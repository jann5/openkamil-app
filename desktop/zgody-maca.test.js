'use strict';

const assert = require('node:assert/strict');
const { test } = require('node:test');
const { zgodyMaca, uklad, doPrzeniesienia, ZGODY, JXA_STAN, JXA_DOPISZ } = require('./zgody-maca');

const TYLE = { width: 520, height: 250 };
const EKRAN = { x: 0, y: 25, width: 1440, height: 800 };

/** Mac na niby: zgody systemu, dysk i okienko z ikoną; `reka(id, mac)` to człowiek przy Ustawieniach. */
function makieta({ zgody = {}, wydanie = 200, zapis = {}, foldery = ['/dom/Desktop'], odmawia = [], reka = (id, mac) => (mac[id] = true), pakiet = '/Applications/OpenKamil.app', limit = 5000, naStan = () => {}, bezCzyszczenia = false } = {}) {
  const mac = { sterowanie: false, ekran: false, kalendarz: 0, kontakty: 0, mikrofon: 'not-determined', dysk: true, ...zgody };
  const slad = [];
  const dzialaja = new Set();
  let naLiscie = false;
  let pamiec = zapis;
  let zamknij;
  const z = zgodyMaca({
    pakiet,
    wydanie,
    limit,
    foldery: () => foldery,
    async skrypt(kod) {
      if (kod === JXA_STAN) {
        naStan();
        return JSON.stringify(mac);
      }
      if (kod === JXA_DOPISZ) {
        naLiscie = true;
        return void slad.push('dopisuje');
      }
      const id = kod.includes('EKEventStore') ? 'kalendarz' : 'kontakty';
      slad.push(`pyta:${id}`);
      mac[id] = odmawia.includes(id) ? 2 : 3;
    },
    mikrofon: {
      stan: () => mac.mikrofon,
      async popros() {
        slad.push('pyta:mikrofon');
        mac.mikrofon = odmawia.includes('mikrofon') ? 'denied' : 'granted';
      },
    },
    async zajrzyj() {
      slad.push('zaglada');
      return mac.dysk;
    },
    async zapomnij(u) {
      slad.push(`czysci:${u}`);
      if (u === 'Accessibility') naLiscie = false;
      if (!bezCzyszczenia) mac[u === 'Accessibility' ? 'sterowanie' : 'ekran'] = false;
    },
    async otworz(a) {
      slad.push(`ustawienia:${a.split('_')[1]}`);
      if (a.endsWith('Accessibility')) assert.ok(naLiscie, 'OpenKamil ma być na liście, zanim otworzą się Ustawienia');
    },
    okienko: () => ({
      zamkniete: new Promise((ok) => (zamknij = ok)),
      stan(s) {
        slad.push(`okienko:${s.id}:${s.nr}/${s.ile}${s.gotowe ? ':gotowe' : ''}`);
        if (!s.gotowe) reka(s.id, mac, zamknij);
      },
      zamknij: () => slad.push('okienko:koniec'),
    }),
    pamiec: { czytaj: () => pamiec, zapisz: (d) => (pamiec = d) },
    czekaj: () => new Promise((ok) => setImmediate(ok)),
    naKoniec: (byly) => slad.push(`koniec:${byly}`),
    dziala: (id) => dzialaja.add(id),
  });
  return { z, mac, slad, dzialaja, pamiec: () => pamiec };
}
const stany = (s) => Object.fromEntries(s.wiersze.map((w) => [w.id, w.stan]));

test('jeden przycisk: najpierw okienka macOS, potem przełącznik, a przeciąganie ekranu na końcu', async () => {
  const { z, slad } = makieta();
  const po = await z.zalatw();
  assert.deepEqual(stany(po), { sterowanie: 'jest', ekran: 'jest', pliki: 'jest', kalendarz: 'jest', kontakty: 'jest', mikrofon: 'jest' });
  assert.equal(po.trwa, false);
  assert.deepEqual(slad.filter((s) => s !== 'zaglada'), [
    'pyta:kalendarz', 'pyta:kontakty', 'pyta:mikrofon',
    'czysci:Accessibility', 'dopisuje', 'ustawienia:Accessibility', 'okienko:sterowanie:1/2', 'okienko:sterowanie:1/2:gotowe',
    'czysci:ScreenCapture', 'ustawienia:ScreenCapture', 'okienko:ekran:2/2', 'okienko:ekran:2/2:gotowe',
    'okienko:koniec', 'koniec:true',
  ]);
});

