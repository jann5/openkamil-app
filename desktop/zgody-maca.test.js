'use strict';

const assert = require('node:assert/strict');
const { test } = require('node:test');
const { zgodyMaca, uklad, doPrzeniesienia, ZGODY, JXA_STAN, JXA_DOPISZ } = require('./zgody-maca');

const TYLE = { width: 520, height: 250 };
const EKRAN = { x: 0, y: 25, width: 1440, height: 800 };

/** Mac na niby: zgody systemu, dysk i okienko z ikoną; `reka(id, mac)` to człowiek przy Ustawieniach. */
function makieta({ zgody = {}, wydanie = 200, zapis = {}, foldery = ['/dom/Desktop'], odmawia = [], reka = (id, mac) => (mac[id] = true), pakiet = '/Applications/OpenKamil.app', limit = 5000, naStan = () => {}, bezCzyszczenia = false, odmawiaDysku = false, przyMacu = () => true, konczySie = () => false, teraz = () => 1_000_000, nieOtwiera = false } = {}) {
  const mac = { sterowanie: false, ekran: false, kalendarz: 0, kontakty: 0, mikrofon: 'not-determined', dysk: false, zaproszenia: null, ...zgody };
  const slad = [];
  const dzialaja = new Set();
  const znaczniki = [];
  const lista = new Set();
  const USLUGI = Object.fromEntries(Object.entries(ZGODY).map(([id, d]) => [d.usluga, id]));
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
        lista.add('Accessibility');
        return void slad.push('dopisuje');
      }
      if (kod.includes('iCal')) {
        if (mac.zaproszenia === null) slad.push('pyta:zaproszenia');
        mac.zaproszenia ??= !odmawia.includes('zaproszenia');
        if (!mac.zaproszenia) throw new Error('Command failed: execution error: Error: Not authorized to send Apple events to Calendar. (-1743)');
        return '4';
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
      return !odmawiaDysku;
    },
    async zapomnij(u) {
      slad.push(`czysci:${u}`);
      lista.delete(u);
      if (!bezCzyszczenia) mac[USLUGI[u]] = false;
    },
    async wpiszDysk() {
      lista.add('AllFiles');
      slad.push('wpisuje');
    },
    async otworz(a) {
      slad.push(`ustawienia:${a.split('_')[1]}`);
      const l = a.split('_')[1];
      if (['Accessibility', 'AllFiles'].includes(l)) assert.ok(lista.has(l), 'OpenKamil ma być na liście, zanim otworzą się Ustawienia');
      return !nieOtwiera;
    },
    okienko: () => ({
      zamkniete: new Promise((ok) => (zamknij = ok)),
      stan(s) {
        if (s.nieOtwarte) slad.push('nie otwarte');
        slad.push(`okienko:${s.id}:${s.nr}/${s.ile}${s.gotowe ? ':gotowe' : ''}`);
        if (!s.gotowe) reka(s.id, mac, zamknij);
      },
      zamknij: () => slad.push('okienko:koniec'),
    }),
    pamiec: { czytaj: () => pamiec, zapisz: (d) => (pamiec = d) },
    czekaj: () => new Promise((ok) => setImmediate(ok)),
    naKoniec: (byly) => slad.push(`koniec:${byly}`),
    dziala: (id) => dzialaja.add(id),
    przyMacu,
    konczySie,
    teraz,
    znacznik: (stan, zgody) => znaczniki.push([stan, ...zgody].join(' ')),
  });
  return { z, znaczniki, mac, slad, dzialaja, pamiec: () => pamiec };
}
const stany = (s) => Object.fromEntries(s.wiersze.map((w) => [w.id, w.stan]));

test('jeden przycisk: wszystkie okienka macOS, potem przełączniki, a ekran na końcu; o foldery osobno nie pyta', async () => {
  const { z, slad } = makieta();
  const po = await z.zalatw();
  assert.deepEqual(stany(po), { sterowanie: 'jest', dysk: 'jest', ekran: 'jest', kalendarz: 'jest', kontakty: 'jest', mikrofon: 'jest' });
  assert.equal(po.trwa, false);
  assert.deepEqual(slad, [
    'pyta:kalendarz', 'pyta:zaproszenia', 'pyta:kontakty', 'pyta:mikrofon',
    'czysci:Accessibility', 'dopisuje', 'ustawienia:Accessibility', 'okienko:sterowanie:1/3', 'okienko:sterowanie:1/3:gotowe',
    'czysci:SystemPolicyAllFiles', 'wpisuje', 'ustawienia:AllFiles', 'okienko:dysk:2/3', 'okienko:dysk:2/3:gotowe',
    'czysci:ScreenCapture', 'ustawienia:ScreenCapture', 'okienko:ekran:3/3', 'okienko:ekran:3/3:gotowe',
    'okienko:koniec', 'koniec:true',
  ]);
});

