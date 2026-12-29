import assert from 'node:assert/strict';
import test from 'node:test';
import { sluchajOkna } from '../src/onboarding/naZywo.ts';

const swiat = (odpowiedzi: (() => string)[]) => {
  const pauzy: number[] = [];
  let zyje = true;
  let odswiezone = 0;
  const gotowe = sluchajOkna({
    czekaj: async () => {
      const nastepna = odpowiedzi.shift();
      if (!nastepna) return ((zyje = false), { nr: '' });
      return { nr: nastepna() };
    },
    odswiez: async () => ((odswiezone += 1), true),
    stan: () => {},
    pauza: async (ms) => void pauzy.push(ms),
    zyje: () => zyje,
  });
  return gotowe.then(() => ({ pauzy, odswiezone }));
};
const blad = () => {
  throw new Error('nie odpowiada');
};

test('gdy Kamil się zamyka i odpowiada od razu tym samym, okno pyta coraz rzadziej', async () => {
  const w = await swiat(['1', '1', '1', '1', '1', '1', '1', '1'].map((nr) => () => nr));
  assert.deepEqual(w, { pauzy: [500, 1000, 2000, 4000, 8000, 10_000, 10_000], odswiezone: 1 });
});

test('nieudane pytania też mają rosnącą pauzę, a zmiana zeruje licznik', async () => {
  const w = await swiat([blad, blad, blad, blad, () => '1', () => '2', blad]);
  assert.deepEqual(w, { pauzy: [2000, 4000, 8000, 10_000, 2000], odswiezone: 2 });
});
