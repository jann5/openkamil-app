import test from 'node:test';
import assert from 'node:assert/strict';
import { randomBytes } from 'node:crypto';
import { DOBA, Komputer, MIN, Swiat, Telefon, urzadzenie } from './atrapy.mjs';

const JA = 'ja@example.com';
const ZLY = 'AAAA-AAAA';

test('pierwsze logowanie zakłada konto, a drugie urządzenie widzi to samo konto', async () => {
  const s = new Swiat();
  const p = await s.kod(' Ja@Example.com ');
  assert.equal(p.status, 200);
  assert.deepEqual([p.wazny_s, p.nowy_za_s], [600, 30]);
  assert.equal(s.maile[0].to, JA);
  const kod = s.zMaila();
  const mac = await s.wejdz(p.proba, kod.toLowerCase().replace('-', ' '), urzadzenie('MacBook', 'komputer', true));
  assert.equal(mac.status, 200);
  assert.equal(mac.mail, JA);
  const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
  const m = await s.zapytaj('GET', 'moje', null, { sesja: tel.sesja });
  assert.deepEqual(m.komputery.map(k => [k.nazwa, k.serwer, k.ten, k.zalogowane]), [['MacBook', false, false, true]]);
  assert.deepEqual(m.urzadzenia.map(u => [u.nazwa, u.rodzaj, u.wejscie, u.ten]), [['iPhone', 'telefon', 'mail', true]]);
  assert.equal(s.ile('konta'), 1);
});

test('w bazie nie ma kodu, klucza sesji, znaku urządzenia ani adresu IP', async () => {
  const s = new Swiat();
  const u = urzadzenie('iPhone');
  const p = await s.kod(JA);
  const w = await s.wejdz(p.proba, s.zMaila(), u);
  const db = s.env.BAZA.db;
  const wszystko = ['konta', 'urzadzenia', 'sesje', 'proby', 'kody', 'limity'].map(t => JSON.stringify(db.prepare(`SELECT * FROM ${t}`).all())).join('');
  for (const tajne of [s.zMaila(), s.zMaila().replace('-', ''), w.sesja, u.znak, p.proba, '203.0.113.5']) assert.ok(!wszystko.includes(tajne));
});

test('pięć pomyłek kończy próbę, także równoległych, a dobry kod już nie pomoże', async () => {
  const s = new Swiat();
  const p = await s.kod(JA);
  const u = urzadzenie('iPhone');
  const w = await Promise.all([1, 2, 3, 4, 5].map(() => s.wejdz(p.proba, ZLY, u)));
  assert.deepEqual(w.map(x => x.kod).sort(), ['proby', 'zly', 'zly', 'zly', 'zly']);
  assert.deepEqual(w.filter(x => x.kod === 'zly').map(x => x.zostalo).sort(), [1, 2, 3, 4]);
  assert.equal((await s.wejdz(p.proba, s.zMaila(), u)).kod, 'proby');
  assert.equal(s.ile('konta'), 0);
});

test('obcy, który psuje próby i prosi o kody, nie zamyka właścicielowi drogi', async () => {
  const s = new Swiat();
  for (let i = 0; i < 40; i++) {
    const p = await s.kod(i % 2 ? JA : `ja+${i}@example.com`, { ip: `198.51.100.${i}` });
    if (p.proba) for (let j = 0; j < 5; j++) await s.wejdz(p.proba, ZLY, urzadzenie('obcy'), { ip: `198.51.100.${i}` });
  }
  const doMnie = s.maile.filter(m => m.to === JA).length;
  assert.ok(doMnie <= 9, `${doMnie} maili w godzinę`);
  const p = await s.kod(JA);
  assert.equal(p.status, 200);
  const nr = s.maile.findLastIndex(m => m.to === JA);
  assert.equal((await s.wejdz(p.proba, s.zMaila(nr), urzadzenie('mój'))).status, 200);
});

test('kto wyczerpał swój limit, nie zajmuje kolejki właściciela bez wysłania maila', async () => {
  const s = new Swiat();
  for (let i = 0; i < 5; i++) await s.kod(JA, { ip: '198.51.100.2' }); // skrzynka dobija do swojego limitu
  for (let i = 0; i < 40; i++) { await s.kod(JA, { ip: '198.51.100.1' }); s.teraz += MIN / 2; }
  s.teraz += 10 * MIN;
  await s.kod(JA, { ip: '198.51.100.1' });
  const przed = s.maile.length;
  assert.equal((await s.kod(JA)).status, 200);
  assert.equal(s.maile.length, przed + 1);
});

