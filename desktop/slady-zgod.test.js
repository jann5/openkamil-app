'use strict';
// Przejście z wydania 1798013162, które nie zapisywało, jakie zgody miało, na następne. Profil budujemy tak, jak zostawia
// go tamta wersja: znacznik, dziennik, baza i folder na zrzuty, bez zgody-maca.json.

const assert = require('node:assert/strict');
require('./miejsce-testow');
const { after, test } = require('node:test');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { DatabaseSync } = require('node:sqlite');
const { zeSladow, przejscie, stalyPodpis, ZGODY_KAMILA } = require('./slady-zgod');
const { zgodyMaca, JXA_STAN } = require('./zgody-maca');

const NOWE = 1798100000;
const PO_23 = '2026-12-23T12:00:00.000Z';
const PRZED = '2026-12-14T12:00:00.000Z'; // wtedy dziennik nie podawał jeszcze narzędzi
const WSZYSTKIE = Object.keys(ZGODY_KAMILA);
const kosz = [];
after(() => kosz.forEach((k) => fs.rmSync(k, { recursive: true, force: true })));

function profil({ od = PO_23, dziennik = [], starszy, szkice = [], zrzuty = false, baza = true } = {}) {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-slady-'));
  kosz.push(k);
  fs.mkdirSync(path.join(k, 'dane'));
  if (od) fs.writeFileSync(path.join(k, 'pierwsze-uruchomienie'), od);
  const wpisy = (l) => l.map((n) => `2026-12-24 10:00:00 INFO openkamil.wykonawca: zlecenie na claude: narzędzia ${n}\n`).join('');
  fs.writeFileSync(path.join(k, 'kamil.log'), `INFO:     Started server process [1]\n${wpisy(dziennik)}`);
  if (starszy) fs.writeFileSync(path.join(k, 'kamil.log.1'), wpisy(starszy));
  if (zrzuty) fs.mkdirSync(path.join(k, 'dane', 'ekran'));
  if (baza) {
    const b = new DatabaseSync(path.join(k, 'dane', 'openkamil.db'));
    b.exec('CREATE TABLE szkice (id INTEGER PRIMARY KEY, narzedzie VARCHAR(80) NOT NULL, stan VARCHAR(16) NOT NULL)');
    for (const [n, stan] of szkice) b.prepare('INSERT INTO szkice (narzedzie, stan) VALUES (?, ?)').run(n, stan);
    b.close();
  }
  return k;
}

/** Starty kolejnych wersji na tym samym profilu; `mac`: co mówi system. Zwraca listę, o której mówi okno na starcie. */
function aplikacja(katalog) {
  let zapis = {};
  let kamil = {};
  return {
    kamil: () => kamil,
    async start(wydanie, mac = {}, staly = true) {
      const n = przejscie({ zapis, dawniej: kamil, wydanie, aktualizacja: true, podpisStaly: () => staly, slady: () => zeSladow(katalog) });
      if (n) zapis = n.zapis;
      if (n?.kamil) kamil = n.kamil;
      const z = zgodyMaca({
        pakiet: '/Applications/OpenKamil.app',
        wydanie,
        foldery: () => [],
        skrypt: async (kod) => (assert.equal(kod, JXA_STAN), JSON.stringify({ sterowanie: false, ekran: false, kalendarz: 0, kontakty: 0, ...mac })),
        mikrofon: { stan: () => 'not-determined' },
        pamiec: { czytaj: () => zapis, zapisz: (d) => (zapis = d) },
        dziala: (id) => (kamil = { ...kamil, zgody: Object.fromEntries(Object.entries(kamil.zgody || {}).filter(([k]) => ZGODY_KAMILA[k] !== id)) }),
      });
      const lista = await z.zgubione();
      return { lista, opis: z.opisZgubionych(lista) };
    },
  };
}

test('używał: jedna informacja na pierwszym starcie, bez powtórki po ponownym uruchomieniu i w następnej wersji', async () => {
  const a = aplikacja(profil({ od: PRZED, zrzuty: true, dziennik: ['ekran_drzewo, ekran_kliknij×2'] }));
  const pierwszy = await a.start(NOWE);
  assert.deepEqual(pierwszy.lista, ['sterowanie', 'ekran']);
  assert.equal(pierwszy.opis.bezZapisu && pierwszy.opis.staly, true);
  assert.equal(a.kamil().zgody.dostepnosc, 'byla');
  assert.equal(a.kamil().zgody.nagrywanie, 'byla');
  assert.equal(a.kamil().staly, true);
  assert.deepEqual((await a.start(NOWE)).lista, []);
  const { od } = a.kamil();
  assert.deepEqual((await a.start(NOWE + 1)).lista, []);
  assert.equal(a.kamil().od, od); // ta sama sprawa, więc Kamil nie prosi drugi raz
  assert.equal(a.kamil().zgody.nagrywanie, 'byla'); // „Później”: przy pierwszej potrzebie Kamil dalej zna powód
});

test('używał i zgoda przetrwała: cisza, a Kamil nie dostaje niczego do powiedzenia', async () => {
  const a = aplikacja(profil({ zrzuty: true, dziennik: ['ekran_zrzut'] }));
  assert.deepEqual((await a.start(NOWE, { sterowanie: true, ekran: true })).lista, []);
  assert.equal(a.kamil().zgody.nagrywanie, undefined);
  assert.equal(a.kamil().zgody.dostepnosc, undefined);
});

