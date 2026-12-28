// Aktualizacja jednym przyciskiem: aplikacja sama sprawdza, czy na stronie pobierania jest nowsze wydanie,
// a po kliknięciu „Aktualizuj” pobiera je, sprawdza sumę SHA-256, podmienia się i uruchamia ponownie.
// Opis wydania musi mieć podpis Ed25519 kluczem wydań (podpis-aktualizacji.js); bez niego aplikacja nic nie pobiera.
// Własny mechanizm zamiast autoUpdater z Electrona, bo ten na macOS wymaga aplikacji podpisanej przez Apple.
// Gdy Kamil akurat pracuje, pobrana wersja czeka na koniec pracy albo na „Zainstaluj teraz”.
// Przy każdym błędzie zostaje stara wersja, a człowiek widzi prosty komunikat. Na Macu stara wersja wraca też wtedy,
// gdy nowa się zainstaluje, ale nie wstanie (ratunek-aktualizacji.js).
'use strict';

const { app } = require('electron');
const { execFile, spawn } = require('node:child_process');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { pipeline } = require('node:stream/promises');
const podpis = require('./podpis-aktualizacji');
const teksty = require('./teksty-aplikacji');
const ratunek = require('./ratunek-aktualizacji');
const { doPrzeniesienia } = require('./zgody-maca');
const T = () => teksty.t().aktualizacje;

// Opis wydań: {"mac": {"wydanie": 1765500000, "sha256": "…", "url": "/pobierz/OpenKamil-mac.dmg", "podpis": "…"}, "windows": {…}}.
// Wydanie testowe (kanał zapisany przy budowaniu) sprawdza własny katalog, np. /pobierz/test/wersja.json.
const ZRODLO =
  process.env.OPENKAMIL_AKTUALIZACJE ||
  `https://openkamil.com/pobierz/${kanalAplikacji() ? `${kanalAplikacji()}/` : ''}wersja.json`;
const PIERWSZE_SPRAWDZENIE_MS = 20 * 1000;
const CO_ILE_MS = 3600 * 1000;
// Po otwarciu okna sprawdzamy znowu, ale najwyżej co 10 minut: aplikacja działa w tle tygodniami,
// a człowiek, który zagląda do okna, ma od razu zobaczyć przycisk „Aktualizuj”.
const PRZY_OTWARCIU_MS = 10 * 60 * 1000;
const PLATFORMA = { darwin: 'mac', win32: 'windows' }[process.platform];

let stan = { faza: 'brak', wydanie: wydanieAplikacji(), nowe: null, postep: null, blad: null, odrzucone: null };
let opisNowego = null;
let ostatnie = 0;
// Czy ostatnie sprawdzenie doszło do strony pobierania (ręczne „Sprawdź aktualizacje” mówi wtedy wprost o braku sieci).
let udane = false;
// Numer wydania, które na tym komputerze nie wstało, więc wróciła poprzednia wersja (ratunek-aktualizacji.js).
let cofniete = null;
let powiedziane = false;
let zmiana = () => {};
let zakoncz = () => app.quit();
// Czy Kamil teraz nad czymś pracuje: true, false albo null, gdy nie odpowiada.
let pracuje = async () => false;
let teraz = false; // człowiek nie chce czekać na koniec pracy
const W_TOKU = ['pobieram', 'czeka', 'instaluje'];
const CO_ILE_PYTAM_MS = 2000;
const BEZ_ODPOWIEDZI = 5; // tyle razy z rzędu bez odpowiedzi: Kamil nie działa, więc nie ma na co czekać

/** Kanał wydań tej kopii (np. "test"); pusty dla zwykłego wydania. */
function kanalAplikacji() {
  try {
    const k = JSON.parse(fs.readFileSync(path.join(__dirname, 'wydanie.json'), 'utf8')).kanal;
    return typeof k === 'string' && /^[a-z0-9-]{1,32}$/.test(k) ? k : '';
  } catch {
    return '';
  }
}

/** Numer wydania tej kopii aplikacji (czas zbudowania w sekundach), zapisany przez skrypt budowania. 0 = wersja deweloperska. */
function wydanieAplikacji() {
  try {
    const w = JSON.parse(fs.readFileSync(path.join(__dirname, 'wydanie.json'), 'utf8')).wydanie;
    return Number.isInteger(w) ? w : 0;
  } catch {
    return 0;
  }
}

/** Klucze publiczne wydań, zapisane w aplikacji przy budowaniu. Bez nich żadna aktualizacja nie przejdzie. */
function kluczeWydan() {
  try {
    return podpis.kluczePubliczne(JSON.parse(fs.readFileSync(path.join(__dirname, 'klucze-aktualizacji.json'), 'utf8')).klucze);
  } catch {
    return [];
  }
}
const KLUCZE = kluczeWydan();