test('samo sprawdzenie stanu niczego nie wywołuje', async () => {
  const { z, slad } = makieta();
  await z.stan();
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

test('foldery osobno: tylko na prośbę i tylko bez zgody na cały dysk', async () => {
  const bez = makieta({ zgody: { zaproszenia: true } });
  await bez.z.zalatw(['pliki']);
  assert.deepEqual(bez.slad, ['zaglada', 'koniec:false']);
  const z = makieta({ zgody: { dysk: true } });
  await z.z.zalatw(['pliki']);
  assert.deepEqual(z.slad, ['koniec:false']);
});

test('odmowa w okienku macOS kończy sprawę: przejście nie otwiera przez nią Ustawień', async () => {
  const { z, slad } = makieta({ zgody: { sterowanie: true, ekran: true, dysk: true }, odmawia: ['kontakty', 'zaproszenia'] });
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
  assert.equal(stany(await z.napraw(['ekran'], async () => (pytan++, true))).ekran, 'jest');
  assert.equal(pytan, 1);
  assert.deepEqual(slad, ['czysci:ScreenCapture', 'ustawienia:ScreenCapture', 'okienko:ekran:1/1', 'okienko:ekran:1/1:gotowe', 'okienko:koniec', 'koniec:true']);
});

test('sam link niczego nie kasuje: „Później” zostawia działającą zgodę, a drugi link nie pokazuje drugiego pytania', async () => {
  const { z, slad, mac } = makieta({ zgody: { sterowanie: true } });
  let odpowiedz;
  let pytan = 0;
  const zapytaj = () => (pytan++, new Promise((ok) => (odpowiedz = ok)));
  const pierwszy = z.napraw(['sterowanie'], zapytaj);
  while (!odpowiedz) await new Promise((ok) => setImmediate(ok));
  await z.napraw(['sterowanie'], zapytaj);
  odpowiedz(false);
  await pierwszy;
  await z.zalatw(['sterowanie']); // zwykły link przy działającej zgodzie
  await z.napraw(['kontakty'], async () => true); // o tę pyta okienko macOS, nie ma wpisu do odnowienia
  assert.equal(pytan, 1);
  assert.equal(mac.sterowanie, true);
  assert.deepEqual(slad, ['koniec:false']);
});

test('naprawa zgody, której i tak nie ma, to zwykłe przejście bez pytania', async () => {
  const { z, slad } = makieta({ zgody: { sterowanie: true } });
  await z.napraw(['ekran'], () => assert.fail('nie ma czego zabrać'));
  assert.ok(slad.includes('ustawienia:ScreenCapture') && slad.includes('okienko:ekran:1/1:gotowe'));
});

test('naprawa, gdy wpis nie dał się usunąć: lista stoi otwarta, aż człowiek włączy zgodę od nowa', async () => {
  const kroki = [];
  const { z, slad, mac } = makieta({ zgody: { ekran: true }, bezCzyszczenia: true, limit: 600_000, reka: () => {}, naStan: () => kroki.push(slad.length) });
  const koniec = z.napraw(['ekran'], async () => true);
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
  assert.deepEqual(stany(await z.zalatw()), { sterowanie: 'nieznane', dysk: 'nieznane', ekran: 'nieznane', kalendarz: 'nieznane', kontakty: 'nieznane', mikrofon: 'jest' });
});

// --- prośba Kamila z zadania ---------------------------------------------------------------------------------------
const BEZ_OKIENEK = { kalendarz: 3, kontakty: 3, mikrofon: 'granted', zaproszenia: true };
const kilka = async (n = 6) => {
  for (let i = 0; i < n; i++) await new Promise((ok) => setImmediate(ok));
};

test('prośba o kilka zgód to jedno przejście, a Kamil wie, że trwa i że się skończyło', async () => {
  const m = makieta({ zgody: { kontakty: 3 } });
  await m.z.poproszono(['sterowanie', 'dysk', 'ekran', 'kalendarz', 'kontakty', 'zaproszenia']);
  assert.equal(m.slad.filter((s) => s === 'okienko:koniec').length, 1);
  assert.equal(m.slad.filter((s) => s === 'pyta:zaproszenia').length, 1);
  assert.ok(!m.slad.includes('pyta:mikrofon'), 'o co Kamil nie prosił, o to nie pytamy');
  assert.deepEqual(m.znaczniki, ['okno sterowanie dysk ekran kalendarz zaproszenia', 'koniec sterowanie dysk ekran kalendarz zaproszenia']);
  assert.equal(m.pamiec().prosba, undefined);
});

test('nikogo przy komputerze: prośba czeka, kolejne dołączają, a po powrocie człowieka jest jedno przejście', async () => {
  let jestKtos = false;
  const m = makieta({ przyMacu: () => jestKtos, zgody: BEZ_OKIENEK });
  const pierwsza = m.z.poproszono(['sterowanie']);
  await kilka();
  await m.z.poproszono(['ekran']);
  await kilka();
  assert.deepEqual(m.slad, []);
  assert.equal(m.znaczniki.at(-1), 'czeka sterowanie ekran');
  jestKtos = true;
  await pierwsza;
  assert.equal(m.slad.filter((s) => s === 'okienko:koniec').length, 1);
  assert.deepEqual(m.znaczniki.slice(-2), ['okno sterowanie ekran', 'koniec sterowanie ekran']);
});

test('prośba, która czekała na człowieka, przeżywa ponowne uruchomienie', async () => {
  let koniecProby = false;
  const pierwsza = makieta({ przyMacu: () => koniecProby, zgody: BEZ_OKIENEK });
  const czeka = pierwsza.z.poproszono(['dysk']);
  await kilka();
  const druga = makieta({ zapis: { ...pierwsza.pamiec() }, zgody: BEZ_OKIENEK });
  assert.equal(await druga.z.dokoncz(), true);
  assert.equal(druga.mac.dysk, true);
  assert.equal(await druga.z.dokoncz(), false);
  koniecProby = true;
  await czeka;
});

test('prośba w trakcie włączania: czego człowiek właśnie nie włączył, o to nie prosimy drugi raz', async () => {
  let zamknij;
  const m = makieta({ zgody: BEZ_OKIENEK, limit: 1e9, reka: (_id, _mac, z) => (zamknij = z) });
  const reczne = m.z.zalatw(['ekran']);
  while (!zamknij) await kilka(1);
  const prosba = m.z.poproszono(['ekran', 'sterowanie']);
  await kilka();
  assert.ok(!m.slad.some((s) => s.includes('sterowanie')));
  const pierwsze = zamknij;
  zamknij = null;
  pierwsze();
  await reczne;
  while (!zamknij) await kilka(1);
  zamknij();
  await prosba;
  assert.deepEqual(m.slad.filter((s) => s.startsWith('ustawienia')), ['ustawienia:ScreenCapture', 'ustawienia:Accessibility']);
});

test('macOS otwiera aplikację od nowa po włączeniu dysku: przejście samo idzie dalej od następnej zgody', async () => {
  let zamyka = false;
  const przed = makieta({
    zgody: { ...BEZ_OKIENEK, sterowanie: true },
    konczySie: () => zamyka,
    reka: (_id, _mac, zamknij) => {
      zamyka = true;
      zamknij();
    },
  });
  await przed.z.zalatw(['dysk', 'ekran']);
  assert.deepEqual(przed.pamiec().wToku, { zgody: ['dysk', 'ekran'], kiedy: 1_000_000 });
  assert.deepEqual(przed.znaczniki, ['okno dysk ekran'], 'Kamil dalej wie, że człowiek włącza');
  const po = makieta({ zgody: { ...BEZ_OKIENEK, sterowanie: true, dysk: true }, zapis: przed.pamiec(), teraz: () => 1_060_000 });
  assert.equal(await po.z.dokoncz(), true);
  assert.deepEqual(po.slad, ['czysci:ScreenCapture', 'ustawienia:ScreenCapture', 'okienko:ekran:1/1', 'okienko:ekran:1/1:gotowe', 'okienko:koniec', 'koniec:true']);
  assert.equal(po.pamiec().wToku, undefined);
});

test('przerwane dawno albo zamknięte przez człowieka nie wraca po starcie', async () => {
  const dawno = makieta({ zapis: { wToku: { zgody: ['ekran'], kiedy: 0 } }, teraz: () => 60 * 60_000 });
  await dawno.z.dokoncz();
  assert.deepEqual(dawno.slad, []);
  const x = makieta({ zgody: BEZ_OKIENEK, reka: (_id, _mac, zamknij) => zamknij() });
  await x.z.zalatw();
  assert.equal(x.pamiec().wToku, undefined);
  assert.equal(await x.z.dokoncz(), false);
});

test('człowiek odszedł w połowie: lista stoi otwarta, aż wróci', async () => {
  let jestKtos = true;
  let odczytow = 0;
  const m = makieta({ zgody: { ...BEZ_OKIENEK, sterowanie: true }, limit: 3000, przyMacu: () => jestKtos, naStan: () => odczytow++, reka: () => (jestKtos = false) });
  const koniec = m.z.poproszono(['ekran']);
  while (odczytow < 40) await kilka(1);
  assert.ok(!m.slad.includes('okienko:koniec'));
  m.mac.ekran = true;
  await koniec;
  assert.ok(m.slad.includes('okienko:ekran:1/1:gotowe'));
});

test('prośba o naprawę kilku zgód: jedno pytanie o te, które macOS uznaje za włączone', async () => {
  const pytania = [];
  const m = makieta({ zgody: { sterowanie: true, dysk: true } });
  await m.z.poproszono(['sterowanie', 'dysk', 'ekran'], { naprawa: true, zapytaj: async (l) => (pytania.push(l), true) });
  assert.deepEqual(pytania, [['sterowanie', 'dysk']]);
  assert.ok(m.slad.includes('okienko:ekran:3/3:gotowe'));
  assert.deepEqual([m.znaczniki[0], m.znaczniki.at(-1)], ['okno sterowanie dysk ekran', 'koniec sterowanie dysk ekran']);
});

test('Ustawienia się nie otworzyły: okienko dowiaduje się o tym, a przejście czeka na człowieka', async () => {
  const m = makieta({ nieOtwiera: true, zgody: BEZ_OKIENEK });
  await m.z.zalatw(['ekran']);
  assert.ok(m.slad.includes('nie otwarte') && m.slad.includes('okienko:ekran:1/1:gotowe'));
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