test('gdy mail nie wyszedł i żaden nie leży w skrzynce, odpowiedź mówi, ile czekać', async () => {
  const s = new Swiat();
  let p;
  for (let i = 0; i < 7; i++) {
    p = await s.kod(JA);
    if (p.proba) assert.equal((await s.wejdz(p.proba, s.zMaila(), urzadzenie(`t${i}`))).status, 200);
  }
  assert.equal(p.status, 429);
  assert.equal(p.za_minut, 10);
  assert.match(p.detail, /Spróbuj za 10 minut/);
});

test('kod: stary po 10 minutach, jednorazowy, powtórzy go tylko to samo urządzenie', async () => {
  const s = new Swiat();
  const p = await s.kod(JA);
  const u = urzadzenie('iPhone');
  const a = await s.wejdz(p.proba, s.zMaila(), u);
  const b = await s.wejdz(p.proba, s.zMaila(), u);
  assert.equal(b.urzadzenie, a.urzadzenie);
  assert.equal((await s.wejdz(p.proba, s.zMaila(), urzadzenie('obcy'))).kod, 'wygasl');
  const q = await s.kod('inny@example.com');
  assert.equal((await s.wejdz(q.proba, s.zMaila(0), u)).kod, 'zly', 'kod z innego adresu');
  s.teraz += 10 * MIN;
  assert.equal((await s.wejdz(q.proba, s.zMaila(), u)).kod, 'wygasl');
  s.teraz += 60 * MIN;
  assert.equal((await s.wejdz(q.proba, s.zMaila(), u)).kod, 'wygasl');
  assert.equal((await s.wejdz('zmyślona', s.zMaila(), u)).kod, 'wygasl');
});

test('odpowiedź na adres z kontem i bez konta jest taka sama', async () => {
  const s = new Swiat();
  await s.zaloguj(JA, urzadzenie('iPhone'));
  const [a, b] = [await s.kod(JA), await s.kod('nowy@example.com')];
  const ksztalt = ({ proba, ...x }) => ({ ...x, proba: proba.length });
  assert.deepEqual(ksztalt(a), ksztalt(b));
  const tresc = m => m.text.replace(/[2-9A-Z]{4}-[2-9A-Z]{4}/, 'KOD');
  assert.equal(tresc(s.maile.at(-1)), tresc(s.maile.at(-2)));
});

test('awaria poczty: druga próba od razu, potem jasna odmowa bez zużycia prób', async () => {
  const s = new Swiat();
  s.poczta = 1;
  assert.equal((await s.kod(JA)).status, 200);
  for (let i = 0; i < 12; i++) {
    s.poczta = 2;
    const p = await s.kod(JA);
    assert.deepEqual([p.status, p.kod], [503, 'poczta']);
  }
  assert.equal(s.ile('kody'), 1);
  assert.equal((await s.kod(JA)).status, 200);
  assert.equal(s.maile.length, 2);
});

test('ten sam telefon wraca na swoje miejsce, a poprzedni klucz żyje jeszcze 10 minut', async () => {
  const s = new Swiat();
  const u = urzadzenie('iPhone');
  const a = await s.zaloguj(JA, u);
  s.teraz += DOBA;
  const p = await s.kod(JA);
  const b = await s.wejdz(p.proba, s.zMaila(), { ...u, nazwa: 'inna' });
  assert.equal(b.urzadzenie, a.urzadzenie);
  s.teraz += 6 * MIN;
  assert.equal((await s.zapytaj('GET', 'moje', null, { sesja: a.sesja })).status, 200);
  s.teraz += 5 * MIN;
  assert.equal((await s.zapytaj('GET', 'moje', null, { sesja: a.sesja })).kod, 'zaloguj');
  const m = await s.zapytaj('GET', 'moje', null, { sesja: b.sesja });
  assert.deepEqual(m.urzadzenia.map(x => x.nazwa), ['iPhone']);
});

