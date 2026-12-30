'use strict';
// To, co na Windowsie działa inaczej niż na Macu: zamykanie Kamila razem z jego programami, liczba na ikonie na pasku
// zadań, foldery przeniesione na inny dysk, okno na małym ekranie przy dużym powiększeniu i czuwanie w trakcie pracy.
// Bez Electrona na wierzchu: potrzebne części podaje main.js, więc większość sprawdza zwykły test (windows.test.js).

const { spawnSync } = require('node:child_process');
const os = require('node:os');
const path = require('node:path');

const NA_WINDOWS = process.platform === 'win32';
/** Ten sam znak aplikacji co w instalatorze (appId): bez niego Windows nie pokazuje powiadomień pod nazwą OpenKamil. */
const ZNAK_APLIKACJI = 'com.openkamil.komputer';

// --- środowisko Kamila ------------------------------------------------------------------------------------------------
// Tylko to, czego potrzebuje system i programy dostawców; bez kluczy i zmiennych z powłoki. Bez SYSTEMDRIVE, PSMODULEPATH
// i folderów „Common Files” PowerShell i Office odmawiają pracy albo zakładają foldery w złym miejscu.
const ZMIENNE = [
  'PATH', 'SYSTEMROOT', 'SYSTEMDRIVE', 'WINDIR', 'COMSPEC', 'PATHEXT', 'OS', 'TEMP', 'TMP', 'USERNAME', 'USERDOMAIN', 'COMPUTERNAME',
  'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'HOMEDRIVE', 'HOMEPATH', 'PUBLIC', 'ALLUSERSPROFILE', 'PROGRAMDATA',
  'PROGRAMFILES', 'PROGRAMFILES(X86)', 'PROGRAMW6432', 'COMMONPROGRAMFILES', 'COMMONPROGRAMFILES(X86)', 'COMMONPROGRAMW6432',
  'PSMODULEPATH', 'ONEDRIVE', 'ONEDRIVECONSUMER', 'ONEDRIVECOMMERCIAL', 'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE',
];

/** Foldery modułów PowerShella: systemowy pierwszy. PowerShell szuka polecenia w nich po kolei, więc duży pakiet w Program
 *  Files (np. Az) potrafił dołożyć pół minuty do pierwszego Get-Date. Modułów PowerShella 7 wersja 5.1 nie umie wczytać,
 *  a siódemka dopisuje swoje foldery sama. */
function moduly(sciezka, windows) {
  if (!sciezka || !windows) return sciezka;
  const systemowe = path.win32.join(windows, 'System32', 'WindowsPowerShell', 'v1.0', 'Modules');
  const klucz = (f) => path.win32.normalize(f.trim()).replace(/\\+$/, '').toLowerCase();
  const reszta = sciezka.split(';').filter((f) => f.trim() && klucz(f) !== klucz(systemowe) && !/\\powershell(\\\d[^\\]*)?\\modules$/.test(klucz(f)));
  return [systemowe, ...reszta].join(';');
}

function srodowisko(env = process.env) {
  // Prawdziwe process.env na Windowsie nie patrzy na wielkość liter, zwykły obiekt (testy) już tak.
  const bezWielkosci = new Map(Object.entries(env).map(([k, w]) => [k.toUpperCase(), w]));
  if (bezWielkosci.has('PSMODULEPATH')) bezWielkosci.set('PSMODULEPATH', moduly(bezWielkosci.get('PSMODULEPATH'), bezWielkosci.get('SYSTEMROOT')));
  return {
    ...Object.fromEntries(ZMIENNE.map((k) => [k, bezWielkosci.get(k)]).filter(([, w]) => w)),
    OPENKAMIL_DYSK_FOLDERY: 'desktop', // foldery wybiera człowiek w menu ikony, tak samo jak na Macu
  };
}

// --- zamykanie Kamila -------------------------------------------------------------------------------------------------
// Tyle Kamil ma na dokończenie zapisu i posprzątanie; sam kończy najpóźniej po ZAPIS_S (src/openkamil/zamykanie.py).
// Mniej niż 5 sekund, które Windows daje programowi przy wyłączaniu i wylogowaniu.
const ZAPIS_MS = 4500;
const SILA_MS = 5000;

const dziala = (pid) => {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
};

/** Czeka bez oddawania sterowania: przy wyłączaniu Windowsa aplikacja znika zaraz po powrocie z obsługi zdarzenia. */
function skonczyl(pid, ms, zyje) {
  const zegar = new Int32Array(new SharedArrayBuffer(4));
  for (const koniec = Date.now() + ms; zyje(pid); Atomics.wait(zegar, 0, 0, 25)) if (Date.now() >= koniec) return false;
  return true;
}

