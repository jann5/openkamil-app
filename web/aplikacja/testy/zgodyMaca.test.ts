import assert from 'node:assert/strict';
import { test } from 'node:test';

import { jestCoZalatwic, mostZgod, NA_LISCIE, naStart, przerwanyKrok, wszystkoJest, zapamietajKrok, type StanDostepu, type StanZgody, type ZgodaMaca } from '../src/onboarding/zgodyMaca.ts';

const stan = (stany: StanZgody[], reszta: Partial<StanDostepu> = {}): StanDostepu => ({
  wiersze: stany.map((s, i) => ({ id: (['sterowanie', 'ekran', 'mikrofon'] as const)[i], stan: s })),
  przenies: false,
  trwa: false,
  ...reszta,
});

test('zgody Maca: jeden przycisk tylko wtedy, gdy ma co załatwić; odmowa i brak odpowiedzi nie blokują przejścia dalej', () => {
  assert.equal(jestCoZalatwic(stan(['jest', 'pytaj'])), true);
  assert.equal(jestCoZalatwic(stan(['jest', 'zablokowane', 'nieznane'])), false);
  assert.equal(jestCoZalatwic(stan(['pytaj'], { przenies: true })), false); // najpierw folder Aplikacje
  assert.equal(wszystkoJest(stan(['jest', 'jest'])), true);
  assert.equal(wszystkoJest(stan(['jest', 'nieznane'])), false);
});

test('zgody Maca: pierwsze uruchomienie prosi o wszystko, a okienka macOS są jednym wierszem', () => {
  const kolejno = (o: Partial<Record<ZgodaMaca, StanZgody>>) =>
    naStart({ przenies: false, trwa: false, wiersze: (['sterowanie', 'dysk', 'ekran', 'kalendarz', 'kontakty', 'mikrofon'] as const).map((id) => ({ id, stan: o[id] ?? 'jest' })) });
  assert.deepEqual(kolejno({ dysk: 'pytaj' }).map((w) => [w.id, w.stan]), [['sterowanie', 'jest'], ['dysk', 'pytaj'], ['ekran', 'jest'], ['okienka', 'jest']]);
  const okienka = (o: Partial<Record<ZgodaMaca, StanZgody>>) => kolejno(o).at(-1);
  assert.deepEqual(okienka({ kalendarz: 'zablokowane', kontakty: 'pytaj' }), { id: 'okienka', stan: 'pytaj', ids: ['kontakty'] });
  assert.deepEqual(okienka({ kalendarz: 'zablokowane', mikrofon: 'zablokowane' }), { id: 'okienka', stan: 'zablokowane', ids: ['kalendarz', 'mikrofon'] });
  assert.deepEqual(okienka({ mikrofon: 'nieznane' })?.stan, 'nieznane');
  assert.deepEqual(kolejno({}).flatMap((w) => w.ids), [...NA_LISCIE, 'kalendarz', 'kontakty', 'mikrofon']);
});

test('zgody Maca: po ponownym otwarciu aplikacji wracamy do przerwanego kroku', () => {
  const m = new Map<string, string>();
  const pamiec = { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) };
  assert.equal(przerwanyKrok(pamiec), false);
  zapamietajKrok(true, pamiec);
  assert.equal(przerwanyKrok(pamiec), true);
  zapamietajKrok(false, pamiec);
  assert.equal(przerwanyKrok(pamiec), false);
  const zepsuta = { getItem: () => { throw new Error('x'); }, setItem: () => { throw new Error('x'); }, removeItem: () => {} };
  zapamietajKrok(true, zepsuta);
  assert.equal(przerwanyKrok(zepsuta), false);
});

test('zgody Maca: poza aplikacją na Macu nie ma tego kroku', () => assert.equal(mostZgod(), undefined));