test('klucz sesji przedłuża się przy używaniu i wygasa po 180 dniach ciszy', async () => {
  const s = new Swiat();
  const { sesja } = await s.zaloguj(JA, urzadzenie('iPhone'));
  for (let i = 0; i < 3; i++) { s.teraz += 170 * DOBA; await s.porzadki(); assert.equal((await s.zapytaj('GET', 'moje', null, { sesja })).status, 200); }
  s.teraz += 181 * DOBA;
  assert.equal((await s.zapytaj('GET', 'moje', null, { sesja })).kod, 'zaloguj');
});

test('odłączony telefon traci dostęp od razu, komputer dowiaduje się o nim, a cudzego urządzenia nie da się ruszyć', async () => {
  const s = new Swiat();
  const mac = await s.zaloguj(JA, urzadzenie('MacBook', 'komputer', true));
  const u = urzadzenie('iPhone');
  const tel = await s.zaloguj(JA, u);
  const obcy = await s.zaloguj('obcy@example.com', urzadzenie('obcy'));
  assert.equal((await s.zapytaj('POST', `urzadzenia/${tel.urzadzenie}/odlacz`, null, { sesja: obcy.sesja })).status, 404);
  assert.equal((await s.zapytaj('POST', `urzadzenia/${tel.urzadzenie}/odlacz`, null, { sesja: mac.sesja })).status, 200);
  assert.equal((await s.zapytaj('POST', `urzadzenia/${tel.urzadzenie}/odlacz`, null, { sesja: mac.sesja })).status, 200, 'drugi raz też spokojnie');
  assert.equal((await s.zapytaj('GET', 'moje', null, { sesja: tel.sesja })).kod, 'wylogowano');
  const wiadomosc = { status: 200, zalogowane: true, mail: JA, zmiana: null, odlaczone: [{ id: tel.urzadzenie, kiedy: new Date(s.teraz).toISOString(), podpis: null }] };
  assert.deepEqual(await s.zapytaj('GET', 'stan', null, { sesja: mac.sesja }), wiadomosc);
  s.teraz += MIN;
  await s.zapytaj('POST', `urzadzenia/${tel.urzadzenie}/odlacz`, null, { sesja: mac.sesja });
  assert.deepEqual(await s.zapytaj('GET', 'stan', null, { sesja: mac.sesja }), wiadomosc, 'to dalej to samo odłączenie');
  const znow = await s.zaloguj(JA, u);
  assert.equal(znow.urzadzenie, tel.urzadzenie, 'wraca na swoje miejsce');
  assert.deepEqual(await s.zapytaj('GET', 'stan', null, { sesja: mac.sesja }), wiadomosc, 'ponowne logowanie nie ukrywa odłączenia przed komputerem, który spał');
});

test('złodziej skrzynki odłącza telefon trzema drogami, telefon dalej zatrzymuje odzyskanie', async () => {
  const drogi = {
    odlacz: async (s, zl, tel, serwer) => s.zapytaj('POST', `urzadzenia/${tel}/odlacz`, { podpis: new Telefon().odlacza(tel, serwer.urzadzenie) }, { sesja: zl.sesja }),
    wszedzie: async (s, zl) => s.zapytaj('POST', 'wyloguj-wszedzie', null, { sesja: zl.sesja }),
    piecdziesiat: async s => { for (let i = 0; i < 50; i++) await s.zaloguj(JA, urzadzenie(`z${i}`), { ip: `198.51.100.${i}` }); },
  };
  for (const [nazwa, atak] of Object.entries(drogi)) {
    const s = new Swiat();
    const serwer = new Komputer(s, await s.zaloguj(JA, urzadzenie('Serwer', 'serwer', true)));
    const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
    serwer.ufa(tel.urzadzenie, new Telefon());
    const zl = await s.zaloguj(JA, urzadzenie('złodziej', 'komputer', true));
    await atak(s, zl, tel.urzadzenie, serwer);
    // Udawany komputer próbuje jeszcze zatrzeć ślad, a sam serwer też zostaje odłączony.
    await s.zapytaj('POST', 'usuniete', { id: tel.urzadzenie }, { sesja: zl.sesja });
    await s.zapytaj('POST', `urzadzenia/${serwer.urzadzenie}/odlacz`, null, { sesja: (await s.zaloguj(JA, urzadzenie('znów'))).sesja });
    assert.equal((await s.zapytaj('GET', 'moje', null, { sesja: tel.sesja })).kod, 'wylogowano', nazwa);
    assert.equal((await serwer.pyta()).status, 200, `${nazwa}: serwer dalej pyta o stan`);
    assert.equal(serwer.pozwalaZatrzymac(tel.urzadzenie), true, nazwa);
    assert.equal(serwer.wpuszcza(tel.urzadzenie), nazwa === 'piecdziesiat', `${nazwa}: wstrzymany tylko przez odłączenie`);
    await s.zapytaj('POST', 'usuniete', { id: serwer.urzadzenie }, { sesja: zl.sesja });
    const nowy = await s.zaloguj(JA, urzadzenie('nowy telefon'));
    const m = await s.zapytaj('GET', 'moje', null, { sesja: nowy.sesja });
    assert.equal(m.komputery.find(k => k.nazwa === 'Serwer')?.odlaczony, true, `${nazwa}: właściciel dalej widzi swój serwer`);
  }
});