/**
 * Kończy Kamila i jego programy, a okna, które otworzył człowiekowi (Excel, przeglądarka), zostawia. Najpierw prośba:
 * zamknięte wejście mówi Kamilowi, żeby dokończył zapis i posprzątał po sobie. Gdy nie zdąży, robi to z zewnątrz `pomoc`
 * ([program, ...argumenty], dalej idzie numer Kamila), a bez niej kończymy samego Kamila. Czekamy, aż zniknie: jego
 * programy trzymają pliki aplikacji i instalator nowej wersji nie mógłby ich podmienić.
 */
function zamknijDrzewo(proces, { pomoc, env = srodowisko(), uruchom = spawnSync, zyje = dziala, zapisMs = ZAPIS_MS } = {}) {
  if (!proces?.pid || proces.exitCode !== null || proces.signalCode !== null || proces.zamkniety) return;
  proces.zamkniety = true; // koniec z zewnątrz wygląda jak awaria: main.js po tym znaku wie, że to my
  if (proces.stdin) {
    proces.stdin.destroy();
    if (skonczyl(proces.pid, zapisMs, zyje)) return;
  }
  const w = pomoc && uruchom(pomoc[0], [...pomoc.slice(1), String(proces.pid)], { env, windowsHide: true, timeout: SILA_MS, stdio: 'ignore' });
  if (!w || w.error || w.status !== 0) proces.kill();
}

// --- foldery ----------------------------------------------------------------------------------------------------------
const w32 = path.win32;
const bezKonca = (f) => {
  const p = w32.normalize(f);
  return p.length > w32.parse(p).root.length ? p.replace(/\\+$/, '') : p;
};
const klucz = (f) => bezKonca(f).toLocaleLowerCase('en-US');
/** Ten sam folder: Windows nie patrzy na wielkość liter ani na ukośnik na końcu. */
const tenSam = (a, b) => klucz(a) === klucz(b);
const wewnatrz = (f, katalog) => tenSam(f, katalog) || klucz(f).startsWith(klucz(katalog).replace(/\\*$/, '\\'));

/** Lista bez powtórzeń, z zachowaniem kolejności i zapisu człowieka. */
const bezPowtorzen = (lista) => lista.filter((f, i) => lista.findIndex((g) => tenSam(f, g)) === i).map(bezKonca);

/** Folder domowy i te z Pulpitu, Dokumentów i Pobranych, które leżą poza nim (OneDrive albo inny dysk). */
const domyslneFoldery = (dom, znane) => bezPowtorzen([dom, ...znane.filter((f) => f && w32.isAbsolute(f) && !wewnatrz(f, dom))]);

/** Cały dysk systemowy, Windows, programy i konta innych osób: tego się nie udostępnia, nawet przez pomyłkę. */
function zakazanyFolder(f, env = process.env, dom = os.homedir()) {
  const dysk = env.SystemDrive || env.SYSTEMDRIVE || 'C:';
  if (tenSam(f, `${dysk}\\`)) return true;
  // Folder publiczny leży obok kont, także gdy firma trzyma je na innym dysku.
  const publiczny = env.PUBLIC || `${dysk}\\Users\\Public`;
  const konta = [`${dysk}\\Users`, w32.dirname(publiczny)].filter((k) => w32.parse(k).root !== k);
  if (konta.some((k) => wewnatrz(f, k)) && ![dom, publiczny].some((d) => wewnatrz(f, d))) return true;
  const systemowe = ['SystemRoot', 'ProgramFiles', 'ProgramFiles(x86)', 'ProgramW6432', 'ProgramData'].map((k) => env[k] || env[k.toUpperCase()]);
  return [`${dysk}\\Windows`, `${dysk}\\Program Files`, `${dysk}\\Program Files (x86)`, `${dysk}\\ProgramData`, ...systemowe]
    .some((s) => s && wewnatrz(f, s));
}

/**
 * Pozycja „Pliki na komputerze” w menu ikony. `foldery`: to, co udostępnione, `zapisz(lista)`: nowa lista,
 * `okienka`: { pytaj(opcje) → numer, wybierz(opcje) → [ścieżki], blad(tytul, tekst) }, `odswiez`: menu od nowa.
 */
