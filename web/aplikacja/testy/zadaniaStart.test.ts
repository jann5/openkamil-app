import assert from 'node:assert/strict';
import { test } from 'node:test';

import { pierwszeZadania, wezPierwsze, zapiszPierwsze } from '../src/app/pierwszeZadanie.ts';
import { ILE_ZADAN, zadaniaNaStart } from '../src/app/zadaniaStart.ts';
import { slownik } from '../src/i18n/index.ts';

const app = (nazwa: string, katalog: string | null, x = {}) => ({ nazwa, katalog, polaczona: true, wygaslo: false, ...x });
const id = (l: { id: string }[]) => l.slice(0, ILE_ZADAN).map((z) => z.id); // to, co widać od razu

test('bez podłączonych rzeczy: cztery zadania, które Kamil zrobi od razu', () => {
  assert.deepEqual(id(zadaniaNaStart(false, [])), ['przypomnienie', 'porownanie', 'przepisy', 'wolne']);
});

test('zadania z poczty i podłączonych aplikacji idą na początek, z nazwą aplikacji', () => {
  assert.deepEqual(id(zadaniaNaStart(true, [])), ['przeglad', 'odpowiedzi', 'faktury', 'przypomnienie']);
  const z = zadaniaNaStart(true, [app('Todoist', 'todoist'), app('Stripe', 'stripe')]);
  assert.deepEqual(id(z), ['przeglad', 'zadania', 'wplaty', 'odpowiedzi']);
  assert.match(z[1].polecenie, /Todoist/);
});

test('gdy Kamil widzi rozmowy zespołu, „Co mnie ominęło?” stoi zaraz za pocztą, a bez poczty pierwsze', () => {
  assert.deepEqual(id(zadaniaNaStart(false, [], true)), ['ominelo', 'przypomnienie', 'porownanie', 'przepisy']);
  assert.deepEqual(id(zadaniaNaStart(true, [app('Todoist', 'todoist')], true)), ['przeglad', 'ominelo', 'zadania', 'odpowiedzi']);
});

test('na Macu osoby jest przygotowanie do spotkania, zaraz za rozmowami zespołu, a bez Kalendarza go nie ma', () => {
  assert.deepEqual(id(zadaniaNaStart(true, [app('Todoist', 'todoist')], true, true)), ['przeglad', 'ominelo', 'spotkanie', 'zadania']);
  assert.deepEqual(id(zadaniaNaStart(false, [], false, true)), ['spotkanie', 'przypomnienie', 'porownanie', 'przepisy']);
  assert.ok(!zadaniaNaStart(true, [], true).some((z) => z.id === 'spotkanie'));
});

test('aplikacja z wygasłym logowaniem albo spoza listy niczego nie obiecuje', () => {
  const z = zadaniaNaStart(false, [app('Asana', 'asana', { wygaslo: true }), app('Close', 'close', { polaczona: false }), app('Nasza', null)]);
  assert.deepEqual(id(z), ['przypomnienie', 'porownanie', 'przepisy', 'wolne']);
});

test('reszta czeka pod „Więcej gotowych zadań”, bez powtórek, a zadania zespołu tylko ze Slackiem albo Teams', () => {
  const bez = zadaniaNaStart(true, []).map((z) => z.id);
  const z = zadaniaNaStart(true, [], true).map((x) => x.id);
  assert.equal(new Set(z).size, z.length);
  assert.deepEqual(z.filter((x) => !bez.includes(x)), ['ominelo', 'przekazanie', 'nowaOsoba']);
  assert.ok(bez.length > ILE_ZADAN && ['lista', 'oferta', 'budzet'].every((x) => (bez as string[]).includes(x)));
});

test('żadne polecenie nie czeka na uzupełnienie', () => {
  for (const j of ['pl', 'en'] as const)
    for (const zad of Object.values(slownik(j).zadaniaStart.zadania)) {
      const p = typeof zad.polecenie === 'function' ? zad.polecenie('X') : zad.polecenie;
      assert.match(p, /[.]$/); // pełne zdanie, bez „Adres strony: ” i bez [wpisz…]
      assert.doesNotMatch(p, /\[/);
    }
});

function schowek() {
  const m = new Map<string, string>();
  return {
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => void m.set(k, v),
    removeItem: (k: string) => void m.delete(k),
  };
}

test('ostatni ekran konfiguracji: trzy zadania, z pocztą albo bez', () => {
  assert.deepEqual(id(pierwszeZadania(true)), ['przeglad', 'odpowiedzi', 'faktury']);
  assert.deepEqual(id(pierwszeZadania(false)), ['przypomnienie', 'porownanie', 'przepisy']);
});

test('wybrane zadanie Kamil dostaje raz, odświeżenie nie zleca go drugi raz', () => {
  for (const z of [...pierwszeZadania(true), ...pierwszeZadania(false)]) {
    const s = schowek();
    zapiszPierwsze(z.id, s);
    assert.equal(wezPierwsze(s)?.polecenie, z.polecenie);
    assert.equal(wezPierwsze(s), null);
  }
});

test('nieznany wybór i zablokowana pamięć karty niczego nie zlecają i niczego nie psują', () => {
  const s = schowek();
  s.setItem('ok-pierwsze-zadanie', 'cos-innego');
  assert.equal(wezPierwsze(s), null);
  const zepsuty = { getItem: () => { throw new Error('blokada'); }, setItem: () => { throw new Error('blokada'); }, removeItem: () => {} };
  zapiszPierwsze('faktury', zepsuty);
  assert.equal(wezPierwsze(zepsuty), null);
});