function ustaw(zmiany) {
  stan = { ...stan, ...zmiany };
  zmiana(stan);
}

/** Błąd z komunikatem dla człowieka; inne (techniczne) błędy zastępuje ogólny komunikat. */
const problem = (tekst) => Object.assign(new Error(tekst), { dlaCzlowieka: true });

const uruchom = (plik, args) =>
  new Promise((ok, zle) => execFile(plik, args, { windowsHide: true }, (e, out) => (e ? zle(e) : ok(out))));

const testowa = kanalAplikacji() === 'test';
const publiczne = testowa && !process.env.OPENKAMIL_AKTUALIZACJE
  ? new URL('../wersja.json', ZRODLO).href : null;

async function odczytaj(adres) {
  try {
    const opis = new URL(adres);
    opis.searchParams.set('czas', String(Date.now()));
    const r = await fetch(opis, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
    if (!r.ok) return null;
    const p = (await r.json())[PLATFORMA];
    if (!p || !Number.isSafeInteger(p.wydanie) || p.wydanie <= 0 ||
        !/^[0-9a-f]{64}$/.test(String(p.sha256)) || typeof p.url !== 'string' || !p.url) return null;
    // Podpis sprawdzamy na wpisie dokładnie takim, jak przyszedł (adres przed rozwinięciem do pełnego).
    if (!podpis.sprawdz(KLUCZE, PLATFORMA, p)) {
      console.warn(`aktualizacja ${p.wydanie} bez poprawnego podpisu: pomijam`);
      return { odrzucone: true, wydanie: p.wydanie };
    }
    const url = new URL(p.url, adres);
    return url.origin === opis.origin ? { ...p, url: url.href } : null;
  } catch { return null; }
}

let trwa = null;
async function sprawdz() {
  if (!PLATFORMA || (!app.isPackaged && !process.env.OPENKAMIL_AKTUALIZACJE)) return stan;
  if (W_TOKU.includes(stan.faza)) return stan;
  if (trwa) return trwa;
  ostatnie = Date.now();
  trwa = (async () => {
    const opisy = await Promise.all([odczytaj(ZRODLO), publiczne ? odczytaj(publiczne) : null]);
    if (W_TOKU.includes(stan.faza)) return stan;
    udane = Boolean(opisy[0] && (!publiczne || opisy[1]));
    // Wpis bez podpisu traktujemy jak brak wydania, ale zapamiętujemy, że był (ręczne sprawdzenie o tym powie).
    const [wlasny, prod] = opisy.map((o) => (o?.odrzucone ? null : o));
    const odrzucone = Math.max(0, ...opisy.filter((o) => o?.odrzucone && o.wydanie > stan.wydanie).map((o) => o.wydanie)) || null;
    if (odrzucone !== stan.odrzucone) ustaw({ odrzucone });
    const przejscie = Boolean(prod && prod.wydanie > (wlasny?.wydanie || 0));
    const p = przejscie ? prod : wlasny;
    if (p && p.wydanie > stan.wydanie) {
      opisNowego = p;
      if (stan.faza !== 'blad' || stan.nowe !== p.wydanie || stan.przejscie !== przejscie)
        ustaw(
          p.wydanie === cofniete
            ? { faza: 'blad', nowe: p.wydanie, blad: T().cofnieta, przejscie }
            : { faza: 'dostepna', nowe: p.wydanie, blad: null, przejscie },
        );
    } else if (udane && opisNowego) {
      opisNowego = null;
      ustaw({ faza: 'brak', nowe: null, blad: null, przejscie: false });
    }
    return stan;
  })();
  try { return await trwa; } finally { trwa = null; }
}

async function pobierz(url, cel, sha256) {
  const r = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(30 * 60 * 1000) });
  if (!r.ok || !r.body) throw problem(T().bladPobrania);
  const calosc = Number(r.headers.get('content-length')) || 0;
  const skrot = crypto.createHash('sha256');
  const plik = fs.createWriteStream(cel);
  let mam = 0;
  let ostatnio = 0;
  async function* kawalki() {
    for await (const kawalek of r.body) {
      skrot.update(kawalek);
      mam += kawalek.length;
      const postep = calosc ? Math.floor((mam / calosc) * 100) : null;
      if (postep !== null && postep !== ostatnio) {
        ostatnio = postep;
        ustaw({ postep });
      }
      yield kawalek;
    }
  }
  try {
    await pipeline(kawalki, plik); // błąd zapisu (np. pełny dysk) przerywa pobieranie, zamiast wywrócić aplikację
  } finally {
    // Czekamy na zamknięcie pliku ('close'), nie tylko na zapis ('finish'): na Windows otwarty uchwyt blokuje
    // uruchomienie instalatora (spawn EBUSY).
    if (!plik.closed) await new Promise((ok) => plik.once('close', ok));
  }
  if (skrot.digest('hex') !== sha256) throw problem(T().uszkodzony);
}