test('odłączenie z podpisem zaufanego telefonu usuwa, a podpis nie ginie pod odłączeniem bez podpisu', async () => {
  const s = new Swiat();
  const mac = new Komputer(s, await s.zaloguj(JA, urzadzenie('MacBook', 'komputer', true)));
  const [ja, zgubiony, u] = [new Telefon(), new Telefon(), urzadzenie('zgubiony')];
  const a = await s.zaloguj(JA, urzadzenie('mój'));
  const b = await s.zaloguj(JA, u);
  mac.ufa(a.urzadzenie, ja);
  mac.ufa(b.urzadzenie, zgubiony);
  const odlacz = (podpis, sesja = a.sesja) => s.zapytaj('POST', `urzadzenia/${b.urzadzenie}/odlacz`, { podpis }, { sesja });
  await odlacz('nie podpis!'); // nieczytelny podpis nie przeszkadza odłączyć
  assert.equal((await mac.pyta()).odlaczone[0].podpis, null);
  assert.deepEqual([mac.wpuszcza(b.urzadzenie), mac.pozwalaZatrzymac(b.urzadzenie)], [false, true]);
  await odlacz(ja.odlacza(b.urzadzenie, 'inny-komputer'));
  await mac.pyta();
  assert.equal(mac.pozwalaZatrzymac(b.urzadzenie), true, 'podpis dla innego komputera tylko wstrzymuje');
  assert.equal((await odlacz(ja.odlacza(b.urzadzenie, mac.urzadzenie))).status, 200);
  await s.zapytaj('POST', 'wyloguj-wszedzie', null, { sesja: a.sesja });
  await mac.pyta();
  assert.equal(mac.pozwalaZatrzymac(b.urzadzenie), false, 'usunięty');
  assert.equal(mac.pozwalaZatrzymac(a.urzadzenie), true, 'podpisujący tylko wstrzymany');

  assert.equal(s.ile('urzadzenia', "nazwa = 'zgubiony'"), 1);
  assert.equal((await s.zapytaj('POST', 'usuniete', { id: b.urzadzenie }, { sesja: a.sesja })).kod, 'wylogowano', 'telefon tego nie potwierdza');
  const obcy = await s.zaloguj('obcy@example.com', urzadzenie('obcy', 'komputer', true));
  await s.zapytaj('POST', 'usuniete', { id: b.urzadzenie }, { sesja: obcy.sesja });
  assert.equal(s.ile('urzadzenia', "nazwa = 'zgubiony'"), 1, 'obcy komputer niczego nie zaciera');
  assert.equal((await s.zapytaj('POST', 'usuniete', { id: b.urzadzenie }, { sesja: mac.sesja })).status, 200);
  assert.equal(s.ile('urzadzenia', "nazwa = 'zgubiony'"), 0, 'po potwierdzeniu nazwa znika');
  assert.notEqual((await s.zaloguj(JA, u)).urzadzenie, b.urzadzenie, 'usunięty wraca jako nowy');
});