function menuPlikow({ dom, znane = [], foldery, zapisz, okienka, odswiez = () => {}, t, env = process.env }) {
  const domowe = domyslneFoldery(dom, znane);
  const szeroki = foldery.some((f) => tenSam(f, dom));
  const osobne = foldery.filter((f) => !tenSam(f, dom));
  const nowa = (lista) => zapisz(bezPowtorzen(lista));
  async function przelaczDom() {
    if (szeroki) return nowa(osobne.filter((f) => !domowe.some((d) => tenSam(d, f))));
    const wybor = await okienka.pytaj({
      type: 'question', title: 'OpenKamil', buttons: [t.anuluj, t.udostepnij], defaultId: 0, cancelId: 0, noLink: true,
      message: t.pytanieDom, detail: `${domowe.join('\n')}\n\n${t.opisDom}`,
    });
    if (wybor === 1) nowa([...domowe, ...osobne]);
    else odswiez();
  }
  async function dodaj() {
    const wybrane = await okienka.wybierz({ title: t.wyborTytul, buttonLabel: t.wyborPrzycisk, properties: ['openDirectory', 'multiSelections'] });
    if (!wybrane.length) return;
    if (wybrane.some((f) => zakazanyFolder(f, env, dom))) okienka.blad(t.tytul, t.zlyFolder);
    else nowa([...foldery, ...wybrane]);
  }
  const widzi = szeroki ? t.widziDom : foldery.length ? t.widzi(foldery.length) : t.nieWidzi;
  return {
    label: t.tytul,
    submenu: [
      { label: widzi, enabled: false },
      { type: 'separator' },
      { label: t.domIPodfoldery, type: 'checkbox', checked: szeroki, click: przelaczDom },
      { label: t.dodaj, click: dodaj },
      { type: 'separator' },
      ...osobne.map((f) => ({
        label: f.replace(/&/g, '&&'), // „&” w menu Windowsa podkreśla literę zamiast się pokazać
        submenu: [{ label: szeroki && wewnatrz(f, dom) ? t.usunOsobna : t.cofnijFolder, click: () => nowa(foldery.filter((k) => !tenSam(k, f))) }],
      })),
      ...(foldery.length ? [{ label: t.cofnijWszystko, click: () => nowa([]) }] : [{ label: t.brak, enabled: false }]),
    ],
  };
}

// --- okno -------------------------------------------------------------------------------------------------------------
/** Laptop Full HD przy powiększeniu 200% ma 960×540 punktów: okno nie może być większe niż miejsce nad paskiem zadań. */
function rozmiarOkna(miejsce, { width, height, minWidth, minHeight }) {
  return {
    width: Math.min(width, miejsce.width),
    height: Math.min(height, miejsce.height),
    minWidth: Math.min(minWidth, miejsce.width),
    minHeight: Math.min(minHeight, miejsce.height),
  };
}

/** „Windows 11 (10.0.26100)”: Windows 11 dalej przedstawia się jako 10, różni go numer kompilacji. */
function nazwaSystemu(wersja) {
  const [glowna, , kompilacja] = String(wersja).split('.').map(Number);
  return `Windows ${glowna === 10 && kompilacja >= 22000 ? 11 : glowna || ''} (${wersja})`;
}

/** Wersja systemu dla stron (Sec-CH-UA-Platform-Version): Chrome na Windowsie podaje wersję UniversalApiContract. */
function wersjaDlaStron(wersja) {
  const k = Number(String(wersja).split('.')[2]);
  if (!k) return null;
  const [, nr] = [[26100, 19], [22621, 15], [22000, 14], [19041, 10], [18362, 8], [17763, 7]].find(([od]) => k >= od) || [0, 7];
  return `${nr}.0.0`;
}

// --- liczba na ikonie ---------------------------------------------------------------------------------------------------
// Windows nie rysuje liczby sam, przyjmuje tylko mały obrazek na rogu ikony na pasku zadań.
const ZNAKI = {
  1: ['..#..', '.##..', '..#..', '..#..', '..#..', '..#..', '.###.'],
  2: ['.###.', '#...#', '....#', '...#.', '..#..', '.#...', '#####'],
  3: ['.###.', '#...#', '....#', '..##.', '....#', '#...#', '.###.'],
  4: ['...#.', '..##.', '.#.#.', '#..#.', '#####', '...#.', '...#.'],
  5: ['#####', '#....', '####.', '....#', '....#', '#...#', '.###.'],
  6: ['..##.', '.#...', '#....', '####.', '#...#', '#...#', '.###.'],
  7: ['#####', '....#', '...#.', '..#..', '.#...', '.#...', '.#...'],
  8: ['.###.', '#...#', '#...#', '.###.', '#...#', '#...#', '.###.'],
  9: ['.###.', '#...#', '#...#', '.####', '....#', '...#.', '.##..'],
  '+': ['.....', '..#..', '..#..', '#####', '..#..', '..#..', '.....'],
};
const BOK = 32;

