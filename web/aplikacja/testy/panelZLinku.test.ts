import assert from 'node:assert/strict';
import { test } from 'node:test';
import { panelZAdresu } from '../src/app/panelZLinku.ts';

test('numer panelu z adresu', () => {
  assert.equal(panelZAdresu('?w=aplikacja&panel=12'), 12);
  for (const zle of ['', '?panel=', '?panel=0', '?panel=-3', '?panel=1e5', '?panel=abc', '?panel=9999999999']) assert.equal(panelZAdresu(zle), null);
});
