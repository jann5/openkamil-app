import assert from 'node:assert/strict';
import { test } from 'node:test';

import { en } from '../src/i18n/en/index.ts';
import { pl } from '../src/i18n/pl/index.ts';
import { coIlePytac, cyfryNaEkran, daSieZatrzymac, minutDoKonca, wToku, type StanDrugiegoKomputera, type StanZadania } from '../src/onboarding/drugiKomputer.ts';

const pusty: StanDrugiegoKomputera = {
  wlaczone: true,
  nazwa: 'Mac',
  przyjmuje: { parowanie: { stan: 'brak', zostalo_s: 0, laptop: '', cyfry: '' }, komputery: [], pytaj_zawsze: false, zadania: [] },
  zleca: { parowanie: { stan: 'brak', dom: '', cyfry: '', blad: '' }, komputery: [], zadania: [] },
};

test('zatrzymać można tylko to, co jeszcze trwa albo czeka na zgodę', () => {
  const stany = Object.keys(pl.drugiKomputer.stany) as StanZadania[];
  assert.deepEqual(stany.filter(daSieZatrzymac), ['wysylane', 'przyjete', 'pytanie', 'trwa', 'czeka_na_zgode']);
  assert.equal(wToku('czeka_na_zgode'), false);
  for (const s of stany) assert.ok(en.drugiKomputer.stany[s]);
});

test('przy łączeniu i pracy ekran pyta częściej', () => {
  assert.equal(coIlePytac(null), 5000);
  assert.equal(coIlePytac(pusty), 5000);
  assert.equal(coIlePytac({ ...pusty, przyjmuje: { ...pusty.przyjmuje!, parowanie: { ...pusty.przyjmuje!.parowanie, stan: 'czeka' } } }), 1000);
  assert.equal(coIlePytac({ ...pusty, zleca: { ...pusty.zleca!, parowanie: { ...pusty.zleca!.parowanie, stan: 'czeka_na_dom' } } }), 1000);
  assert.equal(coIlePytac({ ...pusty, przyjmuje: { ...pusty.przyjmuje!, zadania: [{ numer: 'a', laptop: 'L', stan: 'trwa', przyjeto: 0 }] } }), 2000);
});

test('cyfry i czas kodu czyta się od razu', () => {
  assert.equal(cyfryNaEkran('123456'), '123 456');
  assert.equal(cyfryNaEkran(''), '');
  assert.deepEqual([600, 61, 60, 3, 0].map(minutDoKonca), [10, 2, 1, 1, 1]);
});