test('samo sprawdzenie stanu niczego nie wywołuje: do plików nie zaglądamy przed zgodą', async () => {
  const { z, slad } = makieta();
  assert.equal(stany(await z.stan()).pliki, 'pytaj');
  assert.deepEqual(slad, []);
});

test('odczyt stanu nie woła funkcji, które pokazują okno macOS, a dopisanie do listy jest jedno na przejście', async () => {
  assert.doesNotMatch(JXA_STAN, /AXIsProcessTrusted|CGRequest|request\w*Access|AXUIElement/i);
  let sprawdzen = 0;
  const { z, slad } = makieta({ reka: () => {}, limit: 60_000, naStan: () => sprawdzen++ });
  await z.stan();
  await z.zgubione();
  assert.ok(!slad.includes('dopisuje'));
  await z.zalatw(['sterowanie']);
  assert.ok(sprawdzen > 50);
  assert.equal(slad.filter((s) => s === 'dopisuje').length, 1);
});

test('foldery nieudostępnione Kamilowi nie są na liście', async () => {
  assert.equal(stany(await makieta({ foldery: [] }).z.stan()).pliki, undefined);
});

test('odmowa w okienku macOS kończy sprawę: przejście nie otwiera przez nią Ustawień', async () => {
  const { z, slad } = makieta({ zgody: { sterowanie: true, ekran: true }, odmawia: ['kontakty'] });
  assert.equal(stany(await z.zalatw()).kontakty, 'zablokowane');
  assert.ok(!slad.some((s) => s.startsWith('ustawienia')));
  slad.length = 0;
  await z.zalatw(); // ponownie „wszystko”: dalej szanuje odmowę
  assert.ok(!slad.some((s) => s.startsWith('ustawienia') || s.startsWith('pyta')));
});

test('przycisk przy zablokowanej zgodzie prowadzi do Ustawień i nie czyści listy', async () => {
  const { z, slad } = makieta({ zgody: { kontakty: 2 }, reka: (id, mac) => (mac[id] = 3) });
  assert.equal(stany(await z.zalatw(['kontakty'])).kontakty, 'jest');
  assert.deepEqual(slad.slice(0, 2), ['ustawienia:Contacts', 'okienko:kontakty:1/1']);
});

test('naprawa włączonej zgody: po kliknięciu człowieka usuwa wpis i otwiera listę, mimo że macOS mówi „jest”', async () => {
  let pytan = 0;
  const { z, slad } = makieta({ zgody: { ekran: true, sterowanie: true } });
  assert.equal(stany(await z.napraw('ekran', async () => (pytan++, true))).ekran, 'jest');
  assert.equal(pytan, 1);
  assert.deepEqual(slad, ['czysci:ScreenCapture', 'ustawienia:ScreenCapture', 'okienko:ekran:1/1', 'okienko:ekran:1/1:gotowe', 'okienko:koniec', 'koniec:true']);
});

test('sam link niczego nie kasuje: „Później” zostawia działającą zgodę, a drugi link nie pokazuje drugiego pytania', async () => {
  const { z, slad, mac } = makieta({ zgody: { sterowanie: true } });
  let odpowiedz;
  let pytan = 0;
  const zapytaj = () => (pytan++, new Promise((ok) => (odpowiedz = ok)));
  const pierwszy = z.napraw('sterowanie', zapytaj);
  while (!odpowiedz) await new Promise((ok) => setImmediate(ok));
  await z.napraw('sterowanie', zapytaj);
  odpowiedz(false);
  await pierwszy;
  await z.zalatw(['sterowanie']); // zwykły link przy działającej zgodzie
  await z.napraw('kontakty', async () => true); // o tę pyta okienko macOS, nie ma wpisu do odnowienia
  assert.equal(pytan, 1);
  assert.equal(mac.sterowanie, true);
  assert.deepEqual(slad, ['koniec:false']);
});

