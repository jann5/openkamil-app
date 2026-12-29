import assert from 'node:assert/strict';
import { test } from 'node:test';
import { plikSerwera } from './pliki.js';

test('tylko pliki wydania dla własnych serwerów', () => {
  assert.deepEqual(plikSerwera('/serwer.sh'), ['serwer/serwer.sh', 'text/plain; charset=utf-8']);
  assert.equal(plikSerwera('/pobierz/serwer/narzedzia-1766592000.pyz')[0], 'serwer/narzedzia-1766592000.pyz');
  for (const zla of ['/pobierz/serwer/../wersja.json', '/pobierz/serwer/narzedzia-1.pyz/x', '/pobierz/serwer/inny', '/toString', 'constructor']) {
    assert.equal(plikSerwera(zla), null, zla);
  }
});
