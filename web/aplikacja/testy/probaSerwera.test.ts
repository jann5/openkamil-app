import assert from 'node:assert/strict';
import { test } from 'node:test';

import { cisza, probaZPamieci, doOtwarcia, etap, nowaProba, paraZAdresu, polecenie, przyjmij, pytacDalej, wToku, zegar, type Proba } from '../src/onboarding/probaSerwera.ts';
import type { Skrzynka, Wpis } from '../src/onboarding/skrzynka.ts';

const T0 = 1_766_563_200_000;
const MIN = 60_000;
const ID = 'a'.repeat(64);
const KOD = 'k'.repeat(43);
const PARA = `${'0'.repeat(32)}.${'1'.repeat(16)}.${'x'.repeat(43)}`;
const ADRES = `https://openkamil.com/start/#para=${PARA}`;
/** Zegar skrzynki jest o 5 minut przed naszym. */
const PRZESUNIECIE = 5 * MIN;
const start = (): Proba => nowaProba(KOD, ID, { teraz: T0 + PRZESUNIECIE, kodDo: T0 + PRZESUNIECIE + 15 * MIN }, T0);
const skrzynka = (teraz: number, zajeta = false): Skrzynka => ({ teraz: teraz + PRZESUNIECIE, kodDo: T0 + PRZESUNIECIE + 15 * MIN, zajeta, nr: 0, dane: null });
const wpis = (w: object): Wpis => ({ nr: 1, kiedy: T0 / 1000, ...w }) as Wpis;

test('odliczanie i wygaśnięcie idą według zegara skrzynki, nie naszego', () => {
  const p = start();
  assert.equal(zegar(p, T0), '15:00');
  assert.equal(zegar(p, T0 + 28_000), '14:32');
  assert.equal(etap(p, T0 + 15 * MIN - 1), 'czekam');
  assert.equal(etap(p, T0 + 15 * MIN), 'sprawdzam');
  assert.equal(zegar(p, T0 + 20 * MIN), '0:00');
  // Odpowiedź sprzed terminu nie wystarcza: ktoś mógł wkleić polecenie w ostatniej sekundzie.
  const przed = przyjmij(p, skrzynka(T0 + 15 * MIN - 1), null, T0 + 15 * MIN - 1);
  assert.equal(pytacDalej(przed, T0 + 15 * MIN), true);
  const po = przyjmij(przed, skrzynka(T0 + 15 * MIN), null, T0 + 15 * MIN);
  assert.equal(etap(po, T0 + 15 * MIN), 'wygaslo');
  assert.equal(pytacDalej(po, T0 + 15 * MIN), false);
  assert.equal(wToku(probaZPamieci(JSON.stringify(po)), T0 + 60 * MIN), false);
});

test('polecenie ruszone na czas nie wygasa w połowie instalacji', () => {
  const p = przyjmij(start(), skrzynka(T0 + 14 * MIN, true), wpis({ stan: 'instaluje', krok: 'docker', procent: null }), T0 + 14 * MIN);
  assert.equal(etap(p, T0 + 40 * MIN), 'instaluje');
  assert.equal(pytacDalej(p, T0 + 40 * MIN), true);
});

test('wolne łącze: po 50 minutach i po 5 godzinach okno dalej pokazuje instalację, także otwarte na nowo', () => {
  const p = przyjmij(start(), skrzynka(T0 + 14 * MIN, true), wpis({ stan: 'instaluje', krok: 'pobieram', procent: 1 }), T0 + 14 * MIN);
  for (const po of [50 * MIN, 300 * MIN]) {
    const wrocil = probaZPamieci(JSON.stringify(p));
    assert.ok(wToku(wrocil, T0 + po) && pytacDalej(wrocil, T0 + po));
    assert.equal(etap(wrocil, T0 + po), 'instaluje');
    // Link liczy swój czas od końca instalacji, a nie od skopiowania polecenia.
    const koniec = przyjmij(wrocil, skrzynka(T0 + po, true), wpis({ nr: 9, stan: 'polaczony', nazwa: '', adres: ADRES, wazneDo: (T0 + po + PRZESUNIECIE + 10 * MIN) / 1000, wersja: '1' }), T0 + po);
    assert.deepEqual(doOtwarcia(koniec, T0 + po + 9 * MIN), { adres: ADRES, para: PARA });
  }
});

