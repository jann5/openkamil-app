'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { kawalekEkranu, zaznacz, nazwaObrazu } = require('./kawalek-ekranu');
const { skrzynka } = require('./pliki-z-zewnatrz');

/** Udawany celownik systemu: ostatni argument to plik na obraz. */
function celownik(tresc) {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'celownik-'));
  const p = path.join(k, 'celownik.sh');
  fs.writeFileSync(p, `#!/bin/sh\nfor o; do :; done\necho "$o" > "${k}/gdzie"\n${tresc}\n`, { mode: 0o755 });
  return { program: p, gdzie: () => fs.readFileSync(path.join(k, 'gdzie'), 'utf8').trim() };
}

test('obraz jest oddany, a na dysku nic po nim nie zostaje', async () => {
  const c = celownik('printf obraz > "$o"');
  assert.equal((await zaznacz(c)).dane.toString(), 'obraz');
  assert.equal(fs.existsSync(path.dirname(c.gdzie())), false);
});

test('Esc to rezygnacja, a nie błąd; błąd systemu i brak programu są nazwane', async () => {
  assert.deepEqual(await zaznacz(celownik('exit 1')), { rezygnacja: true });
  assert.deepEqual(await zaznacz(celownik('exit 0')), { rezygnacja: true });
  assert.deepEqual(await zaznacz(celownik('echo "could not create image" >&2; exit 1')), { blad: 'could not create image' });
  assert.deepEqual(await zaznacz({ program: '/nie/ma' }), { blad: 'ENOENT' });
});

function proba(o = {}) {
  const co = [];
  const zapisz = (nazwa) => (x) => void co.push(x === undefined ? nazwa : `${nazwa}: ${x}`);
  const wez = kawalekEkranu({
    wolno: () => true, popros: zapisz('zgoda'), schowaj: zapisz('schowaj'), pokaz: zapisz('pokaz'),
    oddaj: zapisz('oddaj'), powiedzBlad: zapisz('blad'), obraz: async () => ({ dane: 'png' }), ...o,
  });
  return { co, wez };
}

test('z okna Kamila: okno znika na czas zaznaczania i wraca także po rezygnacji i błędzie', async () => {
  for (const [obraz, koniec] of [
    [async () => ({ dane: 'png' }), ['oddaj: png']],
    [async () => ({ rezygnacja: true }), ['pokaz']],
    [async () => ({ blad: 'x' }), ['pokaz', 'blad: x']],
    [async () => { throw new Error('dysk'); }, ['pokaz', 'blad: dysk']],
  ]) {
    const p = proba({ obraz });
    await p.wez(true);
    assert.deepEqual(p.co, ['schowaj', ...koniec]);
  }
});

test('z ikony na pasku menu okna nie ruszam, a rezygnacja nic nie pokazuje', async () => {
  const p = proba({ obraz: async () => ({ rezygnacja: true }) });
  await p.wez();
  assert.deepEqual(p.co, []);
});

test('bez zgody systemu najpierw wyjaśniam, bez celownika i bez chowania okna', async () => {
  const p = proba({ wolno: () => false });
  await p.wez(true);
  assert.deepEqual(p.co, ['zgoda']);
});

test('dwa kliknięcia naraz to jedno zaznaczanie, a następne działa', async () => {
  let daj;
  const p = proba({ obraz: () => new Promise((ok) => (daj = ok)) });
  const pierwsze = p.wez();
  await p.wez();
  daj({ dane: 'a' });
  await pierwsze;
  const drugie = p.wez();
  daj({ dane: 'b' });
  await drugie;
  assert.deepEqual(p.co, ['oddaj: a', 'oddaj: b']);
});

test('obraz idzie do pola tą samą drogą co plik upuszczony na ikonę', async () => {
  let okno = 0;
  const s = skrzynka({ obudz: () => okno++, poczekaj: (f) => f() });
  s.wlacz();
  s.dodaj([{ nazwa: 'Kawałek ekranu.png', dane: Buffer.from('png') }]);
  assert.equal(okno, 1);
  const w = await s.odbierz(30);
  assert.deepEqual([w.pliki.map((p) => [p.nazwa, p.dane.toString()]), w.nieWeszly, w.pusto], [[['Kawałek ekranu.png', 'png']], [], false]);
});

test('nazwa obrazu mówi, co to jest i z kiedy', () => {
  assert.equal(nazwaObrazu('Kawałek ekranu', new Date(2026, 11, 2, 9, 5, 7)), 'Kawałek ekranu 2026-12-02 09.05.07.png');
});

test('bez przełącznika nie ma jej ani w menu ikony, ani w oknie', () => {
  const czytaj = (plik) => require('node:fs').readFileSync(require('node:path').join(__dirname, plik), 'utf8');
  const { env } = process;
  const wOknie = (przelacznik) => {
    let most;
    const electron = { contextBridge: { exposeInMainWorld: (_n, m) => (most = m) }, ipcRenderer: {} };
    new Function('require', 'process', czytaj('preload.js'))(
      () => electron,
      { ...process, platform: 'darwin', env: { ...env, OPENKAMIL_KAWALEK_EKRANU: przelacznik } },
    );
    return 'kawalekEkranu' in most;
  };
  assert.equal(wOknie(''), false);
  assert.equal(wOknie('1'), true);
  assert.match(czytaj('main.js'), /KAWALEK_EKRANU \? \[\{ label: t\.kawalekEkranu/);
  assert.match(czytaj('main.js'), /zEkranu\(e\) && KAWALEK_EKRANU\)/);
});
