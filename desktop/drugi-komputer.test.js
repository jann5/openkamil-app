'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { serwerKamila, pilnujZadan, pozycjeMenu, miejsce, CO_ILE_MS } = require('./drugi-komputer');
const { SLOWNIKI } = require('./teksty-aplikacji');

const T = SLOWNIKI.pl.drugiKomputer;
const A = 'a'.repeat(16);
const B = 'b'.repeat(16);
const zadanie = (numer, stan = 'trwa', przyjeto = 1) => ({ numer, stan, przyjeto, laptop: 'laptop' });

/** Podstawiony serwer Kamila i zegar: `serwer.pasek` to odpowiedź na /pasek, `prosby` to wszystko, o co pytano. */
function scena(pasek) {
  const serwer = { pasek, prosby: [], odpowiedzi: {} };
  const zmiany = [];
  const czasy = [];
  let wTrakcie = 0;
  const p = pilnujZadan({
    zapytaj: async (metoda, sciezka, cialo) => {
      serwer.prosby.push([metoda, sciezka, cialo]);
      if (sciezka === '/pasek') return serwer.pasek ? { status: 200, dane: serwer.pasek } : { status: 0, dane: null };
      return serwer.odpowiedzi[sciezka] || { status: 204, dane: null };
    },
    naZmiane: () => zmiany.push(p.wiersze(T)),
    wTrakcie: () => wTrakcie++,
    zegar: { ustaw: (_f, ms) => czasy.push(ms), skasuj() {} },
  });
  return { p, serwer, zmiany, czasy, wTrakcie: () => wTrakcie };
}

test('pasek mówi, kto prosi, i nie pobiera treści prośby bez kliknięcia', async () => {
  const s = scena({ wlaczone: true, zadania: [zadanie(A)] });
  await s.p.sprawdz();
  await s.p.sprawdz();
  assert.strictEqual(s.zmiany.length, 1, 'bez zmiany stanu nic się nie przerysowuje');
  assert.strictEqual(s.zmiany[0][0].tekst, 'Kamil robi zadanie z: laptop');
  assert.strictEqual(s.zmiany[0][0].tresc, null);
  assert.strictEqual(s.wTrakcie(), 2);
  assert.deepStrictEqual(s.serwer.prosby.map((x) => x[1]), ['/pasek', '/pasek']);

  s.serwer.odpowiedzi[`/zadania/${A}`] = { status: 200, dane: { slowa: ['zrób zestawienie'], opis: 'Zestawienie faktur' } };
  await s.p.tresc(A);
  assert.deepStrictEqual(s.p.wiersze(T)[0].tresc, { slowa: ['zrób zestawienie'], opis: 'Zestawienie faktur' });
  await s.p.tresc(A);
  assert.strictEqual(s.p.wiersze(T)[0].tresc, null, 'drugie kliknięcie chowa');
});

test('wyłączona funkcja: jedno lekkie pytanie na minutę, bez paska i bez pozycji w menu', async () => {
  const s = scena({ wlaczone: false, zadania: [] });
  await s.p.sprawdz();
  assert.deepStrictEqual(s.zmiany, []);
  assert.deepStrictEqual(s.czasy, [CO_ILE_MS.wylaczone]);
  assert.deepStrictEqual(pozycjeMenu(s.p, T), []);
  assert.deepStrictEqual(pozycjeMenu(null, T), []);
});

test('„Zatrzymaj” działa od razu, a gdy serwer nie przyjął, człowiek to widzi', async () => {
  const s = scena({ wlaczone: true, zadania: [zadanie(A), zadanie(B, 'pytanie')] });
  await s.p.sprawdz();
  await s.p.zatrzymaj(A);
  assert.deepStrictEqual(s.serwer.prosby[1], ['POST', '/zadania/zatrzymaj', { numer: A }]);
  assert.strictEqual(s.zmiany.at(-1)[0].uwaga, T.zatrzymuje);
  assert.strictEqual(s.zmiany.at(-1)[0].zatrzymuje, true);

  s.serwer.odpowiedzi['/zadania/zatrzymaj'] = { status: 500, dane: null };
  await s.p.zatrzymaj(A);
  assert.strictEqual(s.p.wiersze(T)[0].uwaga, T.nieUdaloSie);
  assert.strictEqual(s.p.wiersze(T)[0].zatrzymuje, false, 'można kliknąć jeszcze raz');

  s.serwer.pasek = { wlaczone: true, zadania: [] };
  await s.p.sprawdz();
  assert.deepStrictEqual(s.zmiany.at(-1), []);
});

