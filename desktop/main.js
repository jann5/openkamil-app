// OpenKamil na komputer: darmowy pracownik AI, który działa u Ciebie.
// Aplikacja uruchamia w tle serwer Kamila (spakowany program `kamil`), pokazuje ekran konfiguracji i czeka w pasku menu.
// Kamil działa, gdy komputer jest włączony; zamknięcie okna go nie wyłącza. Startuje razem z komputerem.
'use strict';

// Ten sam program rysuje sceny filmów Kamila: osobny proces, bez okien i danych aplikacji, więc zanim cokolwiek wczytamy.
if (process.argv.includes('--rysuj-scene')) {
  require('./render_sceny').uruchom();
  return;
}

const { app, BrowserWindow, Menu, desktopCapturer, Notification, Tray, WebContentsView, ipcMain, nativeImage, nativeTheme, shell, dialog, session, systemPreferences, clipboard, powerSaveBlocker } = require('electron');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const aktualizacje = require('./aktualizacje');
const ratunek = require('./ratunek-aktualizacji');
const przyczynaStartu = require('./przyczyna-startu');
const blokadaStartu = require('./blokada-startu');
const raportProblemu = require('./raport-problemu');
const windows = require('./windows');
const przekaznik = require('./przekaznik');
const zaproszenie = require('./zaproszenie');
const teamsLink = require('./teams-link');
const przegladarka = require('./przegladarka');
const nowosci = require('./nowosci');
const sejf = require('./sejf');
const { bezPeku } = require('./bez-peku');
const zgodyMaca = require('./zgody-maca-okno');
const doProgramow = require('./do-programow');
const drugiKomputer = require('./drugi-komputer');
const { pasek: pasekDrugiegoKomputera } = require('./drugi-komputer-okno');
const { kluczDanych } = require('./klucz-danych');
const { schowajOkno } = require('./chowanie');
const { tloOkna } = require('./tlo-okna');
const { skrzynka, plikiZArgumentow } = require('./pliki-z-zewnatrz');
const { kawalekEkranu, nazwaObrazu, zaznacz, zaznaczWOknie } = require('./kawalek-ekranu');
const { sciezkaProgramow } = require('./sciezka-programow');
const calaDoba = require('./cala-dobe');
const menu = require('./menu-aplikacji');
const teksty = require('./teksty-aplikacji');
const T = () => teksty.t();

// Tryb deweloperski (desktop/dev.sh): Kamil prosto z kodu w src/ (restart po zmianie pliku .py), ekrany z serwera Vite
// (zmiany widać od razu). Osobna nazwa, katalog danych i port: zainstalowana aplikacja OpenKamil działa obok bez zmian.
const DEV = !app.isPackaged && process.env.OPENKAMIL_DEV === '1';
// Na Macu wyłączone do pierwszej próby na prawdziwym komputerze (wymaga zgody na nagrywanie ekranu). Windows takiej zgody nie ma.
// Ten sam warunek jest w preload.js.
const KAWALEK_EKRANU = process.platform === 'win32' || (process.platform === 'darwin' && process.env.OPENKAMIL_KAWALEK_EKRANU === '1');
const REPO = path.join(__dirname, '..');
if (DEV) {
  app.setName('OpenKamil Dev');
  app.setPath('userData', path.join(app.getPath('appData'), 'OpenKamil Dev'));
}
const PORT = DEV ? Number(process.env.OPENKAMIL_DEV_PORT || 47625) : 47615;
const ADRES = `http://127.0.0.1:${PORT}`;
// Skąd okno bierze ekrany: z Kamila (aplikacja) albo z serwera Vite (tryb deweloperski).
const ADRES_EKRANU = DEV ? process.env.OPENKAMIL_DEV_UI || 'http://127.0.0.1:4330' : ADRES;
const EKRAN = `${ADRES_EKRANU}/?w=aplikacja`;
// Schemat adresu: strona w przeglądarce uruchamia Kamila jednym przyciskiem (openkamil://uruchom w tle, openkamil://otworz z oknem).
const SCHEMAT = 'openkamil';
const NA_WINDOWS = process.platform === 'win32';
// Start razem z komputerem: na Windows aplikacja dostaje wtedy --w-tle (macOS sam mówi, że to start z logowaniem).
const AUTOSTART = NA_WINDOWS ? { args: ['--w-tle'] } : {};
// Wylogowanie i wyłączenie Windowsa nie wysyła „before-quit”: Kamil kończy pracę, zanim system go zabije w pół zapisu.
if (NA_WINDOWS) windows.przygotuj({ app, koniecSystemu: () => zatrzymajKamila() });

// Przeglądarka Kamila działa w ukrytym oknie aplikacji: strony nie mogą w nim zasypiać (ustawienia przed „ready”).
przegladarka.przygotuj();

if (!app.requestSingleInstanceLock()) {
  // Druga aplikacja: pierwsza już pokazuje swoje okno. Pełny dysk albo brak prawa zapisu: mówimy o tym zamiast znikać.
  const powod = blokadaStartu.powod(app.getPath('userData'));
  if (!powod) {
    app.quit();
    process.exit(0);
  }
  console.error(`nie da się zapisać w folderze danych: ${powod.kod}`);
  void app.whenReady().then(async () => {
    app.focus({ steal: true });
    const { response } = await dialog.showMessageBox(blokadaStartu.okienko(powod));
    if (response === 0) app.relaunch(); // od nowa, już z blokadą, gdy przyczyna zniknęła
    app.exit(0);
  });
  return; // reszta pliku uruchamia Kamila, a bez blokady i zapisu nie wolno
}

let okno = null;
let tray = null;
let kamil = null;
let konczymy = false;
let zadaniaZDrugiego = null; // zadania z drugiego komputera tej samej osoby: pasek na wierzchu i pozycje w menu ikony
let pasekZadan = null;
let restarty = 0;
let nieWstal = false; // Kamil nie wystartował i człowiek widział o tym okienko (po aktualizacji: wraca poprzednia wersja)
let czasNaPowrot = 0; // ile ms skrypt ratunkowy ma na otwarcie poprzedniej wersji, zanim pokażemy okienko
let ponownyStart = null; // zaplanowany restart Kamila po awarii (żeby „Spróbuj ponownie” nie uruchomił go drugi raz)
let pytajOAutostart = false; // pierwsze uruchomienie: zapytamy o start z komputerem, gdy okno się wczyta
let stanKamila = 'startuje'; // klucz z teksty-aplikacji.js (stan), napis w bieżącym języku
let pytaOProgramy = false; // trwa pytanie o przeniesienie do Aplikacji: okno poczeka na odpowiedź
let startZeStrony = null; // adres openkamil://, którym uruchomiono aplikację (przychodzi przed „ready”)
let most = null; // most do przeglądarki Kamila: { adres, klucz } (klucz tylko w środowisku procesu `kamil`)

const starty = przyczynaStartu.dziennikStartow();
// Po tym znaku aplikacja poznaje swojego Kamila: na tym samym porcie może działać Kamil z innego konta tego komputera.
const URUCHOMIENIE = require('node:crypto').randomUUID();

const zasob = (...p) => (app.isPackaged ? path.join(process.resourcesPath, ...p) : path.join(__dirname, 'build', ...p));
const dane = () => app.getPath('userData');
const logi = () => path.join(dane(), 'kamil.log');

// Klucz do haseł baz danych firmy: w pęku kluczy systemu, do Kamila tylko przez środowisko (raz na uruchomienie aplikacji).
let kluczBaz;
function kluczBazDanych() {
  if (kluczBaz !== undefined) return kluczBaz;
  kluczBaz = null;
  try {
    // Próba aplikacji nie sięga do pęku kluczy; Linux bez pęku „szyfruje” stałym hasłem, więc wtedy też nie.
    const testowy = bezPeku();
    if (process.platform === 'darwin') {
      // Mac: wspólny klucz z sejfem, bez okna z hasłem po aktualizacji (pek-mac.js).
      const sz = require('./pek-mac').szyfrAplikacji();
      if (sz?.dziala()) kluczBaz = kluczDanych({ katalog: dane(), szyfruj: sz.szyfruj, odszyfruj: sz.odszyfruj, czyStary: sz.czyStary });
      return kluczBaz;
    }
    const { safeStorage } = require('electron');
    const dziala = !testowy && safeStorage.isEncryptionAvailable() && !(process.platform === 'linux' && safeStorage.getSelectedStorageBackend?.() === 'basic_text');
    if (dziala) kluczBaz = kluczDanych({ katalog: dane(), szyfruj: (t) => safeStorage.encryptString(t), odszyfruj: (b) => safeStorage.decryptString(b) });
  } catch (e) {
    console.error('klucz baz danych niedostępny:', e?.message || e);
  }
  return kluczBaz;
}

