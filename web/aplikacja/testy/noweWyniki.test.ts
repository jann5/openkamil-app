import assert from 'node:assert/strict';
import { test } from 'node:test';
import { doPowiadomienia, ileNaCiebie, KLUCZ_NOWYCH, noweWyniki, obserwujNowe, oznaczNowy, odczytany, skonczone, zapomnijNowe } from '../src/app/noweWyniki.ts';

const magazyn = () => {
  const d = new Map<string, string>();
  return { getItem: (k: string) => d.get(k) ?? null, setItem: (k: string, v: string) => void d.set(k, v), removeItem: (k: string) => void d.delete(k) };
};

test('nowy wynik zostaje oznaczony do otwarcia rozmowy', () => {
  const m = magazyn();
  zapomnijNowe(m);
  let ile = 0;
  const wyl = obserwujNowe(() => ile++);
  oznaczNowy('a', m);
  oznaczNowy('a', m);
  oznaczNowy('b', m);
  assert.deepEqual([...noweWyniki(m)], ['a', 'b']);
  assert.equal(m.getItem(KLUCZ_NOWYCH), '["a","b"]');
  assert.equal(noweWyniki(m), noweWyniki(m)); // ten sam zbiór, więc spis nie rysuje się w kółko
  odczytany('a', m);
  odczytany('nie ma', m);
  assert.deepEqual([...noweWyniki(m)], ['b']);
  odczytany('b', m);
  assert.equal(m.getItem(KLUCZ_NOWYCH), null);
  assert.equal(ile, 4);
  wyl();
});

test('pełny magazyn nie psuje znaku', () => {
  const m = { ...magazyn(), setItem: () => { throw new Error('pełny'); } };
  zapomnijNowe(m);
  oznaczNowy('a', m);
  assert.ok(noweWyniki(m).has('a'));
  zapomnijNowe(m);
});

test('skończone to tylko to, co było w toku', () => {
  const teraz = [{ id: 'a', status: 'gotowe' }, { id: 'b', status: 'czeka' }, { id: 'c', status: 'w-toku' }, { id: 'd', status: 'gotowe' }, { id: 'e', status: 'gotowe' }];
  assert.deepEqual(skonczone({ a: 'w-toku', b: 'w-toku', c: 'w-toku', d: 'gotowe' }, teraz), ['a', 'b']);
});

test('powiadomienie mówi zdaniami, bez tabel i znaczników', () => {
  assert.equal(
    doPowiadomienia('## Oferty\n\nNajtaniej wychodzi **Papier i Spółka**.\n\n| Firma | Cena |\n|---|---|\n| A | 1 |\n\n---\n\nWięcej na [stronie](https://przyklad.pl/a).\n```\nkod\n```'),
    'Oferty Najtaniej wychodzi Papier i Spółka. Więcej na stronie.',
  );
  assert.equal(doPowiadomienia('a'.repeat(300)).length, 200);
  assert.equal(doPowiadomienia('| a | b |'), '');
});

test('liczba na ikonie: każda sprawa raz, także karta spoza rozmów', () => {
  const rozmowy = [
    { id: 'pyta', czeka: true, karty: [7] },
    { id: 'nowy wynik', czeka: false, karty: [] },
    { id: 'przeczytana', czeka: false, karty: [9] },
    { id: 'archiwum', czeka: true, archiwum: true, karty: [] },
  ];
  const ile = (nowe: string[], karty: number[]) => ileNaCiebie(rozmowy, (r) => r.czeka, new Set(nowe), karty, (r) => r.karty);
  assert.equal(ile([], []), 1);
  assert.equal(ile(['pyta', 'nowy wynik', 'archiwum'], [7]), 2);
  assert.equal(ile([], [7, 8, 9]), 3); // 7 jest w policzonej rozmowie, 8 przyszła ze Slacka, 9 z rozmowy bez innego znaku
});