test('„Wyloguj” dotyczy tylko tego urządzenia', async () => {
  const s = new Swiat();
  const a = await s.zaloguj(JA, urzadzenie('A'));
  const b = await s.zaloguj(JA, urzadzenie('B', 'przegladarka'));
  assert.equal((await s.zapytaj('POST', 'wyloguj', null, { sesja: a.sesja })).status, 200);
  assert.equal((await s.zapytaj('GET', 'moje', null, { sesja: a.sesja })).kod, 'wylogowano');
  assert.deepEqual((await s.zapytaj('GET', 'moje', null, { sesja: b.sesja })).urzadzenia.map(u => u.nazwa), ['B']);
});

test('„Wyloguj wszędzie” kończy każdą sesję i kod w skrzynce, a komputer wie, kogo odłączyć', async () => {
  const s = new Swiat();
  const mac = await s.zaloguj(JA, urzadzenie('MacBook', 'komputer', true));
  const zlodziej = await s.zaloguj(JA, urzadzenie('udawany', 'komputer', true));
  const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
  const p = await s.kod(JA);
  assert.equal((await s.zapytaj('POST', 'wyloguj-wszedzie', null, { sesja: tel.sesja })).status, 200);
  for (const x of [mac, zlodziej, tel]) assert.equal((await s.zapytaj('GET', 'moje', null, { sesja: x.sesja })).kod, 'wylogowano');
  assert.equal((await s.zapytaj('POST', `urzadzenia/${mac.urzadzenie}/odlacz`, null, { sesja: zlodziej.sesja })).kod, 'wylogowano');
  assert.equal((await s.wejdz(p.proba, s.zMaila(), urzadzenie('obcy'))).kod, 'wygasl');
  assert.deepEqual(await s.zapytaj('GET', 'stan', null, { sesja: mac.sesja }), { status: 200, zalogowane: false, odlaczone: [{ id: tel.urzadzenie, kiedy: new Date(s.teraz).toISOString(), podpis: null }] });
  assert.equal((await s.zapytaj('GET', 'stan', null, { sesja: tel.sesja })).kod, 'wylogowano');
  s.teraz += 30 * DOBA;
  await s.porzadki();
  const nowy = await s.zaloguj(JA, urzadzenie('nowy telefon'));
  const m = await s.zapytaj('GET', 'moje', null, { sesja: nowy.sesja });
  assert.deepEqual(m.komputery.map(k => [k.nazwa, k.zalogowane]).sort(), [['MacBook', false], ['udawany', false]]);
  await s.zapytaj('POST', `urzadzenia/${zlodziej.urzadzenie}/odlacz`, null, { sesja: nowy.sesja });
  assert.equal((await s.zapytaj('GET', 'stan', null, { sesja: zlodziej.sesja })).zalogowane, false);
  assert.equal((await s.zapytaj('POST', 'to-urzadzenie', { nazwa: 'x' }, { sesja: zlodziej.sesja })).kod, 'wylogowano');
});

test('nazwa bez sztuczek, a „pracuje tu Kamil” tylko na komputerze i serwerze', async () => {
  const s = new Swiat();
  const a = await s.zaloguj(JA, urzadzenie('Mac\u202eBook\n\u200b <b>' + 'x'.repeat(200), 'telefon', true));
  let m = await s.zapytaj('GET', 'moje', null, { sesja: a.sesja });
  assert.equal(m.komputery.length, 0);
  assert.ok(m.urzadzenia[0].nazwa.startsWith('Mac Book <b>x') && m.urzadzenia[0].nazwa.length === 60);
  const b = await s.zaloguj(JA, urzadzenie('', 'serwer'));
  await s.zapytaj('POST', 'to-urzadzenie', { kamil: true }, { sesja: b.sesja });
  await s.zapytaj('POST', 'to-urzadzenie', { nazwa: 'Mój serwer' }, { sesja: b.sesja });
  m = await s.zapytaj('GET', 'moje', null, { sesja: b.sesja });
  assert.deepEqual(m.komputery.map(k => [k.nazwa, k.serwer]), [['Mój serwer', true]]);
  const p = await s.kod(JA);
  for (const zle of [null, {}, { znak: 'x', rodzaj: 'telefon' }, { ...urzadzenie('x'), rodzaj: 'lodówka' }]) assert.equal((await s.wejdz(p.proba, s.zMaila(), zle)).kod, 'urzadzenie');
});

