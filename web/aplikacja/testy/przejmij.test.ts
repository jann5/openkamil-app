import assert from 'node:assert/strict';
import { test } from 'node:test';

import { STAN_KAFELKA, czyKoniec, odpowiedzPodgladu } from '../src/app/przejecieLogika.ts';
import { BladPrzejecia, NAJDLUZSZY_TEKST, biletZAdresu, biletZHasza, grupyListy, miejsce, odpowiedzOkna, zbierajLitery, type Ruch } from '../src/app/przejecieZdalnie.ts';

test('podgląd w okienku mówi tylko o swoim końcu', () => {
  assert.equal(odpowiedzPodgladu({ podgladKamila: 'zrobione' }), 'zrobione');
  assert.equal(odpowiedzPodgladu({ podgladKamila: 'anulowane' }), 'anulowane');
  assert.equal(odpowiedzPodgladu({ podgladKamila: 'koniec' }), null);
  assert.equal(odpowiedzPodgladu({ podgladKamila: 'cokolwiek' }), undefined);
  assert.equal(odpowiedzPodgladu('zrobione'), undefined);
  assert.equal(odpowiedzPodgladu(null), undefined);
});

test('każdy stan prośby ma prosty napis po polsku', () => {
  for (const s of ['czeka', 'zrobione', 'anulowane', 'wygaslo', 'nie_ma']) assert.ok(STAN_KAFELKA[s]);
  assert.ok(!czyKoniec('czeka') && czyKoniec('zrobione') && czyKoniec('wygaslo'));
});

test('bilet tylko z adresu podglądu albo z linku na karcie, nigdy z czegoś podobnego', () => {
  const b = 'AbC_-123456789012345678901234';
  assert.equal(biletZAdresu(`/przegladarka/na-zywo/${b}`), b);
  assert.equal(biletZHasza(`#przejmij=${b}`), b);
  for (const zly of ['', null, undefined, '/przegladarka/na-zywo/', `/przegladarka/na-zywo/${b}/obraz`]) assert.equal(biletZAdresu(zly), null);
  for (const zly of ['', '#przejmij=', '#przejmij=krotki', `#para=${b}`, `#przejmij=${b}&x=1`]) assert.equal(biletZHasza(zly), null);
});

test('odmowa Kamila mówi, czy próbować dalej', () => {
  assert.deepEqual(odpowiedzOkna({ nr: 3 }), { nr: 3 });
  assert.throws(() => odpowiedzOkna({ stan_okna: { koniec: true, tekst: 'Wygasło.' } }), (e) => e instanceof BladPrzejecia && e.koniec && e.message === 'Wygasło.');
  assert.throws(() => odpowiedzOkna({ stan_okna: { koniec: false, tekst: 'Jeszcze raz.' } }), (e) => e instanceof BladPrzejecia && !e.koniec);
});

test('klik trafia w to samo miejsce na pomniejszonym obrazie i nie wychodzi poza kartę', () => {
  const r = { left: 100, top: 50, width: 400, height: 200 };
  assert.deepEqual(miejsce({ clientX: 300, clientY: 100 }, r), { x: 0.5, y: 0.25 });
  assert.deepEqual(miejsce({ clientX: 20, clientY: 900 }, r), { x: 0, y: 1 });
});

test('litery idą razem i zawsze przed klawiszem, długi tekst w kawałkach', () => {
  const poszlo: Ruch[] = [];
  const l = zbierajLitery((r) => poszlo.push(r), 60_000);
  for (const z of 'hasło') l.litera(z);
  assert.equal(poszlo.length, 0);
  l.ruch({ rodzaj: 'klawisz', klawisz: 'Enter', shift: false });
  assert.deepEqual(poszlo, [{ rodzaj: 'tekst', tekst: 'hasło' }, { rodzaj: 'klawisz', klawisz: 'Enter', shift: false }]);
  poszlo.length = 0;
  for (const z of 'a'.repeat(NAJDLUZSZY_TEKST + 5)) l.litera(z);
  l.oproznij();
  assert.deepEqual(poszlo.map((r) => r.rodzaj === 'tekst' && r.tekst.length), [NAJDLUZSZY_TEKST, 5]);
});

test('lista ze strony trzyma kolejność i grupy, a szukanie nie wymaga polskich znaków', () => {
  const opcje = [
    { nr: 0, tekst: 'Wybierz' },
    { nr: 1, tekst: 'Łotwa', grupa: 'Europa' },
    { nr: 2, tekst: 'Polska', grupa: 'Europa' },
    { nr: 4, tekst: 'Peru', grupa: 'Ameryka' },
  ];
  assert.deepEqual(grupyListy(opcje, '').map((g) => [g.nazwa, g.opcje.map((o) => o.nr)]), [[undefined, [0]], ['Europa', [1, 2]], ['Ameryka', [4]]]);
  assert.deepEqual(grupyListy(opcje, 'lotwa')[0].opcje, [opcje[1]]);
  assert.deepEqual(grupyListy(opcje, 'europa')[0].opcje.length, 2);
  assert.deepEqual(grupyListy(opcje, 'xyz'), []);
});
