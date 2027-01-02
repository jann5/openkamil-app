import test from 'node:test';
import assert from 'node:assert/strict';
import { obsluz } from '../worker.js';
import { podpisPasuje } from '../zmiany.js';
import { WARUNKI } from '../teksty.js';
import { DOBA, MIN, Mac, Swiat, urzadzenie } from './atrapy.mjs';

const JA = 'ja@example.com';
const NOWY = 'nowy@example.com';
const TABELE = ['konta', 'urzadzenia', 'sesje', 'kody', 'proby', 'prosby', 'wpusty', 'zmiany'];

/** Właściciel z komputerem, który założył konto, i ktoś, kto wszedł przez jego skrzynkę. */
async function wlascicielIZlodziej(env) {
  const s = new Swiat(env);
  const mac = await new Mac('Mac Studio').zaloguj(s, JA);
  const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
  const zly = await new Mac('Mac Studio').zaloguj(s, JA);
  return { s, mac, tel, zly };
}
const usun = (s, kto, d = {}) => s.zapytaj('POST', 'usun-konto', { jezyk: 'pl', ...d }, { sesja: kto.sesja });
const mail = (s, kto, d = {}) => s.zapytaj('POST', 'mail', { nowy: NOWY, jezyk: 'pl', ...d }, { sesja: kto.sesja });
const kod = (s, kto, k) => s.zapytaj('POST', 'mail/kod', { kod: k }, { sesja: kto.sesja });
const moje = (s, kto) => s.zapytaj('GET', 'moje', null, { sesja: kto.sesja });

test('usunięcie: komputer potwierdza, a w bazie nie zostaje nic poza skrótami limitów', async () => {
  const { s, mac, tel } = await wlascicielIZlodziej();
  await s.zapytaj('POST', 'wpust', {}, { sesja: mac.sesja });
  await s.zapytaj('POST', 'prosba', { komputer: mac.urzadzenie, nr: 'a'.repeat(32) }, { sesja: tel.sesja });
  await s.kod(JA);
  assert.deepEqual((await moje(s, tel)).potwierdza, { id: mac.urzadzenie, nazwa: 'Mac Studio', ten: false });
  assert.deepEqual(await usun(s, mac, await mac.zgoda(s, 'usun', JA)), { status: 200, usuniete: true });
  assert.deepEqual(TABELE.map(t => s.ile(t)), TABELE.map(() => 0));
  assert.equal(s.maile.at(-1).to, JA);
  assert.equal(s.maile.at(-1).subject, 'Twoje konto OpenKamil zostało usunięte');
  assert.equal((await moje(s, tel)).kod, 'zaloguj');
  const limity = JSON.stringify(s.env.BAZA.db.prepare('SELECT * FROM limity').all());
  assert.ok(!limity.includes('example.com'));
  s.teraz += 61 * MIN;
  await s.porzadki();
  assert.equal(s.ile('limity', "klucz NOT LIKE 'poczta:%'"), 0);
  s.teraz += DOBA;
  await s.porzadki();
  assert.equal(s.ile('limity'), 0);
});

test('usunięcie działa także przy wyłączonym koncie i gdy mail o nim nie wyjdzie', async () => {
  const { s, mac } = await wlascicielIZlodziej();
  s.env.KONTO = 'wylaczone';
  const z = await mac.zgoda(s, 'usun', JA);
  s.poczta = 2;
  assert.equal((await usun(s, mac, z)).usuniete, true);
  assert.equal(s.ile('konta'), 0);
});

test('złodziej skrzynki i świeżo zalogowany telefon nie usuną od razu konta ani nie zmienią maila', async () => {
  const { s, mac, tel, zly } = await wlascicielIZlodziej();
  const ile = s.maile.length;
  for (const kto of [tel, zly]) {
    assert.equal((await s.zapytaj('POST', 'zgoda', {}, { sesja: kto.sesja })).kod, 'na_komputerze');
    for (const w of [await mail(s, kto), await kod(s, kto, 'AAAA-AAAA')]) assert.deepEqual([w.status, w.kod, w.komputer], [403, 'na_komputerze', 'Mac Studio']);
  }
  // Odłącza komputer właściciela, każe mu „usunąć klucz” i loguje się od nowa. Dalej potwierdza tylko tamten.
  await s.zapytaj('POST', `urzadzenia/${mac.urzadzenie}/odlacz`, {}, { sesja: zly.sesja });
  await s.zapytaj('POST', 'usuniete', { id: mac.urzadzenie }, { sesja: zly.sesja });
  await zly.zaloguj(s, JA);
  assert.equal((await mail(s, zly)).kod, 'na_komputerze');
  await s.porzadki();
  assert.equal(s.ile('zmiany'), 0);
  assert.equal(s.maile.slice(ile).filter(m => m.subject !== 'Twój kod do OpenKamila').length, 0);
  // Właściciel loguje swój komputer ponownie i dalej może wszystko.
  await mac.zaloguj(s, JA);
  assert.equal((await usun(s, mac, await mac.zgoda(s, 'usun', JA))).usuniete, true);
});

test('podstawiony nowy klucz komputera nic nie daje', async () => {
  const { s, mac, zly } = await wlascicielIZlodziej();
  // Zna nawet tajny znak komputera, ale nie jego klucz: podaje własny.
  await s.zaloguj(JA, { ...mac.opis, klucz: zly.opis.klucz });
  const w = await s.zaloguj(JA, { ...mac.opis, klucz: zly.opis.klucz });
  const { numer, urzadzenie: id } = await s.zapytaj('POST', 'zgoda', {}, { sesja: w.sesja });
  assert.equal((await usun(s, w, { numer, podpis: zly.podpisz('usun', id, numer, JA) })).kod, 'zgoda');
  assert.equal((await usun(s, w)).kod, 'zgoda');
  assert.equal((await usun(s, w, { numer, podpis: 'x' })).kod, 'zgoda');
  assert.equal(s.ile('konta'), 1);
});