test('pięćdziesiąte pierwsze urządzenie kończy sesję najdawniej używanego i nie zgłasza odłączenia', async () => {
  const s = new Swiat();
  const u = urzadzenie('0');
  const pierwsze = await s.zaloguj(JA, u);
  let ostatnie;
  for (let i = 1; i <= 50; i++) ostatnie = await s.zaloguj(JA, urzadzenie(String(i)), { ip: `198.51.100.${i}` });
  assert.equal((await s.zapytaj('GET', 'moje', null, { sesja: pierwsze.sesja })).kod, 'wylogowano');
  assert.equal((await s.zapytaj('GET', 'moje', null, { sesja: ostatnie.sesja })).urzadzenia.length, 50);
  assert.deepEqual((await s.zapytaj('GET', 'stan', null, { sesja: ostatnie.sesja })).odlaczone, []);
  assert.equal((await s.zaloguj(JA, u, { ip: '198.51.100.60' })).urzadzenie, pierwsze.urzadzenie);
});

test('wyłącznik zatrzymuje logowanie, ale nie odłączanie; próba wpuszcza tylko testerów', async () => {
  const s = new Swiat();
  const a = await s.zaloguj(JA, urzadzenie('A'));
  s.env.KONTO = 'wylaczone';
  assert.deepEqual([(await s.kod(JA)).kod, (await s.wejdz('x', 'x', urzadzenie('B'))).kod], ['wylaczone', 'wylaczone']);
  assert.equal((await s.zapytaj('POST', 'wyloguj-wszedzie', null, { sesja: a.sesja })).status, 200);
  s.env.KONTO = 'test';
  s.env.TEST_ADRESY = 'tester@example.com, Drugi@example.com';
  assert.equal((await s.kod(JA)).kod, 'proba');
  assert.equal((await s.kod('drugi@example.com')).status, 200);
});

test('cudza strona, zły adres, brak sekretu, nieznana trasa i brak klucza', async () => {
  const s = new Swiat();
  assert.equal((await s.kod(JA, { naglowki: { origin: 'https://zla.example' } })).status, 403);
  assert.equal((await s.kod(JA, { naglowki: { 'x-openkamil': '' } })).status, 403);
  assert.equal((await s.kod(JA, { naglowki: { origin: 'https://www.openkamil.com' } })).status, 200);
  for (const zly of ['', 'ja', 'ja@x', 'ja@x.pl\nbcc: y@z.pl', 'a\u200bb@x.pl', null, `${'a'.repeat(250)}@x.pl`]) assert.equal((await s.kod(zly)).kod, 'email');
  assert.equal((await s.zapytaj('GET', 'constructor')).status, 404);
  assert.equal((await s.zapytaj('GET', 'moje')).kod, 'zaloguj');
  s.env.SEKRET = '';
  assert.deepEqual([(await s.kod(JA)).status, s.maile.length], [500, 1]);
});

test('limit maili na godzinę zatrzymuje rozsyłanie do obcych', async () => {
  const s = new Swiat({ MAILE_NA_GODZINE: '20' });
  const w = [];
  for (let i = 0; i < 25; i++) w.push((await s.kod(`obcy${i}@example.com`, { ip: `198.51.100.${i}` })).status);
  assert.equal(s.maile.length, 20);
  assert.equal(w.at(-1), 503);
});

test('sprzątanie usuwa kody, próby i limity po godzinie, a ślad po odłączonym po roku', async () => {
  const s = new Swiat();
  const mac = await s.zaloguj(JA, urzadzenie('MacBook', 'komputer', true));
  const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
  await s.zapytaj('POST', 'wyloguj', null, { sesja: tel.sesja });
  s.teraz += 61 * MIN;
  await s.porzadki();
  assert.deepEqual(['kody', 'proby', 'limity'].map(t => s.ile(t, t === 'limity' ? "klucz NOT LIKE 'poczta:%'" : '1')), [0, 0, 0]); // licznik maili z doby jest bez adresów
  for (let i = 0; i < 4; i++) { s.teraz += 91 * DOBA; await s.zapytaj('GET', 'stan', null, { sesja: mac.sesja }); }
  await s.porzadki();
  assert.equal(s.ile('urzadzenia'), 2);
  s.teraz += 2 * DOBA;
  await s.porzadki();
  assert.equal(s.ile('urzadzenia'), 1);
});

