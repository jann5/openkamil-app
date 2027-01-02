import assert from 'node:assert/strict';
import { test } from 'node:test';

import { jestCoZalatwic, mostZgod, type StanDostepu, type StanZgody } from '../src/onboarding/zgodyMaca.ts';

const stan = (stany: StanZgody[], reszta: Partial<StanDostepu> = {}): StanDostepu => ({
  wiersze: stany.map((s, i) => ({ id: (['sterowanie', 'ekran', 'mikrofon'] as const)[i], stan: s })),
  przenies: false,
  trwa: false,
  ...reszta,
});

test('zgody Maca: jeden przycisk tylko wtedy, gdy ma co załatwić; odmowa i brak odpowiedzi go nie pokazują', () => {
  assert.equal(jestCoZalatwic(stan(['jest', 'pytaj'])), true);
  assert.equal(jestCoZalatwic(stan(['jest', 'zablokowane', 'nieznane'])), false);
  assert.equal(jestCoZalatwic(stan(['pytaj'], { przenies: true })), false); // najpierw folder Aplikacje
});

test('zgody Maca: poza aplikacją na Macu nie ma o co prosić', () => assert.equal(mostZgod(), undefined));