test('stara zgoda, zgoda na co innego i zgoda na inny adres nie działają', async () => {
  const { s, mac } = await wlascicielIZlodziej();
  const naMail = await mac.zgoda(s, 'mail', NOWY);
  assert.equal((await usun(s, mac, naMail)).kod, 'zgoda', 'to była zgoda na zmianę maila');
  assert.equal((await mail(s, mac, { ...naMail, nowy: 'zly@example.com' })).kod, 'zgoda');
  assert.equal((await mail(s, mac, naMail)).status, 200);
  assert.equal((await mail(s, mac, naMail)).kod, 'zgoda', 'drugi raz ta sama');
  const stara = await mac.zgoda(s, 'usun', JA);
  s.teraz += 6 * MIN;
  assert.equal((await usun(s, mac, stara)).kod, 'zgoda', 'po pięciu minutach');
  const pierwsza = await mac.zgoda(s, 'usun', JA);
  await mac.zgoda(s, 'usun', JA);
  assert.equal((await usun(s, mac, pierwsza)).kod, 'zgoda', 'nowa unieważnia poprzednią');
  assert.equal(s.ile('konta'), 1);
});

test('dwa kliknięcia naraz: jedno usunięcie i jedna wiadomość', async () => {
  const { s, mac } = await wlascicielIZlodziej();
  const z = await mac.zgoda(s, 'usun', JA);
  const ile = s.maile.length;
  const w = await Promise.all([usun(s, mac, z), usun(s, mac, z)]);
  assert.equal(w.filter(x => x.usuniete).length, 1);
  assert.equal(s.maile.length - ile, 1);
});

test('zmiana maila: kod na nowy adres, wiadomość na stary, a loguje już tylko nowy', async () => {
  const { s, mac, tel } = await wlascicielIZlodziej();
  await s.kod(JA); // ten kod leży w starej skrzynce
  const stary = { kod: s.zMaila(), proba: (await s.kod(JA)).proba };
  assert.equal((await mail(s, mac, await mac.zgoda(s, 'mail', NOWY))).status, 200);
  assert.deepEqual([s.maile.at(-1).to, s.maile.at(-1).subject], [NOWY, 'Potwierdź nowy adres w OpenKamilu']);
  assert.equal((await moje(s, tel)).mail, JA, 'do podania kodu działa stary');
  assert.deepEqual(await kod(s, mac, s.zMaila()), { status: 200, mail: NOWY });
  assert.equal(s.maile.at(-1).to, JA);
  assert.ok(!s.maile.at(-1).text.includes(NOWY) && !s.maile.at(-1).html.includes(NOWY), 'starej skrzynce nie mówimy, jaki jest nowy adres');
  assert.equal((await moje(s, tel)).mail, NOWY);
  assert.equal((await s.zapytaj('GET', 'stan', null, { sesja: mac.sesja })).mail, NOWY);
  assert.equal((await s.wejdz(stary.proba, stary.kod, urzadzenie('złodziej'))).status, 410);
  const nowy = await s.zaloguj(NOWY, urzadzenie('iPad'));
  assert.equal((await moje(s, nowy)).urzadzenia.length, 2);
  const obcy = await s.zaloguj(JA, urzadzenie('złodziej'));
  assert.equal((await moje(s, obcy)).urzadzenia.length, 1, 'stary adres zakłada już tylko nowe, puste konto');
  assert.deepEqual((await moje(s, mac)).potwierdza, { id: mac.urzadzenie, nazwa: 'Mac Studio', ten: true });
});

test('przerwana albo nieudana zmiana maila zostawia stary adres', async () => {
  const { s, mac, tel, zly } = await wlascicielIZlodziej();
  const zmien = async nowy => mail(s, mac, { nowy, ...(await mac.zgoda(s, 'mail', nowy)) });
  s.poczta = 2;
  assert.equal((await zmien(NOWY)).kod, 'poczta');
  assert.equal(s.ile('zmiany'), 0);
  await zmien(NOWY);
  const dobry = s.zMaila();
  assert.equal((await kod(s, zly, dobry)).kod, 'na_komputerze', 'kod bez komputera to za mało');
  for (let i = 0; i < 5; i++) assert.equal((await kod(s, mac, 'AAAA-AAAA')).kod, i < 4 ? 'zly' : 'proby');
  assert.equal((await kod(s, mac, dobry)).kod, 'wygasl');
  await zmien(NOWY);
  s.teraz += 11 * MIN;
  assert.equal((await kod(s, mac, s.zMaila())).kod, 'wygasl');
  // Kod do logowania nie potwierdza zmiany, a kod zmiany nie loguje.
  await zmien(NOWY);
  const zmiany = s.zMaila();
  const { proba } = await s.kod(NOWY);
  assert.equal((await kod(s, mac, s.zMaila())).kod, 'zly');
  assert.equal((await s.wejdz(proba, zmiany, urzadzenie('x'))).kod, 'zly');
  assert.equal((await moje(s, tel)).mail, JA);
  assert.equal((await s.zaloguj(JA, urzadzenie('iPad'))).mail, JA);
});

test('adres z własnym kontem zdradzamy dopiero temu, kto ma jego skrzynkę', async () => {
  const { s, mac } = await wlascicielIZlodziej();
  await s.zaloguj(NOWY, urzadzenie('inny'));
  assert.equal((await mail(s, mac, await mac.zgoda(s, 'mail', NOWY))).status, 200);
  assert.equal((await kod(s, mac, s.zMaila())).kod, 'zajety');
  assert.deepEqual([(await moje(s, mac)).mail, s.ile('konta')], [JA, 2]);
  assert.equal((await mail(s, mac, { nowy: JA })).kod, 'ten_sam');
});