test('zadanie, które czeka na człowieka: „Zacznij” i „Odrzuć”, po tym, co już trwa', async () => {
  const s = scena({ wlaczone: true, zadania: [zadanie(B, 'pytanie', 1), zadanie(A, 'trwa', 2)] });
  await s.p.sprawdz();
  assert.deepStrictEqual(s.p.wiersze(T).map((w) => [w.numer, w.pyta]), [[A, false], [B, true]]);
  const menu = pozycjeMenu(s.p, T);
  assert.deepStrictEqual(menu.map((m) => m.label || m.type), [
    'Kamil robi zadanie z: laptop', 'Zatrzymaj', 'Prośba z: laptop', 'Zacznij', 'Odrzuć', 'separator',
  ]);
  menu[3].click();
  assert.deepStrictEqual(s.serwer.prosby.at(-1).slice(0, 2), ['POST', `/zadania/${B}/zacznij`]);
});

test('klik w zadanie, którego już nie ma, nic nie wysyła', async () => {
  const s = scena({ wlaczone: true, zadania: [zadanie(A)] });
  await s.p.sprawdz();
  for (const co of ['zacznij', 'zatrzymaj', 'tresc']) for (const n of [B, '../../sejf', null]) await s.p[co](n);
  assert.strictEqual(s.serwer.prosby.length, 1);
});

test('chwilowy brak odpowiedzi nie chowa paska, a martwy serwer nie zostawia go na zawsze', async () => {
  const s = scena({ wlaczone: true, zadania: [zadanie(A)] });
  await s.p.sprawdz();
  s.serwer.pasek = null;
  await s.p.sprawdz();
  await s.p.sprawdz();
  assert.strictEqual(s.p.wiersze(T).length, 1);
  await s.p.sprawdz();
  assert.strictEqual(s.p.wiersze(T).length, 0);
  assert.ok(s.czasy.every((ms) => ms === CO_ILE_MS.wlaczone));
});

test('po zamknięciu aplikacji spóźniona odpowiedź niczego nie pokazuje', async () => {
  const s = scena({ wlaczone: true, zadania: [zadanie(A)] });
  const trwa = s.p.sprawdz();
  s.p.zakoncz();
  await trwa;
  assert.deepStrictEqual([s.zmiany, s.czasy], [[], []]);
});

test('serwer: adres, nagłówek i odpowiedź bez treści; brak połączenia to status 0', async () => {
  const wolane = [];
  const pytaj = serwerKamila('http://127.0.0.1:1', async (adres, o) => (wolane.push([adres, o.method, o.headers, o.body]), { status: 204 }));
  assert.deepStrictEqual(await pytaj('POST', '/zadania/zatrzymaj', { numer: A }), { status: 204, dane: null });
  assert.deepStrictEqual(wolane, [
    ['http://127.0.0.1:1/ai/drugi-komputer/zadania/zatrzymaj', 'POST', { 'X-OpenKamil': '1', 'Content-Type': 'application/json' }, `{"numer":"${A}"}`],
  ]);
  const padl = serwerKamila('http://127.0.0.1:1', async () => Promise.reject(new Error('nie ma')));
  assert.deepStrictEqual(await padl('GET', '/pasek'), { status: 0, dane: null });
});

test('miejsce: środek u góry, potem tam, gdzie człowiek przesunął, zawsze na ekranie', () => {
  const obszar = { x: 0, y: 25, width: 1440, height: 875 };
  const r = { width: 480, height: 60 };
  assert.deepStrictEqual(miejsce(null, obszar, r), { x: 480, y: 25, ...r });
  assert.deepStrictEqual(miejsce({ x: 100, y: 300, ...r }, obszar, { width: 480, height: 200 }), { x: 100, y: 300, width: 480, height: 200 });
  assert.strictEqual(miejsce({ x: 100, y: 840, ...r }, obszar, { width: 480, height: 300 }).y, 600);
  assert.deepStrictEqual(miejsce({ x: 3000, y: 300, ...r }, obszar, r), { x: 480, y: 25, ...r });
});

test('pasek bez „Zamknij” i bez wstawiania cudzego tekstu jako kodu strony', () => {
  const html = fs.readFileSync(path.join(__dirname, 'drugi-komputer.html'), 'utf8');
  assert.doesNotMatch(html, /innerHTML|outerHTML|insertAdjacent|zamknij/i);
  assert.match(fs.readFileSync(path.join(__dirname, 'drugi-komputer-okno.js'), 'utf8'), /closable: false/);
});