function uruchomKamila() {
  fs.mkdirSync(path.join(dane(), 'dane'), { recursive: true });
  // Log bez sekretów: serwer Kamila nie wypisuje kodów ani tokenów. Przycinamy, żeby nie rósł bez końca.
  try {
    if (fs.statSync(logi()).size > 5 * 1024 * 1024) fs.renameSync(logi(), `${logi()}.1`);
  } catch {
    /* brak logu */
  }
  const log = fs.openSync(logi(), 'a');
  // Środowisko od zera: tylko to, czego potrzebuje system i programy dostawców (bez kluczy i zmiennych z powłoki).
  const systemowe = NA_WINDOWS
    ? windows.srodowisko()
    : {
        // Programy z Homebrew i /usr/local (node, gh, ffmpeg, python) też, żeby Kamil mógł ich używać jak w Terminalu.
        PATH: sciezkaProgramow(),
        TMPDIR: process.env.TMPDIR || '/tmp',
        // Prawdziwy użytkownik: bez USER i LOGNAME programy dostawców nie dostaną się do pęku kluczy macOS.
        USER: process.env.USER || os.userInfo().username,
        LOGNAME: process.env.LOGNAME || process.env.USER || os.userInfo().username,
      };
  const env = {
    ...systemowe,
    HOME: app.getPath('home'),
    LANG: process.env.LANG || 'pl_PL.UTF-8',
    PYTHONIOENCODING: 'utf-8',
    OPENKAMIL_KATALOG_DANYCH: path.join(dane(), 'dane'),
    ...(process.platform === 'darwin' ? { OPENKAMIL_DYSK_FOLDERY: 'desktop' } : {}),
    // Brak zgody macOS w trakcie zlecenia: Kamil prosi aplikacje o okienko z ikona do przeciagniecia.
    ...(process.platform === 'darwin' && app.isPackaged ? { OPENKAMIL_ZGODY_W_APLIKACJI: 'true' } : {}),
    // Uruchomiona z obrazu dysku: Kamil nie prosi o zgody, które przepadną, tylko o przeniesienie do Aplikacji.
    ...(zgodyMaca.zObrazu ? { OPENKAMIL_Z_OBRAZU_DYSKU: 'true' } : {}),
    OPENKAMIL_KATALOG_CLI: path.join(dane(), 'programy'),
    OPENKAMIL_INSTALUJ_PROGRAMY: 'true',
    OPENKAMIL_TRYB_DOSTAWCOW: 'client_runtime',
    // Dodatkowe konta AI: tylko tu, na komputerze właściciela konta, nigdy na serwerze.
    OPENKAMIL_DODATKOWE_AI: 'copilot,gemini,cursor,grok',
    OPENKAMIL_URUCHOMIENIE: URUCHOMIENIE,
    ...(DEV ? {} : { OPENKAMIL_KATALOG_UI: zasob('ui') }),
    DISABLE_AUTOUPDATER: '1',
    // Kamil kończy pracę razem z aplikacją, także po jej awarii. W trybie deweloperskim rodzicem jest watchfiles.
    ...(DEV ? {} : { OPENKAMIL_PILNUJ_RODZICA: '1' }),
    // Przeglądarka Kamila w ukrytym oknie tej aplikacji (przegladarka.js), zamiast osobnego okna Chrome na ekranie.
    ...(most ? { OPENKAMIL_PRZEGLADARKA_MOST: most.adres, OPENKAMIL_PRZEGLADARKA_KLUCZ: most.klucz } : {}),
    // Sceny filmów rysuje osobny proces tego samego programu (render_sceny.js).
    OPENKAMIL_RYSOWANIE_SCEN: process.execPath,
    ...(app.isPackaged ? {} : { OPENKAMIL_RYSOWANIE_SCEN_KOD: __dirname }),
    ...(kluczBazDanych() ? { OPENKAMIL_KLUCZ_DANYCH: kluczBazDanych() } : {}),
  };
  const serwer = ['serwer', '--host', '127.0.0.1', '--port', String(PORT)];
  const venv = path.join(REPO, '.venv', NA_WINDOWS ? 'Scripts' : 'bin');
  const [program, argumenty] = DEV
    ? [path.join(venv, 'watchfiles'), ['--filter', 'python', [path.join(venv, 'python'), '-m', 'openkamil', ...serwer].join(' '), path.join(REPO, 'src')]]
    : [zasob('kamil', NA_WINDOWS ? 'kamil.exe' : 'kamil'), serwer];
  kamil = spawn(program, argumenty, {
    cwd: path.join(dane(), 'dane'),
    env,
    // Windows nie ma sygnału „skończ, proszę”: Kamil kończy pracę, gdy zamkniemy mu wejście (windows.js).
    stdio: [NA_WINDOWS && !DEV ? 'pipe' : 'ignore', log, log],
    windowsHide: true,
  });
  kamil.on('exit', (kod, sygnal) => {
    fs.closeSync(log);
    if (kamil?.zamkniety) [kod, sygnal] = [null, 'SIGTERM']; // Windows: zamknęliśmy go sami, to nie awaria
    kamil = null;
    if (konczymy) return;
    try {
      fs.appendFileSync(logi(), raportProblemu.liniaKonca(kod, sygnal));
    } catch {
      /* np. pełny dysk: Kamil i tak wstaje ponownie */
    }
    starty.koniec(przyczynaStartu.kodKonca(kod, sygnal, path.join(dane(), 'dane')));
    if (starty.dosc()) {
      poddajSie();
      return;
    }
    stanKamila = 'zatrzymal';
    odswiezMenu();
    restarty += 1;
    // Po awarii wstajemy sami, coraz wolniej (do minuty), żeby nie mielić procesora.
    ponownyStart = setTimeout(() => {
      ponownyStart = null;
      uruchomKamila();
    }, Math.min(60000, 2000 * restarty));
    console.error(`kamil zakończył się (kod ${kod}), restart ${restarty}`);
  });
}

/**
 * Ta wersja kilka razy nie przeniosła danych: dalsze próby nic nie dadzą. Po aktualizacji z aplikacji skrypt ratunkowy sam
 * otwiera poprzednią wersję. Bez niego mówi o tym okienko (wczytajEkran), a gdy okna nie ma, powiadomienie.
 */
function poddajSie() {
  nieWstal = true;
  stanKamila = 'stoi';
  odswiezMenu();
  czasNaPowrot = ratunek.oddaj(dane());
  if (czasNaPowrot || okno || !Notification.isSupported()) return;
  const n = raportProblemu.pilnujPowiadomienia(new Notification({ title: T().start.przyczyny.migracja[0], body: T().stan.stoi }), logi());
  n.on('click', () => pokazOkno());
  n.show();
}

/** „Spróbuj ponownie”: Kamil od nowa, od razu (bez czekania na kolejny restart po awarii). */
function uruchomKamilaPonownie() {
  restarty = 0;
  starty.odNowa();
  stanKamila = 'startuje';
  odswiezMenu();
  if (ponownyStart) {
    clearTimeout(ponownyStart);
    ponownyStart = null;
  }
  // Działający, ale głuchy Kamil: kończymy go, a obsługa „exit” uruchomi go ponownie. Bez procesu: start od razu.
  if (kamil) zakonczProces(kamil);
  else uruchomKamila();
}

/** Windows: czym zakończyć Kamila, który nie skończył na prośbę (polecenie `zamknij` w kamil_wejscie.py). */
function pomocPrzyZamykaniu() {
  const pomoc = DEV ? [path.join(REPO, '.venv', 'Scripts', 'python.exe'), path.join(REPO, 'desktop', 'kamil_wejscie.py')] : [zasob('kamil', 'kamil.exe')];
  return { pomoc: [...pomoc, 'zamknij'], env: { ...windows.srodowisko(), OPENKAMIL_KATALOG_CLI: path.join(dane(), 'programy') } };
}

/** Koniec procesu Kamila. Windows nie zamyka razem z nim programów, które uruchomił, więc tam robimy to osobno. */
function zakonczProces(proces) {
  if (NA_WINDOWS) windows.zamknijDrzewo(proces, pomocPrzyZamykaniu());
  else proces.kill('SIGTERM');
}

/** Aplikacja kończy pracę: Kamil też, i nie wstaje ponownie. */
function zatrzymajKamila() {
  konczymy = true;
  if (ponownyStart) clearTimeout(ponownyStart);
  if (kamil) zakonczProces(kamil);
}

/** Odpowiedź Kamila uruchomionego przez tę aplikację albo null (nie odpowiada albo to cudzy Kamil). */
async function zdrowie(limitMs) {
  try {
    const r = await fetch(`${ADRES}/zdrowie`, { signal: AbortSignal.timeout(limitMs) });
    const z = r.ok ? await r.json() : null;
    return z?.uruchomienie === URUCHOMIENIE ? z : null;
  } catch {
    return null;
  }
}

const zdrowy = async () => (await zdrowie(1500)) !== null;

/** Czy Kamil teraz nad czymś pracuje; null, gdy nie odpowiada. */
async function kamilPracuje() {
  const z = await zdrowie(3000);
  return z && z.pracuje === true;
}

async function czekajNaKamila(limitMs = 60000) {
  const koniec = Date.now() + limitMs;
  while (Date.now() < koniec) {
    if (await zdrowy()) {
      restarty = 0;
      nieWstal = false;
      stanKamila = 'dziala';
      odswiezMenu();
      starty.odNowa();
      return true;
    }
    if (starty.pewna()) return false;
    await new Promise((r) => setTimeout(r, 400));
  }
  return false;
}

// --- ekran startu: zasłona nad oknem, dopóki Kamil i ekran aplikacji naprawdę się nie wczytają -------------------------
// Zasłona (ekran_startu.html) leży nad stroną aplikacji, więc pod spodem ekran wczytuje się w spokoju, bez błysku.
// Zasłona jest przezroczystym widokiem: rączki Kamila machają, chowają się, a jej tło gaśnie i odsłania aplikację.
// Pierwsze okno danego dnia: cały film, kolejne: sama niebieska dłoń (tlo.film). Kliknięcie albo klawisz kończy film od razu.
// Gdy komputer nie nadąża z filmem, zostaje nieruchoma ikona, a następne starty są od razu z nią (tlo.nieNadaza).
// Schodzi, gdy ekran powie „gotowy” (ekran-gotowy); zaczęty film dobiega do końca (pilnuje tego sama strona).
// Ekran bez tego sygnału (np. konfiguracja przy pierwszym uruchomieniu): najpóźniej START_PO_ZALADOWANIU_MS po wczytaniu.
const START_PO_ZALADOWANIU_MS = 3000;
const START_BEZ_SYGNALU_MS = 700;
// Ile zasłona może jeszcze trwać, gdy aplikacja jest gotowa; gdyby animacja stanęła, i tak zejdzie. Cały film trwa 3,9 s.
const START_NAJDLUZEJ_MS = { pelny: 6500, krotki: 3500, ikona: 3000 };
const PYTANIA_PO_STARCIE_MS = 6000; // pytania o autostart i zgody Maca: dopiero gdy widać już aplikację
let zaslona = null;
// kolor pod stroną: bez pasków w innym kolorze, gdy okno rośnie
const tlo = tloOkna(() => path.join(dane(), 'kolor-okna.json'), () => nativeTheme.shouldUseDarkColors, `${app.getVersion()}/${aktualizacje.wydanieAplikacji()}`);