test('maile z kodem na nowy adres mają limit, a w próbie idą tylko do testujących', async () => {
  const { s, mac } = await wlascicielIZlodziej();
  let w;
  for (let i = 0; i < 6; i++) w = await mail(s, mac, await mac.zgoda(s, 'mail', NOWY));
  assert.equal(w.status, 429);
  Object.assign(s.env, { KONTO: 'test', TEST_ADRESY: JA });
  assert.equal((await mail(s, mac, await mac.zgoda(s, 'mail', NOWY))).kod, 'proba');
});

const strona = async (s, metoda, link) => {
  const r = await obsluz(new Request(link, { method: metoda }), s.env, s.teraz);
  return { status: r.status, csp: r.headers.get('content-security-policy'), html: await r.text() };
};
const linkZMaila = m => /https:\/\/openkamil\.com\/konto\/odwolaj\S+/.exec(m.text)[0];

test('konto bez komputera: 7 dni, wiadomość na stary adres i odwołanie z maila', async () => {
  const s = new Swiat();
  const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
  assert.equal((await moje(s, tel)).potwierdza, null);
  const ile = s.maile.length;
  const w = await Promise.all([usun(s, tel), usun(s, tel)]);
  assert.deepEqual(w.map(x => x.czeka), Array(2).fill(new Date(s.teraz + 7 * DOBA).toISOString()));
  assert.equal(s.maile.length - ile, 1, 'dwa kliknięcia, jeden mail');
  assert.equal(s.maile.at(-1).to, JA);
  assert.deepEqual((await moje(s, tel)).zmiana, { co: 'usun', kiedy: w[0].czeka, komputer: null, odezwal: false });
  assert.equal((await mail(s, tel)).kod, 'czeka');
  const link = linkZMaila(s.maile.at(-1));
  const p = await strona(s, 'GET', link);
  assert.equal(p.status, 200);
  assert.match(p.csp, /default-src 'none'/);
  assert.equal(s.ile('zmiany'), 1, 'samo otwarcie linku niczego nie odwołuje');
  assert.match((await strona(s, 'POST', link)).html, /Odwołane/);
  assert.equal((await strona(s, 'POST', link)).status, 410);
  assert.equal((await strona(s, 'GET', 'https://openkamil.com/konto/odwolaj')).status, 410);
  s.teraz += 8 * DOBA;
  await s.porzadki();
  assert.equal(s.ile('konta'), 1);
});

test('konto bez komputera: po 7 dniach usuwa się samo, dzień wcześniej jeszcze nie', async () => {
  const s = new Swiat();
  const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
  const zly = await new Mac('podstawiony').zaloguj(s, JA); // dodany później, więc niczego nie przyspieszy
  assert.ok((await usun(s, zly, { numer: 'x', podpis: 'x' })).czeka);
  assert.equal((await s.zapytaj('POST', 'zmiana/odwolaj', {}, { sesja: tel.sesja })).status, 200, 'odwoła każde urządzenie z konta');
  await usun(s, tel);
  s.teraz += 6 * DOBA;
  await s.porzadki();
  assert.equal(s.ile('konta'), 1);
  s.teraz += DOBA;
  await s.porzadki();
  assert.deepEqual(TABELE.map(t => s.ile(t)), TABELE.map(() => 0));
  assert.equal(s.maile.at(-1).subject, 'Twoje konto OpenKamil zostało usunięte');
});

test('konto bez komputera: bez wiadomości na stary adres nic się nie wykona', async () => {
  const s = new Swiat();
  const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
  s.poczta = 2;
  assert.equal((await usun(s, tel)).kod, 'poczta');
  assert.equal(s.ile('zmiany'), 0);
  // Worker padł między zapisem a wysłaniem maila.
  s.env.BAZA.db.exec(`INSERT INTO zmiany (konto_id, co, jezyk, od, kiedy) SELECT id, 'usun', 'pl', ${s.teraz}, ${s.teraz} FROM konta`);
  await s.porzadki();
  assert.equal(s.ile('konta'), 1);
});

test('konto bez komputera: zmiana maila po kodzie z nowej skrzynki i 7 dniach', async () => {
  const s = new Swiat();
  const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
  await mail(s, tel);
  const w = await kod(s, tel, s.zMaila());
  assert.ok(w.czeka);
  assert.deepEqual([s.maile.at(-1).to, (await moje(s, tel)).mail], [JA, JA]);
  assert.ok(!s.maile.at(-1).text.includes(NOWY));
  await s.porzadki();
  assert.equal((await moje(s, tel)).mail, JA);
  s.teraz += 7 * DOBA;
  await s.porzadki();
  assert.equal((await moje(s, tel)).mail, NOWY);
});

/* ---------- komputer, który założył konto, przepadł ---------- */

const doby = async (s, ile) => { for (let i = 0; i < ile * 24; i += 6) { s.teraz += DOBA / 4; await s.porzadki(); } };

test('przepadły komputer: 7 dni od prośby i 21 dni ciszy, mail z datą, a „Odwołaj” z każdego urządzenia', async () => {
  const { s, mac, tel, zly } = await wlascicielIZlodziej();
  const slyszany = s.teraz;
  await mac.zyje(s);
  await doby(s, 2);
  const w = await usun(s, tel);
  assert.equal(w.czeka, new Date(slyszany + 21 * DOBA).toISOString(), 'dłuższy z terminów');
  const m = s.maile.at(-1);
  assert.deepEqual([m.to, m.subject], [JA, 'Prośba o usunięcie Twojego konta OpenKamil']);
  assert.ok(m.text.includes('Mac Studio') && m.text.includes('16 stycznia'), m.text);
  const zmiana = { co: 'usun', kiedy: w.czeka, komputer: 'Mac Studio', odezwal: false };
  for (const kto of [mac, tel, zly]) assert.deepEqual((await moje(s, kto)).zmiana, zmiana);
  assert.deepEqual((await s.zapytaj('GET', 'stan', null, { sesja: mac.sesja })).zmiana, zmiana);
  assert.equal((await s.zapytaj('POST', 'zmiana/odwolaj', {}, { sesja: zly.sesja })).status, 200);
  assert.equal((await moje(s, tel)).zmiana, null);

  await usun(s, tel);
  await doby(s, 18.75);
  assert.equal(s.ile('konta'), 1, 'chwilę przed terminem');
  await doby(s, 0.5);
  assert.deepEqual(TABELE.map(t => s.ile(t)), TABELE.map(() => 0));
  assert.equal(s.maile.at(-1).subject, 'Twoje konto OpenKamil zostało usunięte');
});

