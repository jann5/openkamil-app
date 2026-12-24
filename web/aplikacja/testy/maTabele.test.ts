import assert from 'node:assert/strict';
import { test } from 'node:test';
import { maTabele } from '../src/ui/maTabele.ts';

test('arkusz proponujemy tylko wtedy, gdy w odpowiedzi jest tabela z wierszami', () => {
  assert.equal(maTabele('Ceny:\n\n| A | B |\n|---|---|\n| 1 | 2 |'), true);
  assert.equal(maTabele('- punkt\n\n  | A | B |\n  |---|---|\n  | 1 | 2 |'), true);
  assert.equal(maTabele('| A | B |\n|---|---|'), false);
  assert.equal(maTabele('Wybierz jedno: a | b'), false);
  assert.equal(maTabele('```\n| A | B |\n|---|---|\n| 1 | 2 |\n```'), false);
});