test('okno spało, gdy polecenie ruszyło: po powrocie pyta skrzynkę i pokazuje instalację, a nie „wygasło”', () => {
  const zapis = probaZPamieci(JSON.stringify(start()));
  const t = T0 + 50 * MIN;
  assert.ok(wToku(zapis, t) && pytacDalej(zapis, t));
  assert.equal(etap(zapis, t), 'sprawdzam');
  assert.equal(etap(przyjmij(zapis, skrzynka(t, true), wpis({ nr: 100, stan: 'instaluje', krok: 'pobieram', procent: 70 }), t), t), 'instaluje');
  // Zajęta, ale wpisu nie da się odczytać: to dalej instalacja.
  assert.equal(etap(przyjmij(zapis, skrzynka(t, true), null, t), t), 'instaluje');
});

test('stary albo powtórzony wpis nie cofa okna', () => {
  let p = przyjmij(start(), skrzynka(T0, true), wpis({ nr: 5, stan: 'uruchamia' }), T0 + 1000);
  p = przyjmij(p, skrzynka(T0, true), wpis({ nr: 4, stan: 'blad', powod: 'inny' }), T0 + 2000);
  p = przyjmij(p, skrzynka(T0, true), wpis({ nr: 5, stan: 'blad', powod: 'inny' }), T0 + 3000);
  assert.equal(etap(p, T0 + 3000), 'uruchamia');
  assert.equal(p.kiedy, T0 + 1000);
  // Wpis nie do odczytania: zostaje to, co wiemy.
  assert.equal(etap(przyjmij(p, skrzynka(T0, true), null, T0), T0), 'uruchamia');
});

test('połączony tylko z wpisu serwera; potem już nie pytamy', () => {
  const p = przyjmij(start(), skrzynka(T0, true), wpis({ stan: 'polaczony', nazwa: 'domowy', adres: ADRES, wazneDo: (T0 + PRZESUNIECIE + 10 * MIN) / 1000, wersja: '1' }), T0);
  assert.equal(etap(p, T0), 'polaczony');
  assert.equal(pytacDalej(p, T0), false);
  assert.deepEqual(doOtwarcia(p, T0), { adres: ADRES, para: PARA });
  // Po 10 minutach ten sam adres nie zadziała, więc go nie dajemy.
  assert.equal(doOtwarcia(p, T0 + 10 * MIN), null);
  assert.equal(wToku(p, T0 + 60 * MIN), true);
});

test('skrzynka zniknęła: w trakcie to „nie wiem”, przed startem to wygasłe polecenie', () => {
  assert.equal(etap({ ...start(), zgubiona: true }, T0), 'wygaslo');
  assert.equal(etap({ ...start(), zajeta: true, zgubiona: true }, T0), 'zgubiona');
  assert.equal(pytacDalej({ ...start(), zajeta: true, zgubiona: true }, T0), false);
});

test('cisza liczy się dopiero, gdy sami mamy połączenie', () => {
  const p = { ...start(), zajeta: true, kiedy: T0 };
  assert.equal(cisza(p, T0, T0 + 2 * MIN), 0);
  assert.equal(cisza(p, T0, T0 + 4 * MIN), 4);
  // Okno wróciło po godzinie i dopiero zaczęło pytać.
  assert.equal(cisza(p, T0 + 60 * MIN, T0 + 61 * MIN), 0);
  assert.equal(cisza({ ...p, zajeta: false }, T0, T0 + 9 * MIN), 0);
});

test('otwieramy tylko adres parowania na naszej stronie', () => {
  assert.equal(paraZAdresu(ADRES), PARA);
  for (const zly of [ADRES.replace('openkamil.com', 'openkamil.com.zly.pl'), ADRES.replace('https', 'http'), `${ADRES}&x=1`, 'javascript:alert(1)', ''])
    assert.equal(paraZAdresu(zly), null);
});

test('polecenie ma kod na wejściu i zatrzymuje się, gdy pobieranie padnie', () => {
  assert.equal(polecenie(KOD, 'pl'), `{ echo OPENKAMIL_KOD=${KOD} OPENKAMIL_JEZYK=pl; curl -fsSL https://openkamil.com/serwer.sh || echo exit 1; } | bash`);
});

test('zapis w przeglądarce: wraca cały, a zepsuty nie szkodzi', () => {
  const p = start();
  assert.deepEqual(probaZPamieci(JSON.stringify(p)), p);
  for (const z of [null, '', '{', '{}', '[]', JSON.stringify({ ...p, id: 'x' })]) assert.equal(probaZPamieci(z), null);
});