/** Obrazek 32×32 (BGRA, przezroczystość już wmnożona): czerwone kółko z białą liczbą, od dziesięciu „9+”. */
function obrazekLiczby(ile) {
  const napis = ile > 9 ? '9+' : String(ile);
  const b = Buffer.alloc(BOK * BOK * 4);
  const srodek = (BOK - 1) / 2;
  const punkt = (x, y, [r, g, bl], ile_ = 1) => b.set([bl * ile_, g * ile_, r * ile_, 255 * ile_].map(Math.round), (y * BOK + x) * 4);
  for (let y = 0; y < BOK; y++) {
    for (let x = 0; x < BOK; x++) {
      const pokrycie = Math.min(1, Math.max(0, BOK / 2 - Math.hypot(x - srodek, y - srodek)));
      if (pokrycie) punkt(x, y, [208, 32, 44], pokrycie);
    }
  }
  const skala = napis.length === 1 ? 3 : 2;
  const szer = (napis.length * 6 - 1) * skala;
  const [x0, y0] = [Math.round((BOK - szer) / 2), Math.round((BOK - 7 * skala) / 2)];
  [...napis].forEach((znak, i) =>
    ZNAKI[znak].forEach((wiersz, wy) =>
      [...wiersz].forEach((z, wx) => {
        if (z !== '#') return;
        for (let y = 0; y < skala; y++) for (let x = 0; x < skala; x++) punkt(x0 + (i * 6 + wx) * skala + x, y0 + wy * skala + y, [255, 255, 255]);
      }),
    ),
  );
  return b;
}

/** Liczba na ikonie okna na pasku zadań; `opis` czyta czytnik ekranu. Zero zdejmuje obrazek. */
function pokazLiczbe(okno, ile, opis, nativeImage) {
  if (!okno || okno.isDestroyed()) return;
  okno.setOverlayIcon(ile > 0 ? nativeImage.createFromBitmap(obrazekLiczby(ile), { width: BOK, height: BOK, scaleFactor: 2 }) : null, ile > 0 ? opis : '');
}

// --- czuwanie ---------------------------------------------------------------------------------------------------------
const CO_ILE_CZUWA_MS = 30 * 1000;

/** Komputer nie usypia w środku pracy Kamila (ekran może zgasnąć). Po pracy usypia jak zwykle. */
function czuwanie({ blokada, pracuje, coIleMs = CO_ILE_CZUWA_MS }) {
  let id = null;
  const puls = async () => {
    const p = await pracuje().catch(() => null);
    if (p && id === null) id = blokada.start('prevent-app-suspension');
    if (!p && id !== null) {
      blokada.stop(id);
      id = null;
    }
  };
  setInterval(puls, coIleMs).unref?.();
  return { puls, trwa: () => id !== null };
}

/**
 * Przed „ready”: znak aplikacji (powiadomienia, pasek zadań, autostart), okna bez paska menu i koniec pracy systemu.
 * `koniecSystemu`: wylogowanie, wyłączenie albo restart. Zdarzenie dostaje każde okno, więc wystarczy pierwsze.
 */
function przygotuj({ app, koniecSystemu, znak = app.isPackaged }) {
  if (znak) app.setAppUserModelId(ZNAK_APLIKACJI);
  app.on('browser-window-created', (_e, okno) => {
    // Skróty z menu działają dalej. Bez autoukrywania, bo Alt (także AltGr przy ą i ł) pokazywałby pasek menu.
    okno.setAutoHideMenuBar(false);
    okno.setMenuBarVisibility(false);
    okno.on('session-end', koniecSystemu);
  });
}

/** Strony Ustawień Windowsa dla dyktowania: zgoda na mikrofon i wybór mikrofonu. */
const USTAWIENIA_MIKROFONU = { zgoda: 'ms-settings:privacy-microphone', wejscie: 'ms-settings:sound' };

module.exports = {
  NA_WINDOWS, ZNAK_APLIKACJI, USTAWIENIA_MIKROFONU, srodowisko, zamknijDrzewo, tenSam, wewnatrz, domyslneFoldery, zakazanyFolder, menuPlikow,
  rozmiarOkna, nazwaSystemu, wersjaDlaStron, obrazekLiczby, pokazLiczbe, czuwanie, przygotuj,
};