test('komputer dawno milczy: i tak 7 dni od prośby, a link z maila odwołuje', async () => {
  const { s, tel } = await wlascicielIZlodziej();
  await doby(s, 60);
  const w = await usun(s, tel);
  assert.equal(w.czeka, new Date(s.teraz + 7 * DOBA).toISOString());
  const link = linkZMaila(s.maile.at(-1));
  await doby(s, 6.75);
  assert.equal(s.ile('konta'), 1);
  assert.match((await strona(s, 'POST', link)).html, /Odwołane/);
  await doby(s, 30);
  assert.equal(s.ile('konta'), 1);
  await usun(s, tel);
  s.poczta = 2; // wiadomość o prośbie nie wyszła, więc nic się nie wykona
  await s.zapytaj('POST', 'zmiana/odwolaj', {}, { sesja: tel.sesja });
  assert.equal((await usun(s, tel)).kod, 'poczta');
  await doby(s, 30);
  assert.equal(s.ile('konta'), 1);
});

test('odłączenie, „Wyloguj wszędzie”, nowe logowania i rok porządków nie skracają ani nie omijają 21 dni', async () => {
  const { s, mac, zly } = await wlascicielIZlodziej();
  await doby(s, 30);
  await mac.zyje(s);
  const od = s.teraz;
  const granica = new Date(od + 21 * DOBA).toISOString();
  const kiedy = async kto => { await s.zapytaj('POST', 'zmiana/odwolaj', {}, { sesja: kto.sesja }); return (await usun(s, kto)).czeka; };
  await s.zapytaj('POST', `urzadzenia/${mac.urzadzenie}/odlacz`, {}, { sesja: zly.sesja });
  await s.zapytaj('POST', 'usuniete', { id: mac.urzadzenie }, { sesja: zly.sesja });
  assert.equal(await kiedy(zly), granica, 'po odłączeniu');
  await s.zapytaj('POST', 'wyloguj-wszedzie', {}, { sesja: zly.sesja });
  await zly.zaloguj(s, JA);
  assert.equal(await kiedy(zly), granica, 'po „Wyloguj wszędzie” i nowym logowaniu');
  // Zna tajny znak komputera i podaje własny klucz: dalej liczy się tamten.
  const udaje = await s.zaloguj(JA, { ...mac.opis, klucz: zly.opis.klucz });
  assert.equal((await usun(s, udaje)).kod, 'zgoda');
  s.teraz += 61 * MIN;
  for (let i = 0; i < 52; i++) { await s.zaloguj(JA, urzadzenie(`x${i}`), { ip: `203.0.${i}.7` }); s.teraz += 5 * MIN; }
  await zly.zaloguj(s, JA);
  assert.equal(await kiedy(zly), granica, 'po pięćdziesięciu urządzeniach');
  // Rok bez śladu: wpis komputera zostaje, a konto nie spada na drogę bez komputera.
  await s.zapytaj('POST', 'zmiana/odwolaj', {}, { sesja: zly.sesja });
  for (let i = 0; i < 5; i++) { s.teraz += 91 * DOBA; await moje(s, zly); await s.porzadki(); }
  assert.equal((await moje(s, zly)).potwierdza.nazwa, 'Mac Studio');
  assert.equal((await mail(s, zly)).kod, 'na_komputerze', 'maila bez niego nie zmieni nikt');
  // Nawet gdyby wpis zniknął, rozstrzyga klucz zapisany na koncie.
  s.env.BAZA.db.exec('UPDATE urzadzenia SET znak_skrot = NULL');
  await mac.zyje(s);
  assert.equal(await kiedy(zly), new Date(s.teraz + 21 * DOBA).toISOString());
  assert.equal((await mail(s, zly)).kod, 'na_komputerze');
});

test('sesja komputera i jego wpis to nie znak życia, liczy się tylko podpis', async () => {
  const { s, mac, tel } = await wlascicielIZlodziej();
  await doby(s, 20);
  await usun(s, tel);
  const przed = s.env.BAZA.db.prepare('SELECT slyszany FROM konta').get().slyszany;
  for (let i = 0; i < 6; i++) {
    await doby(s, 1);
    await s.zapytaj('GET', 'stan', null, { sesja: mac.sesja });
    await s.zapytaj('POST', 'to-urzadzenie', { nazwa: 'Mac Studio', kamil: true }, { sesja: mac.sesja });
    await mac.zaloguj(s, JA);
  }
  assert.equal(s.env.BAZA.db.prepare('SELECT slyszany FROM konta').get().slyszany, przed);
});

