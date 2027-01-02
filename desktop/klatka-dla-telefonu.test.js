const test = require('node:test');
const assert = require('node:assert/strict');
const { zmniejsz } = require('./klatka-dla-telefonu');

/** Atrapa: wielkość JPEG rośnie z polem obrazu i jakością. */
function obrazki(szer) {
  const obraz = (w) => ({
    getSize: () => ({ width: w }),
    resize: ({ width }) => obraz(width),
    toJPEG: (j) => Buffer.alloc(Math.round((w * w * j) / 400)),
  });
  return { createFromBuffer: () => obraz(szer) };
}
const DANE = Buffer.from('x').toString('base64');
const ile = (b64) => Buffer.from(b64, 'base64').length;

test('bez limitu obraz zostaje taki, jaki przyszedł z karty', () => {
  assert.equal(zmniejsz(obrazki(2400), DANE, 1200), DANE);
});
test('obraz z ekranu Retina schodzi do wielkości strony', () => {
  assert.equal(ile(zmniejsz(obrazki(2400), DANE, 1200, 10 ** 9)), Math.round((1200 * 1200 * 60) / 400));
});
test('za duży obraz maleje, aż się zmieści', () => {
  assert.ok(ile(zmniejsz(obrazki(2400), DANE, 1200, 60_000)) <= 60_000);
});
test('małego obrazu nie powiększamy, a nieczytelny wraca bez zmian', () => {
  assert.equal(ile(zmniejsz(obrazki(800), DANE, 1200, 10 ** 9)), Math.round((800 * 800 * 60) / 400));
  assert.equal(zmniejsz(obrazki(0), DANE, 1200, 1000), DANE);
});
