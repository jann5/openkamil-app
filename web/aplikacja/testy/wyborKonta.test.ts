import assert from 'node:assert/strict';
import { test } from 'node:test';

import { idWybranego, klopotKonta, kolejkaWyboru, kontoOkna } from '../src/app/wyborKonta.ts';

const CLAUDE = { id: 'claude/jan', dostawca: 'claude', ok: true };
const CHATGPT = { id: 'chatgpt/glowne', dostawca: 'chatgpt', ok: true };
const polaczone = (k: { ok: boolean }) => k.ok;
const zapis = { dostawca: 'claude', konto: 'jan', model: 'sonnet', wysilek: 'medium' };

test('nowe okno pokazuje konto z komputera, choć ta przeglądarka pamięta inne, i niczego nie zapisuje', () => {
  assert.deepEqual(kontoOkna([CHATGPT, CLAUDE], zapis, '', 'chatgpt/glowne', polaczone), { id: 'claude/jan', zapisz: false });
  // Drugie okno z innym kontem na ekranie też bierze wybór z komputera, zamiast go nadpisywać.
  assert.deepEqual(kontoOkna([CHATGPT, CLAUDE], zapis, 'chatgpt/glowne', null, polaczone), { id: 'claude/jan', zapisz: false });
});

test('pierwszy wybór na komputerze: połączone konto od razu działa i zostaje zapamiętane', () => {
  assert.deepEqual(kontoOkna([{ ...CLAUDE, ok: false }, CHATGPT], null, '', null, polaczone), { id: 'chatgpt/glowne', zapisz: true });
  assert.deepEqual(kontoOkna([{ ...CLAUDE, ok: false }], null, '', null, polaczone), { id: 'claude/jan', zapisz: false }); // wylogowanego nie zapisujemy
  assert.deepEqual(kontoOkna([], null, '', null, polaczone), { id: '', zapisz: false });
});

test('nie wiadomo, co jest na komputerze (serwer nie podał): okno pracuje, ale niczego nie zapisuje', () => {
  assert.deepEqual(kontoOkna([CHATGPT, CLAUDE], undefined, '', 'claude/jan', polaczone), { id: 'claude/jan', zapisz: false });
  assert.deepEqual(kontoOkna([CHATGPT, CLAUDE], undefined, 'chatgpt/glowne', 'claude/jan', polaczone), { id: 'chatgpt/glowne', zapisz: false });
});

test('wybrane konto zniknęło albo jest wylogowane: okno to mówi i nie przechodzi na inne', () => {
  const { id, zapisz } = kontoOkna([CHATGPT], zapis, '', null, polaczone);
  assert.deepEqual([id, zapisz], ['claude/jan', false]);
  assert.equal(klopotKonta([CHATGPT], id, polaczone), 'brak');
  assert.equal(klopotKonta([CHATGPT, { ...CLAUDE, ok: false }], id, polaczone), 'wylogowane');
  assert.equal(klopotKonta([CHATGPT, CLAUDE], id, polaczone), null);
  assert.equal(klopotKonta([], id, polaczone), null); // bez żadnego konta jest ekran „Połącz swoje konto”
});

test('wybór bez numeru konta to pierwsze konto tej firmy, nigdy innej', () => {
  assert.equal(idWybranego([CHATGPT, CLAUDE], { ...zapis, konto: null }), 'claude/jan');
  assert.equal(idWybranego([CHATGPT], { ...zapis, konto: null }), 'claude/glowne');
});

test('odczyt, w trakcie którego człowiek kliknął, nie cofa kliknięcia; następny widzi już zapis', async () => {
  let naKomputerze = 'claude';
  let pusc = () => {};
  const k = kolejkaWyboru<string>({
    czytaj: () => {
      const w = naKomputerze;
      return new Promise((r) => (pusc = () => r(w)));
    },
    zapisz: async (w) => void (naKomputerze = w),
  });
  const wolny = k.czytaj();
  await new Promise((r) => setTimeout(r));
  await k.zapisz('chatgpt');
  pusc();
  assert.equal(await wolny, undefined);
  const nowy = k.czytaj();
  await new Promise((r) => setTimeout(r));
  pusc();
  assert.equal(await nowy, 'chatgpt');
});

test('dwa szybkie kliknięcia: na komputerze zostaje ostatnie, a nieudany zapis nie blokuje następnych', async () => {
  const zapisane: string[] = [];
  const k = kolejkaWyboru<string>({
    czytaj: async () => zapisane.at(-1) ?? null,
    zapisz: async (w) => {
      if (w === 'zly') throw new Error('sieć');
      await new Promise((r) => setTimeout(r, w === 'a' ? 20 : 0));
      zapisane.push(w);
    },
  });
  const a = k.zapisz('a');
  const zly = k.zapisz('zly');
  const b = k.zapisz('b');
  await assert.rejects(zly);
  await Promise.all([a, b]);
  assert.deepEqual(zapisane, ['a', 'b']);
  assert.equal(await k.czytaj(), 'b');
});