test('naprawa zgody, której i tak nie ma, to zwykłe przejście bez pytania', async () => {
  const { z, slad } = makieta({ zgody: { sterowanie: true } });
  await z.napraw('ekran', () => assert.fail('nie ma czego zabrać'));
  assert.ok(slad.includes('ustawienia:ScreenCapture') && slad.includes('okienko:ekran:1/1:gotowe'));
});

test('naprawa, gdy wpis nie dał się usunąć: lista stoi otwarta, aż człowiek włączy zgodę od nowa', async () => {
  const kroki = [];
  const { z, slad, mac } = makieta({ zgody: { ekran: true }, bezCzyszczenia: true, limit: 600_000, reka: () => {}, naStan: () => kroki.push(slad.length) });
  const koniec = z.napraw('ekran', async () => true);
  while (kroki.length < 10) await new Promise((ok) => setImmediate(ok));
  assert.ok(!slad.some((s) => s.endsWith(':gotowe')));
  mac.ekran = false;
  const teraz = kroki.length;
  while (kroki.length < teraz + 3) await new Promise((ok) => setImmediate(ok));
  mac.ekran = true;
  await koniec;
  assert.ok(slad.includes('okienko:ekran:1/1:gotowe'));
});

test('X na okienku przerywa całość, a dana zgoda zostaje nietknięta', async () => {
  const { z, slad } = makieta({ zgody: { sterowanie: true }, reka: (_id, _mac, zamknij) => zamknij() });
  assert.equal(stany(await z.zalatw(['sterowanie', 'ekran'])).ekran, 'pytaj');
  assert.ok(!slad.includes('czysci:Accessibility'));
  assert.equal(slad.at(-1), 'koniec:true');
});

test('gdy nikt nie przeciągnie ikony, okienko samo się kiedyś zamyka', async () => {
  const { z, slad } = makieta({ reka: () => {} });
  await z.zalatw(['sterowanie', 'ekran']);
  assert.ok(slad.includes('okienko:koniec'));
  assert.ok(!slad.includes('ustawienia:ScreenCapture'));
});

test('drugie kliknięcie w trakcie nie zaczyna drugiego przejścia', async () => {
  const { z, slad } = makieta();
  const [, drugie] = await Promise.all([z.zalatw(), z.zalatw()]);
  assert.equal(drugie.trwa, true);
  assert.equal(slad.filter((s) => s === 'ustawienia:Accessibility').length, 1);
});

test('kopia z obrazu dysku: najpierw folder Aplikacje, żadnych pytań', async () => {
  const { z, slad } = makieta({ pakiet: '/Volumes/OpenKamil/OpenKamil.app' });
  assert.equal((await z.stan()).przenies, true);
  await z.zalatw();
  assert.deepEqual(slad, ['koniec:false']);
  assert.ok(doPrzeniesienia('/private/var/folders/x/AppTranslocation/1/d/OpenKamil.app'));
  assert.ok(!doPrzeniesienia('/Applications/OpenKamil.app'));
});

test('zgody zgubione po aktualizacji: raz i tylko te, które działały', async () => {
  const { z } = makieta({ zapis: { mial: { sterowanie: 100 } } });
  assert.deepEqual(await z.zgubione(), ['sterowanie']);
  assert.deepEqual(await z.zgubione(), []);
  assert.deepEqual(await makieta().z.zgubione(), []);
  assert.deepEqual(await makieta({ zapis: { mial: { sterowanie: 200 } } }).z.zgubione(), []); // wyłączone przez człowieka w tej wersji
  const dalej = makieta({ zgody: { sterowanie: true }, zapis: { mial: { sterowanie: 100 } } });
  assert.deepEqual(await dalej.z.zgubione(), []);
  assert.equal(dalej.pamiec().mial.sterowanie, 200);
});

