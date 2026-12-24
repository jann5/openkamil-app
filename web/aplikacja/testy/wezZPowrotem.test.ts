import assert from 'node:assert/strict';
import { test } from 'node:test';
import { dolozPliki, kolejkiDoZapisu, kolejkiZZapisu, plikiZPowrotem } from '../src/app/wezZPowrotem.ts';

const plik = (nazwa: string) => new File(['abc'], nazwa);

test('wraca plik, który okno trzyma albo który leży już u Kamila; po reszcie zostaje nazwa', () => {
  const a = { nazwa: 'a.csv', rozmiar: 3, plik: plik('a.csv') };
  const b = { nazwa: 'b.pdf', rozmiar: 3, klucz: 'okno/z1/wejscie/b.pdf' };
  assert.deepEqual(plikiZPowrotem([a, b, { nazwa: 'c.txt', rozmiar: 3 }]), { pliki: [a, b], brak: ['c.txt'] });
  assert.deepEqual(plikiZPowrotem(undefined), { pliki: [], brak: [] });
});

test('drugie „Popraw” nie dokłada tego samego pliku, a limit zostaje', () => {
  const b = { nazwa: 'b.pdf', rozmiar: 3, klucz: 'k' };
  const f = plik('a.csv');
  const a = { nazwa: 'a.csv', rozmiar: 3, plik: f };
  assert.deepEqual(dolozPliki([a, b], [{ ...b }, { ...a }], 30), { pliki: [a, b], ponad: false });
  // Ta sama nazwa, inny plik: to dwa pliki.
  assert.equal(dolozPliki([a], [{ ...a, plik: plik('a.csv') }], 30).pliki.length, 2);
  assert.deepEqual(dolozPliki([a], [b], 1), { pliki: [a], ponad: true });
});

test('kolejka przetrwa zamknięcie aplikacji, a zepsuty zapis nic nie psuje', () => {
  const zapis = kolejkiDoZapisu([
    { id: 'z1', kolejka: [{ tekst: 'Dodaj VAT', narzedzia: ['Sieć'] }, { tekst: 'I wyślij mi PDF', pliki: [{ nazwa: 'a.csv', rozmiar: 3, plik: plik('a.csv') }] }] },
    { id: 'z2', kolejka: [] },
    { id: 'z3' },
  ]);
  const [[id, l], ...reszta] = kolejkiZZapisu(zapis);
  assert.equal(id, 'z1');
  assert.equal(reszta.length, 0);
  assert.deepEqual(l.map((k) => k.tekst), ['Dodaj VAT', 'I wyślij mi PDF']);
  assert.deepEqual(plikiZPowrotem(l[1].pliki), { pliki: [], brak: ['a.csv'] });
  assert.equal(kolejkiDoZapisu([{ id: 'z2', kolejka: [] }]), '');
  assert.deepEqual(kolejkiZZapisu('{zepsute'), []);
  assert.deepEqual(kolejkiZZapisu(null), []);
  assert.deepEqual(kolejkiZZapisu('[["z1",[{"x":1}]],7]'), [['z1', []]]);
});