test('komputer się odezwał: samo nic się nie usuwa, czeka na niego, także gdy jest wylogowany', async () => {
  const { s, mac, tel, zly } = await wlascicielIZlodziej();
  await s.zapytaj('POST', `urzadzenia/${mac.urzadzenie}/odlacz`, {}, { sesja: zly.sesja });
  await doby(s, 30);
  await usun(s, zly);
  await doby(s, 6);
  const w = await mac.zyje(s);
  assert.equal(w.zna, true);
  assert.deepEqual(w.prosby.map(p => p.mail), [JA]);
  assert.deepEqual((await moje(s, tel)).zmiana, { co: 'usun', kiedy: null, komputer: 'Mac Studio', odezwal: true });
  assert.equal((await usun(s, zly)).czeka, null, 'ponowna prośba nie zaczyna od nowa');
  await doby(s, 100);
  assert.equal(s.ile('konta'), 1);
  // Zostawia konto, a zużyta decyzja nie działa na następną prośbę.
  const [stara] = w.prosby;
  assert.deepEqual(await mac.zyje(s, 'zostaw', stara), { status: 200, zna: true, prosby: [], urzadzenia: [mac.urzadzenie] });
  assert.equal((await moje(s, tel)).zmiana, null);
  await usun(s, tel);
  assert.equal((await mac.zyje(s, 'usun', stara)).kod, 'zgoda');
  const [nowa] = (await mac.zyje(s)).prosby;
  s.env.KONTO = 'wylaczone'; // wyłącznik logowania tego nie zatrzymuje
  assert.deepEqual(await mac.zyje(s, 'usun', nowa), { status: 200, zna: true, prosby: [], urzadzenia: [] });
  assert.equal(s.ile('konta'), 0);
  assert.equal(s.maile.at(-1).subject, 'Twoje konto OpenKamil zostało usunięte');
  assert.equal((await mac.zyje(s)).zna, false);
});

test('znaku życia ani decyzji nie da się podrobić, powtórzyć ani użyć do czego innego', async () => {
  const { s, mac, tel, zly } = await wlascicielIZlodziej();
  const slyszany = () => s.env.BAZA.db.prepare('SELECT slyszany FROM konta').get().slyszany;
  const na_starcie = slyszany();
  await usun(s, tel);
  const klucz = mac.opis.klucz;
  assert.deepEqual(await zly.zyje(s), { status: 200, zna: false, prosby: [], urzadzenia: [] }, 'cudzy klucz nic nie widzi i niczego nie przedłuża');
  const cudzy = (await s.zapytaj('POST', 'zyje/numer', { klucz })).numer;
  for (const zamiast of [{ klucz }, { klucz, numer: cudzy }]) assert.equal((await zly.zyje(s, '', {}, { zamiast })).kod, 'zgoda');
  assert.equal((await mac.zyje(s, '', {}, { numer: `${s.teraz}.${'a'.repeat(64)}` })).kod, 'zgoda', 'zmyślony numer');
  assert.equal((await mac.zyje(s, '', {}, { numer: '' })).kod, 'zgoda');
  assert.equal((await s.zapytaj('POST', 'zyje/numer', { klucz: 'x' })).status, 400);
  assert.equal(slyszany(), na_starcie);

  // Podpis pod samym „działam” nie jest decyzją, a zgoda na usunięcie ze zwykłej drogi nie jest znakiem życia.
  const [p] = (await mac.zyje(s)).prosby;
  assert.equal((await mac.zyje(s, '', {}, { zamiast: { decyzja: 'usun', konto: p.konto, od: p.od } })).kod, 'zgoda');
  assert.equal((await mac.zyje(s, 'zostaw', p, { zamiast: { decyzja: 'usun' } })).kod, 'zgoda');
  assert.equal((await mac.zyje(s, 'usun', { ...p, konto: 'kon_inne' })).kod, 'zgoda');
  assert.equal(s.ile('konta'), 1);

  // Powtórzony podpis nie przesuwa chwili, a po pięciu minutach nie działa wcale.
  const numer = (await s.zapytaj('POST', 'zyje/numer', { klucz })).numer;
  const chwila = s.teraz;
  await mac.zyje(s, '', {}, { numer });
  s.teraz += 4 * MIN;
  await mac.zyje(s, '', {}, { numer });
  assert.equal(slyszany(), chwila);
  s.teraz += 2 * MIN;
  assert.equal((await mac.zyje(s, '', {}, { numer })).kod, 'zgoda');
});

test('jeden komputer założył dwa konta: decyzja dotyczy tylko jednego', async () => {
  const s = new Swiat();
  const mac = await new Mac('Mac Studio').zaloguj(s, JA);
  const { sesja, urzadzenie: pierwszy } = mac;
  await mac.zaloguj(s, NOWY);
  const oba = [pierwszy, mac.urzadzenie];
  // Cudze konto, na które ten komputer tylko się zalogował, nie jest jego.
  const obcy = await new Mac('Mac kogoś').zaloguj(s, 'ktos@example.com');
  await s.zaloguj('ktos@example.com', mac.opis);
  assert.deepEqual((await mac.zyje(s)).urzadzenia, oba);
  assert.deepEqual((await obcy.zyje(s)).urzadzenia, [obcy.urzadzenie]);
  await usun(s, await s.zaloguj(JA, urzadzenie('iPhone')));
  await usun(s, await s.zaloguj(NOWY, urzadzenie('iPhone')));
  const { prosby } = await mac.zyje(s);
  assert.deepEqual(prosby.map(p => p.mail), [JA, NOWY]);
  assert.deepEqual((await mac.zyje(s, 'usun', prosby[0])).prosby.map(p => p.mail), [NOWY]);
  assert.equal((await moje(s, { sesja })).status, 401);
  assert.equal((await moje(s, mac)).mail, NOWY);
});

/* ---------- ktoś ze skrzynką nie zablokuje komputera, który założył konto ---------- */

const wszedzie = (s, kto) => s.zapytaj('POST', 'wyloguj-wszedzie', {}, { sesja: kto.sesja });
const odlacz = (s, kto, kogo) => s.zapytaj('POST', `urzadzenia/${kogo.urzadzenie}/odlacz`, {}, { sesja: kto.sesja });
const odwolaj = (s, kto) => s.zapytaj('POST', 'zmiana/odwolaj', {}, { sesja: kto.sesja });
const zamiar = async (s, mac, nowy = NOWY) => mail(s, mac, { nowy, ...(await mac.zgoda(s, 'mail', nowy)) });