test('po „Później” następne wersje nie wracają z tym samym, a nowa zguba to nowa wiadomość', async () => {
  const pierwsza = makieta({ zapis: { mial: { sterowanie: 100 } } });
  assert.deepEqual(await pierwsza.z.zgubione(), ['sterowanie']);
  const { mial, przypomniane } = pierwsza.pamiec();
  // Makieta ma zawsze wydanie 200, więc kolejną wersję udaje zgoda, która działała jeszcze dawniej.
  assert.deepEqual(przypomniane, { sterowanie: 100 });
  assert.deepEqual(await makieta({ zapis: { mial, przypomniane } }).z.zgubione(), []);
  assert.deepEqual(await makieta({ zapis: { mial: { sterowanie: 150 }, przypomniane } }).z.zgubione(), ['sterowanie']);
});

test('zguba dotyczy każdej zgody, którą da się sprawdzić po cichu, a działająca nie jest już sprawą po aktualizacji', async () => {
  const { z, dzialaja, pamiec } = makieta({ zgody: { kontakty: 3 }, zapis: { mial: { ekran: 0, kalendarz: 100, kontakty: 100 }, staly: true } });
  const lista = await z.zgubione();
  assert.deepEqual(lista, ['ekran', 'kalendarz']);
  assert.deepEqual(z.opisZgubionych(lista), { bezZapisu: true, staly: true, zUstawien: true, zOkienka: true });
  assert.deepEqual(z.opisZgubionych(['kalendarz']), { bezZapisu: false, staly: true, zUstawien: false, zOkienka: true });
  assert.deepEqual([...dzialaja], ['kontakty']);
  assert.equal(pamiec().mial.kontakty, 200);
  const nowa = makieta({ zgody: { ekran: true } }); // bez niczego do zgubienia też pamięta, co działa
  assert.deepEqual(await nowa.z.zgubione(), []);
  assert.deepEqual(nowa.pamiec().mial, { ekran: 200 });
});

test('macOS nie odpowiada: ani zgoda, ani jej brak, i bez ponownego przeciągania', async () => {
  const z = zgodyMaca({ pakiet: '/A.app', wydanie: 1, foldery: () => [], skrypt: async () => { throw new Error('limit'); }, mikrofon: { stan: () => 'granted' }, pamiec: { czytaj: () => ({}), zapisz() {} }, czekaj: async () => {} });
  assert.deepEqual(stany(await z.zalatw()), { sterowanie: 'nieznane', ekran: 'nieznane', kalendarz: 'nieznane', kontakty: 'nieznane', mikrofon: 'jest' });
});

test('okienko staje pod Ustawieniami, a gdy nie ma miejsca, obok albo na ich dole', () => {
  const pod = uklad({ x: 300, y: 60, width: 720, height: 500 }, EKRAN, TYLE);
  assert.deepEqual([pod.strzalka, pod.y], ['gora', 534]);
  assert.ok(pod.x >= 300 + 230 - 20); // pod listą zgód, nie pod menu po lewej
  assert.deepEqual(uklad({ x: 20, y: 40, width: 720, height: 770 }, EKRAN, TYLE).strzalka, 'lewo');
  assert.deepEqual(uklad({ x: 700, y: 40, width: 720, height: 770 }, EKRAN, TYLE).strzalka, 'prawo');
  for (const u of [{ x: 0, y: 25, width: 1440, height: 800 }, null]) {
    const m = uklad(u, EKRAN, TYLE);
    assert.deepEqual([m.strzalka, m.y], ['gora', 575]);
    assert.ok(m.x >= 0 && m.x + TYLE.width <= 1440);
  }
});

test('każda zgoda ma stronę w Ustawieniach', () => {
  for (const z of Object.values(ZGODY)) assert.match(z.adres, /^x-apple\.systempreferences:com\.apple\.preference\.security\?Privacy_\w+$/);
});
