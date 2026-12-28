import assert from 'node:assert/strict';
import { test } from 'node:test';

import { pilnujKonta, poDecyzji } from '../src/konto/odswiezanie.ts';

const chwila = () => new Promise((g) => setImmediate(g));

test('po „Odwołaj” konto pyta się od razu i nikt nie czeka na wyłączony komputer', async () => {
  const kroki: string[] = [];
  let wstal = () => {};
  const komputer = () => (kroki.push('komputer'), new Promise<void>((g) => (wstal = g)));
  const konto = [async () => void kroki.push('konto'), async () => void kroki.push('zmiana')];
  await poDecyzji({ komputer, konto, czekajNaKomputer: false }); // komputer nie odpowiedział nigdy, a karta już zniknęła
  assert.deepEqual(kroki, ['komputer', 'konto', 'zmiana']);

  let gotowe = false;
  const z = poDecyzji({ komputer, konto, czekajNaKomputer: true }).then(() => (gotowe = true));
  await chwila();
  assert.deepEqual([kroki.length, gotowe], [6, false], 'konto odświeżone, zanim komputer się odezwie');
  wstal();
  await z;
});

class Strona extends EventTarget {
  hidden = false;
  wroc(hidden: boolean) {
    this.hidden = hidden;
    this.dispatchEvent(new Event('visibilitychange'));
  }
}

test('telefon nie pokazuje starego stanu prośby: pyta przy otwarciu i po powrocie do strony', async () => {
  const strona = new Strona();
  let naKoncie: { zmiana: string | null } | null = { zmiana: 'usun' };
  let zalogowany = true;
  const widac: unknown[] = [];
  const o = {
    wczytaj: async () => {
      if (!naKoncie) throw new Error('siec');
      return naKoncie;
    },
    ustaw: (k: { zmiana: string | null }) => void widac.push(k.zmiana),
    zalogowany: () => zalogowany,
    wylogowano: () => void widac.push('wylogowano'),
    strona: strona as unknown as Document,
  };
  const koniec = pilnujKonta({ ...o, odRazu: true });
  await chwila();
  naKoncie = { zmiana: null }; // odwołane na komputerze, gdy telefon leżał
  strona.wroc(true);
  await chwila();
  assert.deepEqual(widac, ['usun'], 'schowana strona nie pyta');
  strona.wroc(false);
  await chwila();
  assert.deepEqual(widac, ['usun', null]);

  naKoncie = null;
  strona.wroc(false);
  await chwila();
  assert.deepEqual(widac, ['usun', null], 'bez sieci zostaje to, co widać');
  zalogowany = false;
  strona.wroc(false);
  await chwila();
  assert.deepEqual(widac, ['usun', null, 'wylogowano']);

  koniec();
  strona.wroc(false);
  await chwila();
  assert.equal(widac.length, 3);
});