test('po roku znika też ślad po tym, co wróciło, i wpis wypchnięty przez 51. urządzenie', async () => {
  const s = new Swiat();
  const [wraca, stary] = [urzadzenie('wraca'), urzadzenie('stary')];
  await s.zaloguj(JA, stary);
  const a = await s.zaloguj(JA, wraca);
  await s.zapytaj('POST', 'wyloguj', { podpis: 'x.y' }, { sesja: a.sesja });
  for (let i = 0; i < 50; i++) await s.zaloguj(JA, urzadzenie(`${i}`), { ip: `198.51.100.${i}` });
  const { sesja } = await s.zaloguj(JA, wraca, { ip: '198.51.100.99' });
  for (let i = 0; i < 5; i++) { s.teraz += 91 * DOBA; await s.zapytaj('GET', 'moje', null, { sesja }); await s.porzadki(); }
  assert.deepEqual([s.ile('urzadzenia', "nazwa = 'stary'"), s.ile('urzadzenia', "nazwa = 'wraca'")], [0, 1]);
  assert.equal(s.ile('urzadzenia', 'odlaczone IS NOT NULL OR podpis IS NOT NULL'), 0);
});

test('mail: kod w treści, a nie w temacie, obie wersje mówią to samo, po polsku i po angielsku', async () => {
  const s = new Swiat();
  for (const jezyk of ['pl', 'en']) {
    await s.zapytaj('POST', 'kod', { email: JA, jezyk });
    const m = s.maile.at(-1);
    const kod = s.zMaila();
    assert.equal(m.subject, jezyk === 'pl' ? 'Twój kod do OpenKamila' : 'Your OpenKamil code');
    assert.ok(m.text.includes(kod));
    for (const zdanie of m.text.split('\n').filter(x => x && x !== 'Kamil' && x !== 'openkamil.com')) assert.ok(m.html.includes(zdanie), zdanie);
    assert.match(m.html, new RegExp(`<html lang="${jezyk}"`));
  }
});

const nr = () => randomBytes(16).toString('hex');

test('prośba o dostęp: komputer dowiaduje się tylko, kto prosi, a obcy niczego', async () => {
  const s = new Swiat();
  const mac = await s.zaloguj(JA, urzadzenie('MacBook', 'komputer', true));
  const mac2 = await s.zaloguj(JA, urzadzenie('Mac Studio', 'komputer', true));
  const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
  const obcy = await s.zaloguj('obcy@example.com', urzadzenie('obcy'));
  assert.equal((await s.zapytaj('POST', 'to-urzadzenie', { adres: 'pokoj.numer.klucz_-' }, { sesja: mac.sesja })).status, 200);
  await s.zapytaj('POST', 'to-urzadzenie', { adres: 'x' }, { sesja: tel.sesja });
  const m = await s.zapytaj('GET', 'moje', null, { sesja: tel.sesja });
  assert.equal(m.komputery.find(k => k.id === mac.urzadzenie).adres, 'pokoj.numer.klucz_-');
  assert.equal(s.ile('urzadzenia', "adres = 'x'"), 0, 'adres ma tylko komputer z Kamilem');

  const n = nr();
  const prosba = (kto, komputer, numer = n) => s.zapytaj('POST', 'prosba', { komputer, nr: numer }, { sesja: kto.sesja });
  const sprawdz = (kto, numer = n) => s.zapytaj('POST', 'prosba/sprawdz', { nr: numer }, { sesja: kto.sesja });
  assert.equal((await sprawdz(mac)).status, 404);
  assert.equal((await prosba(obcy, mac.urzadzenie)).status, 404, 'cudzy komputer');
  assert.equal((await prosba(tel, tel.urzadzenie)).status, 404, 'to nie komputer z Kamilem');
  assert.equal((await prosba(tel, mac.urzadzenie, 'zły')).status, 404);
  assert.equal((await prosba(tel, mac.urzadzenie)).status, 200);
  assert.equal((await prosba(tel, mac2.urzadzenie)).status, 409, 'numer działa raz');
  const w = await sprawdz(mac);
  assert.deepEqual([w.id, w.nazwa, w.odlaczone, w.podpis], [tel.urzadzenie, 'iPhone', null, null]);
  for (const inny of [mac2, tel, obcy]) assert.equal((await sprawdz(inny)).status, 404);
  s.teraz += 61 * MIN;
  assert.equal((await sprawdz(mac)).status, 404);
  await s.porzadki();
  assert.equal(s.ile('prosby'), 0);
});

