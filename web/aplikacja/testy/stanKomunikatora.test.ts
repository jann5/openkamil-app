import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { NOWY_KOD, opisProblemu, polaczenie, USTAWIENIE_BOTA, type KomId } from '../src/app/stanKomunikatora.ts';
import type { StanDiscorda, StanSlacka, StanTeams, StanTelegrama } from '../src/onboarding/apiAi.ts';

/** Kroki z serwera czytane wprost z kanaly/naprawa.py: nowy krok bez zdania w oknie zatrzyma ten test. */
const KROKI = [
  ...readFileSync(new URL('../../../src/openkamil/kanaly/naprawa.py', import.meta.url), 'utf8')
    .match(/Krok = Literal\[([^\]]+)\]/)![1]
    .matchAll(/"(\w+)"/g),
].map((m) => m[1]);
const BOTY: KomId[] = ['telegram', 'discord'];

const telegram = (p: Partial<StanTelegrama>) => polaczenie.telegram({ polaczony: true, wlasciciel: 'Ania', grupy: [], blad: null, krok: null, ...p } as StanTelegrama);
const discord = (p: Partial<StanDiscorda>) => polaczenie.discord({ polaczony: true, wlasciciel: 'Ania', serwery: ['Biuro'], blad: null, krok: null, ...p } as StanDiscorda);

test('zerwany bot dalej jest podłączony, ale z problemem: strona i pasek nie mówią „działa”', () => {
  assert.deepEqual(telegram({}), { polaczony: true, problem: null });
  assert.deepEqual(telegram({ polaczony: false, krok: 'klucz', blad: 'x' }), { polaczony: true, problem: 'klucz' });
  assert.deepEqual(discord({ polaczony: false, krok: 'publiczny', blad: 'x' }), { polaczony: true, problem: 'publiczny' });
  assert.deepEqual(discord({ blad: 'nieznany błąd bez kroku' }), { polaczony: true, problem: 'poczekaj' });
});

test('bot bez właściciela albo bez serwera i odłączony nie są podłączone', () => {
  assert.equal(telegram({ wlasciciel: null }).polaczony, false);
  assert.equal(telegram({ polaczony: false }).polaczony, false);
  assert.equal(discord({ serwery: [] }).polaczony, false);
  assert.deepEqual(polaczenie.slack({ polaczony: false, problem: 'przekaznik' } as StanSlacka), { polaczony: false, problem: null });
});

test('brak treści wiadomości na Discordzie to ustawienie, nie przerwa', () => {
  assert.deepEqual(discord({ krok: 'tresc', blad: 'x' }), { polaczony: true, problem: null });
  assert.deepEqual(discord({ krok: 'zapis', blad: 'x' }), { polaczony: true, problem: null }); // pełny dysk: wiadomości dalej przychodzą
});

test('Slack i Teams: problem z serwera przechodzi bez zmian', () => {
  assert.equal(polaczenie.slack({ polaczony: true, problem: 'inny_komputer' } as StanSlacka).problem, 'inny_komputer');
  assert.equal(polaczenie.teams({ polaczony: true, problem: 'przekaznik' } as StanTeams).problem, 'przekaznik');
});

test('każdy krok z serwera ma tytuł i następny krok, przy pierwszym podłączeniu i później', () => {
  assert.ok(KROKI.length >= 9);
  for (const id of BOTY)
    for (const krok of KROKI)
      for (const wFormie of [false, true]) {
        const { tytul, opis } = opisProblemu(id, krok, wFormie);
        assert.ok(tytul && opis && !/undefined|\bnull\b/.test(tytul + opis), `${id} ${krok}`);
      }
  const ogolny = opisProblemu('discord', 'poczekaj').tytul;
  for (const krok of [...NOWY_KOD.filter((k) => k !== 'gdzie_indziej'), ...USTAWIENIE_BOTA]) assert.notEqual(opisProblemu('discord', krok).tytul, ogolny, krok);
  for (const krok of NOWY_KOD) assert.notEqual(opisProblemu('telegram', krok).tytul, opisProblemu('telegram', 'poczekaj').tytul, krok);
});

test('w formularzu nie odsyłamy do przycisku, którego tam nie ma', () => {
  assert.match(opisProblemu('discord', 'publiczny').opis, /Sprawdź ponownie/);
  assert.doesNotMatch(opisProblemu('discord', 'publiczny', true).opis, /Sprawdź ponownie/);
  assert.equal(opisProblemu('slack', 'inny_komputer').tytul === opisProblemu('slack', 'przekaznik').tytul, false);
});
