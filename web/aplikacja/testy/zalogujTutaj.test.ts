import assert from 'node:assert/strict';
import { test } from 'node:test';

import type { KanalLogowania, Wysylka } from '../src/app/logowanieZdalnie.ts';
import { ZerwanePolaczenie } from '../src/app/przejecieZdalnie.ts';
import { udostepnij, type KluczPaczki, type MostTutaj } from '../src/app/zalogujTutaj.ts';

const PARA = { pokoj: 'a'.repeat(32), urz: 'b'.repeat(16) };
const ADRES = 'https://sklep.example';

function scena({ czesci = ['aa', 'bb', 'cc'], wyslij, blad }: { czesci?: string[]; wyslij?: (w: Wysylka, ktora: number) => { ok: boolean; powod?: 'pozno' | 'inny_adres' }; blad?: 'puste' | 'klucz' }) {
  const wyslane: Wysylka[] = [];
  const prosby: string[][] = [];
  const paczki: KluczPaczki[] = [];
  const kanal = {
    para: () => PARA,
    klucz: async (...x: string[]) => {
      prosby.push(x);
      return { nr: `nr${prosby.length}`, klucz: 'ich' };
    },
    wyslij: async (w: Wysylka) => {
      wyslane.push(w);
      return wyslij ? wyslij(w, wyslane.length) : { ok: true };
    },
  } as unknown as KanalLogowania;
  const most = {
    paczka: async (_id: string, k: KluczPaczki) => {
      paczki.push(k);
      return blad ? { blad } : { klucz: 'moj', czesci };
    },
  } as unknown as MostTutaj;
  return { kanal, most, wyslane, prosby, paczki, start: () => udostepnij(kanal, most, 'okno', 'bilet', ADRES) };
}

test('klucz jest na zalogowanie do tej strony, a części idą po kolei jednym kluczem', async () => {
  const s = scena({});
  assert.deepEqual(await s.start(), { ok: true });
  assert.deepEqual(s.prosby, [['bilet', ADRES, 'zalogowanie']]);
  assert.deepEqual(s.paczki, [{ ...PARA, bilet: 'bilet', nr: 'nr1', klucz: 'ich' }]);
  assert.deepEqual(s.wyslane, ['aa', 'bb', 'cc'].map((dane, czesc) => ({ bilet: 'bilet', nr: 'nr1', klucz: 'moj', dane, czesc, czesci: 3 })));
});

test('po zerwaniu powtarza tę samą część, a nie całe zalogowanie', async () => {
  const s = scena({
    wyslij: (_w, ktora) => {
      if (ktora === 2) throw new ZerwanePolaczenie('zerwane');
      return { ok: true };
    },
  });
  assert.deepEqual(await s.start(), { ok: true });
  assert.deepEqual(s.wyslane.map((w) => w.czesc), [0, 1, 1, 2]);
  assert.equal(s.paczki.length, 1);
});

test('gdy połączenia nie ma, poddaje się z błędem, a nie z „udało się”', async () => {
  const s = scena({
    wyslij: () => {
      throw new ZerwanePolaczenie('zerwane');
    },
  });
  await assert.rejects(s.start(), ZerwanePolaczenie);
  assert.equal(s.wyslane.length, 3);
});

test('odmowa kończy wysyłkę od razu', async () => {
  const s = scena({ wyslij: () => ({ ok: false, powod: 'inny_adres' }) });
  assert.deepEqual(await s.start(), { ok: false, powod: 'inny_adres' });
  assert.equal(s.wyslane.length, 1);
});

test('bez zalogowania w okienku nic nie wychodzi', async () => {
  for (const [blad, powod] of [['puste', 'puste'], ['klucz', 'nie_doszlo']] as const) {
    const s = scena({ blad });
    assert.deepEqual(await s.start(), { ok: false, powod });
    assert.equal(s.wyslane.length, 0);
  }
});