/** Co powiedzieć człowiekowi, gdy aktualizacja się nie udała: brak miejsca i brak sieci może naprawić sam. */
function komunikatBledu(e) {
  if (e?.dlaCzlowieka) return e.message;
  if (e?.code === 'ENOSPC' || /No space left on device/i.test(String(e?.message))) return T().brakMiejsca;
  if (/^(fetch failed|terminated)$/.test(String(e?.message)) || e?.name === 'TimeoutError') return T().bladPobrania;
  return T().nieUdalo;
}

/** macOS: podmiana OpenKamil.app w miejscu, gdzie leży, i ponowne uruchomienie po zamknięciu tej kopii. */
async function zainstalujMac(dmg, katalog) {
  const pakiet = path.resolve(process.execPath, '..', '..', '..');
  const folder = path.dirname(pakiet);
  const przenies = T().przenies;
  if (!pakiet.endsWith('.app') || doPrzeniesienia(pakiet)) throw problem(przenies);
  try {
    fs.accessSync(folder, fs.constants.W_OK);
  } catch {
    throw problem(przenies);
  }
  const punkt = path.join(katalog, 'dysk');
  fs.mkdirSync(punkt, { recursive: true });
  const nowa = path.join(folder, '.OpenKamil-aktualizacja.app');
  const stara = ratunek.miejscePoprzedniej(pakiet);
  fs.rmSync(nowa, { recursive: true, force: true });
  await uruchom('hdiutil', ['attach', '-nobrowse', '-noautoopen', '-readonly', '-mountpoint', punkt, dmg]);
  try {
    const zrodlo = path.join(punkt, 'OpenKamil.app');
    if (!fs.existsSync(path.join(zrodlo, 'Contents', 'MacOS'))) throw problem(T().brakAplikacji);
    await uruchom('ditto', [zrodlo, nowa]).catch((e) => {
      fs.rmSync(nowa, { recursive: true, force: true }); // niepełna kopia nie zajmuje miejsca do następnej próby
      throw e;
    }); // kopia na tym samym dysku, więc podmiana niżej jest natychmiastowa
  } finally {
    await uruchom('hdiutil', ['detach', punkt, '-force']).catch(() => {});
  }
  await uruchom('xattr', ['-dr', 'com.apple.quarantine', nowa]).catch(() => {});
  fs.rmSync(stara, { recursive: true, force: true });
  fs.renameSync(pakiet, stara);
  try {
    fs.renameSync(nowa, pakiet);
  } catch (e) {
    fs.renameSync(stara, pakiet); // nie wyszło: wraca stara wersja
    throw e;
  }
  // Po zamknięciu tej kopii: start nowej. Poprzednia zostaje na dysku, aż nowa potwierdzi, że wstała; inaczej wraca.
  ratunek.pilnuj({ pid: process.pid, stara, pakiet, dane: app.getPath('userData'), wydanie: opisNowego.wydanie });
}

/** Jedno uruchomienie programu w tle: kończy się, gdy system je przyjął ('spawn') albo odrzucił ('error'). */
function uruchomWTle(plik, argumenty, opcje = {}) {
  return new Promise((ok, nie) => {
    let dziecko;
    try {
      dziecko = spawn(plik, argumenty, { detached: true, stdio: 'ignore', windowsHide: true, ...opcje });
    } catch (e) {
      nie(e);
      return;
    }
    dziecko.once('error', nie);
    dziecko.once('spawn', () => {
      dziecko.removeListener('error', nie);
      dziecko.unref();
      ok();
    });
  });
}

// Świeżo pobrany .exe bywa przez chwilę zajęty (antywirus go skanuje): wtedy spawn kończy się EBUSY albo EPERM.
const ZAJETY = new Set(['EBUSY', 'EPERM', 'EACCES']);

/** Uruchamia program, ponawiając przez `doMs`, dopóki system mówi, że plik jest zajęty. */
async function uruchomGdyWolny(plik, argumenty, { doMs = 30 * 1000, coMs = 500, uruchom = uruchomWTle } = {}) {
  const koniec = Date.now() + doMs;
  for (;;) {
    try {
      return await uruchom(plik, argumenty);
    } catch (e) {
      if (!ZAJETY.has(e?.code) || Date.now() + coMs > koniec) throw e;
      console.warn(`instalator zajęty (${e.code}), próbuję jeszcze raz`);
      await new Promise((ok) => setTimeout(ok, coMs));
    }
  }
}