test('„Wyloguj wszędzie” nie zabiera pierwszemu komputerowi zmiany maila ani usunięcia, choćby powtarzane', async () => {
  const { s, mac, tel, zly } = await wlascicielIZlodziej();
  await wszedzie(s, zly);
  await zly.zaloguj(s, JA);
  assert.equal((await zamiar(s, mac)).status, 200);
  const k = s.zMaila();
  await wszedzie(s, zly); // także między prośbą a kodem
  assert.deepEqual(await kod(s, mac, k), { status: 200, mail: NOWY });
  assert.equal((await usun(s, mac, await mac.zgoda(s, 'usun', NOWY))).usuniete, true);
  assert.equal(s.ile('konta'), 0);
  assert.equal((await moje(s, tel)).status, 401);
});

test('wylogowany pierwszy komputer może tylko to: list ani cudzych urządzeń nie rusza, a inne wylogowane nie mogą nic', async () => {
  const { s, mac, tel, zly } = await wlascicielIZlodziej();
  await wszedzie(s, zly);
  for (const w of [await moje(s, mac), await wszedzie(s, mac), await odwolaj(s, mac), await odlacz(s, mac, tel)]) assert.equal(w.kod, 'wylogowano');
  for (const kto of [tel, zly]) for (const w of [await usun(s, kto), await mail(s, kto), await kod(s, kto, 'AAAA-AAAA')]) assert.equal(w.kod, 'wylogowano');
  assert.equal((await usun(s, mac)).kod, 'zgoda', 'bez podpisu nic');
  const z = await mac.zgoda(s, 'mail', NOWY);
  assert.equal((await mail(s, mac, z)).status, 200);
  assert.equal((await mail(s, mac, z)).kod, 'zgoda', 'powtórzona zgoda dalej nie działa');
  const stara = await mac.zgoda(s, 'usun', JA);
  s.teraz += 6 * MIN;
  assert.equal((await usun(s, mac, stara)).kod, 'zgoda', 'ani spóźniona');
});

test('obcy odłącza pierwszy komputer: ten usuwa konto swoim podpisem, ale maila nie zmieni', async () => {
  const { s, mac, zly } = await wlascicielIZlodziej();
  const stara = await mac.zgoda(s, 'usun', JA);
  const naMail = await mac.zgoda(s, 'mail', NOWY);
  await odlacz(s, zly, mac);
  await wszedzie(s, zly);
  await zly.zaloguj(s, JA);
  // Zmiana maila: ani numeru, ani zgody sprzed odłączenia, ani zgody wydanej na usunięcie.
  assert.deepEqual(await s.zapytaj('POST', 'zgoda', { co: 'mail' }, { sesja: mac.sesja }).then(w => [w.status, w.kod, w.odlaczony, w.numer]), [401, 'wylogowano', true, undefined]);
  const { numer, urzadzenie: id } = await s.zapytaj('POST', 'zgoda', { co: 'usun' }, { sesja: mac.sesja });
  const maili = s.maile.length;
  for (const z of [{}, naMail, { numer, podpis: mac.podpisz('mail', id, numer, NOWY) }]) assert.equal((await mail(s, mac, z)).kod, 'wylogowano');
  assert.equal((await kod(s, mac, 'AAAA-AAAA')).kod, 'wylogowano');
  assert.equal(s.maile.length, maili);
  // Reszta konta też jest dla niego zamknięta.
  for (const w of [await moje(s, mac), await wszedzie(s, mac), await odwolaj(s, mac), await odlacz(s, mac, zly)]) assert.equal(w.kod, 'wylogowano');
  // Usunięcie: stara zgoda, brak zgody i cudzy klucz nie, świeży podpis tak.
  assert.equal((await usun(s, mac, stara)).kod, 'zgoda');
  assert.equal((await usun(s, mac)).kod, 'zgoda');
  const druga = await s.zapytaj('POST', 'zgoda', { co: 'usun' }, { sesja: mac.sesja });
  assert.equal((await usun(s, mac, { numer: druga.numer, podpis: zly.podpisz('usun', id, druga.numer, JA) })).kod, 'zgoda');
  assert.equal(s.ile('konta'), 1);
  assert.deepEqual(await usun(s, mac, await mac.zgoda(s, 'usun', JA)), { status: 200, usuniete: true });
  assert.equal(s.ile('konta'), 0);
});

test('numer wydany na usunięcie nie działa przy zmianie maila, choćby podpis był dobry, i odwrotnie', async () => {
  const { s, mac } = await wlascicielIZlodziej();
  const a = await s.zapytaj('POST', 'zgoda', { co: 'usun' }, { sesja: mac.sesja });
  assert.equal((await mail(s, mac, { numer: a.numer, podpis: mac.podpisz('mail', a.urzadzenie, a.numer, NOWY) })).kod, 'zgoda');
  const b = await s.zapytaj('POST', 'zgoda', { co: 'mail' }, { sesja: mac.sesja });
  assert.equal((await usun(s, mac, { numer: b.numer, podpis: mac.podpisz('usun', b.urzadzenie, b.numer, JA) })).kod, 'zgoda');
  assert.equal(s.ile('konta'), 1);
});

test('po własnym „Wyloguj” pierwszy komputer usuwa konto bez logowania, a mail zmienia po zalogowaniu', async () => {
  const { s, mac } = await wlascicielIZlodziej();
  await s.zapytaj('POST', 'wyloguj', {}, { sesja: mac.sesja });
  assert.deepEqual(await s.zapytaj('GET', 'stan', null, { sesja: mac.sesja }).then(w => [w.zalogowane, w.odlaczony, w.mail]), [false, true, undefined]);
  assert.equal((await zamiar(s, mac)).kod, 'wylogowano');
  await mac.zaloguj(s, JA);
  assert.equal((await s.zapytaj('GET', 'stan', null, { sesja: mac.sesja })).odlaczony, undefined);
  assert.equal((await zamiar(s, mac)).status, 200);
  await s.zapytaj('POST', 'wyloguj', {}, { sesja: mac.sesja });
  assert.equal((await kod(s, mac, s.zMaila())).kod, 'wylogowano', 'kod wpisany już po odłączeniu');
  assert.equal((await usun(s, mac, await mac.zgoda(s, 'usun', JA))).usuniete, true);
});

