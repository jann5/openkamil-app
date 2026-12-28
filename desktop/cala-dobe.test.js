'use strict';
require('./miejsce-testow');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const { calaDobe, czytajSystem, USTAWIENIA } = require('./cala-dobe');

/** Mac z podanych odpowiedzi systemu; brak odpowiedzi = polecenie się nie udało. */
const system = ({ batt = "Now drawing from 'AC Power'\n", pmset = ' autorestart          1\n', fv = 'FileVault is Off.\n', konto = 'ola\n' } = {}) => async (program, arg) =>
  program.endsWith('fdesetup') ? fv : program.endsWith('defaults') ? konto : arg.includes('batt') ? batt : pmset;

function mac(t, { start = false, status, ...reszta } = {}) {
  const katalog = fs.mkdtempSync(path.join(os.tmpdir(), 'cala-doba-'));
  t.after(() => fs.rmSync(katalog, { recursive: true, force: true }));
  const dziala = new Set();
  const m = { start, zmianyStartu: [], dziala };
  let nr = 0;
  const nowy = () =>
    calaDobe({
      plik: path.join(katalog, 'cala-dobe.json'),
      blokada: {
        start: (rodzaj) => (assert.strictEqual(rodzaj, 'prevent-app-suspension'), dziala.add(++nr), nr),
        stop: (id) => dziala.delete(id),
        isStarted: (id) => dziala.has(id),
      },
      logowanie: { czytaj: () => ({ openAtLogin: m.start, status }), ustaw: (wl) => ((m.start = wl), m.zmianyStartu.push(wl)) },
      uruchom: system(reszta),
    });
  return Object.assign(m, { nowy, c: nowy() });
}

test('domyślnie wyłączone: start aplikacji niczego nie trzyma i nie włącza startu przy logowaniu', async (t) => {
  const m = mac(t);
  m.c.poStarcie();
  const s = await m.c.stan();
  assert.strictEqual(s.wlaczone, false);
  assert.strictEqual(s.nieZasypia, false);
  assert.strictEqual(s.startPrzyLogowaniu, 'nie');
  assert.deepStrictEqual(m.zmianyStartu, []);
});

test('włączenie: Mac nie zasypia, aplikacja startuje przy logowaniu, a wybór wraca po ponownym uruchomieniu', async (t) => {
  const m = mac(t);
  const s = await m.c.ustaw(true);
  assert.deepStrictEqual([s.wlaczone, s.nieZasypia, s.startPrzyLogowaniu], [true, true, 'tak']);
  await m.c.ustaw(true);
  assert.strictEqual(m.dziala.size, 1); // drugie kliknięcie nie zostawia drugiej blokady

  m.dziala.clear(); // proces się skończył
  m.start = false; // człowiek wyłączył start w Ustawieniach systemowych
  const po = m.nowy();
  po.poStarcie();
  const s2 = await po.stan();
  assert.deepStrictEqual([s2.wlaczone, s2.nieZasypia, s2.startPrzyLogowaniu], [true, true, 'nie']);
  assert.deepStrictEqual(m.zmianyStartu, [true]); // i nie włączamy go drugi raz za niego
});

test('wyłączenie oddaje start przy logowaniu tylko wtedy, gdy włączyło go to ustawienie', async (t) => {
  const nasz = mac(t);
  await nasz.c.ustaw(true);
  await nasz.c.ustaw(true);
  const s = await nasz.c.ustaw(false);
  assert.deepStrictEqual([s.wlaczone, s.nieZasypia, s.startPrzyLogowaniu], [false, false, 'nie']);
  assert.strictEqual(nasz.dziala.size, 0);

  const wczesniej = mac(t, { start: true });
  await wczesniej.c.ustaw(true);
  assert.strictEqual((await wczesniej.c.ustaw(false)).startPrzyLogowaniu, 'tak');
  assert.deepStrictEqual(wczesniej.zmianyStartu, []);
});

test('macOS czeka na zgodę człowieka: okno ma to powiedzieć', async (t) => {
  assert.strictEqual((await mac(t, { status: 'requires-approval' }).c.stan()).startPrzyLogowaniu, 'zgoda');
});

test('stan systemu: laptop, bateria, prąd, logowanie; bez odpowiedzi „nie wiadomo”, bez nazwy konta', async () => {
  const mini = await czytajSystem(system());
  assert.deepStrictEqual(mini, { laptop: false, naBaterii: false, wstajePoAwarii: true, filevault: false, logujeSam: true });
  const laptop = await czytajSystem(system({ batt: "Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1)\t80%", pmset: ' sleep 1\n', fv: 'FileVault is On.\n' }));
  assert.deepStrictEqual(laptop, { laptop: true, naBaterii: true, wstajePoAwarii: null, filevault: true, logujeSam: false });
  assert.strictEqual((await czytajSystem(system({ pmset: ' autorestartatconnect 1\n autorestart 0\n' }))).wstajePoAwarii, false);
  assert.strictEqual((await czytajSystem(system({ konto: null }))).logujeSam, false);
  const nic = await czytajSystem(async () => null);
  assert.deepStrictEqual(Object.values(nic), [null, null, null, null, null]);
});

test('ustawienia systemu tylko czytamy i tylko otwieramy', () => {
  const kod = fs.readFileSync(path.join(__dirname, 'cala-dobe.js'), 'utf8');
  assert.doesNotMatch(kod, /sudo|osascript|'write'|'-a'|'-c'/);
  for (const adres of Object.values(USTAWIENIA)) assert.match(adres, /^x-apple\.systempreferences:com\.apple\.[\w-]+\.extension$/);
});
