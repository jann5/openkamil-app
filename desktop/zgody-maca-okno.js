'use strict';
// Dostęp Kamila do tego Maca po stronie Electrona: okienko z ikoną do przeciągnięcia, które chodzi za oknem Ustawień
// systemowych, polecenia systemu i prośby z ekranu aplikacji. Sam przebieg jest w zgody-maca.js.

const { app, BrowserWindow, dialog, ipcMain, nativeImage, powerMonitor, screen, shell, systemPreferences } = require('electron');
const { execFile, spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const { zgodyMaca, uklad, doPrzeniesienia, NAZWY, JXA_OKNO } = require('./zgody-maca');
const { przejscie, zeSladow, stalyPodpis, ZGODY_KAMILA } = require('./slady-zgod');
const teksty = require('./teksty-aplikacji');

const ROZMIAR = { width: 520, height: 250 };
const PAKIET = path.resolve(process.execPath, '..', '..', '..');
const CHRONIONY = path.join(os.homedir(), 'Library', 'Safari'); // bez zgody na cały dysk macOS go nie pokaże i o nic nie pyta
const BEZCZYNNOSC_S = 60; // tyle bez klawiatury i myszy: przy komputerze nikogo nie ma
const POWROT_MS = 15 * 60_000; // po ponownym otwarciu wracamy do włączania, które trwało przed chwilą
const ODSWIEZANIE_MS = 30_000;
const OSASCRIPT = '/usr/bin/osascript';
const ikona = () => nativeImage.createFromPath(path.join(__dirname, 'zasoby', 'ikona.png'));

const wykonaj = (program, argumenty, timeout) =>
  new Promise((ok, nie) => execFile(program, argumenty, { timeout }, (e, out) => (e ? nie(e) : ok(String(out).trim()))));

/** Usuwa wpis tej kopii. Identyfikator bierze z jej pakietu, żeby kopia próbna z własnym nie kasowała zgód tej używanej. */
async function zapomnijWpis(usluga) {
  const aplikacja = await wykonaj('/usr/bin/plutil', ['-extract', 'CFBundleIdentifier', 'raw', path.join(PAKIET, 'Contents', 'Info.plist')], 10_000);
  await wykonaj('/usr/bin/tccutil', ['reset', usluga, aplikacja], 10_000);
}

/** false, gdy Ustawienia się nie otworzyły: okienko pokazuje wtedy, gdzie wejść samemu. */
const otworzUstawienia = (adres) =>
  shell.openExternal(adres).then(
    () => true,
    (e) => (console.error('Ustawienia systemowe:', e.message), false),
  );

/** Okienko: jest na wierzchu, ale nie zabiera klawiatury Ustawieniom (tam człowiek wpisuje hasło albo przykłada palec). */
function okienko() {
  const okno = new BrowserWindow({
    ...ROZMIAR,
    type: 'panel',
    show: false,
    frame: false,
    transparent: true,
    hasShadow: false,
    resizable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    acceptFirstMouse: true,
    title: 'OpenKamil',
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, preload: path.join(__dirname, 'zgody-maca_preload.js') },
  });
  okno.setAlwaysOnTop(true, 'floating');
  okno.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true, skipTransformProcessType: true });
  okno.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  okno.webContents.on('will-navigate', (e) => e.preventDefault());

  let stan = null;
  let ustawienia; // undefined: jeszcze nie wiemy, null: okno Ustawień zamknięte
  let strzalka = 'gora';
  let gotowe = false;
  const wyslij = () => {
    if (!gotowe || !stan || okno.isDestroyed()) return;
    const bezUstawien = ustawienia === null || Boolean(!ustawienia && stan.nieOtwarte);
    okno.webContents.send('zgody-okno-stan', { ...stan, strzalka, bezUstawien, teksty: teksty.t().zgodyMaca });
  };
  const ustaw = () => {
    if (okno.isDestroyed()) return;
    const obszar = (ustawienia ? screen.getDisplayMatching(ustawienia) : screen.getPrimaryDisplay()).workArea;
    const u = uklad(ustawienia, obszar, ROZMIAR);
    okno.setBounds({ x: u.x, y: u.y, ...ROZMIAR });
    strzalka = u.strzalka;
    wyslij();
  };

  // Ustawienia otwierają się chwilę: pokazujemy okienko, gdy wiadomo, gdzie stoją (najpóźniej po dwóch sekundach).
  const pokaz = () => {
    if (okno.isDestroyed() || okno.isVisible() || !gotowe) return;
    ustaw();
    okno.showInactive();
  };
  const najpozniej = setTimeout(pokaz, 2000);
  const sledzenie = spawn(OSASCRIPT, ['-l', 'JavaScript', '-e', JXA_OKNO], { stdio: ['ignore', 'pipe', 'ignore'] });
  sledzenie.on('error', () => {});
  readline.createInterface({ input: sledzenie.stdout }).on('line', (l) => {
    try {
      ustawienia = JSON.parse(l);
    } catch {
      return;
    }
    if (ustawienia) pokaz();
    ustaw();
  });

  const swoje = (e) => !okno.isDestroyed() && e.sender === okno.webContents;
  const kanaly = {
    'zgody-okno-gotowe': () => {
      gotowe = true;
      wyslij();
      if (ustawienia) pokaz();
    },
    // Prawdziwe przeciąganie systemu, takie jak z Findera: na listę trafia plik aplikacji.
    'zgody-okno-ciagnij': () => okno.webContents.startDrag({ file: PAKIET, icon: ikona().resize({ width: 72, height: 72 }) }),
    'zgody-okno-ustawienia': () => stan && void otworzUstawienia(stan.adres),
    'zgody-okno-zamknij': () => okno.close(),
  };
  const nasluch = Object.entries(kanaly).map(([k, f]) => [k, (e) => swoje(e) && f()]);
  for (const [k, f] of nasluch) ipcMain.on(k, f);

  const zamkniete = new Promise((ok) =>
    okno.once('closed', () => {
      clearTimeout(najpozniej);
      sledzenie.kill();
      for (const [k, f] of nasluch) ipcMain.removeListener(k, f);
      ok();
    }),
  );
  void okno.loadFile(path.join(__dirname, 'zgody-maca.html')).catch(() => okno.isDestroyed() || okno.close());
  return {
    zamkniete,
    stan(s) {
      stan = s;
      wyslij();
    },
    zamknij: () => okno.isDestroyed() || okno.close(),
  };
}