const czekaj = (ms) => new Promise((r) => setTimeout(r, ms));

/**
 * Motyw wybrany w aplikacji, z pamięci jej okna („ok-prefs”), zanim Kamil i ekran wstaną: pusta strona pod adresem aplikacji,
 * bez sieci. Tylko przy pierwszym starcie po aktualizacji (tlo-okna.js), ok. 0,1 s; najwyżej 0,6 s, potem kolor z pliku.
 */
async function motywAplikacji() {
  const v = new WebContentsView({ webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false } });
  const motyw = v.webContents
    .loadURL('data:text/html,<!doctype html>', { baseURLForDataURL: `${ADRES_EKRANU}/` })
    .then(() => v.webContents.executeJavaScript(`JSON.parse(localStorage.getItem('ok-prefs') || '{}').motyw || null`))
    .catch(() => null);
  const wynik = await Promise.race([motyw, czekaj(600)]);
  v.webContents.close();
  return wynik;
}

// Pytanie do strony aplikacji: gdzie jest kafel Kamila i jaki kolor ma pod sobą. Najpierw chwila spokoju (100 ms bez zmian,
// najwyżej 500 ms), żeby listy i nazwa konta nie wskakiwały dopiero na oczach. Ekran powitalny ma zamiast kafla sam znak
// (`znak`: jego kolor). Bez kafla i znaku (albo gdy coś je zakrywa) null: ikona startu gaśnie wtedy na środku.
const GDZIE_KAFEL = `new Promise((gotowe) => {
  let cisza;
  const spokoj = new MutationObserver(() => { clearTimeout(cisza); cisza = setTimeout(znajdz, 100); });
  spokoj.observe(document.documentElement, { subtree: true, childList: true, characterData: true });
  cisza = setTimeout(znajdz, 100);
  const najdluzej = setTimeout(znajdz, 500);
  function znajdz() {
    spokoj.disconnect();
    clearTimeout(cisza);
    clearTimeout(najdluzej);
    for (const k of document.querySelectorAll('svg.mark-tile, .ok-account-row > svg.mark')) {
      const { x, y, width: bok } = k.getBoundingClientRect();
      if (bok < 12 || bok > 96 || !k.contains(document.elementFromPoint(x + bok / 2, y + bok / 2))) continue;
      for (let e = k.parentElement; e; e = e.parentElement) {
        const kolor = getComputedStyle(e).backgroundColor;
        if (kolor.startsWith('rgb(')) return gotowe({ x, y, bok, kolor, znak: k.matches('.mark') ? getComputedStyle(k).color : null });
      }
    }
    gotowe(null);
  }
})`;

function pokazZaslone(win) {
  const v = new WebContentsView({ webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false } });
  v.setBackgroundColor('#00000000'); // tło rysuje sama strona zasłony, żeby na koniec mogła odsłonić aplikację
  win.contentView.addChildView(v);
  const dopasuj = () => {
    if (win.isDestroyed()) return;
    const [width, height] = win.getContentSize();
    v.setBounds({ x: 0, y: 0, width, height });
  };
  dopasuj();
  win.on('resize', dopasuj);
  v.webContents.on('will-navigate', (e) => e.preventDefault());
  v.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  const film = tlo.film();
  const wczytana = v.webContents.loadFile(path.join(__dirname, 'ekran_startu.html'), { query: { tlo: tlo.kolor().slice(1), film } }).catch(() => {});
  void wczytana
    .then(() => v.webContents.executeJavaScript('window.nieNadaza')) // spełnia się dopiero, gdy film się tnie
    .then((tak) => tak === true && tlo.nieNadaza())
    .catch(() => {}); // zasłona zeszła wcześniej
  // Klawisze: do zasłony, a gdy strona pod nią przy wczytywaniu przejmie klawiaturę, też kończą film (zamiast coś w niej wpisać).
  const skup = () => {
    if (!win.isDestroyed() && win.isFocused() && !v.webContents.isDestroyed()) v.webContents.focus();
  };
  win.on('focus', skup);
  void wczytana.then(skup);
  const klawisz = (e, k) => {
    if (k.type !== 'keyDown' || k.meta || k.control || k.alt || ['Shift', 'Meta', 'Control', 'Alt', 'CapsLock'].includes(k.key)) return;
    e.preventDefault();
    v.webContents.executeJavaScript('window.pomin && window.pomin()').catch(() => {});
  };
  win.webContents.on('before-input-event', klawisz);
  const odegrajKoniec = async () => {
    await wczytana;
    const cel = await Promise.race([win.webContents.executeJavaScript(GDZIE_KAFEL).catch(() => null), czekaj(800)]);
    await v.webContents.executeJavaScript(`window.koniec && window.koniec(${JSON.stringify(cel ?? null)})`);
  };
  let zamykam = false;
  let powiedzZeszla;
  const z = {
    wczytana,
    zeszla: new Promise((r) => (powiedzZeszla = r)),
    async zamknij({ odRazu = false } = {}) {
      if (zamykam) return;
      zamykam = true;
      if (!odRazu) await Promise.race([odegrajKoniec().catch(() => {}), czekaj(START_NAJDLUZEJ_MS[film])]);
      win.off('resize', dopasuj);
      win.off('focus', skup);
      if (!win.isDestroyed()) {
        win.webContents.off('before-input-event', klawisz);
        win.contentView.removeChildView(v);
        if (win.isFocused()) win.webContents.focus();
      }
      v.webContents.close();
      if (zaslona === z) zaslona = null;
      powiedzZeszla();
    },
  };
  return z;
}

/** Windows: okno mieści się nad paskiem zadań także przy powiększeniu 200%, a w ciemnym motywie nie błyska na jasno. */
function wygladNaWindowsie() {
  const { screen, nativeTheme } = require('electron');
  const miejsce = screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workAreaSize;
  return {
    ...windows.rozmiarOkna(miejsce, { width: 1180, height: 820, minWidth: 820, minHeight: 600 }),
    ...(nativeTheme.shouldUseDarkColors ? { backgroundColor: '#0e1430' } : {}),
  };
}

/** Pierwsze zamknięcie okna na Windowsie: raz mówimy, że Kamil pracuje dalej i gdzie jest jego ikona. */
function powiedzOZasobniku() {
  const znacznik = path.join(dane(), 'ikona-obok-zegara');
  if (fs.existsSync(znacznik) || !Notification.isSupported()) return;
  fs.writeFileSync(znacznik, new Date().toISOString());
  const [title, body] = T().ikona.wTle;
  const n = raportProblemu.pilnujPowiadomienia(new Notification({ title, body }), logi());
  n.on('click', () => pokazOkno());
  n.show();
}

const liczbaNaPasku = () => windows.pokazLiczbe(okno, ileCzeka, T().ikona.czeka(ileCzeka), nativeImage);

