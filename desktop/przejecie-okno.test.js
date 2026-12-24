'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { utworz } = require('./przejecie-okno');

/** Udawane okno przeglądarki Kamila: widoczne albo nie, na wierzchu albo nie. */
function okno({ widac = false, skupione = false } = {}) {
  const o = { widac, skupione, schowano: 0 };
  o.p = utworz({
    widac: () => o.widac,
    skupione: () => o.skupione,
    schowaj: () => {
      o.schowano += 1;
      o.widac = false;
    },
  });
  /** Kamil prosi: okno wychodzi na wierzch (jak pokaz() w przegladarka.js). */
  o.prosba = (innychTrwa = false) => {
    o.p.poczatek(innychTrwa);
    o.widac = true;
    o.skupione = true;
  };
  return o;
}

test('Gotowe i Anuluj: okno wyciągnięte przez prośbę Kamila znika', () => {
  for (const stan of ['zrobione', 'anulowane']) {
    const o = okno();
    o.prosba();
    assert.strictEqual(o.p.koniec(stan, false), true, stan);
    assert.strictEqual(o.schowano, 1, stan);
    assert.strictEqual(o.widac, false, stan);
  }
});

test('człowiek miał okno otwarte sam, zanim Kamil poprosił: zostaje na ekranie', () => {
  const o = okno({ widac: true });
  o.prosba();
  assert.strictEqual(o.p.koniec('zrobione', false), false);
  assert.strictEqual(o.schowano, 0);
  assert.strictEqual(o.widac, true);
});

test('zminimalizowane okno liczy się jak schowane: po Gotowe znika', () => {
  const o = okno({ widac: false }); // widac() w aplikacji: widoczne i nie zminimalizowane
  o.prosba();
  assert.strictEqual(o.p.koniec('zrobione', false), true);
});

test('wygaśnięcie po 10 minutach: chowa, chyba że człowiek akurat pracuje w oknie', () => {
  const wTle = okno();
  wTle.prosba();
  wTle.skupione = false; // człowiek poszedł do innego okna
  assert.strictEqual(wTle.p.koniec('wygaslo', false), true);

  const pracuje = okno();
  pracuje.prosba();
  assert.strictEqual(pracuje.p.koniec('wygaslo', false), false);
  assert.strictEqual(pracuje.widac, true);
  // Okno jest teraz człowieka: następne przejęcie zaczyna się przy widocznym oknie i go nie chowa.
  pracuje.prosba();
  assert.strictEqual(pracuje.p.koniec('zrobione', false), false);
});

test('dwa przejęcia naraz: okno znika dopiero po końcu ostatniego', () => {
  const o = okno();
  o.prosba(false); // pierwsza prośba wyciąga okno
  o.prosba(true); // druga przy już widocznym oknie (to nadal okno Kamila)
  assert.strictEqual(o.p.koniec('zrobione', true), false, 'trwa jeszcze drugie');
  assert.strictEqual(o.widac, true);
  assert.strictEqual(o.p.koniec('anulowane', false), true);
  assert.strictEqual(o.schowano, 1);
});

test('człowiek sam zamknął kartę z prośbą: okno zostaje', () => {
  const o = okno();
  o.prosba();
  assert.strictEqual(o.p.koniec('anulowane', false, true), false);
  assert.strictEqual(o.widac, true);
  // A po tym końcu następna prośba przy widocznym oknie też go nie chowa.
  o.prosba();
  assert.strictEqual(o.p.koniec('zrobione', false), false);
});

test('koniec bez prośby albo drugi raz: nic nie robi', () => {
  const o = okno({ widac: true });
  assert.strictEqual(o.p.koniec('zrobione', false), false);
  const k = okno();
  k.prosba();
  assert.strictEqual(k.p.koniec('zrobione', false), true);
  k.widac = true; // człowiek otworzył okno sam z menu
  assert.strictEqual(k.p.koniec('zrobione', false), false);
  assert.strictEqual(k.schowano, 1);
});

test('prośba, gdy człowieka nie ma (okno nie wyszło na wierzch): koniec i tak dba, by okno było schowane', () => {
  const o = okno();
  o.p.poczatek(false); // pokazOkno: false albo człowiek nieobecny
  o.widac = true; // wrócił i otworzył okno, żeby pomóc
  assert.strictEqual(o.p.koniec('zrobione', false), true);
  assert.strictEqual(o.widac, false);
});