test('„To nie ja” wyrzuca z konta tylko urządzenie, które prosiło', async () => {
  const s = new Swiat();
  const mac = await s.zaloguj(JA, urzadzenie('MacBook', 'komputer', true));
  const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
  const zlodziej = await s.zaloguj(JA, urzadzenie('obcy'));
  const n = nr();
  await s.zapytaj('POST', 'prosba', { komputer: mac.urzadzenie, nr: n }, { sesja: zlodziej.sesja });
  assert.equal((await s.zapytaj('POST', 'prosba/to-nie-ja', { nr: n }, { sesja: tel.sesja })).status, 404, 'telefon mówi to komputerowi');
  assert.equal((await s.zapytaj('POST', 'prosba/to-nie-ja', { nr: n }, { sesja: mac.sesja })).status, 200);
  assert.equal((await s.zapytaj('GET', 'moje', null, { sesja: zlodziej.sesja })).kod, 'wylogowano');
  assert.equal((await s.zapytaj('POST', 'prosba/sprawdz', { nr: n }, { sesja: mac.sesja })).status, 404);
  assert.equal((await s.zapytaj('GET', 'moje', null, { sesja: tel.sesja })).status, 200);
});

test('jedno urządzenie nie zasypie konta prośbami', async () => {
  const s = new Swiat();
  const mac = await s.zaloguj(JA, urzadzenie('MacBook', 'komputer', true));
  const a = await s.zaloguj(JA, urzadzenie('obcy'));
  const b = await s.zaloguj(JA, urzadzenie('iPhone'));
  let w;
  for (let i = 0; i < 31; i++) w = await s.zapytaj('POST', 'prosba', { komputer: mac.urzadzenie, nr: nr() }, { sesja: a.sesja });
  assert.equal(w.status, 429);
  assert.equal((await s.zapytaj('POST', 'prosba', { komputer: mac.urzadzenie, nr: nr() }, { sesja: b.sesja })).status, 200);
});

test('wejście z kodu QR: raz, 15 minut, tylko od komputera z Kamilem i nigdy jako komputer', async () => {
  const s = new Swiat();
  const mac = await s.zaloguj(JA, urzadzenie('MacBook', 'komputer', true));
  const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
  const daj = async (kto = mac) => s.zapytaj('POST', 'wpust', {}, { sesja: kto.sesja });
  const wejdz = (wpust, u) => s.zapytaj('POST', 'wejscie-qr', { wpust, urzadzenie: u });
  assert.equal((await daj(tel)).status, 404);
  const { wpust } = await daj();
  assert.ok(!JSON.stringify(s.env.BAZA.db.prepare('SELECT * FROM wpusty').all()).includes(wpust));
  const u = urzadzenie('iPad', 'komputer', true);
  const w = await wejdz(wpust, u);
  assert.deepEqual([w.status, w.mail], [200, JA]);
  assert.equal((await wejdz(wpust, u)).urzadzenie, w.urzadzenie);
  assert.equal((await wejdz(wpust, urzadzenie('obcy'))).kod, 'wygasl');
  const m = await s.zapytaj('GET', 'moje', null, { sesja: w.sesja });
  assert.equal(m.komputery.length, 1);
  assert.equal(m.urzadzenia.find(x => x.ten).wejscie, 'qr');
  const drugi = await daj();
  s.teraz += 15 * MIN;
  assert.equal((await wejdz(drugi.wpust, urzadzenie('późny'))).kod, 'wygasl');
  const trzeci = await daj();
  await s.zapytaj('POST', 'wyloguj-wszedzie', {}, { sesja: tel.sesja });
  assert.equal((await wejdz(trzeci.wpust, urzadzenie('obcy'))).kod, 'wygasl');
  assert.equal((await wejdz(undefined, urzadzenie('obcy'))).kod, 'wygasl');
  s.env.KONTO = 'wylaczone';
  assert.equal((await wejdz(wpust, u)).status, 503);
});