/** Windows: instalator NSIS po cichu (sam zamyka starą kopię), a po instalacji uruchamia aplikację. */
async function zainstalujWindows(exe) {
  await uruchomGdyWolny(exe, ['--updated', '/S', '--force-run']);
}

/** Pobrana wersja czeka, aż Kamil skończy pracę: instalacja zamyka aplikację, a z nią trwające zlecenie. */
async function czekajNaKoniecPracy(coMs = CO_ILE_PYTAM_MS) {
  teraz = false;
  for (let cisza = 0; !teraz; ) {
    const p = await pracuje();
    cisza = p === null ? cisza + 1 : 0;
    if (p === false || cisza >= BEZ_ODPOWIEDZI) return;
    if (p && stan.faza !== 'czeka') ustaw({ faza: 'czeka', postep: null });
    await new Promise((ok) => setTimeout(ok, coMs));
  }
}

let pytam = false;
async function aktualizuj(potwierdzoneWydanie) {
  if (stan.faza === 'czeka') teraz = true;
  if (!opisNowego || !['dostepna', 'blad'].includes(stan.faza)) return stan;
  if (pytam) return stan;
  const wybrane = opisNowego;
  if (stan.przejscie && potwierdzoneWydanie !== wybrane.wydanie) {
    pytam = true;
    try {
      const { response } = await require('electron').dialog.showMessageBox({
        message: T().pytanieTestowa,
        detail: T().opisTestowa,
        buttons: [T().przejdz, T().anuluj], defaultId: 1, cancelId: 1,
      });
      if (response !== 0 || wybrane !== opisNowego) return stan;
    } finally { pytam = false; }
  }
  const katalog = path.join(app.getPath('temp'), 'openkamil-aktualizacja');
  try {
    fs.rmSync(katalog, { recursive: true, force: true });
    fs.mkdirSync(katalog, { recursive: true });
    ustaw({ faza: 'pobieram', postep: 0, blad: null });
    const plik = path.join(katalog, PLATFORMA === 'mac' ? 'OpenKamil-mac.dmg' : 'OpenKamil-windows.exe');
    await pobierz(opisNowego.url, plik, opisNowego.sha256);
    await czekajNaKoniecPracy();
    ustaw({ faza: 'instaluje', postep: null });
    if (PLATFORMA === 'mac') await zainstalujMac(plik, katalog);
    else await zainstalujWindows(plik);
    setTimeout(zakoncz, 300);
  } catch (e) {
    console.error('aktualizacja nie powiodła się', e);
    ustaw({ faza: 'blad', postep: null, blad: komunikatBledu(e) });
    try {
      fs.rmSync(katalog, { recursive: true, force: true });
    } catch {
      /* resztki po pobieraniu usunie następna próba */
    }
  }
  return stan;
}

/**
 * Start sprawdzania. `naZmiane(stan)` dostaje każdą zmianę, `koniec()` zamyka aplikację po podmianie, a
 * `czyPracuje()` mówi, czy Kamil teraz nad czymś pracuje (null: nie odpowiada).
 */
function wlacz({ naZmiane, koniec, czyPracuje }) {
  pracuje = czyPracuje || pracuje;
  zmiana = naZmiane || zmiana;
  zakoncz = koniec || zakoncz;
  cofniete = ratunek.odczytajCofniete(app.getPath('userData'));
  setTimeout(sprawdz, PIERWSZE_SPRAWDZENIE_MS);
  setInterval(sprawdz, CO_ILE_MS).unref();
}

/**
 * Po powrocie poprzedniej wersji: krótki komunikat, raz, przy oknie z wczytanym ekranem Kamila. Okienko bez rodzica
 * na Macu zatrzymuje całą aplikację, więc pokazane przy starcie nie dałoby Kamilowi wstać, dopóki ktoś nie kliknie „OK”.
 */
function powiedzOCofnietej(okno) {
  if (!cofniete || powiedziane) return;
  powiedziane = true;
  void require('electron').dialog.showMessageBox(okno, { message: T().cofnietaTytul, detail: T().cofnieta, buttons: ['OK'] });
}

/** Sprawdzenie przy otwarciu okna: tylko gdy ostatnie było dawniej niż PRZY_OTWARCIU_MS. */
function sprawdzJesliDawno() {
  return Date.now() - ostatnie > PRZY_OTWARCIU_MS ? sprawdz() : Promise.resolve(stan);
}

module.exports = { wydanieAplikacji, kanalAplikacji, pobierz, komunikatBledu, uruchomGdyWolny, czekajNaKoniecPracy, testowa, wlacz, sprawdz, sprawdzJesliDawno, powiedzOCofnietej, aktualizuj, stan: () => stan, udane: () => udane };