const czytajJson = (plik) => {
  try {
    return JSON.parse(fs.readFileSync(plik, 'utf8')) || {};
  } catch {
    return {};
  }
};
const zapiszJson = (plik, dane) => {
  try {
    fs.mkdirSync(path.dirname(plik), { recursive: true });
    fs.writeFileSync(`${plik}.tmp`, JSON.stringify(dane), { mode: 0o600 });
    fs.renameSync(`${plik}.tmp`, plik);
  } catch (e) {
    console.error('zgody Maca, zapis:', e.message);
  }
};

let zgody = null;
let zamyka = false;

/** Dla Kamila (src/openkamil/dostepy.py, `przejscie`): co dzieje się teraz ze zgodami na ekranie. Świeży, póki trwa. */
function znacznikKamila(plik) {
  let teraz = null;
  let zegar = null;
  const zapisz = () => zapiszJson(plik, { ...teraz, czas: Date.now() / 1000 });
  return (stan, lista) => {
    const nowe = { stan, zgody: Object.keys(Z_LINKU).filter((id) => lista.includes(Z_LINKU[id])) };
    if (JSON.stringify(nowe) === JSON.stringify(teraz) && stan !== 'koniec') return;
    teraz = nowe;
    zapisz();
    clearInterval(zegar);
    zegar = stan === 'koniec' ? null : setInterval(zapisz, ODSWIEZANIE_MS);
  };
}

/**
 * `ekran(e)`: wiadomość z ekranu aplikacji; `wyslij()`: ekran ma odczytać zgody od nowa; `pokazOkno()`; `foldery()`:
 * udostępnione Kamilowi foldery, o które macOS pyta osobno; `wydanie`: numer tej wersji; `aktualizacja`: aplikacja była
 * tu już wcześniej. Wołane przed startem Kamila, żeby od pierwszego zlecenia znał skutki aktualizacji.
 */