async function pokazOkno() {
  if (pytaOProgramy) return;
  if (process.platform === 'darwin') app.dock.show();
  if (okno) {
    if (okno.isMinimized()) okno.restore();
    okno.show();
    okno.focus();
    void aktualizacje.sprawdzJesliDawno();
    return;
  }
  ratunek.potwierdz(dane(), 'laduje'); // po starcie w tle: od teraz da się sprawdzić ekran
  okno = new BrowserWindow({
    width: 1180,
    height: 820,
    minWidth: 820,
    minHeight: 600,
    title: 'OpenKamil',
    backgroundColor: tlo.kolor(),
    show: false,
    ...(NA_WINDOWS ? wygladNaWindowsie() : {}),
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, preload: path.join(__dirname, 'preload.js') },
  });
  if (NA_WINDOWS) okno.on('show', () => liczbaNaPasku()); // schowane okno znika z paska zadań razem z liczbą
  // Nowa strona w oknie: prośby do ekranu (np. „pokaż Hasła”) czekają, aż ekran aplikacji powie, że jest gotowy.
  okno.webContents.on('did-start-navigation', (d) => {
    if (d.isMainFrame && !d.isSameDocument) ekranGotowy = false;
  });
  okno.on('page-title-updated', (e) => e.preventDefault()); // zawsze „OpenKamil”
  // Okno otwarte po długiej pracy w tle: od razu sprawdzamy nowe wydanie (najwyżej co 10 minut).
  okno.on('focus', () => void aktualizacje.sprawdzJesliDawno());
  // Linki na zewnątrz (dokumentacja, strony logowania) w zwykłej przeglądarce, nie w oknie aplikacji.
  okno.webContents.setWindowOpenHandler(({ url }) => {
    // Strona zrobiona przez Kamila (/projekt/…) też otwiera się w zwykłej przeglądarce, choć adres jest nasz.
    if (/^https?:\/\//.test(url) && (!url.startsWith(ADRES_EKRANU) || new URL(url).pathname.startsWith('/projekt/'))) shell.openExternal(url);
    return { action: 'deny' };
  });
  okno.webContents.on('context-menu', (_e, p) => {
    const szablon = menu.szablonPrawegoPrzycisku(p, { kopiujOdnosnik: (adres) => clipboard.writeText(adres), popraw: (slowo) => okno?.webContents.replaceMisspelling(slowo) });
    if (szablon.length) Menu.buildFromTemplate(szablon).popup({ window: okno });
  });
  okno.webContents.on('will-navigate', (e, url) => {
    if (!url.startsWith(ADRES_EKRANU) && !url.startsWith('data:')) {
      e.preventDefault();
      if (/^https?:\/\//.test(url)) shell.openExternal(url);
    }
  });
  // Zamknięcie okna chowa je: Kamil dalej pracuje w tle (ikona w pasku menu).
  okno.on('close', (e) => {
    if (!konczymy) {
      e.preventDefault();
      schowajOkno(okno); // z pełnego ekranu najpierw wychodzi, inaczej Mac zostawia czarny ekran
      if (NA_WINDOWS) powiedzOZasobniku();
    }
  });
  // Po aktualizacji: Kamil odpowiada i jego ekran jest w oknie, więc poprzednia wersja może zniknąć z dysku.
  okno.webContents.on('did-finish-load', () => {
    if (!okno?.webContents.getURL().startsWith(ADRES_EKRANU)) return;
    ratunek.potwierdz(dane(), 'dziala');
    aktualizacje.powiedzOCofnietej(okno);
  });
  okno.on('closed', () => {
    okno = null;
  });
  await wczytajEkran(okno);
}

/**
 * Strona aplikacji w oknie, gdy Kamil odpowiada. Kamil może paść albo wstać od nowa między odpowiedzią a wczytaniem
 * strony, więc nieudane wczytanie próbujemy dalej: inaczej zostałoby puste okno. false: nie udało się na czas.
 */
async function wczytajStrone(win, limitMs = 60000) {
  const koniec = Date.now() + limitMs;
  while (Date.now() < koniec && (await czekajNaKamila())) {
    if (win.isDestroyed()) return true;
    try {
      await win.loadURL(EKRAN);
      return true;
    } catch (e) {
      if (win.isDestroyed() || e?.code === 'ERR_ABORTED') return true; // zastąpiło je inne wczytywanie w tym oknie
      await czekaj(400);
    }
  }
  return false;
}

/** Kamil od nowa, chyba że wstał już sam (przyczyna zniknęła, gdy okienko było otwarte): działającego nie zatrzymujemy. */
async function podniesKamila() {
  if (!(await zdrowy())) uruchomKamilaPonownie();
}

/**
 * Okno pokazuje się z ekranem startu; strona aplikacji wczytuje się pod nim. Gdy Kamil nie wstanie, okienko mówi,
 * co zrobić, i daje „Spróbuj ponownie” (wcześniej było tylko okno ze ścieżką do dziennika).
 */
async function wczytajEkran(win) {
  let blad = null; // czemu nie udała się aktualizacja z okienka „ta wersja jest za stara”
  if (starty.pewna()) await podniesKamila(); // okno otwarte od nowa: może przyczyna już zniknęła
  for (;;) {
    const z = (zaslona = pokazZaslone(win));
    const pokaz = () => {
      if (!win.isDestroyed() && !win.isVisible()) win.show();
    };
    void z.wczytana.then(pokaz);
    setTimeout(pokaz, 1500); // gdyby plik ekranu startu się nie wczytał
    if (await wczytajStrone(win)) {
      if (win.isDestroyed()) return;
      setTimeout(() => void z.zamknij(), START_PO_ZALADOWANIU_MS);
      // Konfiguracja nie daje sygnału, ale ma już swój kafel Kamila: wtedy nie ma na co czekać.
      setTimeout(async () => {
        const cel = !win.isDestroyed() && (await win.webContents.executeJavaScript(GDZIE_KAFEL).catch(() => null));
        if (cel && !cel.znak) void z.zamknij();
      }, START_BEZ_SYGNALU_MS);
      setTimeout(async () => {
        const wrocilo = await dokonczZgody(); // jedna rzecz naraz: najpierw zgody przerwane ponownym otwarciem
        if (pytajOAutostart) void zapytajOAutostart(win);
        else if (!wrocilo) void zgodyMaca.poAktualizacji(win);
      }, PYTANIA_PO_STARCIE_MS);
      return;
    }
    nieWstal = true;
    if (starty.dosc() && czasNaPowrot) await czekaj(czasNaPowrot); // poprzednia wersja zaraz zamknie tę
    czasNaPowrot = 0;
    await z.zamknij({ odRazu: true });
    if (win.isDestroyed()) return;
    pokaz();
    const pakiet = path.resolve(process.execPath, '..', '..', '..');
    const stara = process.platform === 'darwin' ? ratunek.poprzednia(dane(), pakiet) : null;
    const o = przyczynaStartu.okienko(starty.pewna(), { blad, poprzednia: Boolean(stara) });
    let wybor = 'raport';
    while (wybor === 'raport') {
      wybor = o.akcje[(await dialog.showMessageBox(win, o.opcje)).response];
      if (wybor === 'raport') await zapiszRaport(win);
      if (win.isDestroyed()) return;
    }
    blad = null;
    if (wybor === 'wroc') {
      ratunek.pilnuj({ pid: process.pid, stara, pakiet, dane: dane(), wydanie: aktualizacje.wydanieAplikacji(), odRazu: true });
      app.quit();
      return;
    }
    if (wybor === 'aktualizuj') {
      const pobieranie = (zaslona = pokazZaslone(win));
      blad = await przyczynaStartu.zaktualizuj(aktualizacje);
      if (blad === null) return; // nowa wersja zaraz się otworzy
      await pobieranie.zamknij({ odRazu: true });
      if (win.isDestroyed()) return;
      continue;
    }
    if (wybor !== 'ponow') {
      // Zamknięcie bez pozostawienia pustego okna: „Otwórz OpenKamil” w menu ikony spróbuje od nowa.
      win.destroy();
      return;
    }
    await podniesKamila();
  }
}

/** „Zapisz raport o problemie”: człowiek wybiera miejsce, a potem widzi plik i sam decyduje, komu go wyśle. */
async function zapiszRaport(win = null) {
  const pytaj = (f, opcje) => (win && !win.isDestroyed() ? f(win, opcje) : f(opcje));
  const { canceled, filePath } = await pytaj(dialog.showSaveDialog, {
    defaultPath: path.join(app.getPath('downloads'), raportProblemu.nazwaPliku()),
  });
  if (canceled || !filePath) return;
  const gb = (b) => `${(b / 1024 ** 3).toFixed(1)} GB`;
  const przyczyna = starty.pewna();
  let dysk = null;
  try {
    const d = fs.statfsSync(dane());
    dysk = gb(d.bavail * d.bsize);
  } catch {
    /* raport bez tej linii */
  }
  const wersja = [app.getVersion(), aktualizacje.wydanieAplikacji(), aktualizacje.kanalAplikacji()].filter(Boolean).join(', ');
  try {
    const tekst = raportProblemu.raport({
      dane: [
        ['wersja', wersja],
        ['system', `${NA_WINDOWS ? windows.nazwaSystemu(process.getSystemVersion()) : `${process.platform === 'darwin' ? 'macOS' : process.platform} ${process.getSystemVersion()}`}, ${process.arch}`],
        ['pamiec', gb(os.totalmem())],
        ['dysk', dysk],
        ['stan', T().stan[stanKamila]],
        ['przyczyna', przyczyna && T().start.przyczyny[przyczyna][0]],
        ['bladAktualizacji', aktualizacje.stan().blad],
      ],
      dziennik: raportProblemu.dziennik(logi()),
      slowa: [os.userInfo().username, os.hostname().replace(/\.local$/, '')],
    });
    fs.writeFileSync(filePath, tekst, { mode: 0o600 });
    shell.showItemInFolder(filePath);
  } catch (e) {
    console.error('raport:', e?.message || e);
    await pytaj(dialog.showMessageBox, { type: 'warning', title: 'OpenKamil', message: T().raport.blad });
  }
}

/** Włączanie zgód przerwane ponownym otwarciem albo prośba, która czekała na człowieka: raz na uruchomienie. */
const ZGODY_BEZ_OKNA_MS = 60_000;
let dokonczone = null;
const dokonczZgody = () => (dokonczone ??= zgodyMaca.dokoncz().catch((e) => (console.error('zgody Maca:', e), false)));

/** Pierwsze uruchomienie: pytamy raz, czy Kamil ma startować z komputerem. Odpowiedź zostaje w menu ikony. */
async function zapytajOAutostart(win) {
  if (!pytajOAutostart) return;
  pytajOAutostart = false;
  const opcje = menu.pytanieAutostart();
  const { response } = win && !win.isDestroyed() && win.isVisible() ? await dialog.showMessageBox(win, opcje) : await dialog.showMessageBox(opcje);
  app.setLoginItemSettings({ openAtLogin: response === menu.AUTOSTART_TAK, openAsHidden: true, ...AUTOSTART });
  fs.rmSync(path.join(dane(), 'zapytaj-o-autostart'), { force: true });
  odswiezMenu();
}

// --- prośby do ekranu aplikacji: „Co nowego” i „Hasła” są okienkami w głównym oknie, nie osobnymi oknami ------------
let ekranGotowy = false;
let czekaNaEkran = [];

/** Wiadomość z ekranu aplikacji (strona Kamila w głównym oknie), a nie z innej strony. */
function zEkranu(e) {
  return Boolean(okno && !okno.isDestroyed() && e.sender === okno.webContents && e.senderFrame?.url.startsWith(`${ADRES_EKRANU}/`));
}

/** Okno aplikacji na wierzch i prośba do ekranu; zanim ekran się załaduje, prośba czeka. */
function doEkranu(kanal, dane) {
  void pokazOkno();
  if (process.platform === 'darwin') app.focus({ steal: true });
  if (ekranGotowy && okno && !okno.isDestroyed()) okno.webContents.send(kanal, dane);
  else czekaNaEkran = [...czekaNaEkran.filter(([k]) => k !== kanal), [kanal, dane]];
}

ipcMain.handle('zaproszenie-odbierz', (e) => (zEkranu(e) ? zaproszenie.odbierz() : null));
ipcMain.handle('teams-link-odbierz', (e) => (zEkranu(e) ? teamsLink.odbierz() : null));

ipcMain.on('ekran-gotowy', (e) => {
  if (!zEkranu(e)) return;
  ekranGotowy = true;
  if (zaslona) void zaslona.zamknij();
  const prosby = czekaNaEkran;
  czekaNaEkran = [];
  for (const [kanal, dane] of prosby) e.sender.send(kanal, dane);
});

const pokazNowosci = () => doEkranu('nowosci-pokaz', { wpisy: nowosci.ostatnie(), poAktualizacji: false });

const plikFolderow = () => path.join(dane(), 'dane', 'foldery-mac.json');

/** Foldery udostępnione Kamilowi. Bez wyboru właściciela: jego katalog domowy (tak samo serwer, dysk.py). */
function udostepnioneFoldery() {
  const plik = plikFolderow();
  try {
    const lista = JSON.parse(fs.readFileSync(plik, 'utf8'));
    if (Array.isArray(lista)) return lista.filter(f => typeof f === 'string' && path.isAbsolute(f));
  } catch { /* Brak pliku: domyślnie katalog domowy; uszkodzony plik: nic. */ }
  return fs.existsSync(plik) ? [] : [app.getPath('home')];
}

/** Biurko, Dokumenty i Pobrane: macOS otwiera je dopiero po zgodzie. Tylko te, które obejmuje udostępnienie. */
function folderyZeZgoda(lista) {
  return ['Desktop', 'Documents', 'Downloads']
    .map(n => path.join(app.getPath('home'), n))
    .filter(k => lista.some(f => k === f || k.startsWith(f + path.sep) || f.startsWith(k + path.sep)));
}

function menuPlikow() {
  const t = T().pliki;
  const plik = plikFolderow();
  const dom = app.getPath('home');
  const foldery = udostepnioneFoldery();
  // Zaglądamy do folderów od razu po udostępnieniu, żeby system zapytał teraz, przy człowieku,
  // a nie później, gdy Kamil szuka pliku w zleceniu.
  function zapytajSystem(lista) {
    const ze = folderyZeZgoda(lista);
    if (process.platform === 'darwin' && ze.length > 1) return void zgodyMaca.zLinku('dysk'); // raz, a nie o każdy folder osobno
    for (const k of ze) fs.readdir(k, () => { /* Odmowa jest odpowiedzią: Kamil powie, co kliknąć w Ustawieniach. */ });
  }
  function zapisz(lista) {
    try {
      fs.mkdirSync(path.dirname(plik), { recursive: true });
      fs.writeFileSync(plik + '.tmp', JSON.stringify([...new Set(lista)]), { mode: 0o600 });
      fs.renameSync(plik + '.tmp', plik);
      zapytajSystem(lista);
      odswiezMenu();
      menuAplikacji();
    } catch { dialog.showErrorBox(T().pliki.tytul, T().pliki.bladZapisu); }
  }
  const szeroki = foldery.includes(dom);
  const osobne = foldery.filter(f => f !== dom);
  async function przelaczDom() {
    if (szeroki) return zapisz(osobne);
    const { response } = await dialog.showMessageBox({
      type: 'question', buttons: [t.anuluj, t.udostepnij], defaultId: 0, cancelId: 0,
      message: t.pytanieDom,
      detail: dom + '\n' + t.opisDom,
    });
    if (response === 1) zapisz([...osobne, dom]);
    else { odswiezMenu(); menuAplikacji(); }
  }
  async function dodaj() {
    const wybor = await dialog.showOpenDialog({
      title: t.wyborTytul, buttonLabel: t.wyborPrzycisk,
      message: t.wyborOpis,
      properties: ['openDirectory', 'multiSelections'],
    });
    if (wybor.canceled) return;
    if (wybor.filePaths.some(f => f === '/' || f === '/Users' || f === '/Volumes' || f.startsWith('/System/'))) {
      dialog.showErrorBox(t.tytul, t.zlyFolder);
      return;
    }
    zapisz([...foldery, ...wybor.filePaths]);
  }
  const widzi = szeroki ? t.widziDom : foldery.length ? t.widzi(foldery.length) : t.nieWidzi;
  return { label: t.tytul, submenu: [
    { label: widzi, enabled: false },
    { type: 'separator' },
    { label: t.domIPodfoldery, type: 'checkbox', checked: szeroki, click: przelaczDom },
    { label: t.dodaj, click: dodaj },
    { type: 'separator' },
    ...osobne.map(f => ({ label: f, submenu: [
      { label: szeroki && f.startsWith(dom + path.sep) ? t.usunOsobna : t.cofnijFolder, click: () => zapisz(foldery.filter(k => k !== f)) },
    ] })),
    ...(foldery.length ? [{ label: t.cofnijWszystko, click: () => zapisz([]) }]
      : [{ label: t.brak, enabled: false }]),
  ] };
}

/** Windows: ten sam plik i te same zasady co na Macu, plus Pulpit, Dokumenty i Pobrane przeniesione poza folder domowy. */
function menuPlikowWindows() {
  const plik = path.join(dane(), 'dane', 'foldery-mac.json');
  const dom = app.getPath('home');
  const znane = ['desktop', 'documents', 'downloads'].map((n) => {
    try {
      return app.getPath(n);
    } catch {
      return null; // folder wskazuje na odłączony dysk
    }
  });
  function zapisz(lista) {
    try {
      fs.mkdirSync(path.dirname(plik), { recursive: true });
      fs.writeFileSync(`${plik}.tmp`, JSON.stringify(lista), { mode: 0o600 });
      fs.renameSync(`${plik}.tmp`, plik);
    } catch {
      dialog.showErrorBox(T().pliki.tytul, T().pliki.bladZapisu);
    }
    odswiezMenu();
  }
  let foldery = [];
  if (!fs.existsSync(plik)) {
    // Brak pliku to dla Kamila sam folder domowy. Foldery spoza niego trzeba mu zapisać wprost.
    foldery = windows.domyslneFoldery(dom, znane);
    if (foldery.length > 1) {
      try {
        fs.mkdirSync(path.dirname(plik), { recursive: true });
        fs.writeFileSync(plik, JSON.stringify(foldery), { mode: 0o600 });
      } catch {
        foldery = [dom];
      }
    }
  } else {
    try {
      const lista = JSON.parse(fs.readFileSync(plik, 'utf8'));
      if (Array.isArray(lista)) foldery = lista.filter((f) => typeof f === 'string' && path.isAbsolute(f));
    } catch { /* uszkodzony plik: nic nie jest udostępnione, tak samo widzi to Kamil */ }
  }
  return windows.menuPlikow({
    dom, znane, foldery, zapisz, odswiez: odswiezMenu, t: T().pliki,
    okienka: {
      pytaj: async (opcje) => (await dialog.showMessageBox(opcje)).response,
      wybierz: async (opcje) => (await dialog.showOpenDialog(opcje)).filePaths,
      blad: (tytul, tekst) => dialog.showErrorBox(tytul, tekst),
    },
  });
}

/** Czy Kamil startuje razem z komputerem. Windows pozwala to wyłączyć także w Menedżerze zadań i wtedy pole ma być puste. */
function startujeZKomputerem() {
  const s = app.getLoginItemSettings(AUTOSTART);
  return s.openAtLogin && (!NA_WINDOWS || s.executableWillLaunchAtLogin !== false);
}

function odswiezMenu() {
  if (!tray) return;
  if (NA_WINDOWS) liczbaNaPasku();
  const start = startujeZKomputerem();
  const t = T().ikona;
  const stan = T().stan[stanKamila];
  tray.setToolTip(`OpenKamil: ${ileCzeka ? t.czeka(ileCzeka) : stan}`);
  tray.setContextMenu(
    Menu.buildFromTemplate([
      ...drugiKomputer.pozycjeMenu(zadaniaZDrugiego, T().drugiKomputer),
      ...menuAktualizacji(),
      ...(ileCzeka ? [{ label: t.czeka(ileCzeka), click: () => pokazOkno() }] : []),
      { label: t.otworz, click: () => pokazOkno() },
      ...(KAWALEK_EKRANU ? [{ label: t.kawalekEkranu, click: () => void wezKawalekEkranu() }] : []),
      ...(most ? [{ label: t.oknoInternetowe, click: () => przegladarka.pokaz() }] : []),
      ...(process.platform === 'darwin' ? [menuPlikow()] : NA_WINDOWS ? [menuPlikowWindows()] : []),
      { label: t.hasla, click: () => sejf.pokaz() },
      { label: stan, enabled: false },
      { type: 'separator' },
      {
        label: t.autostart,
        type: 'checkbox',
        checked: start,
        click: (i) => {
          app.setLoginItemSettings({ openAtLogin: i.checked, openAsHidden: true, ...AUTOSTART });
          odswiezMenu();
        },
      },
      { label: t.zapiszRaport, click: () => void zapiszRaport() },
      { type: 'separator' },
      { label: t.zakoncz, click: () => zakoncz() },
    ]),
  );
}

/** Pozycja w menu ikony, gdy jest nowa wersja (to samo robi przycisk „Aktualizuj” w oknie). */
function menuAktualizacji() {
  const a = aktualizacje.stan();
  const t = T().ikona;
  if (a.faza === 'dostepna' || a.faza === 'blad') {
    return [{ label: t.aktualizuj, click: () => aktualizacje.aktualizuj() }, { type: 'separator' }];
  }
  if (a.faza === 'pobieram') return [{ label: t.pobieram(a.postep ?? 0), enabled: false }, { type: 'separator' }];
  if (a.faza === 'czeka') return [{ label: T().aktualizacje.zainstalujTeraz, click: () => aktualizacje.aktualizuj() }, { type: 'separator' }];
  if (a.faza === 'instaluje') return [{ label: t.instaluje, enabled: false }, { type: 'separator' }];
  return [
    { label: t.sprawdzAktualizacje, click: () => sprawdzRecznie() },
    { label: t.coNowego, click: pokazNowosci },
    { type: 'separator' },
  ];
}

/** „Sprawdź aktualizacje” z menu ikony albo z menu aplikacji: zawsze mówimy wprost, co wyszło. */
let sprawdzam = false;
async function sprawdzRecznie() {
  if (sprawdzam) return;
  sprawdzam = true;
  try {
    const a = await aktualizacje.sprawdz();
    if (a.faza === 'pobieram' || a.faza === 'instaluje') return;
    const t = T().aktualizacje;
    const wiadomosc = (tresc, przyciski = ['OK']) => {
      const opcje = { type: 'info', title: 'OpenKamil', message: tresc, buttons: przyciski, defaultId: 0, cancelId: przyciski.length - 1 };
      return okno && !okno.isDestroyed() && okno.isVisible() ? dialog.showMessageBox(okno, opcje) : dialog.showMessageBox(opcje);
    };
    if (a.faza === 'czeka') {
      if ((await wiadomosc(t.czeka, [t.zainstalujTeraz, t.poczekaj])).response === 0) void aktualizacje.aktualizuj();
    } else if (a.faza === 'dostepna' || a.faza === 'blad') {
      const { response } = a.przejscie
        ? await wiadomosc(t.przejscie, [t.przejdz, t.pozniej])
        : await wiadomosc(t.nowa, [t.aktualizuj, t.pozniej]);
      if (response === 0 && aktualizacje.stan().nowe === a.nowe) void aktualizacje.aktualizuj(a.nowe);
    } else if (a.odrzucone) {
      await wiadomosc(t.bezPodpisu);
    } else if (aktualizacje.udane()) {
      await wiadomosc(t.najnowsza(aktualizacje.testowa, a.wydanie));
    } else {
      await wiadomosc(t.bladSprawdzania);
    }
  } finally {
    sprawdzam = false;
  }
}

/**
 * Menu aplikacji w języku okna: na Macu pasek u góry ekranu, na Windowsie ukryte, dla skrótów. Szablony w menu-aplikacji.js,
 * napisy w teksty-aplikacji.js.
 */
function menuAplikacji() {
  if (process.platform !== 'darwin' && !NA_WINDOWS) return;
  Menu.setApplicationMenu(
    Menu.buildFromTemplate(
      menu[NA_WINDOWS ? 'szablonMenuWindows' : 'szablonMenuMac']({
        nazwa: app.name,
        menuPlikow: NA_WINDOWS ? null : menuPlikow(),
        deweloper: !app.isPackaged,
        akcje: {
          sprawdzAktualizacje: () => void sprawdzRecznie(),
          coNowego: pokazNowosci,
          oknoInternetowe: most ? () => przegladarka.pokaz() : null,
          // Tylko w oknie aplikacji: w przeglądarce Kamila ⌘F nie może szukać w rozmowie, która jest pod spodem.
          znajdz: () => okno && !okno.isDestroyed() && okno.isFocused() && okno.webContents.send('znajdz'),
          hasla: () => sejf.pokaz(),
          pokazOkno: () => pokazOkno(),
          zapiszRaport: () => void zapiszRaport(),
          pokazDziennik: () => shell.showItemInFolder(logi()),
        },
      }),
    ),
  );
}

function zakoncz() {
  zatrzymajKamila();
  app.quit();
}

process.on('SIGTERM', zakoncz);
process.on('SIGINT', zakoncz);

// Przekaźnik logowania: Kamil na serwerze zespołu, przeglądarka na tym komputerze (przekaznik.js).
const uiPrzekaznika = {
  async zapytaj(serwer) {
    const host = new URL(serwer).host;
    // Link przychodzi z przeglądarki, a aplikacja zwykle jest w tle: bez tego pytanie schowałoby się za przeglądarką.
    app.focus({ steal: true });
    const t = T().przekaznik;
    const { response, checkboxChecked } = await dialog.showMessageBox({
      type: 'question',
      buttons: [t.polacz, t.anuluj],
      defaultId: 0,
      cancelId: 1,
      message: t.pytanie(host),
      detail: t.opis,
      checkboxLabel: t.zapamietaj,
      checkboxChecked: true,
    });
    return { zgoda: response === 0, zapamietaj: checkboxChecked };
  },
  otworz: (adres) => shell.openExternal(adres),
  powiadom: (tytul, tekst) => {
    if (Notification.isSupported()) raportProblemu.pilnujPowiadomienia(new Notification({ title: tytul, body: tekst }), logi()).show();
  },
};

/** openkamil://uruchom: Kamil ma działać (już działa, bo aplikacja jest otwarta). openkamil://otworz: pokaż okno.
 * Z ?dolacz=…: razem z zaproszeniem do zespołu (zaproszenie.js).
 * openkamil://przegladarka: przeglądarka Kamila na wierzchu. openkamil://hasla: „Hasła Kamila” w oknie aplikacji.
 * openkamil://ekran?strona=…: strona ustawień, na której podłącza się usługę (przycisk „Połącz…” na karcie Kamila).
 * openkamil://zgoda?co=dostepnosc: zgoda macOS, której brakuje Kamilowi (zgody-maca-okno.js); z &naprawa=1: jest, a nie
 * działa, więc po kliknięciu człowieka dodaje się ją od nowa.
 * openkamil://teams?z=…: przycisk „Połącz z tym komputerem” z Teams (teams-link.js); okno pyta, z kim łączyć.
 * openkamil://polacz?serwer=…&bilet=…: połączenie konta AI z Kamilem na serwerze zespołu (przekaźnik logowania). */
const EKRANY_Z_LINKU = ['poczta', 'wiedza', 'aplikacje'];
function obsluzAdres(adres) {
  let akcja = '';
  let strona = '';
  try {
    const u = new URL(adres);
    akcja = u.hostname;
    strona = u.searchParams.get('strona') || '';
  } catch {
    return;
  }
  if (akcja === 'otworz') {
    const zaprasza = zaproszenie.przyjmij(adres);
    pokazOkno();
    if (zaprasza && okno && !okno.isDestroyed()) okno.webContents.send('zaproszenie');
  }
  if (akcja === 'teams') {
    const jest = teamsLink.przyjmij(adres);
    pokazOkno();
    if (jest && okno && !okno.isDestroyed()) okno.webContents.send('teams-link');
  }
  if (akcja === 'przegladarka' && most) przegladarka.pokaz();
  if (akcja === 'hasla') sejf.pokaz();
  // Link może otworzyć każda strona, więc tylko te ekrany; obcy albo pusty pokazuje samo okno.
  if (akcja === 'ekran') EKRANY_Z_LINKU.includes(strona) ? doEkranu('ekran-pokaz', { strona }) : pokazOkno();
  // Kamil w trakcie pracy: brakuje zgody macOS, więc Ustawienia i okienko z ikoną do przeciągnięcia.
  if (akcja === 'zgoda') {
    const u = new URL(adres).searchParams;
    if (!zgodyMaca.zLinku(u.get('co') || '', u.get('naprawa') === '1')) pokazOkno();
  }
  if (akcja === 'polacz') przekaznik.polacz(adres, uiPrzekaznika, dane());
}

// macOS podaje adres zdarzeniem; przy starcie aplikacji przychodzi ono przed „ready”.
app.on('open-url', (e, adres) => {
  e.preventDefault();
  if (app.isReady()) obsluzAdres(adres);
  else startZeStrony = adres;
});

// Plik upuszczony na ikonę w Docku albo „Otwórz w programie › OpenKamil” trafia do pola wiadomości. Też bywa przed „ready”.
const plikiZZewnatrz = skrzynka({ obudz: () => doEkranu('pliki-z-zewnatrz') });
app.on('open-file', (e, sciezka) => {
  e.preventDefault();
  plikiZZewnatrz.dodaj([sciezka]);
});
ipcMain.handle('pliki-z-zewnatrz-odbierz', (e, limit) => (zEkranu(e) ? plikiZZewnatrz.odbierz(Number(limit) || 1) : null));

// „Kawałek ekranu” z menu ikony albo z „+” w polu wiadomości. Zaznacza człowiek; do pola idzie tylko ten kawałek.
let zPelnegoEkranu = false;
const wezKawalekEkranu = kawalekEkranu({
  wolno: () => NA_WINDOWS || systemPreferences.getMediaAccessStatus('screen') === 'granted',
  async popros() {
    if (zgodyMaca.przeniesNajpierw()) return;
    const t = T().ekran;
    const opcje = { type: 'info', message: t.zgoda, detail: t.zgodaOpis, buttons: [t.ustawienia, t.nieTeraz], defaultId: 0, cancelId: 1 };
    app.focus({ steal: true });
    const widac = okno && !okno.isDestroyed() && okno.isVisible();
    const { response } = await (widac ? dialog.showMessageBox(okno, opcje) : dialog.showMessageBox(opcje));
    if (response !== 0) return;
    zgodyMaca.zLinku('nagrywanie');
  },
  schowaj: () =>
    new Promise((gotowe) => {
      const zaraz = () => setTimeout(gotowe, 250); // okno znika z animacją
      zPelnegoEkranu = Boolean(okno && !okno.isDestroyed() && okno.isFullScreen());
      if (!zPelnegoEkranu) {
        if (NA_WINDOWS) okno?.hide();
        else app.hide();
        return zaraz();
      }
      okno.once('hide', zaraz);
      schowajOkno(okno);
    }),
  pokaz: () => wrocPoEkranie(),
  obraz: () => (NA_WINDOWS ? zaznaczWOknie({ screen: require('electron').screen, desktopCapturer, BrowserWindow, wskazowka: T().ekran.wskazowka }) : zaznacz()),
  oddaj(dane) {
    plikiZZewnatrz.dodaj([{ nazwa: nazwaObrazu(T().ekran.nazwaPliku), dane }]);
    wrocPoEkranie();
  },
  async powiedzBlad(blad) {
    console.error('kawałek ekranu:', blad);
    await dialog.showMessageBox({ type: 'warning', message: T().ekran.blad, detail: T().ekran.bladOpis });
  },
});
function wrocPoEkranie() {
  void pokazOkno();
  app.focus({ steal: true });
  if (zPelnegoEkranu && okno && !okno.isDestroyed()) okno.setFullScreen(true);
  zPelnegoEkranu = false;
}
ipcMain.on('kawalek-ekranu', (e) => {
  if (zEkranu(e) && KAWALEK_EKRANU) void wezKawalekEkranu(true);
});

const adresZArgumentow = (argv) => argv.find((a) => a.startsWith(`${SCHEMAT}://`));

// Okno pokazuje się na wierzchu na prośbę strony (np. po zalogowaniu konta AI w przeglądarce).
ipcMain.on('na-wierzch', (e) => {
  if (!okno || e.sender !== okno.webContents) return;
  if (okno.isMinimized()) okno.restore();
  okno.show();
  if (process.platform === 'darwin') app.focus({ steal: true });
  else okno.focus();
});

// Przycisk „Aktualizuj” w oknie: stan aktualizacji i jej uruchomienie (tylko z okna aplikacji).
const zOkna = (e) => okno && e.sender === okno.webContents;
// „Zaloguj się tutaj”: Kamil pracuje na innym komputerze, a człowiek loguje się na stronie przy tym (zaloguj-tutaj.js).
ipcMain.handle('zaloguj-tutaj-otworz', (e, strona) => (zEkranu(e) ? przegladarka.tutaj.zacznij(e.sender, strona) : null));
ipcMain.handle('zaloguj-tutaj-paczka', (e, id, klucz) => (zEkranu(e) ? przegladarka.tutaj.paczka(id, klucz) : null));
ipcMain.on('zaloguj-tutaj-wynik', (e, id, w) => zEkranu(e) && przegladarka.tutaj.wynik(id, w));
ipcMain.on('zaloguj-tutaj-pokaz', (e, id) => zEkranu(e) && przegladarka.tutaj.pokaz(id));
ipcMain.on('zaloguj-tutaj-zamknij', (e, id) => zEkranu(e) && przegladarka.tutaj.zamknij(String(id)));
ipcMain.handle('aktualizacja-stan', (e) => (zOkna(e) ? aktualizacje.stan() : null));
ipcMain.handle('aktualizacja-sprawdz', (e) => (zOkna(e) ? aktualizacje.sprawdz() : null));
ipcMain.handle('aktualizuj', (e) => (zOkna(e) ? aktualizacje.aktualizuj() : null));
// Ile rzeczy czeka na człowieka (decyzje i nowe wyniki). Okno schowane nadal to liczy, więc liczbę widać też bez niego.
let ileCzeka = 0;
ipcMain.on('czeka-na-ciebie', (e, ile) => {
  if (!zOkna(e)) return;
  const n = Number.isInteger(ile) && ile > 0 ? ile : 0;
  if (n === ileCzeka) return;
  ileCzeka = n;
  app.setBadgeCount(n);
  odswiezMenu();
});

// Powiadomienie systemowe z okna (przypomnienie, gotowy wynik); kliknięcie pokazuje okno i rozmowę, o której mówi.
// Trzymamy je do zamknięcia: powiadomienie sprzątnięte z pamięci nie odpowiada na kliknięcie.
const powiadomienia = new Set();
ipcMain.on('powiadom', (e, dane) => {
  if (!zOkna(e) || !Notification.isSupported() || !dane || typeof dane !== 'object') return;
  const tytul = String(dane.tytul ?? 'Kamil').slice(0, 120);
  const tekst = String(dane.tekst ?? '').slice(0, 300);
  const n = raportProblemu.pilnujPowiadomienia(new Notification({ title: tytul, body: tekst }), logi());
  const zlecenie = typeof dane.zlecenie === 'string' ? dane.zlecenie.slice(0, 200) : '';
  n.on('click', () => {
    powiadomienia.delete(n);
    if (zlecenie) doEkranu('zlecenie-otworz', { zlecenie });
    else void pokazOkno();
  });
  n.on('close', () => powiadomienia.delete(n));
  if (powiadomienia.size >= 50) powiadomienia.delete(powiadomienia.values().next().value);
  powiadomienia.add(n);
  n.show();
});
// Przycisk w oknie aplikacji: pokaż przeglądarkę Kamila (podgląd albo logowanie na stronie).
ipcMain.on('przegladarka-pokaz', (e) => zOkna(e) && most && przegladarka.pokaz());
// Dyktowanie bez zgody na mikrofon albo bez mikrofonu: właściwa strona Ustawień systemowych (tylko te dwa adresy).
const USTAWIENIA_MIKROFONU = NA_WINDOWS ? windows.USTAWIENIA_MIKROFONU : {
  zgoda: 'x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone',
  wejscie: 'x-apple.systempreferences:com.apple.Sound-Settings.extension?input',
};
ipcMain.on('mikrofon-ustawienia', (e, co) => {
  if (!zOkna(e) || process.platform === 'linux' || !Object.hasOwn(USTAWIENIA_MIKROFONU, co)) return;
  if (process.platform === 'darwin' && co === 'zgoda') zgodyMaca.oMikrofon();
  else void zgodyMaca.otworzUstawienia(USTAWIENIA_MIKROFONU[co]);
});
// „Ten Mac pracuje całą dobę”: włącza i wyłącza tylko człowiek w oknie aplikacji. Ustawienia systemu okno najwyżej otwiera.
const dobaMaca = calaDoba.calaDobe({
  plik: path.join(dane(), 'cala-dobe.json'),
  blokada: powerSaveBlocker,
  logowanie: {
    czytaj: () => app.getLoginItemSettings(AUTOSTART),
    ustaw: (wlacz) => app.setLoginItemSettings({ openAtLogin: wlacz, openAsHidden: true, ...AUTOSTART }),
  },
});
const naMacu = (e) => zEkranu(e) && process.platform === 'darwin';
ipcMain.handle('cala-dobe-stan', (e) => (naMacu(e) ? dobaMaca.stan() : null));
ipcMain.handle('cala-dobe-ustaw', async (e, wl) => {
  if (!naMacu(e) || typeof wl !== 'boolean') return null;
  const stan = await dobaMaca.ustaw(wl);
  odswiezMenu();
  return stan;
});
ipcMain.on('cala-dobe-ustawienia', (e, co) => {
  if (naMacu(e) && Object.hasOwn(calaDoba.USTAWIENIA, co)) void shell.openExternal(calaDoba.USTAWIENIA[co]);
});
// Kolor aplikacji (motyw jasny albo ciemny): okno pod stroną ma taki sam.
ipcMain.on('tlo-okna', (e, kolor, jakSystem) => zOkna(e) && tlo.odStrony(okno, kolor, jakSystem));
// Język z okna (Ustawienia → Ogólne): menu na pasku i menu ikony przechodzą na ten sam język.
ipcMain.on('jezyk', (e, j) => {
  if (!zOkna(e) || !teksty.ustawJezyk(j)) return;
  menuAplikacji();
  odswiezMenu();
  przegladarka.odswiezJezyk();
  pasekZadan?.odswiez();
});
ipcMain.handle('przegladarka-jest', (e) => Boolean(zOkna(e) && most));
// Przeglądarka Kamila rusza tylko razem z aplikacją, więc naprawia ją ponowne uruchomienie.
ipcMain.on('uruchom-ponownie', (e) => {
  if (!zOkna(e)) return;
  app.relaunch();
  app.quit();
});
// Po „Usuń moje dane” w oknie: profil przeglądarki Kamila (ciasteczka, dane stron, pamięć podręczna) też znika.
ipcMain.handle('przegladarka-wyczysc', (e) => (zOkna(e) ? przegladarka.wyczyscProfil() : null));
// Folder do puli „Udostępnione zespołowi”: wybiera człowiek w oknie systemowym, strona dostaje tylko ścieżkę.
ipcMain.handle('wspolne-wybierz-folder', async (e) => {
  if (!zOkna(e)) return null;
  const rodzic = BrowserWindow.fromWebContents(e.sender);
  const opcje = { title: T().wybor.folderZespolu, buttonLabel: T().wybor.udostepnijFolder, properties: ['openDirectory'] };
  const w = rodzic ? await dialog.showOpenDialog(rodzic, opcje) : await dialog.showOpenDialog(opcje);
  return w.canceled || !w.filePaths.length ? null : w.filePaths[0];
});
// Plik bazy SQLite dla „Wiedza i dane”: też tylko z okna systemowego, strona dostaje samą ścieżkę.
ipcMain.handle('wiedza-wybierz-plik-bazy', async (e) => {
  if (!zOkna(e)) return null;
  const rodzic = BrowserWindow.fromWebContents(e.sender);
  const opcje = {
    title: T().wybor.plikBazy,
    buttonLabel: T().wybor.wybierzBaze,
    properties: ['openFile'],
    filters: [{ name: T().wybor.bazaSqlite, extensions: ['db', 'sqlite', 'sqlite3', 'db3'] }, { name: T().wybor.wszystkiePliki, extensions: ['*'] }],
  };
  const w = rodzic ? await dialog.showOpenDialog(rodzic, opcje) : await dialog.showOpenDialog(opcje);
  return w.canceled || !w.filePaths.length ? null : w.filePaths[0];
});

// „Kamil obserwuje”: plik albo folder z okna systemowego, strona dostaje samą ścieżkę. Windows nie łączy obu w jednym oknie.
ipcMain.handle('rutyny-wybierz-plik', async (e) => {
  if (!zOkna(e)) return null;
  const rodzic = BrowserWindow.fromWebContents(e.sender);
  let properties = process.platform === 'darwin' ? ['openFile', 'openDirectory'] : ['openFile'];
  if (NA_WINDOWS) {
    const t = T().wybor;
    const pytanie = { type: 'question', title: 'OpenKamil', message: t.plikCzyFolder, buttons: [t.plik, t.folder, t.anuluj], defaultId: 0, cancelId: 2, noLink: true };
    const { response } = await dialog.showMessageBox(rodzic, pytanie);
    if (response === 2) return null;
    if (response === 1) properties = ['openDirectory'];
  }
  const opcje = { title: T().wybor.obserwowany, buttonLabel: T().wybor.obserwuj, properties };
  const w = rodzic ? await dialog.showOpenDialog(rodzic, opcje) : await dialog.showOpenDialog(opcje);
  return w.canceled || !w.filePaths.length ? null : w.filePaths[0];
});

// Folder sejfu Obsidian dla „Wiedza i dane”: wybór tylko w oknie systemowym, strona dostaje samą ścieżkę.
ipcMain.handle('wiedza-wybierz-folder-obsidian', async (e) => {
  if (!zOkna(e)) return null;
  const rodzic = BrowserWindow.fromWebContents(e.sender);
  const opcje = { title: T().wybor.folderObsidian, buttonLabel: T().wybor.wybierzSejf, properties: ['openDirectory'] };
  const w = rodzic ? await dialog.showOpenDialog(rodzic, opcje) : await dialog.showOpenDialog(opcje);
  return w.canceled || !w.filePaths.length ? null : w.filePaths[0];
});

// Windows podaje adres jako argument: przy drugim uruchomieniu trafia tu, przy pierwszym jest w process.argv.
app.on('second-instance', (_e, argv) => {
  const adres = adresZArgumentow(argv);
  if (adres) obsluzAdres(adres);
  else pokazOkno();
  if (NA_WINDOWS) plikiZZewnatrz.dodaj(plikiZArgumentow(argv));
});
app.on('activate', () => pokazOkno());
app.on('window-all-closed', () => {}); // bez okna aplikacja (i Kamil) działa dalej
app.on('before-quit', () => {
  // Człowiek zamyka działającą aplikację: to nie awaria nowej wersji, więc poprzednia nie wraca.
  if (!nieWstal) ratunek.potwierdz(dane(), 'zamknieta');
  zadaniaZDrugiego?.zakoncz();
  pasekZadan?.zakoncz();
  zatrzymajKamila();
});

app.whenReady().then(async () => {
  ratunek.potwierdz(dane(), 'laduje');
  // Przed pękiem kluczy, openkamil:// i Kamilem: gdy kopia przenosi się do Aplikacji, ta już niczego nie zaczyna.
  if (process.platform === 'darwin') {
    pytaOProgramy = true;
    const przenosiSie = await doProgramow.zapytaj({
      app,
      dialog,
      dane: dane(),
      kanal: aktualizacje.kanalAplikacji(),
      moje: aktualizacje.wydanieAplikacji(),
      teksty: T().doProgramow,
      zLinku: startZeStrony !== null,
      pytanie: () => ratunek.potwierdz(dane(), 'pytanie'), // odpowiedź może przyjść dużo później
    });
    if (przenosiSie) return;
    pytaOProgramy = false;
    ratunek.potwierdz(dane(), 'laduje');
  }
  // Tryb deweloperski nie przejmuje openkamil:// od zainstalowanej aplikacji.
  if (!DEV && !app.isDefaultProtocolClient(SCHEMAT)) app.setAsDefaultProtocolClient(SCHEMAT);
  startZeStrony = startZeStrony || adresZArgumentow(process.argv) || null;
  // Ekrany idą z Kamila na tym komputerze, więc pamięć podręczna okna nic nie przyspiesza, a po aktualizacji
  // potrafiła pokazać stare ekrany z poprzedniej wersji. Czyścimy ją przy każdym starcie.
  await session.defaultSession.clearCache().catch(() => {});
  await tlo.przypomnij(motywAplikacji);
  // Mikrofon tylko dla ekranu aplikacji i tylko dźwięk (dyktowanie w polu wiadomości); kamera i ekran nigdy.
  // Na Macu najpierw systemowe pytanie o mikrofon (Ustawienia systemowe › Prywatność i ochrona › Mikrofon).
  session.defaultSession.setPermissionRequestHandler((wc, uprawnienie, odpowiedz, szczegoly) => {
    // Od Electrona 45 prośba o ekran przychodzi pod własną nazwą, nie jako 'media'.
    if (uprawnienie === 'display-capture') return odpowiedz(false);
    if (uprawnienie !== 'media') return odpowiedz(true); // reszta jak dotąd (np. kopiowanie do schowka)
    const typy = szczegoly.mediaTypes || [];
    const swoj = !!okno && wc === okno.webContents && String(szczegoly.requestingUrl || '').startsWith(ADRES_EKRANU);
    if (!swoj || !typy.length || typy.some((t) => t !== 'audio')) return odpowiedz(false);
    if (process.platform !== 'darwin') return odpowiedz(true);
    systemPreferences.askForMediaAccess('microphone').then(odpowiedz, () => odpowiedz(false));
  });
  // „Pobierz” przy pliku od Kamila: okno zapisu z nazwą pliku w Pobranych i zwykłym tytułem.
  // Bez tego macOS pokazywał w tytule surowy adres Kamila (127.0.0.1…/pliki/pobierz?klucz=…).
  session.defaultSession.on('will-download', (_e, item, wc) => {
    if (!okno || wc !== okno.webContents) return;
    item.setSaveDialogOptions({
      title: T().pliki.zapiszOdKamila,
      defaultPath: path.join(app.getPath('downloads'), item.getFilename()),
    });
  });
  // Pierwsze uruchomienie: pytamy, czy Kamil ma startować razem z komputerem (pytanie, gdy okno się wczyta).
  const znacznik = path.join(dane(), 'pierwsze-uruchomienie');
  // „Co nowego” tylko po aktualizacji: znacznik z wcześniejszego uruchomienia znaczy, że aplikacja już tu była.
  // Otwiera się, gdy ikona startu usiądzie na swoim miejscu: inaczej okienko zakryłoby jej kafel.
  nowosci.wlacz({ ekran: zEkranu, poStarcieEkranu: () => zaslona?.zeszla });
  sejf.wlacz({ ekran: zEkranu, pokazNaEkranie: doEkranu });
  if (process.platform === 'darwin') {
    zgodyMaca.wlacz({
      ekran: zEkranu,
      wyslij: () => okno && !okno.isDestroyed() && okno.webContents.send('zgody-maca'),
      pokazOkno,
      foldery: () => folderyZeZgoda(udostepnioneFoldery()),
      wydanie: aktualizacje.stan().wydanie,
      aktualizacja: fs.existsSync(znacznik),
    });
  }
  setTimeout(() => void dokonczZgody(), ZGODY_BEZ_OKNA_MS); // start w tle, bez okna: prośba, która czekała na człowieka
  // Mac: klucz z pęku kluczy i jednorazowe przeszyfrowanie danych sprzed tej wersji od razu przy starcie,
  // żeby ewentualne pytanie systemu nie wyskoczyło w środku pracy.
  if (process.platform === 'darwin') {
    ratunek.potwierdz(dane(), 'pytanie'); // człowiek może odpowiedzieć systemowi dużo później
    kluczBazDanych();
    try {
      sejf.sejf();
    } catch (e) {
      console.error('sejf niedostępny:', e?.message || e);
    }
    ratunek.potwierdz(dane(), 'laduje');
  }
  nowosci.poStarcie({ katalog: dane(), aktualizacja: fs.existsSync(znacznik) });
  // Pytanie czeka w pliku, aż ktoś zobaczy okno: zamknięcie aplikacji przed odpowiedzią nie włącza autostartu po cichu.
  const doZapytania = path.join(dane(), 'zapytaj-o-autostart');
  if (!fs.existsSync(znacznik)) {
    fs.mkdirSync(dane(), { recursive: true });
    if (app.isPackaged && !process.argv.includes('--bez-autostartu')) fs.writeFileSync(doZapytania, new Date().toISOString());
    fs.writeFileSync(znacznik, new Date().toISOString());
  }
  pytajOAutostart = fs.existsSync(doZapytania) && !app.getLoginItemSettings(AUTOSTART).openAtLogin;
  // macOS: ikona-szablon w pasku menu; Windows: kolorowa ikona w zasobniku obok zegara (kliknięcie otwiera okno).
  const ikona = NA_WINDOWS
    ? nativeImage.createFromPath(path.join(__dirname, 'zasoby', 'ikona.png')).resize({ width: 32, height: 32 })
    : nativeImage.createFromPath(path.join(__dirname, 'zasoby', 'trayTemplate.png'));
  if (!NA_WINDOWS) ikona.setTemplateImage(true);
  // Most do przeglądarki Kamila przed startem Kamila: adres i klucz idą w jego środowisku. Bez mostu Kamil działa dalej,
  // tylko bez przeglądarki w aplikacji.
  try {
    most = await przegladarka.wlacz({ portyDoOchrony: [PORT], pokazNaEkranie: doEkranu });
  } catch (e) {
    console.error('przeglądarka Kamila niedostępna:', e);
  }
  if (process.platform === 'darwin') dobaMaca.poStarcie();
  tray = new Tray(ikona);
  if (NA_WINDOWS) tray.on('click', () => pokazOkno());
  menuAplikacji();
  odswiezMenu();
  aktualizacje.wlacz({
    naZmiane: (stan) => {
      odswiezMenu();
      if (okno && !okno.isDestroyed()) okno.webContents.send('aktualizacja', stan);
    },
    koniec: zakoncz,
    czyPracuje: kamilPracuje,
  });
  zadaniaZDrugiego = drugiKomputer.pilnujZadan({
    zapytaj: drugiKomputer.serwerKamila(ADRES),
    naZmiane() {
      odswiezMenu();
      pasekZadan?.odswiez();
    },
    wTrakcie: () => pasekZadan?.dopilnuj(),
  });
  // Na Windowsie na razie bez paska: te same przyciski są w menu ikony i w oknie aplikacji.
  if (process.platform === 'darwin') pasekZadan = pasekDrugiegoKomputera({ pilnuje: zadaniaZDrugiego, teksty: () => T().drugiKomputer });
  uruchomKamila();
  void zadaniaZDrugiego.sprawdz();
  if (NA_WINDOWS) windows.czuwanie({ blokada: require('electron').powerSaveBlocker, pracuje: kamilPracuje });
  if (startZeStrony && startZeStrony.startsWith(`${SCHEMAT}://polacz`)) obsluzAdres(startZeStrony);
  if (startZeStrony) zaproszenie.przyjmij(startZeStrony);
  if (startZeStrony) teamsLink.przyjmij(startZeStrony);
  // Start razem z komputerem: bez okna, Kamil pracuje w tle. Ręczne uruchomienie: od razu okno.
  // Uruchomienie ze strony (openkamil://uruchom) też bez okna: człowiek zostaje w przeglądarce, strona sama widzi Kamila.
  const zeStronyWTle = startZeStrony !== null && !/^\w+:\/\/(otworz|teams)\b/.test(startZeStrony);
  const wTle = app.getLoginItemSettings(AUTOSTART).wasOpenedAtLogin || process.argv.includes('--w-tle') || zeStronyWTle;
  if (wTle) {
    if (process.platform === 'darwin') app.dock.hide();
    void czekajNaKamila().then((wstal) => wstal && !okno && ratunek.potwierdz(dane(), 'w-tle'));
  } else {
    pokazOkno();
  }
  if (NA_WINDOWS && app.isPackaged) plikiZZewnatrz.dodaj(plikiZArgumentow(process.argv));
  plikiZZewnatrz.wlacz();
});