test('nie używał: bez okna, a Kamil prosi jak za pierwszym razem', async () => {
  const pusty = aplikacja(profil({ dziennik: ['żadne'] }));
  assert.deepEqual((await pusty.start(NOWE)).lista, []);
  assert.deepEqual(pusty.kamil().zgody, {});
  const praca = aplikacja(profil({ dziennik: ['dysk_szukaj×3, poczta_szukaj', 'żadne'] }));
  assert.deepEqual((await praca.start(NOWE)).lista, []);
  for (const id of ['dostepnosc', 'nagrywanie', 'kalendarz', 'kontakty']) assert.equal(praca.kamil().zgody[id], undefined, id);
  assert.equal(praca.kamil().zgody.pliki, 'moze');
});

test('nie wiadomo: bez okna, a Kamil wie, że zgoda mogła przepaść', async () => {
  const wszystko = Object.fromEntries(WSZYSTKIE.map((id) => [id, 'moze']));
  for (const [opis, p] of Object.entries({
    'aplikacja starsza niż zapis narzędzi': { od: PRZED },
    'bez znacznika': { od: null },
    'dziennik zaczęty od nowa': { starszy: ['żadne'] },
    'bez bazy do odczytu': { szkice: [], baza: true, zepsuta: true },
    'polecenie systemu mogło dotknąć każdej': { dziennik: ['mac_polecenie'] },
  })) {
    const k = profil(p);
    if (p.zepsuta) fs.writeFileSync(path.join(k, 'dane', 'openkamil.db'), 'to nie baza');
    const a = aplikacja(k);
    assert.deepEqual((await a.start(NOWE)).lista, [], opis);
    assert.deepEqual(a.kamil().zgody, wszystko, opis);
  }
  const pomocnik = profil({ dziennik: ['pomocnicy'] });
  fs.appendFileSync(path.join(pomocnik, 'kamil.log'), '2026-12-24 10:00:00 INFO openkamil.pomocnicy: pomocnik 1: gotowe po 12 s\n');
  assert.equal(zeSladow(pomocnik).dostepnosc, 'moze');
});

test('sama próba to nie dowód: odczyt okna i szkic bez „Zatwierdź” zostają przy „nie wiadomo”', () => {
  assert.equal(zeSladow(profil({ dziennik: ['ekran_drzewo×2, ekran_klawisz'] })).dostepnosc, 'moze');
  assert.equal(zeSladow(profil({ dziennik: ['ekran_kliknij'] })).dostepnosc, 'moze');
  assert.equal(zeSladow(profil({ dziennik: ['mac_kalendarz_zmien'], szkice: [['mac_kalendarz_zmien', 'odrzucony']] })).kalendarz, 'moze');
  for (const n of ['ekran_zrzut', 'ekran_nagraj']) assert.equal(zeSladow(profil({ dziennik: [n] })).nagrywanie, 'moze', n);
  assert.notEqual(zeSladow(profil({ dziennik: ['ekran_kroki'] })).nagrywanie, 'moze');
  const z = zeSladow(profil({ szkice: [['mac_kalendarz_zmien', 'wykonany'], ['ekran_zatwierdz_krok', 'wykonany']] }));
  assert.deepEqual([z.kalendarz, z.dostepnosc, z.nagrywanie], ['byla', 'byla', undefined]);
});

test('następne aktualizacje: przy stałym podpisie nic nie przepada, a przy zmianie podpisu Kamil wie o każdej zgodzie', async () => {
  const a = aplikacja(profil({ dziennik: ['żadne'] }));
  await a.start(NOWE, { sterowanie: true });
  assert.deepEqual((await a.start(NOWE + 1, { sterowanie: true })).lista, []);
  assert.deepEqual(a.kamil().zgody, {});
  const po = await a.start(NOWE + 2, {}, false);
  assert.deepEqual([po.lista, po.opis.bezZapisu], [['sterowanie'], false]);
  assert.ok(a.kamil().od > 1.7e9);
  assert.deepEqual({ ...a.kamil(), od: 0 }, { zgody: { dostepnosc: 'byla', zaproszenia: 'moze', automatyzacja: 'moze', pliki: 'moze', dysk: 'moze' }, staly: false, od: 0 });
});

test('nowa instalacja i wersja z kodu nie mają żadnego przejścia', () => {
  const o = { zapis: {}, wydanie: NOWE, aktualizacja: false, podpisStaly: () => true, slady: () => assert.fail('nie ma czego szukać') };
  assert.deepEqual(przejscie(o), { zapis: { wydanie: NOWE, staly: true }, kamil: null });
  assert.equal(przejscie({ ...o, aktualizacja: true, wydanie: null }), null);
});

test('stały podpis to certyfikat, a nie suma jednej wersji', () => {
  assert.equal(stalyPodpis('designated => identifier "com.openkamil.komputer" and certificate leaf = H"de57"\n'), true);
  assert.equal(stalyPodpis('designated => identifier "x" and anchor apple generic and certificate 1[field.1] /* exists */ and certificate leaf[subject.OU] = AB\n'), true);
  assert.equal(stalyPodpis('# designated => cdhash H"d9a212c4"\n'), false);
  assert.equal(stalyPodpis(''), false);
});
