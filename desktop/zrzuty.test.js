const test = require('node:test');
const assert = require('node:assert');
const { EventEmitter } = require('node:events');
const { zrzut, wToku, pilnuj } = require('./zrzuty');

const CZASY = { klatkaMs: 30, powierzchniaMs: 30, coMs: 1 };
const obraz = { isEmpty: () => false, toPNG: () => Buffer.from('png'), toJPEG: (j) => Buffer.from(`jpeg${j}`) };

function karta({ klatka = async () => true, zdjecie = async () => obraz, devtools = async () => ({ data: 'dt' }) } = {}) {
  const kolejno = [];
  return Object.assign(new EventEmitter(), {
    kolejno,
    padla: false,
    isDestroyed: () => false,
    isCrashed() {
      return this.padla;
    },
    mainFrame: { executeJavaScript: () => (kolejno.push('klatka'), klatka()) },
    capturePage: (_r, opcje) => (kolejno.push(['zdjecie', opcje]), zdjecie()),
    debugger: { sendCommand: (m, p) => (kolejno.push([m, p]), devtools()) },
  });
}
const dekoduj = (r) => Buffer.from(r.data, 'base64').toString();
const doDevTools = (wc) => wc.kolejno.filter((x) => x[0] === 'Page.captureScreenshot').length;

test('zwykły zrzut nie idzie drogą, na której silnik pada, i czeka na narysowanie zmian', async () => {
  const wc = karta();
  assert.strictEqual(dekoduj(await zrzut(wc, { format: 'png' }, 100, CZASY)), 'png');
  assert.strictEqual(dekoduj(await zrzut(wc, { format: 'jpeg', quality: 70 }, 100, CZASY)), 'jpeg70');
  assert.deepStrictEqual(wc.kolejno.slice(0, 2), ['klatka', ['zdjecie', { stayHidden: true, stayAwake: true }]]);
  assert.strictEqual(doDevTools(wc), 0);
});

test('świeża strona bez obrazu: próbujemy znowu, a gdy obrazu dalej nie ma, idzie droga DevTools', async () => {
  let ile = 0;
  const zaraz = karta({ zdjecie: async () => (++ile < 3 ? Promise.reject(new Error('Current display surface not available')) : obraz) });
  assert.strictEqual(dekoduj(await zrzut(zaraz, {}, 100, CZASY)), 'png');
  assert.strictEqual(doDevTools(zaraz), 0);
  const nigdy = karta({ zdjecie: async () => ({ isEmpty: () => true }) });
  assert.deepStrictEqual(await zrzut(nigdy, {}, 100, CZASY), { data: 'dt' });
  const stoi = karta({ klatka: () => new Promise(() => {}) });
  assert.deepStrictEqual(await zrzut(stoi, {}, 100, CZASY), { data: 'dt' });
});

test('wycinek strony i udawany ekran robi DevTools z tymi samymi parametrami', async () => {
  const wycinek = { format: 'png', clip: { x: 0, y: 900, width: 10, height: 10, scale: 1 }, captureBeyondViewport: true };
  const wc = karta();
  await zrzut(wc, wycinek, 100, CZASY);
  await zrzut(wc, { format: 'png' }, 100, { ...CZASY, innyEkran: true });
  assert.deepStrictEqual(wc.kolejno, [['Page.captureScreenshot', wycinek], ['Page.captureScreenshot', { format: 'png' }]]);
});

test('zrzut DevTools w toku trzyma stronę obudzoną do końca w silniku', async () => {
  let oddaj;
  const wc = karta({ devtools: () => new Promise((ok) => (oddaj = ok)) });
  pilnuj(wc);
  assert.strictEqual(wToku(wc), false);
  const praca = zrzut(wc, { clip: {} }, 100, CZASY);
  assert.strictEqual(wToku(wc), true);
  oddaj({ data: 'x' });
  await praca;
  assert.strictEqual(wToku(wc), false);
  for (const koniec of ['render-process-gone', 'did-navigate']) {
    zrzut(wc, { clip: {} }, 100, CZASY);
    assert.strictEqual(wToku(wc), true);
    wc.emit(koniec); // silnik już nie odpowie, a karta nie może przez to czuwać bez końca
    assert.strictEqual(wToku(wc), false);
  }
});

test('strona, która padła w trakcie, daje błąd zamiast zrzutu na siłę', async () => {
  const wc = karta({ zdjecie: async () => Promise.reject(new Error('gone')) });
  wc.padla = true;
  await assert.rejects(zrzut(wc, {}, 100, CZASY), /zniknęła/);
  assert.strictEqual(doDevTools(wc), 0);
});