test('ślad sesji odłączonego pierwszego komputera przetrwa lata porządków, a innych odłączonych nie', async () => {
  const { s, mac, tel, zly } = await wlascicielIZlodziej();
  await odlacz(s, zly, mac);
  await odlacz(s, zly, tel);
  for (let i = 0; i < 9; i++) { s.teraz += 91 * DOBA; await moje(s, zly); await s.porzadki(); }
  assert.equal(s.ile('sesje'), 2, 'złodzieja i ślad komputera');
  assert.equal((await usun(s, tel)).kod, 'zaloguj');
  assert.deepEqual(await moje(s, mac).then(w => [w.kod, w.odlaczony]), ['wylogowano', true]);
  assert.equal((await zamiar(s, mac)).kod, 'wylogowano');
  assert.equal((await usun(s, mac, await mac.zgoda(s, 'usun', JA))).usuniete, true);
});

test('pierwszy komputer, który jest tylko oknem innego: traci dostęp jak reszta, ale dalej potwierdza', async () => {
  const { s, mac, zly } = await wlascicielIZlodziej();
  await s.zapytaj('POST', 'to-urzadzenie', { nazwa: 'Mac Studio', kamil: false }, { sesja: mac.sesja });
  await wszedzie(s, zly);
  await zly.zaloguj(s, JA);
  const { odlaczone } = await s.zapytaj('GET', 'stan', null, { sesja: zly.sesja });
  assert.ok(odlaczone.some(o => o.id === mac.urzadzenie), 'drugi komputer dalej wie, że ma mu wstrzymać dostęp');
  assert.equal((await usun(s, mac, await mac.zgoda(s, 'usun', JA))).usuniete, true);
});

test('dawno niewłączany pierwszy komputer i pięćdziesiąt nowych urządzeń też go nie blokują', async () => {
  const { s, mac } = await wlascicielIZlodziej();
  for (let i = 0; i < 52; i++) { await s.zaloguj(JA, urzadzenie(`x${i}`), { ip: `203.0.${i}.7` }); s.teraz += 5 * MIN; }
  assert.equal((await moje(s, mac)).status, 200);
  for (let i = 0; i < 5; i++) { s.teraz += 100 * DOBA; await s.porzadki(); }
  assert.equal((await moje(s, mac)).kod, 'zaloguj', 'sama sesja wygasła jak każda');
  assert.equal(s.ile('sesje'), 1, 'z wygasłych został tylko jego ślad');
  assert.equal((await usun(s, mac, await mac.zgoda(s, 'usun', JA))).usuniete, true);
});

test('prośby i odwołania z telefonu nie zużywają limitu pierwszego komputera', async () => {
  const { s, mac, zly } = await wlascicielIZlodziej();
  let w;
  for (let i = 0; i < 6; i++) { w = await usun(s, zly); await odwolaj(s, zly); }
  assert.equal(w.status, 429);
  assert.equal((await zamiar(s, mac)).status, 200);
  assert.equal((await kod(s, mac, s.zMaila())).mail, NOWY);
});

test('czekająca prośba o usunięcie nie zatrzyma zmiany maila z pierwszego komputera', async () => {
  const { s, mac, zly } = await wlascicielIZlodziej();
  await usun(s, zly);
  const link = linkZMaila(s.maile.at(-1));
  assert.equal((await zamiar(s, mac)).status, 200);
  const k = s.zMaila();
  assert.equal((await moje(s, mac)).zmiana, null, 'podpisana zmiana zastąpiła prośbę');
  assert.equal((await strona(s, 'POST', link)).status, 410, 'link do dawnej prośby jej nie odwoła');
  assert.equal((await kod(s, mac, k)).mail, NOWY);
  await doby(s, 40);
  assert.equal(s.ile('konta'), 1);
});

test('prośba złożona po wysłaniu kodu nie nadpisze ani nie odwoła zmiany z pierwszego komputera', async () => {
  const { s, mac, tel, zly } = await wlascicielIZlodziej();
  await zamiar(s, mac);
  const k = s.zMaila();
  const ile = s.maile.length;
  for (const kto of [zly, tel]) assert.equal((await usun(s, kto)).kod, 'czeka');
  assert.equal(s.maile.length, ile);
  await odwolaj(s, zly);
  assert.equal((await kod(s, mac, k)).mail, NOWY);
  // Porzucona zmiana nie blokuje prośby, a komputer może swoją odwołać.
  await zamiar(s, mac, JA);
  s.teraz += 11 * MIN;
  assert.ok((await usun(s, tel)).czeka);
  await zamiar(s, mac, JA);
  await odwolaj(s, mac);
  assert.equal(s.ile('zmiany'), 0);
});

/* ---------- awaria bazy w połowie ---------- */

const awaria = (s, co) => { s.env.BAZA.db.exec(`CREATE TRIGGER awaria BEFORE ${co} ON konta BEGIN SELECT RAISE(ABORT, 'awaria'); END`); return () => s.env.BAZA.db.exec('DROP TRIGGER awaria'); };
const stanBazy = s => ['konta', 'urzadzenia', 'sesje', 'zmiany'].map(t => s.ile(t)); // stare kody sprzątają się i tak

