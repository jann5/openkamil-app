import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { mozeWznowic, stanUruchomienia, stanZlecenia } from '../src/app/stanZlecenia.ts';
import { en } from '../src/i18n/en/index.ts';
import { pl } from '../src/i18n/pl/index.ts';

const przerwana = { kto: 'kamil', przebieg: { zatrzymane: true } };

test('zlecenie zatrzymane przyciskiem nie jest gotowe ani nie czeka na człowieka', () => {
  assert.equal(stanZlecenia({ status: 'gotowe', msgs: [{ kto: 'ty' }, przerwana] }), 'zatrzymane');
  assert.equal(stanZlecenia({ status: 'czeka', msgs: [przerwana] }), 'zatrzymane');
  // Karta do zgody pod przerwaną pracą nadal czeka na decyzję.
  assert.equal(stanZlecenia({ status: 'czeka', msgs: [{ ...przerwana, szkice: [1] }] }), 'czeka');
  assert.equal(stanZlecenia({ status: 'czeka', msgs: [{ ...przerwana, formularze: ['f1'] }] }), 'czeka');
  // Po decyzji nic już nie czeka (poDecyzji.ts), więc to znowu zwykła przerwana praca.
  assert.equal(stanZlecenia({ status: 'gotowe', msgs: [{ ...przerwana, szkice: [1] }] }), 'zatrzymane');
  // Następna prośba w tej samej rozmowie: liczy się ostatnia odpowiedź.
  assert.equal(stanZlecenia({ status: 'w-toku', msgs: [przerwana, { kto: 'ty' }, { kto: 'pracuje' }] }), 'w-toku');
  assert.equal(stanZlecenia({ status: 'gotowe', msgs: [przerwana, { kto: 'ty' }, { kto: 'kamil', przebieg: { zatrzymane: false } }] }), 'gotowe');
  assert.equal(stanZlecenia({ status: 'gotowe', msgs: [] }), 'gotowe');
});

test('„Wznów” jest tylko pod ostatnią, zatrzymaną odpowiedzią', () => {
  const ja = { id: 1, kto: 'ty' };
  const stop = { id: 2, ...przerwana };
  assert.equal(mozeWznowic({ status: 'gotowe', msgs: [ja, stop] }, 2), true);
  assert.equal(mozeWznowic({ status: 'gotowe', msgs: [ja, stop] }, 1), false);
  assert.equal(mozeWznowic({ status: 'gotowe', msgs: [ja, stop], kolejka: ['dalej'] }, 2), false); // czeka już następna prośba
  assert.equal(mozeWznowic({ status: 'gotowe', msgs: [ja, stop, { id: 3, kto: 'ty' }] }, 2), false); // napisane „dalej” w oknie albo na telefonie
  assert.equal(mozeWznowic({ status: 'czeka', msgs: [ja, { ...stop, szkice: [1] }] }, 2), false); // decyduje karta
  assert.equal(mozeWznowic({ status: 'w-toku', msgs: [ja, stop, { id: 3, kto: 'ty' }, { id: 4, kto: 'pracuje' }] }, 2), false);
  assert.deepEqual([pl.aplikacja.watek.wznow, en.aplikacja.watek.wznow], ['Wznów', 'Resume']);
});

test('stałe zadanie: pusty wynik przy dacie to praca w toku, bez daty jeszcze nie ruszyło', () => {
  assert.equal(stanUruchomienia({ ostatnio: null, wynik: null }), null);
  assert.equal(stanUruchomienia({ ostatnio: '2026-12-23T05:57:00Z', wynik: null }), 'w-toku');
  for (const wynik of ['ok', 'blad', 'bez_zmian', 'zatrzymane'] as const) assert.equal(stanUruchomienia({ ostatnio: '2026-12-23T05:57:00Z', wynik }), wynik);
});

test('każdy stan ma swoje słowa po polsku i po angielsku', () => {
  assert.deepEqual([pl, en].map((t) => [t.zaplanowane.wynikNaZywo['w-toku'], t.zaplanowane.wynikNaZywo.zatrzymane, t.aplikacja.watek.zatrzymane]), [
    ['W toku', 'Zatrzymane', 'Zatrzymane'],
    ['In progress', 'Stopped', 'Stopped'],
  ]);
});

test('ekrany biorą stan z jednego miejsca', () => {
  const czytaj = (p: string) => readFileSync(new URL(`../src/app/${p}`, import.meta.url), 'utf8');
  const apka = czytaj('Aplikacja.tsx');
  assert.doesNotMatch(apka, /<StatusIkona status=\{(aktualne|z)\.status\}/);
  assert.doesNotMatch(apka, /STATUS_TXT\[(aktualne|z)\.status\]/);
  assert.doesNotMatch(czytaj('Zaplanowane.tsx'), /wynikNaZywo\)?\[z\.wynik\]/);
});