function wlacz({ ekran, wyslij, pokazOkno, foldery, wydanie, aktualizacja }) {
  const katalog = app.getPath('userData');
  const plik = path.join(katalog, 'zgody-maca.json');
  const plikKamila = path.join(katalog, 'dane', 'zgody-po-aktualizacji.json');
  const nowaWersja = przejscie({
    zapis: czytajJson(plik),
    dawniej: czytajJson(plikKamila),
    wydanie,
    aktualizacja,
    podpisStaly: () => stalyPodpis(spawnSync('/usr/bin/codesign', ['-d', '-r-', PAKIET], { encoding: 'utf8', timeout: 10_000 }).stdout || ''),
    slady: () => zeSladow(katalog),
  });
  if (nowaWersja?.kamil) zapiszJson(plikKamila, nowaWersja.kamil);
  if (nowaWersja) zapiszJson(plik, nowaWersja.zapis);
  const znacznik = znacznikKamila(path.join(katalog, 'dane', 'zgody-przejscie.json'));
  // macOS właśnie otworzył aplikację od nowa w środku włączania: Kamil ma poczekać, aż je dokończymy.
  const { wToku } = czytajJson(plik);
  if (wToku && Date.now() - wToku.kiedy < POWROT_MS) znacznik('okno', wToku.zgody);
  app.once('before-quit', () => (zamyka = true));
  zgody = zgodyMaca({
    powrot: POWROT_MS,
    znacznik,
    konczySie: () => zamyka,
    przyMacu: () => !['idle', 'locked'].includes(powerMonitor.getSystemIdleState(BEZCZYNNOSC_S)),
    pakiet: PAKIET,
    wydanie,
    foldery,
    skrypt: (kod, ms) => wykonaj(OSASCRIPT, ['-l', 'JavaScript', '-e', kod], ms),
    mikrofon: {
      stan: () => systemPreferences.getMediaAccessStatus('microphone'),
      popros: () => systemPreferences.askForMediaAccess('microphone').catch(() => false),
    },
    zajrzyj: (f) => new Promise((ok) => fs.readdir(f, (e) => ok(!e || e.code === 'ENOENT'))),
    // Tylko wpis tej aplikacji i tylko w zbudowanej wersji: z kodu działa program Electron, którego nie ruszamy.
    zapomnij: (usluga) => (app.isPackaged ? zapomnijWpis(usluga).catch(() => {}) : undefined),
    wpiszDysk: () => new Promise((ok) => fs.readdir(CHRONIONY, () => ok())), // odmowa dopisuje OpenKamil do listy
    otworz: otworzUstawienia,
    okienko,
    pamiec: { czytaj: () => czytajJson(plik), zapisz: (d) => zapiszJson(plik, d) },
    dziala(id) {
      const d = czytajJson(plikKamila);
      const zostaje = Object.entries(d.zgody || {}).filter(([k]) => ZGODY_KAMILA[k] !== id);
      if (zostaje.length < Object.keys(d.zgody || {}).length) zapiszJson(plikKamila, { ...d, zgody: Object.fromEntries(zostaje) });
    },
    czekaj: (ms) => new Promise((ok) => setTimeout(ok, ms)),
    naZmiane: wyslij,
    // Po Ustawieniach człowiek wraca tam, skąd wyszedł, bez szukania okna.
    naKoniec(bylyUstawienia) {
      if (!bylyUstawienia) return;
      pokazOkno();
      app.focus({ steal: true });
    },
  });
  ipcMain.handle('zgody-maca-stan', (e) => (ekran(e) ? zgody.stan() : null));
  ipcMain.handle('zgody-maca-zalatw', (e, lista) =>
    ekran(e) ? zgody.zalatw(Array.isArray(lista) ? lista.filter((id) => NAZWY.includes(id)) : null) : null,
  );
  ipcMain.handle('zgody-maca-napraw', (e, id) => (ekran(e) ? zgody.napraw([id], zapytajONaprawe) : null));
}