test('baza pada w połowie czekającego usunięcia albo zmiany maila: prośba zostaje i wykonuje się w następnej godzinie', async () => {
  for (const co of ['usun', 'mail']) {
    const s = new Swiat();
    const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
    if (co === 'usun') await usun(s, tel);
    else { await mail(s, tel); await kod(s, tel, s.zMaila()); }
    s.teraz += 7 * DOBA;
    const przed = stanBazy(s);
    const ile = s.maile.length;
    const napraw = awaria(s, co === 'usun' ? 'DELETE' : 'UPDATE OF email');
    await s.porzadki();
    assert.deepEqual([stanBazy(s), s.maile.length], [przed, ile], 'nic nie znikło i nic nie obiecaliśmy');
    napraw();
    s.teraz += 60 * MIN;
    await s.porzadki();
    if (co === 'usun') assert.equal(s.ile('konta'), 0);
    else assert.equal((await moje(s, tel)).mail, NOWY);
    assert.equal(s.maile.length, ile + 1);
  }
});

test('baza pada w połowie decyzji przy komputerze: prośba zostaje i można zdecydować jeszcze raz', async () => {
  const { s, mac, tel } = await wlascicielIZlodziej();
  await usun(s, tel);
  const [p] = (await mac.zyje(s)).prosby;
  const przed = stanBazy(s);
  const napraw = awaria(s, 'DELETE');
  assert.equal((await mac.zyje(s, 'usun', p)).status, 500);
  assert.deepEqual(stanBazy(s), przed);
  napraw();
  assert.deepEqual((await mac.zyje(s, 'usun', p)).prosby, []);
  assert.equal(s.ile('konta'), 0);
});

test('komputer odzywa się samym kluczem, więc baza szuka konta po kluczu bez czytania całej tabeli', async () => {
  const s = new Swiat();
  for (const q of ['UPDATE konta SET slyszany = 1 WHERE klucz = ?1', "SELECT k.id FROM zmiany z JOIN konta k ON k.id = z.konto_id WHERE k.klucz = ?1 AND z.co = 'usun'"]) {
    assert.match(JSON.stringify(s.env.BAZA.db.prepare(`EXPLAIN QUERY PLAN ${q}`).all('x')), /USING (COVERING )?INDEX konta_klucz/);
  }
});

/* ---------- warunki konta ---------- */

test('warunki: zapis przy pierwszym udanym logowaniu, raz, a przy nowszej wersji od nowa', async () => {
  const s = new Swiat();
  const zapis = () => { const k = s.env.BAZA.db.prepare('SELECT warunki, warunki_przyjeto FROM konta').get(); return k && { ...k }; };
  const dane = { warunki: true };
  const { proba } = await s.kod(JA, { dane });
  await s.wejdz(proba, 'AAAA-AAAA', urzadzenie('iPhone'));
  assert.equal(s.ile('konta'), 0, 'samo wysłanie kodu i zły kod niczego nie zapisują');
  s.teraz += MIN;
  const tel = await s.wejdz(proba, s.zMaila(), urzadzenie('iPhone'));
  const pierwszy = { warunki: WARUNKI, warunki_przyjeto: s.teraz };
  assert.deepEqual(zapis(), pierwszy);
  s.teraz += 30 * DOBA;
  await s.zaloguj(JA, urzadzenie('iPad'), { dane });
  await s.zaloguj(JA, urzadzenie('stara aplikacja'));
  assert.deepEqual(zapis(), pierwszy, 'drugie logowanie nie zmienia zapisu');
  s.env.BAZA.db.exec("UPDATE konta SET warunki = '2026-01-01'"); // przyjął dawniejsze, a weszły nowe
  assert.equal((await moje(s, tel)).status, 200, 'zalogowany pracuje dalej');
  const chwila = s.teraz;
  await s.zaloguj(JA, urzadzenie('iPhone 2'), { dane });
  assert.deepEqual(zapis(), { warunki: WARUNKI, warunki_przyjeto: chwila });
  await usun(s, tel);
  await doby(s, 7);
  assert.equal(s.ile('konta'), 0, 'zapis znika razem z kontem');
});

test('nowe maile: obie wersje mówią to samo, po polsku i po angielsku', async () => {
  for (const jezyk of ['pl', 'en']) {
    const s = new Swiat();
    const tel = await s.zaloguj(JA, urzadzenie('iPhone'));
    await s.zapytaj('POST', 'mail', { nowy: NOWY, jezyk }, { sesja: tel.sesja });
    await kod(s, tel, s.zMaila());
    await s.zapytaj('POST', 'zmiana/odwolaj', {}, { sesja: tel.sesja });
    await usun(s, tel, { jezyk });
    s.teraz += 7 * DOBA;
    await s.porzadki();
    const nasze = s.maile.slice(1);
    assert.equal(nasze.length, 4);
    const t = await wlascicielIZlodziej();
    await usun(t.s, t.tel, { jezyk });
    for (const m of [...nasze, t.s.maile.at(-1)]) {
      assert.match(m.html, new RegExp(`<html lang="${jezyk}"`));
      assert.ok(!m.text.includes('undefined'));
    }
  }
});

test('podpis zrobiony przez Kamila (protokol.podpisz_dla_konta) pasuje tylko do swojej treści', async () => {
  const klucz = 'BIYX53kZV64bAUP3MqTQPZc-4zG_WYk_qg9o5VYoEW1qzZPI_1PyXxR8eSZHPpyrA9jp4msa0gRMykWlKeLMCPo';
  const podpis = '_f-aqzgSuO3TN-XUIvjhFHOu7h3AvERR1wmsDPFP4yKFYoZbPTJ5fpDCLjkEjws042_hVLer5MH_Li8AnRXkrg';
  const tresc = (co, mail) => `openkamil-konto|1|${co}|urz_mac|${'ab'.repeat(16)}|${mail}`;
  assert.equal(await podpisPasuje(klucz, podpis, tresc('mail', 'zażółć@example.com')), true);
  assert.equal(await podpisPasuje(klucz, podpis, tresc('usun', 'zażółć@example.com')), false);
  assert.equal(await podpisPasuje(klucz, podpis, tresc('mail', 'inny@example.com')), false);
});
