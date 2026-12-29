import assert from 'node:assert/strict';
import { test } from 'node:test';

import { en } from '../src/i18n/en/index.ts';
import { slownikNaInnym } from '../src/i18n/index.ts';
import { pl } from '../src/i18n/pl/index.ts';
import { bezTutejszych, czytajOkno, KLUCZ_OKNA } from '../src/onboarding/gdzie.ts';
import { schowaj, wyjmij } from '../src/onboarding/pamiecKomputera.ts';

class Pamiec {
  dane = new Map<string, string>();
  getItem = (k: string) => this.dane.get(k) ?? null;
  setItem = (k: string, v: string) => void this.dane.set(k, v);
  removeItem = (k: string) => void this.dane.delete(k);
}
const KLUCZE = ['ok-niewyslane', 'ok-ostatnie'];

test('rozmowy tego komputera wracają po wycieczce w całości i nigdy nie mieszają się z tamtymi', () => {
  const p = new Pamiec();
  p.setItem('ok-niewyslane', 'laptop');
  p.setItem('ok-prefs', 'wspolne');
  schowaj(p, KLUCZE, 'tutaj');
  wyjmij(p, KLUCZE, 'mini');
  assert.equal(p.getItem('ok-niewyslane'), null, 'Kamil z Maca mini nie widzi wiadomości z laptopa');
  p.setItem('ok-niewyslane', 'mini');
  p.setItem('ok-ostatnie', 'mini-2');
  schowaj(p, KLUCZE, 'mini');
  wyjmij(p, KLUCZE, 'tutaj');
  assert.deepEqual([p.getItem('ok-niewyslane'), p.getItem('ok-ostatnie'), p.getItem('ok-prefs')], ['laptop', null, 'wspolne']);
  schowaj(p, KLUCZE, 'tutaj');
  wyjmij(p, KLUCZE, 'mini');
  assert.deepEqual([p.getItem('ok-niewyslane'), p.getItem('ok-ostatnie')], ['mini', 'mini-2']);
});

test('ponowione wyjmowanie po przerwanej zmianie nie nadpisuje nowszych zapisów', () => {
  const p = new Pamiec();
  p.setItem('ok-niewyslane', 'stare');
  schowaj(p, KLUCZE, 'tutaj');
  wyjmij(p, KLUCZE, 'tutaj');
  p.setItem('ok-niewyslane', 'nowe');
  wyjmij(p, KLUCZE, 'tutaj');
  assert.equal(p.getItem('ok-niewyslane'), 'nowe');
});

test('okno innego komputera nie dostaje mostów do rzeczy tego komputera', () => {
  const most = { sejf: 1, rutyny: 1, przegladarka: 1, calaDobe: 1, naWierzch: 1, jezyk: 1 };
  assert.deepEqual(Object.keys(bezTutejszych(most, { id: 'a', nazwa: 'Mac Studio' })!), ['naWierzch', 'jezyk']);
  assert.equal(bezTutejszych(most, null), most);
});

test('uszkodzony zapis okna znaczy „na tym komputerze”', () => {
  const p = new Pamiec();
  for (const z of ['{', 'null', '{"id":1}']) {
    p.setItem(KLUCZ_OKNA, z);
    assert.equal(czytajOkno(p), null);
  }
});

test('zdania okna innego komputera zastępują tylko istniejące i podają jego nazwę', () => {
  for (const j of ['pl', 'en'] as const) {
    const zwykly = { pl, en }[j];
    const nowy = slownikNaInnym(j, 'Mac Studio');
    const porownaj = (a: unknown, b: unknown, gdzie: string) => {
      assert.equal(typeof b, typeof a, `${j} ${gdzie}: nie ma takiego napisu w słowniku`);
      if (a && typeof a === 'object' && !Array.isArray(a)) {
        assert.deepEqual(Object.keys(b as object), Object.keys(a), `${j} ${gdzie}`);
        for (const k of Object.keys(a)) porownaj((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k], `${gdzie}.${k}`);
      }
    };
    porownaj(zwykly, nowy, 'T');
    assert.match(nowy.telefon.offline, /Mac Studio/);
    if (j === 'en') assert.doesNotMatch(JSON.stringify(nowy.telefon), /[ąćęłńśźż]/i);
  }
});