/** „Później” jest domyślne: okno może wyskoczyć w środku pisania, a Enter nie ma zabrać Kamilowi zgody. */
async function zapytajONaprawe(lista) {
  const t = teksty.t().zgodyMaca;
  app.focus({ steal: true });
  const { response } = await dialog.showMessageBox({
    type: 'question',
    message: t.nieDziala.replace('{co}', lista.map((id) => t.nazwy[id]).join(', ')),
    detail: t.nieDzialaOpis,
    buttons: [t.napraw, t.pozniej],
    defaultId: 1,
    cancelId: 1,
  });
  return response === 0;
}

/** Kopia z obrazu dysku: zamiast okienka i Ustawień jeden krok, ten sam, który podaje Kamil (z_obrazu_dysku.py). */
const zObrazu = process.platform === 'darwin' && app.isPackaged && doPrzeniesienia(PAKIET);
let stoi = false; // link może otworzyć każda strona, więc okienek nie przybywa
function przeniesNajpierw() {
  if (!zObrazu) return false;
  if (stoi) return true;
  stoi = true;
  const t = teksty.t().zgodyMaca;
  app.focus({ steal: true });
  void dialog.showMessageBox({ type: 'info', message: t.przeniesTytul, detail: t.przenies }).finally(() => (stoi = false));
  return true;
}

// Nazwy z linku, który podaje Kamil, gdy w trakcie pracy brakuje mu zgód (openkamil://zgoda?co=…,…). Z &naprawa=1: zgoda
// jest włączona, a macOS i tak odmawia.
const Z_LINKU = {
  dostepnosc: 'sterowanie',
  nagrywanie: 'ekran',
  dysk: 'dysk',
  kalendarz: 'kalendarz',
  kontakty: 'kontakty',
  zaproszenia: 'zaproszenia',
  pliki: 'pliki',
};
function zLinku(co, naprawa = false) {
  if (!zgody) return false;
  if (przeniesNajpierw()) return true;
  const lista = co.split(',').filter((id) => Object.hasOwn(Z_LINKU, id)).map((id) => Z_LINKU[id]);
  if (!lista.length) return false;
  void zgody.poproszono(lista, { naprawa, zapytaj: zapytajONaprawe });
  return true;
}

/** Mikrofon do dyktowania: okienko macOS, a po dawnej odmowie Ustawienia. Kamil z zadania o niego nie prosi. */
function oMikrofon() {
  if (zgody && !przeniesNajpierw()) void zgody.zalatw(['mikrofon']);
}

/** Start aplikacji: najpierw kończymy to, co przerwało ponowne otwarcie. false: nie było czego. */
const dokoncz = async () => (zgody ? zgody.dokoncz(zapytajONaprawe) : false);

/** Po aktualizacji macOS bywa, że nie uznaje dawnych zgód. Mówimy o tym od razu, a nie w środku zlecenia. */
async function poAktualizacji(okno) {
  const lista = zgody ? await zgody.zgubione() : [];
  if (!lista.length || !okno || okno.isDestroyed()) return;
  const t = teksty.t().zgodyMaca;
  const o = zgody.opisZgubionych(lista);
  const nazwy = lista.map((id) => t.nazwy[id]).join(', ');
  const kroki = [o.zUstawien && t.krokUstawienia, o.zOkienka && t.krokOkienko, o.staly && t.naStale].filter(Boolean);
  const { response } = await dialog.showMessageBox(okno, {
    type: 'info',
    message: o.bezZapisu ? t.nowyPodpis : t.zgubione,
    detail: [(o.bezZapisu ? t.nowyPodpisOpis : t.zgubioneOpis).replace('{lista}', nazwy), ...kroki].join('\n\n'),
    buttons: [t.napraw, t.pozniej],
    defaultId: 0,
    cancelId: 1,
  });
  if (response === 0) void zgody.zalatw(lista);
}

module.exports = { wlacz, zLinku, zObrazu, przeniesNajpierw, poAktualizacji, dokoncz, oMikrofon, otworzUstawienia, okienko };
