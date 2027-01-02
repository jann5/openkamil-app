// Przeglądarka Kamila w aplikacji: ukryte okno z osobnym profilem, w którym Kamil pracuje w tle.
// Człowiek widzi je dopiero wtedy, gdy sam zechce (menu ikony › Przeglądarka Kamila), np. żeby się zalogować.
// Kamil (proces `kamil`) steruje kartami przez lokalny most HTTP: 127.0.0.1, losowy port, klucz tylko w jego środowisku.
// Na stronie działa tylko kilka poleceń DevTools z białej listy. Pobrania idą do Pobrane/Kamil, mikrofon, kamera i schowek
// czekają na „Pozwól” człowieka, a czego strona nie dostanie, o tym Kamil dostaje notatkę z drogą dalej.
'use strict';

const { app, BaseWindow, BrowserWindow, Menu, Notification, WebContentsView, dialog, ipcMain, nativeImage, nativeTheme, powerMonitor, session, shell, systemPreferences, webContents } = require('electron');
const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const sejfy = require('./sejf');
const bezPeku = require('./bez-peku');
const pobrania = require('./pobrania');
const uprawnieniaStron = require('./uprawnienia_stron');
const logowanieOsobne = require('./logowanie_osobne');
const zalogujTutaj = require('./zaloguj-tutaj');
const { zmniejsz } = require('./klatka-dla-telefonu');
const listaStrony = require('./lista-strony');
const logowanieZTelefonu = require('./logowanie-z-telefonu');
const przypiete = require('./przypiete');
const przegladarki = require('./przegladarki');
const pasekPrzegladarek = require('./pasek-przegladarek');
const { schowajOkno } = require('./chowanie');
const oknoWTle = require('./okno-w-tle');
const przejecieOkno = require('./przejecie-okno');
const profilPrzegladarki = require('./profil-przegladarki');
const usypianie = require('./usypianie');
const okienkaStron = require('./okienka-strony');
const { wyslijDoStrony } = require('./miedzy-stronami');
const zrzuty = require('./zrzuty');
const raportProblemu = require('./raport-problemu');
const teksty = require('./teksty-aplikacji');
const { wersjaDlaStron } = require('./windows');

// Napisy dla człowieka idą w języku aplikacji; powody i notatki dla Kamila zostają po polsku (`dlaKamila`).
const napisy = () => teksty.t().przegladarka;
const dlaKamila = teksty.SLOWNIKI.pl.przegladarka;

const { GLOWNA } = przegladarki;
const PASEK = 80; // wysokość paska z kartami i adresem (widać go tylko w pokazanym oknie)
const BANER = 52; // pasek z prośbą do człowieka pod paskiem adresu (przejęcie okna, pobranie pliku, zgoda na kartę)
const SZEROKOSC = 1280;
const WYSOKOSC = 860;
// Polecenia, których potrzebują narzędzia Kamila (openkamil.przegladarka). Nic więcej przez most nie przejdzie.
const METODY = new Set([
  'Runtime.evaluate',
  'Page.navigate',
  'Page.getNavigationHistory',
  'Page.navigateToHistoryEntry',
  'Input.dispatchMouseEvent',
  'Input.insertText',
  'Input.dispatchKeyEvent',
  'Page.captureScreenshot',
  'Page.printToPDF', // karta jako plik do zlecenia; okna drukarki nie ma
  // Strona jak na telefonie, tablecie i w ciemnych kolorach: karta udaje inny ekran, nic poza nią się nie zmienia.
  'Emulation.setDeviceMetricsOverride',
  'Emulation.clearDeviceMetricsOverride',
  'Emulation.setTouchEmulationEnabled',
  'Emulation.setUserAgentOverride',
  'Emulation.setEmulatedMedia',
  'DOM.setFileInputFiles', // plik zlecenia do pola wyboru pliku (np. załącznik maila); sprawdza go plikDoPola
]);
// A4, a gdy strona ma w stylu własny rozmiar kartki (bilet, etykieta), to jej.
const KARTKA = { printBackground: true, pageSize: 'A4', preferCSSPageSize: true };
const PLIKOW_NARAZ = 50;
const NAJDLUZEJ_MS = 60000;

let okno = null;
let naEkran = null; // (kanał, dane) => okno aplikacji na wierzch i prośba do ekranu; daje ją main.js
let pasek = null;
const karty = new Map(); // id -> WebContentsView
let aktywna = null;
let licznik = 0;
let konczymy = false;
const sesje = new Map(); // id przeglądarki -> jej osobna, trwała sesja
const przegladarkaKarty = new WeakMap(); // WebContentsView -> id przeglądarki; karta nigdy jej nie zmienia
let biezaca = GLOWNA; // przeglądarka ostatnio pokazanej karty: w niej człowiek otwiera następną
const ostatniaKarta = new Map(); // id przeglądarki -> karta, którą człowiek oglądał w niej ostatnio
let przypieteStrony = null; // przypiete.utworz(...) po starcie aplikacji (katalog danych)
let pasekNaWierzchu = false; // na ekranie startowym pasek (z Nową kartą) przykrywa pustą kartę
// Gdzie są karty: w oknie przeglądarki, a na Windowsie, gdy go nie widać, w przezroczystym oknie w tle.
const gdzieKarty = oknoWTle.utworz({ BaseWindow, okno: () => okno, widac: () => otwieramy || oknoWidac(), rozmiar: rozmiarOkna, konczymy: () => konczymy });
let otwieramy = false; // okno zaraz się pokaże: karty wracają do niego wcześniej, bez pustej strony na chwilę
let formularzPaska = false; // człowiek dodaje albo zmienia przeglądarkę: pasek na chwilę zajmuje całe okno
const chronionePorty = new Set(); // most i serwer Kamila: strony w przeglądarce Kamila ich nie dotkną

/** Przed „ready”: ukryte okno nie zasypia (liczniki na stronach, rysowanie i zrzuty działają w tle). */
function przygotuj() {
  bezPeku.przelaczniki(app);
  app.commandLine.appendSwitch('disable-renderer-backgrounding');
  app.commandLine.appendSwitch('disable-backgrounding-occluded-windows');
  app.commandLine.appendSwitch('disable-background-timer-throttling');
  // Nowy silnik wyrzuca bez śladu klawisze i kliknięcia, które przyszły przed pierwszym narysowaniem strony, a samo
  // rysowanie wstrzymuje po przejściu na nią. Kamil bywa szybszy, więc hasło czy kliknięcie by przepadło.
  app.commandLine.appendSwitch('allow-pre-commit-input');
  app.commandLine.appendSwitch('disable-features', 'PaintHolding');
}

// Przedstawiamy się jak zwykły Chrome tej samej wersji co silnik: bez „Electron/…” i nazwy aplikacji, z numerem
// skróconym do „156.0.0.0” (pełnego numeru w UA prawdziwy Chrome od dawna nie wysyła). Wersja Chromium i
// navigator.userAgentData zostają prawdziwe, więc strona nie widzi sprzeczności.
function uaJakChrome(ua) {
  const zostaw = new Set(['Mozilla', 'AppleWebKit', 'Chrome', 'Safari', 'Version', 'Mobile']);
  return ua
    .replace(/ ([A-Za-z][\w-]*)\/\S+/g, (calosc, nazwa) => (zostaw.has(nazwa) ? calosc : ''))
    .replace(/(Chrome\/\d+)(?:\.\d+)+/, '$1.0.0.0')
    .trim();
}

// Logowanie Google odrzuca przeglądarki wbudowane w aplikacje, które udają zwykłego Chrome. Tylko tam w nagłówku
// dopisujemy więc, kim jesteśmy („OpenKamil/1.2.3” zaraz po Chrome). Słowa „Electron” nie wysyłamy nigdzie.
const LOGOWANIE_GOOGLE = new Set(['accounts.google.com']);

function logowanieGoogle(adres) {
  try {
    return LOGOWANIE_GOOGLE.has(new URL(adres).hostname.toLowerCase().replace(/\.+$/, ''));
  } catch {
    return false;
  }
}

let uaChrome = null; // ustalany raz, z pierwotnego UA Electrona (potem app.userAgentFallback jest już czysty)
function uaBazowy() {
  if (!uaChrome) uaChrome = uaJakChrome(app.userAgentFallback);
  return uaChrome;
}

/** UA nagłówka dla adresu żądania. W JavaScripcie strona zawsze widzi czysty UA Chrome. */
function uaDla(adres) {
  const ua = uaBazowy();
  return logowanieGoogle(adres) ? ua.replace(/(Chrome\/\S+)/, `$1 OpenKamil/${app.getVersion()}`) : ua;
}

/** Języki do Accept-Language jak w Chrome: najpierw z systemu, przy „pl-PL” zaraz po nim samo „pl”. */
function jezykiPrzegladarki() {
  const zSystemu = (app.getPreferredSystemLanguages?.() || []).filter((j) => /^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$/.test(j));
  const wynik = [];
  for (const j of zSystemu.length ? zSystemu : [app.getLocale() || 'en-US']) {
    for (const k of [j, j.split('-')[0]]) if (!wynik.includes(k)) wynik.push(k);
  }
  return wynik.join(',');
}

// Nagłówki Sec-CH-UA (dane o przeglądarce). Electron ich nie wysyła, a zwykły Chrome tak, więc ich brak zdradza
// aplikację. Marki liczymy tak jak Chromium (ta sama „marka-zmyłka” GREASE co w navigator.userAgentData).
const ZMYLKA_ZNAKI = [' ', '(', ':', '-', '.', '/', ')', ';', '=', '?', '_'];
const ZMYLKA_WERSJE = ['8', '99', '24'];

function markiNaglowek(wersja, pelna) {
  const glowna = Number.parseInt(wersja, 10);
  const z = ZMYLKA_WERSJE[glowna % ZMYLKA_WERSJE.length];
  const nazwa = `Not${ZMYLKA_ZNAKI[glowna % ZMYLKA_ZNAKI.length]}A${ZMYLKA_ZNAKI[(glowna + 1) % ZMYLKA_ZNAKI.length]}Brand`;
  const zmylka = `"${nazwa}";v="${pelna ? `${z}.0.0.0` : z}"`;
  const chromium = `"Chromium";v="${pelna ? wersja : glowna}"`;
  return glowna % 2 === 0 ? `${zmylka}, ${chromium}` : `${chromium}, ${zmylka}`;
}

const nazwaSystemu = () => ({ darwin: 'macOS', win32: 'Windows' })[process.platform] || 'Linux';

function podstawoweWskazowki() {
  return {
    'Sec-CH-UA': markiNaglowek(process.versions.chrome, false),
    'Sec-CH-UA-Mobile': '?0',
    'Sec-CH-UA-Platform': `"${nazwaSystemu()}"`,
  };
}

/** Szczegóły, które strona dostaje tylko wtedy, gdy sama o nie poprosi (nagłówek Accept-CH). */
function szczegoloweWskazowki() {
  const w = {
    'Sec-CH-UA-Full-Version-List': markiNaglowek(process.versions.chrome, true),
    'Sec-CH-UA-Full-Version': `"${process.versions.chrome}"`,
    'Sec-CH-UA-Model': '""',
    'Sec-CH-UA-WoW64': '?0',
    'Sec-CH-UA-Form-Factors': '"Desktop"',
  };
  const arch = { arm64: 'arm', x64: 'x86' }[process.arch];
  if (arch) {
    w['Sec-CH-UA-Arch'] = `"${arch}"`;
    w['Sec-CH-UA-Bitness'] = '"64"';
  }
  const m = /^(\d+)(?:\.(\d+))?(?:\.(\d+))?/.exec(process.getSystemVersion?.() || '');
  if (process.platform === 'darwin' && m) w['Sec-CH-UA-Platform-Version'] = `"${m[1]}.${m[2] || 0}.${m[3] || 0}"`;
  if (process.platform === 'win32' && m) w['Sec-CH-UA-Platform-Version'] = `"${wersjaDlaStron(m[0]) || ''}"`;
  if (process.platform === 'linux') w['Sec-CH-UA-Platform-Version'] = '""';
  return w;
}

// O które szczegóły poprosiła dana strona (Accept-CH w odpowiedzi). Pamiętamy ostatnie 500 stron.
const prosbyOWskazowki = new Map();

function zapiszProsbe(adres, naglowki) {
  let zrodlo;
  try {
    zrodlo = new URL(adres).origin;
  } catch {
    return;
  }
  const wpis = Object.entries(naglowki || {}).find(([k]) => k.toLowerCase() === 'accept-ch');
  if (!wpis) return;
  const nazwy = [].concat(wpis[1]).flatMap((v) => String(v).split(',')).map((n) => n.trim().toLowerCase()).filter(Boolean);
  prosbyOWskazowki.delete(zrodlo);
  if (!nazwy.length) return;
  prosbyOWskazowki.set(zrodlo, new Set(nazwy));
  if (prosbyOWskazowki.size > 500) prosbyOWskazowki.delete(prosbyOWskazowki.keys().next().value);
}

function bezpieczne(adres) {
  try {
    const u = new URL(adres);
    return u.protocol === 'https:' || (u.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(u.hostname));
  } catch {
    return false;
  }
}

function zrodloAdresu(adres) {
  try {
    return new URL(adres).origin;
  } catch {
    return null;
  }
}

/** Nagłówki żądania z przeglądarki Kamila: UA zależny od adresu i dane o przeglądarce jak w Chrome. `uaWidoku`: karta
 *  udaje telefon albo tablet, więc serwis ma dostać to samo, co widzi jego skrypt. */
function naglowkiZadania(adres, strona, naglowki, uaWidoku = '') {
  const wynik = {};
  const naTelefon = Boolean(uaWidoku) && !logowanieGoogle(adres);
  for (const [k, v] of Object.entries(naglowki)) if (k.toLowerCase() !== 'user-agent') wynik[k] = v;
  wynik['User-Agent'] = naTelefon ? uaWidoku : uaDla(adres);
  if (!bezpieczne(adres)) return wynik;
  if (naTelefon) {
    for (const k of Object.keys(wynik)) if (/^sec-ch-ua(-mobile|-platform)?$/i.test(k)) delete wynik[k];
    return {
      ...wynik,
      'Sec-CH-UA': markiNaglowek(process.versions.chrome, false),
      'Sec-CH-UA-Mobile': / Mobile /.test(uaWidoku) ? '?1' : '?0',
      'Sec-CH-UA-Platform': '"Android"',
    };
  }
  const zrodlo = zrodloAdresu(adres);
  const prosba = zrodlo && zrodlo === zrodloAdresu(strona) ? prosbyOWskazowki.get(zrodlo) : null;
  const dodaj = { ...podstawoweWskazowki() };
  if (prosba) {
    for (const [k, v] of Object.entries(szczegoloweWskazowki())) if (prosba.has(k.toLowerCase())) dodaj[k] = v;
  }
  const juz = new Set(Object.keys(wynik).map((k) => k.toLowerCase()));
  for (const [k, v] of Object.entries(dodaj)) if (!juz.has(k.toLowerCase())) wynik[k] = v;
  return wynik;
}

let listaPrzegladarek = null;
/** Lista przeglądarek (przegladarki.js) z katalogu danych aplikacji. */
function lista() {
  if (!listaPrzegladarek) listaPrzegladarek = przegladarki.utworz({ katalog: app.getPath('userData') });
  return listaPrzegladarek;
}

sejfy.ustawPrzegladarki(() => lista().lista().map(({ id, nazwa, kolor }) => ({ id, nazwa, kolor })));

/** Ciasteczka na dysk kilka sekund po zmianie: logowanie przetrwa też zamknięcie na siłę albo brak prądu. */
function zapisujCiasteczka(s) {
  let zegar = null;
  s.cookies.on('changed', () => {
    if (zegar) return;
    zegar = setTimeout(() => {
      zegar = null;
      s.cookies.flushStore().catch(() => {});
    }, 3000);
    zegar.unref?.();
  });
}

/** Sesja jednej przeglądarki, dla każdej tak samo ustawiona. Nieznana przeglądarka to błąd, nigdy inna sesja. */
function sesja(id = GLOWNA) {
  lista().znajdz(id);
  if (sesje.has(id)) return sesje.get(id);
  const ua = uaBazowy();
  // Okna otwierane przez strony biorą UA aplikacji, nie sesji: czyścimy więc oba.
  app.userAgentFallback = ua;
  const s = session.fromPartition(przegladarki.partycja(id));
  s.setUserAgent(ua, jezykiPrzegladarki());
  // Skrypt przed skryptami każdej strony (i okienka otwartego przez stronę): wygląda jak w zwykłym Chrome.
  const skrypty = s.getPreloadScripts();
  for (const [type, plik] of [
    ['frame', 'strona_preload.js'],
    ['service-worker', 'strona_sw_preload.js'],
  ]) {
    const filePath = path.join(__dirname, plik);
    if (!skrypty.some((x) => x.type === type && x.filePath === filePath)) s.registerPreloadScript({ type, filePath });
  }
  // Pobrania: od razu do Pobrane/Kamil, a zamówione przez przegladarka_pobierz prosto do plików zlecenia (pobrania.js).
  s.on('will-download', (_e, item, wc) => {
    const idK = wc && !wc.isDestroyed() ? idKarty(wc) : null;
    pobieranie().przyjmij(item, idK, wc && !wc.isDestroyed() ? wc.getURL() : '', zamowienieDla(idK, item));
    wyslijStan();
  });
  // Uprawnienia: drobne od razu, mikrofon, kamera, schowek i położenie za „Pozwól” w pasku, reszta z notatką (uprawnienia_stron.js).
  s.setPermissionRequestHandler((wc, uprawnienie, odpowiedz, szczegoly) => {
    const idK = wc && !wc.isDestroyed() ? idKarty(wc) : null;
    if (uprawnienie === 'openExternal') {
      if (idK && szczegoly?.externalURL) obcyAdres(idK, szczegoly.externalURL, false);
      return odpowiedz(false); // obcyAdres sam zapyta człowieka i otworzy aplikację
    }
    uprawnienia().obsluz(idK, wc && !wc.isDestroyed() ? wc.getURL() : '', uprawnienie, szczegoly, odpowiedz);
  });
  s.webRequest.onBeforeRequest({ urls: ['*://127.0.0.1/*', '*://localhost/*', '*://[::1]/*'] }, (d, odpowiedz) => {
    let port = 0;
    try {
      port = Number(new URL(d.url).port);
    } catch {
      /* zły adres: przepuszczamy, przeglądarka sama go odrzuci */
    }
    odpowiedz({ cancel: chronionePorty.has(port) });
  });
  s.webRequest.onBeforeSendHeaders({ urls: ['http://*/*', 'https://*/*'] }, (d, odpowiedz) => {
    const wc = d.webContents && !d.webContents.isDestroyed() ? d.webContents : null;
    const strona = d.resourceType === 'mainFrame' ? d.url : wc?.getURL() || '';
    if (wc && d.resourceType === 'mainFrame') wc.__wyslanyFormularz = d.method !== 'GET';
    odpowiedz({ requestHeaders: naglowkiZadania(d.url, strona, d.requestHeaders, wc?.__uaWidoku) });
  });
  s.webRequest.onHeadersReceived({ urls: ['http://*/*', 'https://*/*'] }, (d, odpowiedz) => {
    if (d.resourceType === 'mainFrame') zapiszProsbe(d.url, d.responseHeaders);
    odpowiedz({});
  });
  zapisujCiasteczka(s);
  sesje.set(id, s);
  return s;
}

const PREFERENCJE_STRONY = {
  contextIsolation: true,
  sandbox: true,
  nodeIntegration: false,
  backgroundThrottling: false,
  spellcheck: false,
};

// Kolor paska (jasny albo ciemny jak system): bez błysku przed narysowaniem paska i Nowej karty i przy powiększaniu okna.
const tloOkna = () => (nativeTheme.shouldUseDarkColors ? '#182040' : '#f3f6fc');
nativeTheme?.on('updated', () => okno && !okno.isDestroyed() && okno.setBackgroundColor(tloOkna()));

function oknoPrzegladarki() {
  if (okno && !okno.isDestroyed()) return okno;
  okno = new BrowserWindow({
    width: SZEROKOSC,
    height: WYSOKOSC + PASEK,
    minWidth: 720,
    minHeight: 480,
    show: false,
    paintWhenInitiallyHidden: true,
    title: napisy().okno,
    backgroundColor: tloOkna(),
    // Na Macu karty siedzą w pasku tytułu, obok świateł okna (pasek.html zostawia im miejsce).
    ...(process.platform === 'darwin' ? { titleBarStyle: 'hiddenInset', trafficLightPosition: { x: 14, y: 13 } } : {}),
    webPreferences: { ...PREFERENCJE_STRONY },
  });
  okno.on('page-title-updated', (e) => e.preventDefault());
  // Zamknięcie tylko chowa okno: karty i zalogowania zostają, Kamil pracuje dalej w tle.
  okno.on('close', (e) => {
    if (!konczymy) {
      e.preventDefault();
      schowajOkno(okno); // z pełnego ekranu najpierw wychodzi, inaczej Mac zostawia czarny ekran
    }
  });
  okno.on('closed', () => {
    clearInterval(zegarPodpowiedzi);
    okno = null;
    pasek = null;
    podp = null;
    podpWidac = false;
  });
  okno.on('resize', ulozWidoki);
  // Najpierw karty, potem reszta: poniższe odczytują strony, które mają się już rysować we właściwym oknie.
  // Zminimalizowane okno wraca na Windowsie jako „restore” albo od razu pełny ekran czy zmaksymalizowane.
  const wrocilo = ['show', 'restore', 'enter-full-screen', 'leave-full-screen', 'maximize', 'unmaximize'];
  for (const zd of [...wrocilo, 'hide', 'minimize']) okno.on(zd, przeniesKarty);
  for (const zd of wrocilo) okno.on(zd, () => oknoWidac() && aktywna && obudz(aktywna));
  for (const zd of ['hide', 'minimize']) okno.on(zd, () => uzyj(aktywna));
  okno.on('hide', () => schowajPodpowiedz());
  okno.on('minimize', () => schowajPodpowiedz());
  for (const zd of [...wrocilo, 'hide', 'minimize']) okno.on(zd, wyslijStan);
  pasek = new WebContentsView({
    webPreferences: { ...PREFERENCJE_STRONY, preload: path.join(__dirname, 'pasek_preload.js') },
  });
  pasek.setBackgroundColor('#00000000'); // pod formularzem nad stroną widać przyciemnioną stronę, a nie puste tło
  formularzPaska = false;
  pasek.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  pasek.webContents.on('will-navigate', (e) => e.preventDefault());
  pasek.webContents.on('did-finish-load', () => {
    wyslijPrzypiete();
    wyslijStan();
  });
  // OPENKAMIL_LAPKA=dol|bok: układ łapki na Nowej karcie (do zrzutów; człowiek zmienia go przyciskiem w rogu).
  const lapka = ['dol', 'znak'].includes(process.env.OPENKAMIL_LAPKA) ? { lapka: process.env.OPENKAMIL_LAPKA } : {};
  pasek.webContents.loadFile(path.join(__dirname, 'pasek.html'), { query: { jezyk: teksty.jezyk(), ...lapka } });
  okno.contentView.addChildView(pasek);
  utworzPodpowiedz();
  pasekNaWierzchu = false; // okienko haseł doszło nad pasek; na starcie ulozWidoki przeniesie pasek na wierzch
  ulozWidoki();
  return okno;
}

const zwyklyAdres = (adres) => /^https?:\/\//i.test(adres || '');
const pustyAdres = (adres) => !adres || adres === 'about:blank';

/** Ekran startowy („Nowa karta”): aktywna karta jest pusta i nic się w niej nie ładuje (albo kart nie ma wcale). */
function naStarcie() {
  const v = karty.get(aktywna);
  if (!v || v.webContents.isDestroyed()) return true;
  return pustyAdres(v.webContents.getURL()) && !v.webContents.isLoading();
}

/** Rozmiar wnętrza okna. Zminimalizowane na Windowsie ma rozmiar ikony, więc wtedy liczy się ostatni prawdziwy. */
let ostatniRozmiar = null;
function rozmiarOkna() {
  if (!ostatniRozmiar || !okno.isMinimized()) ostatniRozmiar = okno.getContentSize();
  return ostatniRozmiar;
}

function ulozWidoki() {
  if (!okno || okno.isDestroyed()) return;
  const [w, h] = rozmiarOkna();
  const g = wysokoscPaska();
  const start = naStarcie();
  // Na starcie pasek zajmuje całe okno i leży nad pustą kartą (karta zostaje w oknie, więc Kamil może jej dalej używać).
  const cale = start || formularzPaska;
  pasek?.setBounds({ x: 0, y: 0, width: w, height: cale ? h : g });
  if (cale && pasek && !pasekNaWierzchu) {
    okno.contentView.addChildView(pasek); // ponowne dodanie przenosi widok na wierzch
    pasekNaWierzchu = true;
  }
  karty.get(aktywna)?.setBounds({ x: 0, y: g, width: w, height: Math.max(0, h - g) });
  gdzieKarty.uloz();
}

/** Karty tam, gdzie system je teraz rysuje; aktywna na wierzchu pozostałych. */
function przeniesKarty() {
  const v = karty.get(aktywna);
  gdzieKarty.przenies([...[...karty.values()].filter((k) => k !== v), ...(v ? [v] : [])]);
  ulozWidoki();
}

function opisKarty(id, v) {
  const wc = v.webContents;
  const spi = wc.isCrashed();
  return { id, tytul: wc.getTitle() || '', adres: wc.getURL() || '', laduje: !spi && wc.isLoading(), wDrodze: !spi && wc.__wDrodze === true, spi, przegladarka: przegladarkaKarty.get(v) };
}

function listaKart() {
  return [...karty].filter(([, v]) => !v.webContents.isDestroyed()).map(([id, v]) => opisKarty(id, v));
}

/** Stan dla paska w pokazanym oknie: karty, adres, wstecz/dalej. */
// „Kamil działa…” w pasku: przez chwilę po każdym poleceniu Kamila na stronie.
let kamilPracuje = false;
let kamilCzasomierz = null;
function kamilCos() {
  clearTimeout(kamilCzasomierz);
  kamilCzasomierz = setTimeout(() => {
    kamilPracuje = false;
    wyslijStan();
  }, 4000);
  if (!kamilPracuje) {
    kamilPracuje = true;
    wyslijStan();
  }
}

function wyslijStan() {
  if (!pasek || pasek.webContents.isDestroyed()) return;
  ulozWidoki();
  const v = karty.get(aktywna);
  const h = v?.webContents.navigationHistory;
  const adres = v ? v.webContents.getURL() : '';
  pasek.webContents.send('stan', {
    jezyk: teksty.jezyk(),
    przegladarki: lista().lista(),
    przegladarka: biezaca,
    barwy: przegladarki.BARWY,
    karty: listaKart(),
    aktywna,
    adres: v ? v.webContents.getURL() : '',
    wstecz: Boolean(h?.canGoBack()),
    dalej: Boolean(h?.canGoForward()),
    laduje: Boolean(v?.webContents.isLoading()),
    kamil: kamilPracuje,
    prosba: opisProsby(prosbaDlaWidoku()),
    prosbInnych: Math.max(0, prosbyOkna.size - 1),
    start: naStarcie(),
    widoczne: Boolean(okno && !okno.isDestroyed() && okno.isVisible() && !okno.isMinimized()),
    przypieta: Boolean(przypieteStrony && zwyklyAdres(adres) && przypieteStrony.czyPrzypieta(adres)),
  });
  if (okno && !okno.isDestroyed()) {
    const tytul = v && v.webContents.getURL() !== 'about:blank' ? v.webContents.getTitle() : '';
    okno.setTitle(tytul ? napisy().oknoZe(tytul) : napisy().okno);
  }
}

// --- prośby do człowieka w pasku -----------------------------------------------------------------------------------
// Pod paskiem adresu: „Kamil prosi: zaloguj się…”, „Strona chce zapisać plik…”, „Zgoda na kartę…”. Człowiek klika jeden
// przycisk. Pokazujemy jedną naraz: najpierw tę z widocznej karty, potem pozostałe.
const prosbyOkna = new Map(); // id -> { id, karta, rodzaj, tytul, opis, pole?, przyciski: [{ id, etykieta, glowny }], wybierz(id, tekst z pola) }
let licznikProsb = 0;

function dodajProsbe(p) {
  const id = `p${++licznikProsb}`;
  prosbyOkna.set(id, { ...p, id });
  odswiezPasek();
  return id;
}

function usunProsbe(id) {
  if (id && prosbyOkna.delete(id)) odswiezPasek();
}

function prosbaDlaWidoku() {
  const wszystkie = [...prosbyOkna.values()];
  return wszystkie.find((p) => p.karta === aktywna) || wszystkie[0] || null;
}

function opisProsby(p) {
  if (!p) return null;
  const naInnej = p.karta && p.karta !== aktywna && karty.has(p.karta);
  return { id: p.id, rodzaj: p.rodzaj, tytul: p.tytul, opis: p.opis || '', pole: p.pole ?? null, przyciski: p.przyciski, naInnej };
}

const wysokoscPaska = () => PASEK + (prosbyOkna.size ? BANER : 0);

function odswiezPasek() {
  ulozWidoki();
  if (podpWidac && podpOstatnie) ustawPodpowiedz(podpOstatnie);
  wyslijStan();
}

// --- okienka stron (alert, confirm, prompt, „opuścić stronę?”) -----------------------------------------------------
// Kto otworzył okienko, ten na nie odpowiada: człowiek w zwykłym okienku systemowym, a Kamil przez most (okienka-strony.js).
const RUCH_KAMILA_MS = 5000;
const ruchyKamila = new Map(); // karta -> kiedy Kamil ostatnio na niej klikał, pisał albo wchodził pod adres (ms)
const okienka = okienkaStron.utworz({
  czlowiekPrzy: (id) =>
    oknoWidac() && aktywna === id && (Boolean(przejecieKarty(id)) || Date.now() - (ruchyKamila.get(id) || 0) > RUCH_KAMILA_MS),
  przejeta: (id) => Boolean(przejecieKarty(id)),
  prosba: (karta, o, odpowiedz) => {
    const n = napisy().prosby;
    const wyjscie = o.typ === 'wyjscie';
    return dodajProsbe({
      karta,
      rodzaj: 'okienko',
      tytul: wyjscie ? n.opuscic : o.tekst || n.stronaPyta(o.strona || n.strona),
      opis: wyjscie ? n.opuscicOpis : n.stronaPyta(o.strona || n.strona),
      przyciski: [
        { id: 'nie', etykieta: wyjscie ? n.zostan : napisy().anuluj },
        { id: 'tak', etykieta: wyjscie ? n.wyjdz : 'OK', glowny: true },
      ],
      pole: o.typ === 'pole' ? o.domyslny : null,
      wybierz: (p, tekst) => odpowiedz(p === 'tak', tekst),
    });
  },
  koniecProsby: usunProsbe,
  wyjsc: () => {
    const n = napisy().prosby;
    const przyciski = { type: 'question', buttons: [n.wyjdz, n.zostan], defaultId: 0, cancelId: 1 };
    return dialog.showMessageBoxSync(okno, { ...przyciski, message: n.opuscic, detail: n.opuscicOpis }) === 0;
  },
});

// --- przejęcie okna: Kamil prosi człowieka o pomoc i czeka ------------------------------------------------------------
// Kamil mówi, czemu prosi (passkey, captcha, SMS…). Do końca przejęcia jego narzędzia nie klikają i nie piszą na tej
// karcie (i nie przełączają kart), żeby nie przeszkadzać człowiekowi. Koniec: „Gotowe” albo „Anuluj” w pasku albo na czacie,
// albo po 10 minutach. Okno wyciągnięte na ekran przez prośbę Kamila po końcu znika (przejecie-okno.js).
const PRZEJECIE_MS = 10 * 60 * 1000;
const przejecia = new Map(); // id -> { id, karta, powod, opis, stan, do, koniec, prosba, zegar }

/** Człowiek nie dotykał komputera od 5 minut albo ekran jest zablokowany: okna wtedy nie wyciągamy na wierzch. */
function nieobecny() {
  if (process.argv.includes('--obecny')) return false; // testy: człowiek „przy komputerze”
  try {
    return ['idle', 'locked'].includes(powerMonitor.getSystemIdleState(300));
  } catch {
    return false;
  }
}

const trwajace = () => [...przejecia.values()].filter((p) => p.stan === 'czeka');
const przejecieKarty = (id) => trwajace().find((p) => p.karta === id) || null;
const oknoWidac = () => Boolean(okno && !okno.isDestroyed() && okno.isVisible() && !okno.isMinimized());

// Okno wyciągnięte na ekran przez prośbę Kamila znika po końcu przejęcia (zasady w przejecie-okno.js).
let dockUkrytyPrzedPrzejeciem = false;
const oknoPrzejec = przejecieOkno.utworz({
  widac: oknoWidac,
  skupione: () => Boolean(okno && !okno.isDestroyed() && okno.isFocused()),
  schowaj: schowajPoPrzejeciu,
});

function schowajPoPrzejeciu() {
  if (oknoHttp && !oknoHttp.win.isDestroyed()) oknoHttp.win.close();
  if (okno && !okno.isDestroyed()) okno.hide();
  // Kamil pracował w tle bez ikony w Docku: wraca do tła, chyba że na ekranie jest inne okno aplikacji.
  if (process.platform === 'darwin' && dockUkrytyPrzedPrzejeciem && !BrowserWindow.getAllWindows().some((w) => w.isVisible())) {
    app.dock.hide();
  }
  dockUkrytyPrzedPrzejeciem = false;
}

/** Kończy przejęcie. `zostawOkno`: kończy je sam człowiek w oknie (zamknął kartę), więc okna nie chowamy. */
function zakonczPrzejecie(p, stan, { zostawOkno = false } = {}) {
  if (!p || p.stan !== 'czeka') return false;
  p.stan = stan;
  p.koniec = Date.now();
  clearTimeout(p.zegar);
  usunProsbe(p.prosba);
  setTimeout(() => zTelefonu.oddajKarte(p.karta).catch(() => {}), 0); // hasło z telefonu nie zostaje w polu strony
  // „Anuluj” i wygaśnięcie zamykają też osobne okno logowania tej karty (po „Gotowe” zostaje, żeby dokończyć w nim).
  if (stan !== 'zrobione' && logowanieTrwa?.karta === p.karta) logowanieTrwa.okienko.zamknij();
  return oknoPrzejec.koniec(stan, trwajace().length > 0, zostawOkno);
}

function przyciskiPrzejecia(powod) {
  const p = [];
  if (powod === 'logowanie_zablokowane' || powod === 'logowanie') p.push({ id: 'osobno', etykieta: napisy().prosby.osobno });
  if (powod === 'http') p.push({ id: 'http', etykieta: napisy().prosby.wpiszLogin, glowny: true });
  p.push({ id: 'zrobione', etykieta: napisy().prosby.gotowe, glowny: powod !== 'http' }, { id: 'anulowane', etykieta: napisy().anuluj });
  return p;
}

function zacznijPrzejecie({ karta, powod, opis, pokazOkno }) {
  const id0 = karta && karty.has(karta) ? karta : aktywna;
  if (!id0) throw new Error('nie ma karty, na której człowiek mógłby pomóc');
  let pw = Object.hasOwn(dlaKamila.prosby.powody, powod) ? powod : 'inne';
  // Strona pyta w okienku systemowym: wtedy pomoc dotyczy tego okienka (pasek ma przycisk „Wpisz login i hasło”).
  const h = httpKarty.get(id0);
  if (h && ['logowanie', 'inne', 'http'].includes(pw)) {
    pw = 'http';
    usunProsbe(h.prosba);
    h.prosba = null;
  }
  const tekst = String(opis || '').replace(/\s+/g, ' ').trim().slice(0, 300);
  let p = przejecieKarty(id0);
  if (p) {
    // Kamil prosi znowu o tę samą kartę: zostaje jedno przejęcie, z nowym powodem i opisem.
    usunProsbe(p.prosba);
    Object.assign(p, { powod: pw, opis: tekst });
    clearTimeout(p.zegar);
  } else {
    // Zapamiętujemy, czy okno było już na ekranie (wtedy otworzył je człowiek i po końcu zostaje).
    const innychTrwa = trwajace().length > 0;
    if (!innychTrwa) dockUkrytyPrzedPrzejeciem = process.platform === 'darwin' && !app.dock.isVisible();
    oknoPrzejec.poczatek(innychTrwa);
    // Numer losowy, nie kolejny: karta na czacie sprzed ponownego uruchomienia nie może zamknąć nowej prośby.
    uzylCzlowiek(id0);
    p = { id: `j${crypto.randomBytes(6).toString('hex')}`, karta: id0, powod: pw, opis: tekst, stan: 'czeka', koniec: 0 };
    przejecia.set(p.id, p);
  }
  p.do = Date.now() + PRZEJECIE_MS;
  p.zegar = setTimeout(() => zakonczPrzejecie(p, 'wygaslo'), PRZEJECIE_MS);
  p.prosba = dodajProsbe({
    karta: id0,
    rodzaj: 'przejecie',
    tytul: napisy().prosby.kamil(napisy().prosby.powody[pw]),
    opis: tekst,
    przyciski: przyciskiPrzejecia(pw),
    wybierz: (przycisk) => {
      if (przycisk === 'osobno') return zalogujWOsobnymOknie(p.karta).catch(() => {});
      if (przycisk === 'http') return otworzOkienkoHttp(p.karta);
      zakonczPrzejecie(p, przycisk === 'zrobione' ? 'zrobione' : 'anulowane');
    },
  });
  // Stare, zakończone przejęcia znikają (Kamil pyta o stan tylko świeżych).
  for (const [k, s] of przejecia) if (s.stan !== 'czeka' && Date.now() - s.koniec > 30 * 60 * 1000) przejecia.delete(k);
  const brak = nieobecny();
  if (pokazOkno && !brak) {
    wstrzymane.delete(id0);
    pokaz(id0);
    if (pw === 'logowanie_zablokowane') zalogujWOsobnymOknie(id0).catch(() => {});
    if (pw === 'http') otworzOkienkoHttp(id0);
  }
  return { id: p.id, karta: id0, pokazano: Boolean(pokazOkno && !brak), nieobecny: brak };
}

const opisPrzejecia = (p) => ({ id: p.id, karta: p.karta, powod: p.powod, stan: p.stan, koniec: p.koniec });

/** Czemu Kamil nie może teraz tego zrobić (człowiek ma okno). Null: może. */
function blokadaPrzejecia(trasa, d) {
  const teraz = trwajace();
  const karta = typeof d.karta === 'string' ? d.karta : null;
  // Człowiek wpisał tu hasło z telefonu: do zniknięcia pól Kamil nie czyta tej karty. Po końcu prośby może z niej wyjść.
  const zamknieta = karta && /^POST \/(cdp|pobierz|sejf\/(wpisz|zaloguj|karta-wpisz|http))$/.test(trasa) ? zTelefonu.blokada(karta) : null;
  if (zamknieta && (przejecieKarty(karta) || d.metoda !== 'Page.navigate')) return zamknieta;
  if (!teraz.length) return null;
  const jej = karta ? przejecieKarty(karta) : null;
  const powod = (p) => `człowiek ma teraz to okno (${dlaKamila.prosby.powody[p.powod]}). Nie klikaj i nie pisz tam; poczekaj na niego narzędziem przegladarka_czekaj_na_czlowieka`;
  if (trasa === 'POST /cdp') {
    // Czytać i robić zrzut tej karty wolno (nic na niej nie zmienia; podgląd dla człowieka robi to samo).
    // Przewijanie, wybór z listy i przeniesienie kursora też idą przez Runtime.evaluate: Kamil oznacza je `rusza`.
    if (jej && (d.rusza === true || !['Runtime.evaluate', 'Page.captureScreenshot'].includes(String(d.metoda)))) return powod(jej);
    // Klik albo zrzut na innej karcie przełączyłby kartę, którą człowiek właśnie ogląda.
    const przelaczy = String(d.metoda).startsWith('Input.') || d.metoda === 'Page.captureScreenshot';
    if (przelaczy && karta !== aktywna && teraz.some((p) => p.karta === aktywna)) return powod(teraz[0]);
    return null;
  }
  if (trasa === 'POST /przelacz') return powod(teraz[0]);
  if (trasa === 'POST /zamknij-karte') return jej ? powod(jej) : null;
  // Prośba dotyczy jednej przeglądarki: w pozostałych Kamil dalej otwiera strony (w tle, patrz nowaKarta).
  // Usunięcie zamyka karty tej przeglądarki, więc także tę, w której człowiek właśnie się loguje.
  if (trasa === 'POST /nowa' || trasa === 'POST /przegladarki/usun') {
    const id = trasa === 'POST /nowa' ? wskazana(d) : d.id;
    const zajeta = teraz.find((p) => karty.has(p.karta) && przegladarkaKarty.get(karty.get(p.karta)) === id);
    if (zajeta) return powod(zajeta);
  }
  if (/^POST \/sejf\/(wpisz|zaloguj|karta-wpisz|http)$/.test(trasa) && jej) return powod(jej);
  return null;
}

// Bez wskazania: pierwsza przeglądarka, a nie ta, którą człowiek ma akurat na ekranie.
const wskazana = (d) => (d.przegladarka === undefined ? GLOWNA : d.przegladarka);

/** Człowiek pomaga teraz na widocznej karcie: nic, co robi Kamil gdzie indziej, nie może mu jej zabrać sprzed oczu. */
const czlowiekPomaga = () => trwajace().some((p) => p.karta === aktywna);

/** Nowa karta w przeglądarce `przegladarka`. Okienko otwarte przez stronę (`przyjete`) zostaje w przeglądarce karty-matki.
 * `wTle`: karta powstaje bez pokazywania, z tym samym rozmiarem co widoczna. */
function nowaKarta(adres = 'about:blank', przyjete = null, przegladarka = biezaca, wTle = false) {
  const jejSesja = sesja(przegladarka); // najpierw: nieznana przeglądarka nie zostawia pustej karty
  oknoPrzegladarki();
  const v = przyjete
    ? new WebContentsView({ webContents: przyjete })
    : new WebContentsView({ webPreferences: { ...PREFERENCJE_STRONY, session: jejSesja } });
  const id = `k${++licznik}`;
  karty.set(id, v);
  przegladarkaKarty.set(v, przegladarka);
  uzyj(id);
  const wc = v.webContents;
  pilnujUsypiania(id, wc);
  okienka.podlacz(id, wc);
  // Nowe okna stron (target=_blank, logowanie w okienku) to nowe karty, z zachowanym powiązaniem z kartą-matką.
  // Adres spoza sieci (blob: z fakturą, mailto:, zoommtg:…) nie znika po cichu: obcyAdres go zapisze, przełoży na stronę
  // albo zapyta człowieka o aplikację, a Kamil dostanie notatkę.
  wc.setWindowOpenHandler(({ url }) => {
    if (zwyklyAdres(url) || url === 'about:blank') {
      return {
        action: 'allow',
        outlivesOpener: true,
        createWindow: (opcje) => {
          const corka = nowaKarta(null, opcje.webContents, przegladarka, aktywna !== id && czlowiekPomaga());
          otwartaPrzez.set(corka, id);
          if (kartyKamila.has(id)) kartyKamila.add(corka);
          return karty.get(corka).webContents;
        },
      };
    }
    obcyAdres(id, url, true);
    return { action: 'deny' };
  });
  wc.on('will-navigate', (e, url) => {
    if (zwyklyAdres(url) || url.startsWith('about:')) return;
    e.preventDefault();
    obcyAdres(id, url, false);
  });
  for (const zd of ['did-navigate', 'did-navigate-in-page', 'page-title-updated', 'did-start-loading', 'did-stop-loading']) {
    wc.on(zd, wyslijStan);
  }
  // Ikona strony: zapamiętana dla „Przypnij tę stronę” i dopisana do przypiętych kafelków, które jeszcze ikony nie mają.
  wc.on('did-start-navigation', (s) => {
    if (s?.isMainFrame && !s.isSameDocument) wc.__ikonyKamila = [];
  });
  wc.on('page-favicon-updated', (_e, adresy) => {
    wc.__ikonyKamila = (adresy || []).filter(zwyklyAdres).slice(0, 4);
    uzupelnijIkony(wc.getURL(), wc.__ikonyKamila);
  });
  wc.on('destroyed', () => {
    if (konczymy) return;
    gdzieKarty.wyjmij(v); // bez tego zamknięta strona zostaje w oknie
    porzucKarte(id);
    karty.delete(id);
    if (aktywna === id) przelacz(nastepnaKarta(przegladarka));
    wyslijStan();
  });
  wc.debugger.attach('1.3');
  // Serwer jeszcze nie odpowiedział: na karcie jest dalej poprzednia strona, więc Kamil czeka na nową. Reklama w ramce,
  // która wczytuje się bez końca, tu się nie liczy.
  wc.__wDrodze = wc.isLoadingMainFrame();
  wc.on('did-start-navigation', (s) => {
    if (s?.isMainFrame && !s.isSameDocument) wc.__wDrodze = true;
  });
  for (const zd of ['did-navigate', 'did-stop-loading']) wc.on(zd, () => (wc.__wDrodze = false));
  wc.on('did-start-navigation', (szczegoly) => {
    if (!szczegoly?.isMainFrame || szczegoly.isSameDocument) return;
    if (aktywna === id) schowajPodpowiedz();
    nawigacjaKarty(id, szczegoly.url);
  });
  // Okienko systemowe „login i hasło” (HTTP Basic/Digest): strona pyta o nie zamiast pokazać formularz.
  wc.on('login', (e, szczegoly, info, odpowiedzLogin) => {
    e.preventDefault();
    logowanieHttp(id, szczegoly, info, odpowiedzLogin);
  });
  // Nowa strona po wpisaniu (np. „złe hasło” pod tym samym adresem): okienko może wrócić od razu.
  wc.on('did-navigate', () => {
    if (wstrzymane.get(id)?.do !== Infinity) wstrzymane.delete(id);
  });
  if (wTle) {
    // Pod widoczną kartą i paskiem: karta, która nigdy nie była w oknie, ma zerowy rozmiar i strona układa się na 0 px.
    gdzieKarty.osadz(v, 0);
    v.setBounds(karty.get(aktywna).getBounds());
    wyslijStan();
  } else {
    przelacz(id);
  }
  if (!przyjete) wc.loadURL(adres || 'about:blank').catch(() => {});
  return id;
}

function przelacz(id) {
  if (id !== null && !karty.has(id)) throw new Error('nie ma takiej karty');
  const o = oknoPrzegladarki();
  const stara = karty.get(aktywna);
  if (stara && aktywna !== id) {
    gdzieKarty.wyjmij(stara);
    schowajPodpowiedz();
  }
  if (stara) uzyj(aktywna);
  aktywna = id;
  const v = karty.get(id);
  if (v) {
    uzyj(id);
    if (oknoWidac()) obudz(id);
    biezaca = przegladarkaKarty.get(v);
    ostatniaKarta.set(biezaca, id);
    gdzieKarty.osadz(v);
    if (podp) o.contentView.addChildView(podp); // okienko haseł zostaje nad kartą
    pasekNaWierzchu = false;
    ulozWidoki();
  }
  wyslijStan();
}

const nastepnaKarta = (przegladarka, opcje) =>
  pasekPrzegladarek.kartaDoPokazania(
    [...karty].map(([id, v]) => ({ id, przegladarka: przegladarkaKarty.get(v) })),
    przegladarka,
    ostatniaKarta.get(przegladarka),
    opcje,
  );

/** Człowiek wybrał przeglądarkę w pasku: wraca do karty, którą w niej oglądał, albo zaczyna od pustej. */
function pokazPrzegladarke(id) {
  lista().znajdz(id);
  const karta = nastepnaKarta(id, { tylkoTa: true });
  if (karta) przelacz(karta);
  else nowaKarta('about:blank', null, id);
  if (naStarcie()) fokusAdresu();
}

function fokusAdresu() {
  pasek?.webContents.focus();
  pasek?.webContents.send('fokus-adres');
}

function zamknijKarte(id) {
  const v = karty.get(id);
  if (!v) return;
  gdzieKarty.wyjmij(v);
  porzucKarte(id);
  karty.delete(id);
  if (!v.webContents.isDestroyed()) v.webContents.close();
  if (aktywna === id) przelacz(nastepnaKarta(przegladarkaKarty.get(v)));
  wyslijStan();
}

/** Pliki do pola wyboru pliku: tylko istniejące zwykłe pliki (bez dowiązań) i tylko pole wskazane przez obiekt.
 * Które pliki wolno dołączyć (z wątku, zrobione w zleceniu, Pobrane/Kamil), sprawdza już Kamil przed poleceniem. */
function plikDoPola(parametry) {
  const p = parametry || {};
  const pliki = p.files;
  const zwykly = (f) => {
    try {
      return typeof f === 'string' && path.isAbsolute(f) && fs.lstatSync(f).isFile();
    } catch {
      return false;
    }
  };
  if (!Array.isArray(pliki) || !pliki.length) throw new Error('nie podano plików do dołączenia');
  if (pliki.length > PLIKOW_NARAZ) {
    throw new Error(`naraz dołączę najwyżej ${PLIKOW_NARAZ} plików (podano ${pliki.length}); dołącz je w kilku turach albo spakuj w ZIP`);
  }
  for (const f of pliki) {
    const nazwa = typeof f === 'string' ? path.basename(f) : String(f);
    if (typeof f !== 'string' || !path.isAbsolute(f)) throw new Error(`„${nazwa}” to nie pełna ścieżka do pliku`);
    let st;
    try {
      st = fs.lstatSync(f);
    } catch {
      throw new Error(`pliku „${nazwa}” nie ma na dysku (może został przeniesiony albo usunięty)`);
    }
    if (st.isSymbolicLink()) throw new Error(`„${nazwa}” to skrót do innego pliku; dołącz sam plik, na który wskazuje`);
    if (st.isDirectory()) throw new Error(`„${nazwa}” to folder; dołącz pliki z niego albo spakuj go w ZIP`);
    if (!zwykly(f)) throw new Error(`„${nazwa}” to nie zwykły plik`);
  }
  if (typeof p.objectId !== 'string' || p.nodeId !== undefined || p.backendNodeId !== undefined) {
    throw new Error('nieprawidłowe pole pliku');
  }
  return { files: pliki, objectId: p.objectId };
}

/** Kamil zamyka kartę jak człowiek krzyżykiem: strona z niezapisanymi danymi może najpierw zapytać (Zatrzymane 423). */
async function zamknijKarteKamila(id) {
  const wc = karty.get(id)?.webContents;
  if (!wc || wc.isDestroyed()) throw new Error('nie ma takiej karty');
  const stoi = okienka.przeszkoda(id);
  if (stoi && (stoi.kod === 409 || stoi.okienko?.typ === 'wyjscie')) throw stoi;
  if (!stoi && !wc.isCrashed()) {
    let zegar;
    await okienka
      .wykonaj(id, () =>
        Promise.race([
          new Promise((ok) => {
            wc.once('destroyed', ok);
            wc.close({ waitForBeforeUnload: true });
          }),
          new Promise((ok) => {
            zegar = setTimeout(ok, 5000); // strona nie odpowiada: zamykamy bez pytania
          }),
        ]),
      )
      .finally(() => clearTimeout(zegar));
  }
  zamknijKarte(id);
}

/** Karta jako PDF. Elektron nie ma `Page.printToPDF` w DevTools, więc te same ustawienia idą przez jego funkcję. */
async function wydruk(wc, p) {
  const pdf = await wc.printToPDF({
    ...KARTKA,
    landscape: p.landscape === true,
    scale: Math.min(2, Math.max(0.1, Number(p.scale) || 1)),
    displayHeaderFooter: p.displayHeaderFooter === true,
    headerTemplate: String(p.headerTemplate || ''),
    footerTemplate: String(p.footerTemplate || ''),
    margins: { top: p.marginTop, bottom: p.marginBottom, left: p.marginLeft, right: p.marginRight },
  });
  return { data: pdf.toString('base64') };
}

/** Jedno polecenie DevTools na stronie karty, z limitem czasu (zawieszona strona nie blokuje Kamila). */
async function polecenie(id, metoda, parametry, czasS) {
  if (!METODY.has(metoda)) throw new Error(`polecenie ${metoda} jest niedostępne`);
  if (metoda === 'DOM.setFileInputFiles') parametry = plikDoPola(parametry);
  if ((metoda.startsWith('Input.') || metoda === 'DOM.setFileInputFiles') && karty.has(id)) {
    Object.assign(karty.get(id).webContents, { __ruszana: true, __kamilRusza: Date.now() });
  }
  const v = karty.get(id);
  if (!v || v.webContents.isDestroyed()) throw new Error('nie ma takiej karty');
  // Nagłówki wysyła sesja (naglowkiZadania), więc sama zmiana nazwy na stronie by do serwisu nie doszła.
  if (metoda === 'Emulation.setUserAgentOverride') v.webContents.__uaWidoku = String(parametry?.userAgent || '');
  if (metoda.endsWith('DeviceMetricsOverride')) v.webContents.__innyEkran = metoda.startsWith('Emulation.set');
  // Zrzut i kliknięcia potrzebują narysowanej strony: karta musi być tą widoczną w oknie (nawet ukrytym).
  if (aktywna !== id && (metoda === 'Page.captureScreenshot' || metoda.startsWith('Input.'))) przelacz(id);
  const ms = Math.min(NAJDLUZEJ_MS, Math.max(1000, Number(czasS) * 1000 || 20000));
  const ruch = !['Runtime.evaluate', 'Page.captureScreenshot', 'Page.printToPDF'].includes(metoda);
  if (ruch) ruchyKamila.set(id, Date.now());
  const najdluzej = Math.min(ms - 500, 5000);
  const wyslij = () => {
    if (metoda === 'Page.printToPDF') return wydruk(v.webContents, parametry || {});
    if (metoda !== 'Page.captureScreenshot') return wyslijDoStrony(v.webContents, metoda, parametry || {}, najdluzej);
    return zrzuty.zrzut(v.webContents, parametry || {}, najdluzej, { innyEkran: v.webContents.__innyEkran === true });
  };
  let zegar;
  try {
    const praca = () =>
      Promise.race([
        wyslij(),
        new Promise((_, zle) => {
          zegar = setTimeout(() => zle(new Error(`brak odpowiedzi na ${metoda}`)), ms);
        }),
      ]);
    return await okienka.wykonaj(id, praca, metoda === 'Page.navigate' ? String(parametry?.url || '') : null);
  } finally {
    clearTimeout(zegar);
    if (ruch && karty.has(id)) ruchyKamila.set(id, Date.now());
  }
}

function hostKarty(id) {
  const v = karty.get(id);
  if (!v || v.webContents.isDestroyed()) return '';
  try {
    return new URL(v.webContents.getURL()).hostname;
  } catch {
    return '';
  }
}

/** Pokazuje okno; `karta`: przełącza na nią (np. tę, na której Kamil czeka na logowanie). */
function pokaz(karta = null) {
  const o = oknoPrzegladarki();
  if (karta && karty.has(karta)) przelacz(karta);
  if (!aktywna) nowaKarta('about:blank');
  if (process.platform === 'darwin') app.dock.show();
  if (o.isMinimized()) o.restore();
  otwieramy = true;
  try {
    przeniesKarty();
    o.show();
  } finally {
    otwieramy = false;
  }
  o.focus();
  if (process.platform === 'darwin') app.focus({ steal: true });
  wyslijStan();
  // Nowa karta: od razu można pisać w polu wyszukiwania.
  if (naStarcie()) fokusAdresu();
}

// --- usypianie nieużywanych kart ------------------------------------------------------------------------------------
// Karta, której nikt nie używa, oddaje pamięć: kończymy tylko proces jej strony. Karta, historia i zalogowania zostają,
// a następne użycie wczytuje stronę od nowa. Tak samo wraca karta, której strona sama się zawiesiła i padła.
const uzyte = new Map(); // karta -> kiedy ktoś jej ostatnio używał (ms)
const trzymane = new Map(); // karta -> do kiedy nie zasypia, bo jej krok czeka na zgodę człowieka (ms)
const otwartaPrzez = new Map(); // karta -> karta, której strona ją otworzyła (np. okienko logowania)
const kartyKamila = new Set(); // karty otwarte przez Kamila, na których człowiek nic nie robił
let poPracy = false; // Kamil skończył wszystkie zlecenia i nic od tej pory nie robił w przeglądarce
let limitMB = usypianie.limitStron(os.totalmem() / 1048576);
const budzone = new Map(); // karta -> obietnica trwającego wczytywania
const BUDZENIE_MS = 8000; // tyle najwyżej czekamy na stronę, potem polecenie idzie do tego, co już jest

const uzyj = (id) => id && uzyte.set(id, Date.now());
/** Człowiek zrobił coś na karcie: od tej pory zasypia tylko po długim czasie, jak każda jego karta. */
const uzylCzlowiek = (id) => kartyKamila.delete(id);

function pilnujUsypiania(id, wc) {
  zrzuty.pilnuj(wc);
  wc.on('did-navigate', () => {
    wc.__ruszana = false;
    trzymane.delete(id);
  });
  wc.on('input-event', (_e, ruch) => {
    if (!/^(mouseDown|keyDown|rawKeyDown|char|touchStart)$/.test(ruch.type)) return;
    wc.__ruszana = true;
    if (Date.now() - (wc.__kamilRusza || 0) > 1500) uzylCzlowiek(id); // klik Kamila przychodzi tą samą drogą
  });
  wc.on('render-process-gone', () => {
    if (konczymy) return;
    wyslijStan();
    // Strona padła człowiekowi na oczach: wczytujemy ją raz sami. Gdy pada w kółko, zostaje „Odśwież”.
    const dawno = Date.now() - (wc.__padla || 0) > 60000;
    wc.__padla = Date.now();
    if (dawno && id === aktywna && oknoWidac()) setTimeout(() => obudz(id), 500);
  });
}

function zajetaKarta(id, wc) {
  const zwiazana = karty.has(otwartaPrzez.get(id)) || [...otwartaPrzez].some(([corka, matka]) => matka === id && karty.has(corka));
  return (
    zwiazana ||
    (id === aktywna && oknoWidac()) ||
    !zwyklyAdres(wc.getURL()) || // pusta karta albo strona, której adresu nie da się wczytać drugi raz
    wc.__wyslanyFormularz === true || // wynik wysłanego formularza: nie wysyłamy go ponownie
    wc.isLoadingMainFrame() || // reklama w ramce potrafi wczytywać się bez końca
    wc.isCurrentlyAudible() ||
    budzone.has(id) ||
    zrzuty.wToku(wc) || // strona uśpiona w trakcie takiego zrzutu zamyka całą aplikację
    (trzymane.get(id) || 0) > Date.now() ||
    httpKarty.has(id) ||
    okienka.otwarte(id) !== null ||
    oknoHttp?.karta === id ||
    (zamowione.get(id)?.length || 0) > 0 ||
    (menedzerPobran?.trwajace(id).length || 0) > 0 ||
    [...prosbyOkna.values()].some((p) => p.karta === id) ||
    trwajace().some((p) => p.karta === id)
  );
}

/** Procesy, w których działa ta zawartość (strona i jej ramki z innych adresów). */
const procesy = (wc) => wc.mainFrame.framesInSubtree.map((r) => r.osProcessId);

async function maNiezapisane(wc) {
  const kod = usypianie.NIEZAPISANE(wc.__ruszana === true);
  let zegar;
  const wyniki = await Promise.race([
    Promise.all(wc.mainFrame.framesInSubtree.map((r) => r.executeJavaScript(kod))),
    new Promise((ok) => {
      zegar = setTimeout(() => ok([true]), 2000); // nie odpowiada (np. otwarte okienko strony): zostawiamy
    }),
  ]).catch(() => [true]);
  clearTimeout(zegar);
  return wyniki.some((x) => x !== false);
}

async function uspij(id) {
  const wc = karty.get(id)?.webContents;
  if (!wc || wc.isDestroyed()) return;
  const kiedy = uzyte.get(id);
  // Karta Kamila, na której nikt nic nie robił: pola wypełnił najwyżej skrypt strony, więc wrócą po wczytaniu.
  const nietknieta = kartyKamila.has(id) && wc.__ruszana !== true;
  if (!nietknieta && (await maNiezapisane(wc))) {
    uzyj(id); // zapytamy znowu dopiero po następnym takim czasie
    return;
  }
  const przewiniecie = await wc.executeJavaScript('window.scrollY').catch(() => 0);
  if (wc.isDestroyed() || uzyte.get(id) !== kiedy || zajetaKarta(id, wc)) return;
  const pid = wc.getOSProcessId();
  const wspolny = webContents.getAllWebContents().some((o) => o !== wc && !o.isDestroyed() && !o.isCrashed() && procesy(o).includes(pid));
  if (!pid || wspolny) return;
  wc.__uspiona = true;
  wc.__przewiniecie = przewiniecie > 0 ? Math.round(przewiniecie) : 0;
  wc.__padla = Date.now();
  process.kill(pid, 'SIGKILL');
}

let sprawdzamy = false;
async function uspijNieuzywane() {
  if (konczymy || sprawdzamy) return;
  sprawdzamy = true;
  try {
    await sprawdzNieuzywane();
  } finally {
    sprawdzamy = false;
  }
}

async function sprawdzNieuzywane() {
  if (oknoWidac()) uzyj(aktywna);
  const mb = new Map(app.getAppMetrics().map((p) => [p.pid, p.memory.workingSetSize / 1024]));
  const stron = new Set(); // procesy wszystkich wczytanych stron, każdy raz
  const stan = [...karty]
    .filter(([, v]) => !v.webContents.isDestroyed())
    .map(([id, v]) => {
      const spi = v.webContents.isCrashed();
      const pidy = spi ? [] : [...new Set(procesy(v.webContents))];
      pidy.forEach((p) => stron.add(p));
      return {
        id,
        uzyta: uzyte.get(id) || 0,
        spi,
        zajeta: !spi && zajetaKarta(id, v.webContents),
        kamila: kartyKamila.has(id),
        ruszana: v.webContents.__ruszana === true,
        mb: pidy.reduce((s, p) => s + (mb.get(p) || 0), 0),
      };
    });
  const zajete = [...stron].reduce((s, p) => s + (mb.get(p) || 0), 0);
  for (const id of usypianie.doUspienia(stan, Date.now(), usypianie.CZASY, { zajete, limit: limitMB, poPracy })) await uspij(id);
}

/** Strona wraca w to samo miejsce. Rośnie w miarę wczytywania, więc próbujemy przez 3 s; ruch człowieka to kończy. */
const PRZEWIN = (y) => `(async () => {
  let stop = false;
  for (const z of ['wheel', 'keydown', 'mousedown', 'touchstart']) addEventListener(z, () => (stop = true), { once: true, passive: true });
  for (let i = 0; i < 30 && !stop && scrollY < ${y} - 5; i++) {
    scrollTo({ top: ${y}, behavior: 'instant' });
    await new Promise((r) => setTimeout(r, 100));
  }
})()`;

/** Wczytuje stronę uśpionej karty (albo takiej, która padła) i czeka, aż da się na niej pracować. */
function obudz(id) {
  if (budzone.has(id)) return budzone.get(id);
  const wc = karty.get(id)?.webContents;
  if (!wc || wc.isDestroyed() || !wc.isCrashed()) return Promise.resolve();
  notujStrone({ karta: id, stan: wc.__uspiona ? 'wczytana_po_przerwie' : 'wczytana_po_bledzie', strona: hostKarty(id) });
  const y = wc.__uspiona ? wc.__przewiniecie : 0;
  wc.__uspiona = false;
  let zegar;
  const praca = new Promise((ok) => {
    zegar = setTimeout(ok, BUDZENIE_MS);
    wc.once('dom-ready', ok);
    wc.once('did-fail-load', ok);
    wc.loadURL(wc.getURL() || 'about:blank').then(ok, ok);
  }).then(() => {
    if (y && !wc.isDestroyed()) wc.executeJavaScript(PRZEWIN(y)).catch(() => {}); // w tle: karta już działa
  }).finally(() => {
    clearTimeout(zegar);
    budzone.delete(id);
  });
  budzone.set(id, praca);
  wyslijStan();
  return praca;
}

/** Karta, której dotyczy polecenie Kamila, najpierw wraca do życia. Wejście na nowy adres i tak wczyta ją samo. */
async function doUzycia(trasa, d) {
  if (trasa === 'POST /zamknij-karte') return; // uśpionej nie ma po co budzić
  const bezKarty = ['POST /pokaz', 'POST /przejecie', 'POST /zaloguj-osobno'].includes(trasa) ? aktywna : null;
  const zPrzejecia = trasa.startsWith('POST /przejecie/') ? przejecia.get(String(d.id))?.karta : null;
  const id = [d.karta, trasa === 'POST /przelacz' ? d.id : null, zPrzejecia, bezKarty].find((x) => karty.has(x));
  if (!id) return;
  poPracy = false;
  uzyj(id);
  if (trasa === 'POST /cdp' && d.metoda === 'Page.navigate') uspijNieuzywane().catch(() => {}); // miejsce na nową stronę
  else await obudz(id);
}

// --- przypięte strony na Nowej karcie ------------------------------------------------------------------------------
function wyslijPrzypiete() {
  if (!przypieteStrony || !pasek || pasek.webContents.isDestroyed()) return;
  pasek.webContents.send('przypiete', przypieteStrony.lista());
}

/** Pobiera ikonę strony przez sesję przeglądarki Kamila (jak zwykła wizyta). Zwraca „data:image/…” albo null. */
/** fetch sesją Kamila z limitem czasu 5 s; null przy błędzie. */
async function pobierz(a, f) {
  const stop = new AbortController();
  const zegar = setTimeout(() => stop.abort(), 5000);
  try {
    const r = await sesja().fetch(a, { signal: stop.signal, redirect: 'follow' });
    return r.ok ? await f(r) : null;
  } catch {
    return null;
  } finally {
    clearTimeout(zegar);
  }
}

/**
 * Ikona strony jako data: URL. Kolejno: ikony zgłoszone przez otwartą stronę, znana ścieżka (np. Kalendarz Google),
 * /favicon.ico, /apple-touch-icon.png, a na końcu <link rel="icon"> z kodu strony, ale tylko gdy strona nie przekierowała
 * na inny host (np. na logowanie, które ma własną ikonę).
 */
async function pobierzIkone(adresStrony, kandydaci = []) {
  let u;
  try {
    u = new URL(adresStrony);
  } catch {
    return null;
  }
  const obrazek = (a) =>
    pobierz(a, async (r) => {
      if (Number(r.headers.get('content-length') || 0) > przypiete.IKONA_MAX) return null;
      return przypiete.ikonaZBajtow(Buffer.from(await r.arrayBuffer()));
    });
  const proste = [...kandydaci.filter(zwyklyAdres), przypiete.znanaIkona(adresStrony), `${u.origin}/favicon.ico`, `${u.origin}/apple-touch-icon.png`];
  const sprawdzone = new Set();
  for (const a of proste.filter(Boolean).slice(0, 6)) {
    if (sprawdzone.has(a)) continue;
    sprawdzone.add(a);
    const ikona = await obrazek(a);
    if (ikona) return ikona;
  }
  const zKodu = await pobierz(u.href, async (r) => {
    if (new URL(r.url || u.href).host !== u.host || !/html/i.test(r.headers.get('content-type') || '')) return [];
    return przypiete.ikonyZHtml((await r.text()).slice(0, 300000), r.url || u.href);
  });
  for (const a of (zKodu || []).filter((x) => !sprawdzone.has(x))) {
    const ikona = await obrazek(a);
    if (ikona) return ikona;
  }
  return null;
}
async function ikonaDlaWpisu(wpis, kandydaci) {
  if (!wpis || wpis.ikona) return;
  const ikona = await pobierzIkone(wpis.adres, kandydaci);
  if (ikona && przypieteStrony?.ustawIkone(wpis.id, ikona)) wyslijPrzypiete();
}

function uzupelnijIkony(adresStrony, kandydaci) {
  if (!przypieteStrony || !kandydaci?.length) return;
  for (const w of przypieteStrony.bezIkonyDla(adresStrony)) ikonaDlaWpisu(w, kandydaci).catch(() => {});
}

function przypnij({ adres, nazwa, ikona } = {}) {
  if (!przypieteStrony) throw new Error('przypięte strony są niedostępne');
  const otwarta = [...karty.values()].map((v) => v.webContents).find((wc) => !wc.isDestroyed() && przypiete.klucz(wc.getURL()) === przypiete.klucz(adres));
  const wpis = przypieteStrony.dodaj({ adres, nazwa: nazwa || (otwarta ? przypiete.krotkaNazwa(otwarta.getTitle(), adres) : ''), ikona });
  wyslijPrzypiete();
  wyslijStan();
  ikonaDlaWpisu(wpis, otwarta?.__ikonyKamila || []).catch(() => {});
  return wpis;
}

// --- hasła z sejfu: Kamil wskazuje pole i wpis, aplikacja wpisuje hasło (Kamil go nie widzi) ---------------------------
const PRZEZ_HTTP = new Set(['localhost', '127.0.0.1']); // strony testowe; prawdziwe strony tylko przez https
const wpisaneWpisy = new Set(); // wpisy, których hasło albo kod aplikacja wpisała w tej sesji (zakrywamy je w odpowiedziach)
const czekaj = (ms) => new Promise((r) => setTimeout(r, ms));

// Wspólne kawałki skryptów w osobnym świecie karty (strona nie widzi ich i nie podmieni im funkcji).
// aktywny(): pole z kursorem, także w shadow DOM; rodzajPola(): haslo | tekst | inne; jakiKod(e): kod | sms | nie.
const POLA_JS = `
const typPola = (e) => (e.getAttribute('type') || 'text').toLowerCase();
const aktywny = () => {
  let e = document.activeElement;
  while (e && e.shadowRoot && e.shadowRoot.activeElement) e = e.shadowRoot.activeElement;
  return e && e.tagName === 'INPUT' && !e.disabled && !e.readOnly ? e : null;
};
const zakryte = (e) => { const s = getComputedStyle(e).webkitTextSecurity; return Boolean(s && s !== 'none'); };
const rodzajPola = (e) => {
  if (!e) return 'inne';
  const t = typPola(e);
  if (t === 'password' || (t === 'text' && zakryte(e))) return 'haslo';
  return ['text', 'email', 'tel', 'search', 'url'].includes(t) ? 'tekst' : 'inne';
};
const opisPola = (e) => [e.getAttribute('autocomplete'), e.name, e.id, e.getAttribute('aria-label'), e.placeholder,
  e.getAttribute('inputmode'), ...(e.labels ? [...e.labels].map((l) => l.textContent) : [])].join(' ').toLowerCase();
const tekstWokol = (e) => {
  let r = e;
  for (let i = 0; i < 6 && r.parentElement; i += 1) {
    r = r.parentElement;
    if ((r.innerText || '').length > 300) break;
  }
  return ((r.innerText || '').slice(0, 1500) + ' ' + document.title).toLowerCase();
};
// Pole na kod z aplikacji 2FA (TOTP). Kod z SMS-a albo e-maila to „sms”: taki wpisuje człowiek.
const jakiKod = (e) => {
  if (!e || !['text', 'tel', 'number'].includes(typPola(e))) return 'nie';
  const o = opisPola(e);
  if (/backup|recovery|zapasow|odzyskiw|promo|coupon|kupon|rabat|zip|postal|pocztow|card|karty|cvc|cvv|captcha|search|szukaj/.test(o)) return 'nie';
  const w = tekstWokol(e);
  const kodowe = o.includes('one-time-code') || /(^|[^a-z])(code|kod|otp|totp|2fa|mfa|token|verification|weryfikac|pin)/.test(o)
    || (e.maxLength > 0 && e.maxLength <= 8 && /(^|[^a-z])(code|kod|verif|weryfik)/.test(w));
  if (!kodowe) return 'nie';
  const zAplikacji = /authenticator|uwierzytelni|aplikacj|authy|totp|2fa|two-factor|dwuetapow|dwuskładnik|(^|[^a-z])app([^a-z]|$)/.test(w);
  const zSms = /sms|text message|wiadomo\\S* tekstow|e-?mail|telefon|phone|wysłaliśmy|we sent|we've sent|sent a code|sent you/.test(w);
  return zSms && !zAplikacji ? 'sms' : 'kod';
};`;

// Przed wpisaniem: zapamiętuje pole z kursorem (pilnujemy, by kursor z niego nie uciekł) i mówi, co to za pole.
const OZNACZ_POLE = `(() => { ${POLA_JS}
  const e = aktywny();
  window.kamilPole = e;
  return { pole: rodzajPola(e), kod: jakiKod(e), adres: location.origin };
})()`;
const WYCZYSC_POLE = `(() => {
  const e = window.kamilPole;
  if (!e || !e.isConnected) return false;
  const ustaw = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  ustaw.call(e, '');
  e.dispatchEvent(new Event('input', { bubbles: true }));
  return true;
})()`;
const WARTOSC_POLA = `(() => { const e = window.kamilPole; return e && e.isConnected ? e.value : null; })()`;
// Przed każdym znakiem: ta sama strona i kursor nadal w tym samym polu hasła (kod 2FA: w polu kodu; pola po jednej cyfrze
// same przesuwają kursor dalej).
const PILNUJ = (co, adres) => `(() => { ${POLA_JS}
  const e = aktywny();
  if (!e || location.origin !== ${JSON.stringify(adres)}) return false;
  return ${co === 'kod' ? "e === window.kamilPole || jakiKod(e) === 'kod'" : "e === window.kamilPole && rodzajPola(e) === 'haslo'"};
})()`;

// Przycisk wysyłający formularz pola z kursorem (albo jedyny „Zaloguj/Dalej” na stronie). Nigdy „Zaloguj przez Google”,
// „Zapomniałem hasła” ani rejestracja.
const ZNAJDZ_PRZYCISK = `(() => { ${POLA_JS}
  const e = aktywny() || window.kamilPole;
  const widac = (b) => { const r = b.getBoundingClientRect(); const s = getComputedStyle(b);
    return r.width > 4 && r.height > 4 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const napis = (b) => [b.innerText, b.value, b.getAttribute('aria-label'), b.title].filter(Boolean).join(' ').trim().toLowerCase();
  const SLOWA = /zaloguj|log ?in|sign ?in|dalej|next|continue|kontynuuj|weryfikuj|verify|potwierd|confirm|submit|wyślij|zatwierd|^ok$/;
  const OBCE = /google|facebook|apple|microsoft|github|linkedin|twitter|passkey|klucz\\S* dost|sso|qr|magic|link do|zapomnia|forgot|reset|rejestr|sign ?up|utwórz|create|anuluj|cancel|wróć|back/;
  const doWyslania = (b) => b.tagName === 'BUTTON' ? (b.getAttribute('type') || 'submit').toLowerCase() === 'submit'
    : b.tagName === 'INPUT' && ['submit', 'image'].includes(typPola(b));
  const przyciski = (root) => [...root.querySelectorAll('button, input[type=submit], input[type=image], [role=button]')].filter(widac);
  let b = null;
  const f = e && e.form;
  if (f) {
    const zewn = f.id ? [...document.querySelectorAll('[form="' + CSS.escape(f.id) + '"]')].filter(widac) : [];
    const k = [...przyciski(f), ...zewn].filter((x) => doWyslania(x) && !OBCE.test(napis(x)));
    b = k.find((x) => SLOWA.test(napis(x))) || (k.length === 1 ? k[0] : null);
  }
  if (!b) {
    const k = przyciski(document).filter((x) => SLOWA.test(napis(x)) && !OBCE.test(napis(x)));
    if (k.length === 1) b = k[0];
  }
  window.kamilPrzycisk = b;
  return Boolean(b);
})()`;
// Czy przycisk już działa (strony włączają go dopiero po wpisaniu) i czy nic go nie zasłania; zwraca środek do kliknięcia.
const PRZYCISK_GOTOWY = `(() => {
  const b = window.kamilPrzycisk;
  if (!b || !b.isConnected) return null;
  if (b.disabled || b.getAttribute('aria-disabled') === 'true') return { czeka: true };
  b.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  const r = b.getBoundingClientRect();
  const x = r.left + r.width / 2;
  const y = r.top + r.height / 2;
  let t = document.elementFromPoint(x, y);
  while (t && t.shadowRoot) { const g = t.shadowRoot.elementFromPoint(x, y); if (!g || g === t) break; t = g; }
  if (!t || !(t === b || b.contains(t))) return { czeka: true };
  return { x, y };
})()`;

function sejfKarty(id) {
  if (!karty.has(id)) throw new Error(napisy().bledy.nieMaKarty);
  const u = adresKarty(id);
  const host = u?.hostname || '';
  const wszystkie = host ? sejfy.sejf().doStrony(host, u.protocol, przegladarkaTej(id)) : [];
  return {
    strona: sejfy.strona(host),
    wpisy: wszystkie.filter((w) => w.tutaj),
    gdzieIndziej: wszystkie.filter((w) => !w.tutaj).map(({ login, przegladarki }) => ({ login, przegladarki })),
  };
}

const przegladarkaTej = (karta) => przegladarkaKarty.get(karty.get(karta));

/** Kamil używa hasła tylko w przeglądarce, do której należy. Człowiek w swoim oknie może kliknąć każde. */
function tylkoTutaj(karta, wpisId) {
  const w = sejfy.sejf().wpis(String(wpisId));
  if (w && karty.has(karta) && !sejfy.wolnoW(w, przegladarkaTej(karta))) {
    throw new Error('to hasło jest przypisane do innej przeglądarki; nic nie wpisano');
  }
}

/** Do jakiej przeglądarki zapisać hasło wpisane na karcie: przy jednej wspólnej do żadnej, czyli działa wszędzie. */
function przypiszDoTej(karta) {
  const wszystkie = lista().lista();
  const w = wszystkie.find((x) => x.id === przegladarkaTej(karta));
  return w && (wszystkie.length > 1 || w.prywatna) ? { przegladarki: [w.id] } : {};
}

/** Konta dla człowieka na karcie: przy haśle z innej przeglądarki jej nazwa. */
function kontaCzlowieka(karta, wpisy) {
  const nazwy = new Map(lista().lista().map((w) => [w.id, w.nazwa]));
  return wpisy.map(({ id, strona, login, tutaj, przegladarki: idy }) => ({
    id,
    strona,
    login,
    skad: tutaj ? '' : idy.map((x) => nazwy.get(x) || napisy().usunieta).join(', '),
  }));
}

async function kliknijW(id, x, y) {
  const m = { x, y, button: 'left', clickCount: 1 };
  await polecenie(id, 'Input.dispatchMouseEvent', { type: 'mouseMoved', x, y }, 5);
  await polecenie(id, 'Input.dispatchMouseEvent', { type: 'mousePressed', ...m }, 5);
  await polecenie(id, 'Input.dispatchMouseEvent', { type: 'mouseReleased', ...m }, 5);
}

// --- „Przejmij przeglądarkę”: człowiek pomaga z podglądu na żywo (strona serwera Kamila, nie to okno) ---------------
// Tylko na karcie trwającej prośby i tylko te ruchy: obraz karty, klik, kółko myszy, tekst i kilka klawiszy. Kamil
// nadal nie klika na tej karcie (blokadaPrzejecia); te trasy woła serwer w imieniu człowieka z ważnym biletem podglądu.
const KLAWISZE_PODGLADU = {
  Enter: [13, '\r'],
  Tab: [9],
  Backspace: [8],
  Delete: [46],
  Escape: [27],
  ArrowLeft: [37],
  ArrowUp: [38],
  ArrowRight: [39],
  ArrowDown: [40],
  Home: [36],
  End: [35],
  PageUp: [33],
  PageDown: [34],
};
const TEKST_PODGLADU = 2000;

function przejecieCzlowieka(id) {
  const p = przejecia.get(String(id));
  if (!p || p.stan !== 'czeka') throw new Error('ta prośba jest już zamknięta');
  if (!karty.has(p.karta) || karty.get(p.karta).webContents.isDestroyed()) throw new Error('karty z prośbą już nie ma');
  return p;
}

function rozmiarKarty(id) {
  const b = karty.get(id)?.getBounds() || {};
  return { szerokosc: b.width || SZEROKOSC, wysokosc: b.height || WYSOKOSC - PASEK };
}

/** Okienko strony dla człowieka, który pomaga z podglądu: pytanie z karty albo komunikat, który już się zamknął. */
function okienkoPodgladu(karta) {
  const o = okienka.otwarte(karta);
  if (o) return { okienko: o };
  const tekst = okienka.komunikaty(karta).join('\n\n');
  return tekst ? { okienko: { id: '', typ: 'komunikat', tekst, domyslny: '', strona: hostKarty(karta) } } : null;
}

/** `najwyzej`: limit bajtów, gdy obraz idzie do telefonu. */
async function klatkaPodgladu(p, najwyzej) {
  const okienko = okienkoPodgladu(p.karta);
  if (okienko) return okienko;
  p.zDaleka = najwyzej > 0; // tylko telefon umie pokazać rozwijaną listę; przy komputerze rysuje ją system
  const lista = await listaStrony.otwarta(p, wStronie(p.karta));
  if (lista) return { okienko: lista };
  let r;
  try {
    r = await polecenie(p.karta, 'Page.captureScreenshot', { format: 'jpeg', quality: 70 }, 10);
  } catch (e) {
    if (e instanceof okienkaStron.Zatrzymane && okienka.otwarte(p.karta)) return okienkoPodgladu(p.karta);
    throw e;
  }
  const wc = karty.get(p.karta).webContents;
  const rozmiar = rozmiarKarty(p.karta);
  const dane = zmniejsz(nativeImage, r.data, rozmiar.szerokosc, najwyzej);
  return { dane, ...rozmiar, adres: wc.getURL(), tytul: wc.getTitle(), do: p.do };
}

const wStronie = (karta) => (kod) => wSwiecie(karty.get(karta).webContents, kod);

async function wejscieCzlowieka(p, d) {
  const { szerokosc, wysokosc } = rozmiarKarty(p.karta);
  const punkt = () => {
    const fx = Number(d.x);
    const fy = Number(d.y);
    if (!(fx >= 0 && fx <= 1 && fy >= 0 && fy <= 1)) throw new Error('nieprawidłowe miejsce na stronie');
    return { x: Math.round(fx * szerokosc), y: Math.round(fy * wysokosc) };
  };
  if (d.rodzaj === 'okienko' && p.lista?.id === d.id) return listaStrony.odpowiedz(p, d.ok === true, String(d.tekst ?? ''), wStronie(p.karta));
  p.lista = null;
  if (d.rodzaj === 'okienko') return okienka.odpowiedz(p.karta, String(d.id), d.ok === true, d.tekst);
  if (d.rodzaj === 'klik') {
    const { x, y } = punkt();
    if (p.zDaleka && (await listaStrony.otworz(p, x, y, wStronie(p.karta)))) return undefined;
    return kliknijW(p.karta, x, y);
  }
  if (d.rodzaj === 'kolko') {
    const dy = Math.max(-3000, Math.min(3000, Math.round(Number(d.dy) || 0)));
    return polecenie(p.karta, 'Input.dispatchMouseEvent', { type: 'mouseWheel', ...punkt(), deltaX: 0, deltaY: dy }, 5);
  }
  if (d.rodzaj === 'tekst') {
    const t = typeof d.tekst === 'string' ? d.tekst : '';
    if (!t || t.length > TEKST_PODGLADU) throw new Error('nieprawidłowy tekst');
    return polecenie(p.karta, 'Input.insertText', { text: t }, 5);
  }
  if (d.rodzaj === 'klawisz') {
    const k = Object.hasOwn(KLAWISZE_PODGLADU, d.klawisz) ? KLAWISZE_PODGLADU[d.klawisz] : null;
    if (!k) throw new Error('nieznany klawisz');
    const [kod, tekst] = k;
    const wspolne = { key: d.klawisz, code: d.klawisz, windowsVirtualKeyCode: kod, nativeVirtualKeyCode: kod, modifiers: d.shift ? 8 : 0 };
    const dol = tekst ? { type: 'keyDown', text: tekst, unmodifiedText: tekst } : { type: 'rawKeyDown' };
    await polecenie(p.karta, 'Input.dispatchKeyEvent', { ...dol, ...wspolne }, 5);
    return polecenie(p.karta, 'Input.dispatchKeyEvent', { type: 'keyUp', ...wspolne }, 5);
  }
  throw new Error('nieznany ruch człowieka');
}

async function nacisnijEnter(id) {
  const klawisz = { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 };
  await polecenie(id, 'Input.dispatchKeyEvent', { type: 'keyDown', text: '\r', unmodifiedText: '\r', ...klawisz }, 5);
  await polecenie(id, 'Input.dispatchKeyEvent', { type: 'keyUp', ...klawisz }, 5);
}

/** Wysyła formularz: klika jego przycisk, gdy da się go pewnie znaleźć (czeka do 2 s, aż się włączy), inaczej Enter. */
async function zatwierdzFormularz(id) {
  const wc = karty.get(id)?.webContents;
  if (!wc || wc.isDestroyed()) throw new Error('nie ma takiej karty');
  if (await wSwiecie(wc, ZNAJDZ_PRZYCISK).catch(() => false)) {
    const koniec = Date.now() + 2000;
    while (Date.now() < koniec) {
      const p = await wSwiecie(wc, PRZYCISK_GOTOWY).catch(() => null);
      if (!p) break;
      if (Number.isFinite(p.x)) {
        await kliknijW(id, p.x, p.y);
        return 'przycisk';
      }
      await czekaj(100);
    }
  }
  await nacisnijEnter(id);
  return 'enter';
}

/** Wpisuje znaki jak klawiatura; przed każdym sprawdza, czy kursor nadal stoi w tym samym polu na tej samej stronie. */
async function klawiszami(id, wc, tekst, pilnuj) {
  for (const z of tekst) {
    if (!(await wSwiecie(wc, pilnuj, 2000).catch(() => false))) throw new Error(napisy().bledy.kursorZszedl);
    if (/^[\x20-\x7e]$/.test(z)) {
      await polecenie(id, 'Input.dispatchKeyEvent', { type: 'keyDown', key: z, text: z, unmodifiedText: z }, 5);
      await polecenie(id, 'Input.dispatchKeyEvent', { type: 'keyUp', key: z }, 5);
    } else await polecenie(id, 'Input.insertText', { text: z }, 5);
  }
}

/**
 * Wpisuje z sejfu login, hasło albo bieżący kod 2FA w pole, w którym stoi kursor na karcie `id`. Z `zatwierdz`
 * wysyła potem formularz (przycisk albo Enter). Zwraca { ok, zatwierdzono: 'przycisk' | 'enter' | null }.
 */
async function wpiszZSejfu(id, wpisId, co, { zatwierdz = false } = {}) {
  const v = karty.get(id);
  if (!v || v.webContents.isDestroyed()) throw new Error(napisy().bledy.nieMaKarty);
  const wc = v.webContents;
  const w = sejfy.sejf().wpis(String(wpisId));
  if (!w) throw new Error(napisy().bledy.nieMaWpisu);
  const u = adresKarty(id);
  if (!u) throw new Error(napisy().bledy.bezAdresu);
  if (!sejfy.pasuje(w.strona, u.hostname, u.protocol)) {
    throw new Error(napisy().bledy.innaStrona(w.strona, u.hostname));
  }
  if (u.protocol !== 'https:' && !PRZEZ_HTTP.has(u.hostname)) throw new Error(napisy().bledy.bezHttps);
  if (co === 'login' && !w.login) throw new Error(napisy().bledy.wpisBezLoginu);
  if (co === 'kod' && !w.dwuetapowe) throw new Error(napisy().bledy.wpisBez2fa);
  const pole = await wSwiecie(wc, OZNACZ_POLE).catch(() => null);
  if (!pole || pole.adres !== u.origin) throw new Error(napisy().bledy.stronaSieZmienia);
  if (co === 'haslo' && pole.pole !== 'haslo') throw new Error(napisy().bledy.nieWPoluHasla);
  if (co === 'login' && pole.pole !== 'tekst') throw new Error(napisy().bledy.nieWPoluLoginu);
  if (co === 'kod' && pole.kod === 'sms') throw new Error(napisy().bledy.kodSms);
  if (co === 'kod' && pole.kod !== 'kod') throw new Error(napisy().bledy.nieWPoluKodu);

  if (co === 'login') await polecenie(id, 'Input.insertText', { text: w.login }, 10);
  else {
    wpisaneWpisy.add(w.id);
    let tekst;
    if (co === 'haslo') tekst = w.haslo();
    else {
      let k = w.kod();
      if (k.zostalo <= 2) {
        await czekaj(k.zostalo * 1000 + 300); // kod zaraz wygaśnie: bierzemy następny
        k = w.kod();
      }
      tekst = k.kod;
    }
    try {
      await klawiszami(id, wc, tekst, PILNUJ(co, u.origin));
      if (co === 'haslo' && (await wSwiecie(wc, WARTOSC_POLA).catch(() => null)) !== tekst) {
        throw new Error(napisy().bledy.nieCaleHaslo);
      }
    } catch (e) {
      await wSwiecie(wc, WYCZYSC_POLE).catch(() => {});
      throw new Error(napisy().bledy.przerwane(e.message));
    }
  }
  return { ok: true, zatwierdzono: zatwierdz ? await zatwierdzFormularz(id) : null };
}

/** Teksty do zakrycia w odpowiedziach dla Kamila: hasła i klucze 2FA dla stron z otwartych kart i wpisane w tej sesji. */
function tajneTeraz() {
  try {
    const hosty = [...karty.keys()].map(hostKarty).filter(Boolean);
    return [...zTelefonu.tajne(), ...sejfy.sejf().tajne({ hosty, idy: [...wpisaneWpisy] })];
  } catch {
    return zTelefonu.tajne();
  }
}

// --- logowanie z telefonu: login, hasło i kod przychodzą raz od człowieka, aplikacja wpisuje je w pola karty ----------
const zTelefonu = logowanieZTelefonu.utworz({
  polaJs: POLA_JS,
  adresKarty,
  bezpieczna: (u) => Boolean(stronaDlaHasla(u)),
  laduje: (karta) => Boolean(karty.get(karta)?.webContents.isLoadingMainFrame()),
  uruchom: (karta, skrypt) => wSwiecie(karty.get(karta).webContents, skrypt),
  klawiszami: (karta, tekst, pilnuj) => klawiszami(karta, karty.get(karta).webContents, tekst, pilnuj),
  zatwierdz: zatwierdzFormularz,
  okienko: (karta) => okienka.otwarte(karta),
  trwa: przejecieKarty,
  http: (karta) => httpKarty.get(karta) || null,
  // Zalogowanie z innego komputera: sprawdzone od nowa dla strony, która jest na karcie teraz.
  sprawdzZalogowanie: (d, u) => logowanieOsobne.przyjmij(d, u, domenaGlowna),
  doOtwarcia: (u) => (zalogujTutaj.adresStrony(u.href) ? u.href : ''),
  wstawZalogowanie: async (karta, z, zrodlo) => {
    const v = karty.get(karta);
    await logowanieOsobne.zapiszCiastka(sesja(przegladarkaKarty.get(v)), z.ciastka);
    if (z.magazyn.length && adresKarty(karta)?.origin === zrodlo) await wSwiecie(v.webContents, logowanieOsobne.ZAPISZ_MAGAZYN(z.magazyn));
  },
  odswiez: (karta) => karty.get(karta).webContents.reload(),
  przejdz: (karta, adres) => karty.get(karta).webContents.loadURL(adres).catch(() => {}),
  odpowiedzHttp: (karta, login, haslo) => {
    odpowiedzHttp(karta, login, haslo);
    httpKarty.delete(karta); // to okienko ma już odpowiedź; gdy strona pyta znowu, login albo hasło były złe
  },
  sejf: {
    dziala: () => sejfy.sejf().dziala(),
    zapisz: (karta, w) => sejfy.sejf().dodaj({ strona: domenaGlowna(w.host), login: w.login, haslo: w.haslo, ...przypiszDoTej(karta) }),
  },
});

// --- okienko „Hasła Kamila” pod polem logowania (człowiek w pokazanym oknie) -------------------------------------------
// Aplikacja sama patrzy na widoczną kartę: gdy jest na niej pole hasła (albo pierwszy krok logowania z samym e-mailem),
// tuż pod nim pokazuje okienko podpowiedz.html. Tam człowiek klika zapisane konto albo wpisuje login i hasło; aplikacja
// zapisuje je w sejfie i wpisuje w formularz. Hasło nie idzie do Kamila ani przez czat.
const SWIAT_PODPOWIEDZI = 1207; // osobny świat JS: strona nie widzi tych skryptów i nie podmieni im funkcji
const SZER_PODPOWIEDZI = 376; // karta 340 px + margines na cień po bokach (podpowiedz.html, body padding 10/18/26)
const MARGINES_GORA = 10;
const MARGINES_BOK = 18;
const CO_ILE_MS = 350;
const CZEKA_NA_HASLO_MS = 120000; // logowanie dwuetapowe: hasło wpisujemy, gdy pole pojawi się w ciągu 2 minut

// Znajduje pole hasła i pole loginu przed nim; bez pola hasła: pojedyncze pole e-mail/login na stronie logowania;
// bez nich: puste pole na kod z aplikacji 2FA (krok po haśle).
const ZNAJDZ_POLA = `${POLA_JS}
const znajdzPola = (wszedzie) => {
  const typ = (e) => (e.getAttribute('type') || 'text').toLowerCase();
  const tekstowe = ['text', 'email', 'tel'];
  const widac = (e) => {
    if (e.disabled || e.readOnly) return false;
    const r = e.getBoundingClientRect();
    if (r.width < 24 || r.height < 12) return false;
    const s = getComputedStyle(e);
    if (s.visibility === 'hidden' || s.display === 'none' || Number(s.opacity) < 0.1) return false;
    return wszedzie || (r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth);
  };
  const wszystkie = [...document.querySelectorAll('input')].filter(widac);
  const pola = wszystkie.filter((e) => typ(e) === 'password' || tekstowe.includes(typ(e)));
  const hasla = pola.filter((e) => typ(e) === 'password');
  // Rejestracja albo zmiana hasła (dwa pola hasła, new-password) to nie logowanie.
  if (hasla.length > 1 || hasla.some((e) => (e.getAttribute('autocomplete') || '').includes('new-password'))) return null;
  const opis = (e) => [e.getAttribute('autocomplete'), e.name, e.id, e.getAttribute('aria-label'), e.placeholder].join(' ').toLowerCase();
  const nieLogin = (e) => /search|szukaj|query|newsletter|promo|coupon|kupon|kod/.test(opis(e));
  const naLogin = (e) => !nieLogin(e) && (typ(e) === 'email' || /user|login|e-?mail|identifier|konto|account|nick/.test(opis(e)));
  const haslo = hasla[0] || null;
  let login = null;
  if (haslo) {
    const przed = pola.slice(0, pola.indexOf(haslo)).filter((e) => typ(e) !== 'password' && !nieLogin(e));
    login = przed.filter(naLogin).at(-1) || przed.at(-1) || null;
  } else {
    const stronaLogowania = /log|sign|auth|account|konto|zaloguj|identifier|session/i.test(location.host + location.pathname);
    const kandydaci = pola.filter(naLogin);
    if (kandydaci.length === 1 && (stronaLogowania || document.activeElement === kandydaci[0])) login = kandydaci[0];
  }
  if (haslo || login) return { haslo, login, kod: null };
  const kody = wszystkie.filter((e) => jakiKod(e) === 'kod');
  const kod = kody.find((e) => !e.value) || null;
  return kod ? { haslo: null, login: null, kod, kodMa: kody.some((e) => e.value) } : null;
};`;

const SKRYPT_WYKRYJ = (wszedzie) => `(() => {
  ${ZNAJDZ_POLA}
  const p = znajdzPola(${wszedzie ? 'true' : 'false'});
  if (!p) return null;
  const r = (p.haslo || p.login || p.kod).getBoundingClientRect();
  return {
    haslo: Boolean(p.haslo), login: Boolean(p.login), hasloMa: Boolean(p.haslo && p.haslo.value),
    kod: Boolean(p.kod), kodMa: Boolean(p.kodMa),
    wartoscLoginu: p.login ? String(p.login.value || '').slice(0, 300) : '',
    kotwica: { x: r.left, y: r.top, w: r.width, h: r.height },
  };
})()`;

const SKRYPT_FOKUS = (co) => `(() => {
  ${ZNAJDZ_POLA}
  const p = znajdzPola(true);
  const e = p && p[${JSON.stringify(co)}];
  if (!e) return false;
  e.scrollIntoView({ block: 'center' });
  e.focus();
  e.select?.();
  return document.activeElement === e;
})()`;

/** Wynik skryptu w osobnym świecie karty, z limitem czasu (zawieszona strona nie blokuje aplikacji). */
function wSwiecie(wc, kod, ms = 3000) {
  let zegar;
  return Promise.race([
    wc.executeJavaScriptInIsolatedWorld(SWIAT_PODPOWIEDZI, [{ code: kod }]),
    new Promise((_, zle) => {
      zegar = setTimeout(() => zle(new Error('strona nie odpowiada')), ms);
    }),
  ]).finally(() => clearTimeout(zegar));
}

const domenaGlowna = sejfy.domenaGlowna; // część adresu, pod którą zapisujemy hasło: login.otomoto.pl → otomoto.pl

const stronaDlaHasla = (u) => u && (u.protocol === 'https:' || (u.protocol === 'http:' && PRZEZ_HTTP.has(u.hostname)));
function adresKarty(id) {
  const v = karty.get(id);
  if (!v || v.webContents.isDestroyed()) return null;
  try {
    return new URL(v.webContents.getURL());
  } catch {
    return null;
  }
}

let podp = null; // widok okienka
let podpWysokosc = 0;
let podpWidac = false;
let podpStan = '';
let podpKarta = null;
let podpGotoweDo = 0;
let podpOstatnie = null; // ostatnie wykrycie (pozycja)
let podpPokazanie = 0; // rośnie przy każdym pojawieniu się okienka: wtedy zaczyna od nowa (lista albo formularz)
let podpPrzypiete = null; // {x, y}: człowiek przesunął okienko; zostaje tam, aż okienko zniknie
let podpChwyt = null; // pozycja widoku w chwili chwycenia nagłówka
let sprawdzanie = false;
let zegarPodpowiedzi = null;
const wstrzymane = new Map(); // karta -> { klucz, do }: okienko zamknięte przez człowieka albo chwilę po wpisaniu
const czekaNaHaslo = new Map(); // karta -> { wpisId, strona, do }: po kroku z samym e-mailem
const czekaNaKod = new Map(); // karta -> { wpisId, strona, do }: po haśle z wpisu z kluczem 2FA
const CZEKA_NA_KOD_MS = 180000;
let podpKrok = 'haslo';

function utworzPodpowiedz() {
  podp = new WebContentsView({
    webPreferences: { ...PREFERENCJE_STRONY, preload: path.join(__dirname, 'podpowiedz_preload.js') },
  });
  podp.setBackgroundColor('#00000000');
  podp.setVisible(false);
  podp.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  podp.webContents.on('will-navigate', (e) => e.preventDefault());
  podp.webContents.loadFile(path.join(__dirname, 'podpowiedz.html'), { query: { jezyk: teksty.jezyk() } });
  okno.contentView.addChildView(podp);
  clearInterval(zegarPodpowiedzi);
  zegarPodpowiedzi = setInterval(() => {
    sprawdzPodpowiedz().catch(() => {});
  }, CO_ILE_MS);
}

function schowajPodpowiedz() {
  if (!podpWidac || !podp) return;
  podpWidac = false;
  podpGotoweDo = 0;
  podpPrzypiete = null;
  podpChwyt = null;
  podp.setVisible(false);
}

function ustawPodpowiedz(w) {
  if (!okno || okno.isDestroyed() || !podp || !w) return;
  podpOstatnie = w;
  const v = karty.get(podpKarta);
  const zoom = v && !v.webContents.isDestroyed() ? v.webContents.getZoomFactor() : 1;
  const [szer, wys] = okno.getContentSize();
  const wysokosc = podpWysokosc || 280;
  const k = w.kotwica;
  // Karta okienka równo z lewą krawędzią pola, 6 px pod nim; bez miejsca pod spodem: nad polem.
  const x = Math.round(Math.min(Math.max(0, k.x * zoom - MARGINES_BOK), Math.max(0, szer - SZER_PODPOWIEDZI)));
  const g = wysokoscPaska();
  let y = Math.round(g + (k.y + k.h) * zoom + 6 - MARGINES_GORA);
  const nad = Math.round(g + k.y * zoom - 6 - (wysokosc - 26));
  if (y + wysokosc > wys && nad >= g) y = nad;
  let miejsce = { x, y: Math.max(g, y) };
  if (podpPrzypiete) miejsce = przytnijPodpowiedz(podpPrzypiete.x, podpPrzypiete.y, wysokosc);
  podp.setBounds({ ...miejsce, width: Math.min(SZER_PODPOWIEDZI, szer), height: wysokosc });
  if (!podpWidac) {
    podpWidac = true;
    okno.contentView.addChildView(podp); // na wierzch, nad kartą
    podp.setVisible(true);
  }
}

/** Przesunięte okienko zostaje w oknie, pod paskiem; margines na cień może wyjść poza krawędź. */
function przytnijPodpowiedz(x, y, wysokosc) {
  const [szer, wys] = okno.getContentSize();
  const g = wysokoscPaska();
  const xMax = Math.max(-MARGINES_BOK, szer - SZER_PODPOWIEDZI + MARGINES_BOK);
  const yMax = Math.max(g - MARGINES_GORA, wys - wysokosc + 26);
  return {
    x: Math.round(Math.min(Math.max(-MARGINES_BOK, x), xMax)),
    y: Math.round(Math.min(Math.max(g - MARGINES_GORA, y), yMax)),
  };
}

function wyslijDoPodpowiedzi(kanal, dane) {
  if (podp && !podp.webContents.isDestroyed()) podp.webContents.send(kanal, dane);
}

async function sprawdzPodpowiedz() {
  if (sprawdzanie || !okno || okno.isDestroyed() || !podp) return;
  if (!okno.isVisible() || okno.isMinimized()) return schowajPodpowiedz();
  const id = aktywna;
  const v = karty.get(id);
  const u = adresKarty(id);
  if (!v || !stronaDlaHasla(u)) return schowajPodpowiedz();
  const adres = u.href;
  sprawdzanie = true;
  let w = null;
  try {
    w = await wSwiecie(v.webContents, SKRYPT_WYKRYJ(false));
  } catch {
    w = null;
  } finally {
    sprawdzanie = false;
  }
  if (aktywna !== id || v.webContents.isDestroyed() || v.webContents.getURL() !== adres) return;
  const teraz = Date.now();
  if (!w) {
    if (teraz > podpGotoweDo) schowajPodpowiedz();
    return;
  }
  podpKarta = id;
  // Drugi krok logowania (po e-mailu): hasło z tego samego wpisu, bez pytania.
  const czeka = czekaNaHaslo.get(id);
  if (czeka && teraz > czeka.do) czekaNaHaslo.delete(id);
  else if (czeka && w.haslo && !w.hasloMa && sejfy.pasuje(czeka.strona, u.hostname, u.protocol)) {
    czekaNaHaslo.delete(id);
    ustawPodpowiedz(w);
    await zalogujZSejfu(id, czeka.wpisId, { tylkoHaslo: true }).catch(() => {});
    return;
  }
  // Krok z kodem 2FA po haśle z wpisu, który ma klucz: kod z aplikacji wpisujemy od razu.
  const czekaK = czekaNaKod.get(id);
  if (czekaK && teraz > czekaK.do) czekaNaKod.delete(id);
  else if (czekaK && w.kod && !w.kodMa && sejfy.pasuje(czekaK.strona, u.hostname, u.protocol)) {
    czekaNaKod.delete(id);
    ustawPodpowiedz(w);
    await wpiszKodZSejfu(id, czekaK.wpisId).catch(() => {});
    return;
  }
  if (teraz < podpGotoweDo) return ustawPodpowiedz(w);
  const klucz = `${u.origin}${u.pathname}`;
  const wst = wstrzymane.get(id);
  if (wst && wst.klucz === klucz && teraz < wst.do) return schowajPodpowiedz();
  if (w.hasloMa || w.kodMa) return schowajPodpowiedz(); // człowiek sam wpisuje na stronie
  const s = sejfy.sejf();
  let wpisy = s.doStrony(u.hostname, u.protocol, przegladarkaTej(id));
  if (w.kod) {
    wpisy = wpisy.filter((x) => x.dwuetapowe); // kod z SMS-a albo bez klucza w sejfie: wpisuje człowiek
    if (!wpisy.length) return schowajPodpowiedz();
  }
  if (!podpWidac) podpPokazanie += 1;
  podpKrok = w.haslo ? 'haslo' : w.login ? 'login' : 'kod';
  const stan = JSON.stringify({
    jezyk: teksty.jezyk(),
    pokazanie: podpPokazanie,
    strona: domenaGlowna(u.hostname),
    wpisy: kontaCzlowieka(id, wpisy),
    login: w.wartoscLoginu,
    szyfrowanie: s.dziala(),
    krok: podpKrok,
  });
  if (stan !== podpStan) {
    podpStan = stan;
    wyslijDoPodpowiedzi('podp-stan', JSON.parse(stan));
  }
  ustawPodpowiedz(w);
}

function poWpisaniu(id, u, tekst) {
  wstrzymane.set(id, { klucz: `${u.origin}${u.pathname}`, do: Date.now() + 5000 });
  podpGotoweDo = Date.now() + 1800;
  podpStan = '';
  wyslijDoPodpowiedzi('podp-gotowe', tekst);
}

/**
 * Wpisuje login i hasło z wpisu w formularz na karcie i wysyła go (przycisk albo Enter). Krok z samym e-mailem:
 * hasło w następnym kroku; wpis z kluczem 2FA: kod w kroku po haśle.
 */
async function zalogujZSejfu(id, wpisId, { tylkoHaslo = false } = {}) {
  const v = karty.get(id);
  const u = adresKarty(id);
  if (!v || !u) throw new Error(napisy().bledy.nieMaKarty);
  const w = sejfy.sejf().wpis(String(wpisId));
  if (!w) throw new Error(napisy().bledy.nieMaWpisu);
  const pola = await wSwiecie(v.webContents, SKRYPT_WYKRYJ(true));
  if (!pola || !(pola.haslo || pola.login)) throw new Error(napisy().bledy.bezFormularza);
  v.webContents.focus(); // klawiatura z okienka wraca na stronę
  const wpisz = async (co, zatwierdz) => {
    if (!(await wSwiecie(v.webContents, SKRYPT_FOKUS(co)))) throw new Error(napisy().bledy.nieKliknieto);
    await wpiszZSejfu(id, w.id, co, { zatwierdz });
  };
  const zLoginem = !tylkoHaslo && pola.login && w.login;
  if (!zLoginem && !pola.haslo) throw new Error(napisy().bledy.najpierwLogin);
  if (zLoginem) await wpisz('login', !pola.haslo);
  if (pola.haslo) await wpisz('haslo', true);
  else if (zLoginem) czekaNaHaslo.set(id, { wpisId: w.id, strona: w.strona, do: Date.now() + CZEKA_NA_HASLO_MS });
  if (pola.haslo && w.dwuetapowe) czekaNaKod.set(id, { wpisId: w.id, strona: w.strona, do: Date.now() + CZEKA_NA_KOD_MS });
  poWpisaniu(id, u, pola.haslo ? napisy().hasla.loguje : napisy().hasla.emailWpisany);
  return { ok: true };
}

/** Krok z kodem 2FA: wpisuje bieżący kod z klucza zapisanego we wpisie i wysyła formularz. */
async function wpiszKodZSejfu(id, wpisId) {
  const v = karty.get(id);
  const u = adresKarty(id);
  if (!v || !u) throw new Error(napisy().bledy.nieMaKarty);
  v.webContents.focus();
  if (!(await wSwiecie(v.webContents, SKRYPT_FOKUS('kod')))) throw new Error(napisy().bledy.bezPolaKodu);
  await wpiszZSejfu(id, String(wpisId), 'kod', { zatwierdz: true });
  poWpisaniu(id, u, napisy().hasla.kodWpisany);
  return { ok: true };
}

const zPodpowiedzi = (e) => podp && e.sender === podp.webContents;
const bezpiecznie = async (f) => {
  try {
    return await f();
  } catch (e) {
    return { ok: false, blad: String(e?.message || e) };
  }
};

ipcMain.on('podp-wysokosc', (e, h) => {
  if (!zPodpowiedzi(e)) return;
  podpWysokosc = Math.min(600, Math.max(60, Math.ceil(Number(h) || 0)));
  if (podpWidac && podpOstatnie) ustawPodpowiedz(podpOstatnie);
});
ipcMain.on('podp-chwyc', (e) => {
  if (!zPodpowiedzi(e) || !podpWidac || !podp) return;
  const b = podp.getBounds();
  podpChwyt = { x: b.x, y: b.y };
});
ipcMain.on('podp-przesun', (e, dx, dy) => {
  if (!zPodpowiedzi(e) || !podpWidac || !podpChwyt || !okno || okno.isDestroyed()) return;
  const x = podpChwyt.x + (Number.isFinite(dx) ? dx : 0);
  const y = podpChwyt.y + (Number.isFinite(dy) ? dy : 0);
  podpPrzypiete = przytnijPodpowiedz(x, y, podpWysokosc || 280);
  podp.setBounds({ ...podpPrzypiete, width: podp.getBounds().width, height: podpWysokosc || 280 });
});
ipcMain.on('podp-zamknij', (e) => {
  if (!zPodpowiedzi(e)) return;
  const u = adresKarty(podpKarta);
  if (u) wstrzymane.set(podpKarta, { klucz: `${u.origin}${u.pathname}`, do: Infinity });
  schowajPodpowiedz();
  karty.get(podpKarta)?.webContents.focus();
});
ipcMain.handle('podp-wpisz', (e, wpisId) => {
  if (!zPodpowiedzi(e) || !podpKarta) return { ok: false };
  const karta = podpKarta;
  return bezpiecznie(() => (podpKrok === 'kod' ? wpiszKodZSejfu(karta, String(wpisId)) : zalogujZSejfu(karta, String(wpisId))));
});
ipcMain.handle('podp-zapisz', (e, d) => {
  if (!zPodpowiedzi(e) || !podpKarta) return { ok: false };
  return bezpiecznie(async () => {
    const u = adresKarty(podpKarta);
    if (!stronaDlaHasla(u)) throw new Error(napisy().bledy.bezHttpsZapis);
    const wpis = sejfy.sejf().dodaj({ strona: domenaGlowna(u.hostname), login: String(d?.login || ''), haslo: String(d?.haslo || ''), ...przypiszDoTej(podpKarta) });
    return zalogujZSejfu(podpKarta, wpis.id);
  });
});

/** Czy na karcie jest formularz logowania; strona może go dorysować chwilę po załadowaniu, więc próbujemy do `ms`. */
async function maFormularzLogowania(id, ms = 4000) {
  const v = karty.get(id);
  if (!v || v.webContents.isDestroyed()) return false;
  const koniecCzekania = Date.now() + ms;
  while (Date.now() < koniecCzekania) {
    if (!v.webContents.isLoading()) {
      const w = await wSwiecie(v.webContents, SKRYPT_WYKRYJ(true), 2000).catch(() => null);
      if (w) return true;
    }
    await new Promise((r) => setTimeout(r, 300));
  }
  return false;
}

// --- okienko systemowe „login i hasło” (HTTP Basic/Digest) -----------------------------------------------------------
// Strona pyta o login i hasło zamiast pokazać formularz. Aplikacja odmawia od razu (strona pokaże „brak dostępu”), a
// człowiek wpisuje dane w naszym okienku albo wybiera wpis z sejfu; potem karta się odświeża i odpowiedź idzie raz, tylko
// do tej strony i tego „obszaru”. Kamil wie tylko, że strona o to pyta; może wskazać wpis z sejfu (bez widzenia hasła).
const httpKarty = new Map(); // karta -> { origin, host, realm, prosba }
const odpowiedziHttp = new Map(); // `${karta}|${origin}|${realm}` -> { login, haslo, zegar } (jedno użycie)
const adresWToku = new Map(); // karta -> adres nawigacji, która właśnie trwa
let oknoHttp = null; // { win, karta }

function nawigacjaKarty(id, url) {
  adresWToku.set(id, url);
  const h = httpKarty.get(id);
  if (h) {
    httpKarty.delete(id);
    usunProsbe(h.prosba);
  }
}

function porzucKarte(id) {
  uzyte.delete(id);
  ruchyKamila.delete(id);
  okienka.porzuc(id);
  trzymane.delete(id);
  otwartaPrzez.delete(id);
  kartyKamila.delete(id);
  zakonczPrzejecie(przejecieKarty(id), 'anulowane', { zostawOkno: true });
  nawigacjaKarty(id, '');
  adresWToku.delete(id);
  menedzerUprawnien?.zamknietaKarta(id);
  zTelefonu.zamknieta(id);
  for (const z of zamowione.get(id)?.splice(0) || []) z.gotowe({ stan: 'przerwano', powod: 'karta została zamknięta' });
  zamowione.delete(id);
  for (const p of [...prosbyOkna.values()]) if (p.karta === id) usunProsbe(p.id);
  if (oknoHttp?.karta === id && !oknoHttp.win.isDestroyed()) oknoHttp.win.close();
}

function logowanieHttp(id, szczegoly, info, odp) {
  let u;
  try {
    u = new URL(szczegoly.url);
  } catch {
    return odp();
  }
  const strona = adresWToku.get(id) || karty.get(id)?.webContents.getURL() || '';
  // Tylko strona główna karty (nie obrazek z obcego serwera), przez https (albo lokalnie do testów); nigdy proxy.
  if (info.isProxy || !stronaDlaHasla(u) || zrodloAdresu(strona) !== u.origin) return odp();
  const realm = String(info.realm || '').slice(0, 200);
  const klucz = `${id}|${u.origin}|${realm}`;
  const gotowa = odpowiedziHttp.get(klucz);
  if (gotowa) {
    odpowiedziHttp.delete(klucz);
    clearTimeout(gotowa.zegar);
    return odp(gotowa.login, gotowa.haslo);
  }
  odp();
  const stara = httpKarty.get(id);
  if (stara) usunProsbe(stara.prosba);
  const h = { origin: u.origin, host: u.hostname, realm, prosba: null };
  httpKarty.set(id, h);
  if (przejecieKarty(id)) return wyslijStan(); // trwa przejęcie: jego pasek ma już przycisk
  h.prosba = dodajProsbe({
    karta: id,
    rodzaj: 'http',
    tytul: napisy().http.tytulHosta(u.hostname),
    opis: realm ? napisy().prosby.obszar(realm) : napisy().prosby.httpOpis,
    przyciski: [
      { id: 'http', etykieta: napisy().prosby.wpiszLogin, glowny: true },
      { id: 'nie', etykieta: napisy().prosby.nieTeraz },
    ],
    wybierz: (p) => (p === 'http' ? otworzOkienkoHttp(id) : usunProsbe(h.prosba)),
  });
}

function odpowiedzHttp(karta, login, haslo) {
  const h = httpKarty.get(karta);
  const v = karty.get(karta);
  if (!h || !v || v.webContents.isDestroyed()) throw new Error(napisy().bledy.nieMaHttp);
  if (login.length > 1024 || haslo.length > 4096) throw new Error(napisy().bledy.zaDlugieHttp);
  const klucz = `${karta}|${h.origin}|${h.realm}`;
  clearTimeout(odpowiedziHttp.get(klucz)?.zegar);
  odpowiedziHttp.set(klucz, { login, haslo, zegar: setTimeout(() => odpowiedziHttp.delete(klucz), 60000) });
  v.webContents.reload();
}

function zalogujHttpZSejfu(karta, wpisId) {
  const h = httpKarty.get(karta);
  if (!h) throw new Error(napisy().bledy.nieMaHttp);
  const w = sejfy.sejf().wpis(String(wpisId));
  if (!w) throw new Error(napisy().bledy.nieMaWpisu);
  const u = new URL(h.origin);
  if (!sejfy.pasuje(w.strona, u.hostname, u.protocol)) {
    throw new Error(napisy().bledy.innaStrona(w.strona, u.hostname));
  }
  wpisaneWpisy.add(w.id);
  odpowiedzHttp(karta, w.login || '', w.haslo());
  return { ok: true };
}

function otworzOkienkoHttp(id) {
  if (!httpKarty.has(id)) return;
  if (oknoHttp && !oknoHttp.win.isDestroyed()) {
    oknoHttp.win.focus();
    return;
  }
  pokaz(id);
  const win = new BrowserWindow({
    parent: okno,
    modal: true,
    width: 420,
    height: 460,
    resizable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    show: false,
    title: napisy().http.okno,
    autoHideMenuBar: true,
    webPreferences: { ...PREFERENCJE_STRONY, preload: path.join(__dirname, 'http_logowanie_preload.js') },
  });
  oknoHttp = { win, karta: id };
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', (e) => e.preventDefault());
  win.once('ready-to-show', () => win.show());
  win.on('closed', () => {
    if (oknoHttp?.win === win) oknoHttp = null;
  });
  win.loadFile(path.join(__dirname, 'http_logowanie.html'), { query: { jezyk: teksty.jezyk() } });
}

const zOknaHttp = (e) => oknoHttp && !oknoHttp.win.isDestroyed() && e.sender === oknoHttp.win.webContents;
ipcMain.handle('http-stan', (e) => {
  if (!zOknaHttp(e)) return null;
  const h = httpKarty.get(oknoHttp.karta);
  if (!h) return null;
  const s = sejfy.sejf();
  const { karta } = oknoHttp;
  const wpisy = kontaCzlowieka(karta, s.doStrony(h.host, new URL(h.origin).protocol, przegladarkaTej(karta)));
  return { host: h.host, realm: h.realm, wpisy, szyfrowanie: s.dziala() };
});
ipcMain.handle('http-zaloguj', (e, d) => {
  if (!zOknaHttp(e)) return { ok: false };
  const { karta, win } = oknoHttp;
  return bezpiecznie(async () => {
    if (d?.wpisId) zalogujHttpZSejfu(karta, String(d.wpisId));
    else {
      const login = String(d?.login || '');
      const haslo = String(d?.haslo || '');
      if (!login && !haslo) throw new Error(napisy().http.wpisz);
      const h = httpKarty.get(karta);
      if (d?.zapisz && h && sejfy.sejf().dziala()) {
        try {
          sejfy.sejf().dodaj({ strona: domenaGlowna(h.host), login, haslo, ...przypiszDoTej(karta) });
        } catch {
          /* zapis się nie udał (np. taki wpis już jest): logujemy dalej */
        }
      }
      odpowiedzHttp(karta, login, haslo);
    }
    if (!win.isDestroyed()) win.close();
    // Kamil prosił o to logowanie: człowiek skończył, więc przejęcie też (i okno przeglądarki znika).
    zakonczPrzejecie(przejecieKarty(karta), 'zrobione');
    return { ok: true };
  });
});
ipcMain.on('http-anuluj', (e) => zOknaHttp(e) && oknoHttp.win.close());

// --- osobne okno logowania z czystym profilem --------------------------------------------------------------------
let logowanieTrwa = null; // { karta, okienko }

const czysteOkno = (co) =>
  logowanieOsobne.otworz({
    electron: require('electron'),
    ua: uaBazowy(),
    jezyki: jezykiPrzegladarki(),
    naglowki: naglowkiZadania,
    chronionePorty,
    preloady: [
      { type: 'frame', filePath: path.join(__dirname, 'strona_preload.js') },
      { type: 'service-worker', filePath: path.join(__dirname, 'strona_sw_preload.js') },
    ],
    domenaGlowna,
    preferencje: PREFERENCJE_STRONY,
    ...co,
  });

/** Człowiek loguje się na tym komputerze, a Kamil pracuje na innym (main.js podłącza to pod okno aplikacji). */
const tutaj = zalogujTutaj.utworz({ otworz: czysteOkno, domenaGlowna });

async function zalogujWOsobnymOknie(karta) {
  const id = karta && karty.has(karta) ? karta : aktywna;
  const u = adresKarty(id);
  if (!u || !zwyklyAdres(u.href)) throw new Error('na karcie nie ma strony, na którą można się zalogować');
  if (logowanieTrwa) {
    logowanieTrwa.okienko.pokaz();
    return { ok: false, juzOtwarte: true };
  }
  const okienko = czysteOkno({ adres: u.href, host: u.hostname, docelowa: sesja(przegladarkaKarty.get(karty.get(id))) });
  logowanieTrwa = { karta: id, okienko };
  try {
    const w = await okienko.wynik;
    const v = karty.get(id);
    if (w.ok && v && !v.webContents.isDestroyed()) {
      // localStorage tej strony (niektóre trzymają tam sesję) wpisujemy w karcie, gdy jest na tej samej stronie.
      if (w.magazyn?.wpisy?.length && adresKarty(id)?.origin === w.magazyn.zrodlo) {
        await wSwiecie(v.webContents, logowanieOsobne.ZAPISZ_MAGAZYN(w.magazyn.wpisy)).catch(() => {});
      }
      v.webContents.reload();
      zakonczPrzejecie(przejecieKarty(id), 'zrobione');
      // Okno przeglądarki pokazujemy tylko, gdy już było na ekranie (np. logowanie z paska). Schowane po przejęciu
      // albo w tle (Kamil sam otworzył logowanie) zostaje schowane: Kamil pracuje dalej na zalogowanej karcie.
      if (oknoWidac()) pokaz(id);
    }
    return { ok: w.ok, przeniesiono: w.przeniesiono, anulowano: w.anulowano };
  } finally {
    logowanieTrwa = null;
  }
}

// --- pobieranie plików (pobrania.js) ----------------------------------------------------------------------------------
let menedzerPobran = null;
function pobieranie() {
  if (!menedzerPobran) menedzerPobran = pobrania.utworz({ katalog: path.join(app.getPath('downloads'), 'Kamil') });
  return menedzerPobran;
}

// Pobrania zamówione przez Kamila (POST /pobierz): karta -> [{ adres, cel, maks, gotowe }]. will-download dopasowuje je po adresie.
const zamowione = new Map();
function zamowienieDla(karta, item) {
  const lista = karta ? zamowione.get(karta) : null;
  if (!lista?.length) return null;
  const adres = item.getURLChain?.()[0] || item.getURL();
  const i = lista.findIndex((z) => z.adres === adres);
  if (i < 0) return null;
  const [z] = lista.splice(i, 1);
  if (!lista.length) zamowione.delete(karta);
  return z;
}

const POBIERZ_MS = 170000;
/** Plik spod `adres` siecią i sesją karty prosto do `cel` (plik zlecenia „.pobieranie-…”). Zwraca nazwę, typ, rozmiar. */
function pobierzNaZamowienie(karta, adres, cel, maks) {
  const v = karty.get(karta);
  if (!v || v.webContents.isDestroyed()) throw new Error('nie ma takiej karty');
  if (!zwyklyAdres(adres) && !/^(blob|data):/i.test(adres)) throw new Error('pobieram tylko adresy http(s), blob: i data:');
  if (typeof cel !== 'string' || !path.isAbsolute(cel) || !path.basename(cel).startsWith('.pobieranie-') || fs.existsSync(cel)) {
    throw new Error('zły plik docelowy');
  }
  if (!fs.statSync(path.dirname(cel), { throwIfNoEntry: false })?.isDirectory()) throw new Error('nie ma folderu zlecenia');
  return new Promise((ok) => {
    const z = { adres, cel, maks: Number(maks) > 0 ? Number(maks) : 0, gotowe: null };
    const zegar = setTimeout(() => {
      const lista = zamowione.get(karta) || [];
      const i = lista.indexOf(z);
      if (i >= 0) {
        lista.splice(i, 1);
        return ok({ stan: 'przerwano', powod: 'strona nie zaczęła wysyłać pliku przez prawie 3 minuty' });
      }
      z.przerwij?.('pobieranie trwało dłużej niż 3 minuty');
    }, POBIERZ_MS);
    z.gotowe = (w) => {
      clearTimeout(zegar);
      ok(w);
    };
    if (!zamowione.has(karta)) zamowione.set(karta, []);
    zamowione.get(karta).push(z);
    v.webContents.downloadURL(adres);
  });
}

// --- uprawnienia stron (uprawnienia_stron.js) ---------------------------------------------------------------------
let menedzerUprawnien = null;
let infoAplikacji = null;
/** Mac zamyka aplikację, która bez opisu w Info.plist sięga po mikrofon albo kamerę: wtedy strona dostaje „nie” z notatką. */
function maOpisUzycia(typ) {
  if (process.platform !== 'darwin') return true;
  if (infoAplikacji === null) {
    try {
      infoAplikacji = fs.readFileSync(path.join(path.dirname(process.execPath), '..', 'Info.plist'), 'utf8');
    } catch {
      infoAplikacji = '';
    }
  }
  return infoAplikacji.includes(typ === 'camera' ? 'NSCameraUsageDescription' : 'NSMicrophoneUsageDescription');
}
function uprawnienia() {
  if (!menedzerUprawnien) {
    menedzerUprawnien = uprawnieniaStron.utworz({
      prosba: dodajProsbe,
      koniecProsby: usunProsbe,
      plikZgod: path.join(app.getPath('userData'), 'uprawnienia-stron.json'),
      moznaMedia: maOpisUzycia,
      dostepSystemu:
        process.platform === 'darwin'
          ? async (typ) => systemPreferences.getMediaAccessStatus(typ) === 'granted' || systemPreferences.askForMediaAccess(typ)
          : null,
    });
  }
  return menedzerUprawnien;
}

// --- adresy spoza sieci: blob:, data:, mailto:, linki do aplikacji -------------------------------------------------------
// Plik z blob:/data: zapisujemy jak zwykłe pobranie. Link do aplikacji, który ma wersję w przeglądarce (Zoom, Teams,
// Slack), otwieramy jako stronę. Inną znaną aplikację otworzy tylko człowiek przyciskiem w pasku. O wszystkim notatka.
const notatkiStron = []; // { karta, stan, ... } dla Kamila (zabiera je /uwagi)
const notujStrone = (n) => {
  notatkiStron.push(n);
  if (notatkiStron.length > 20) notatkiStron.shift();
};
const APLIKACJE = {
  ...dlaKamila.prosby.aplikacje, // te same klucze po angielsku; reszta to nazwy własne
  facetime: 'FaceTime',
  'facetime-audio': 'FaceTime',
  zoommtg: 'Zoom',
  zoomus: 'Zoom',
  msteams: 'Microsoft Teams',
  slack: 'Slack',
  skype: 'Skype',
  whatsapp: 'WhatsApp',
  tg: 'Telegram',
  spotify: 'Spotify',
  notion: 'Notion',
  figma: 'Figma',
  linear: 'Linear',
  'ms-word': 'Word',
  'ms-excel': 'Excel',
  'ms-powerpoint': 'PowerPoint',
};

/** Wersja linku do aplikacji w przeglądarce (albo ''), np. zoommtg://zoom.us/join?confno=1 → https://zoom.us/j/1. */
function wersjaWPrzegladarce(adres) {
  let u;
  try {
    u = new URL(adres);
  } catch {
    return '';
  }
  const q = u.searchParams;
  const proto = u.protocol.slice(0, -1).toLowerCase();
  if ((proto === 'zoommtg' || proto === 'zoomus') && /^\d{6,}$/.test(q.get('confno') || '')) {
    const host = /(^|\.)zoom\.(us|com)$/i.test(u.hostname) ? u.hostname : 'zoom.us';
    return `https://${host}/j/${q.get('confno')}${q.get('pwd') ? `?pwd=${encodeURIComponent(q.get('pwd'))}` : ''}`;
  }
  if (proto === 'msteams' && u.pathname.startsWith('/l/')) return `https://teams.microsoft.com${u.pathname}${u.search}`;
  if (proto === 'slack' && /^T[A-Z0-9]+$/.test(q.get('team') || '')) {
    const kanal = u.hostname === 'channel' && /^[CGD][A-Z0-9]+$/.test(q.get('id') || '') ? `/${q.get('id')}` : '';
    return `https://app.slack.com/client/${q.get('team')}${kanal}`;
  }
  return '';
}

const ostatnioObce = new Map(); // karta -> { adres, czas }: strona, która co chwilę woła ten sam link, nie zasypie paska
function obcyAdres(karta, adres, wNowejKarcie) {
  const v = karty.get(karta);
  if (!v || v.webContents.isDestroyed()) return;
  const wc = v.webContents;
  const host = (() => {
    try {
      return new URL(wc.getURL()).hostname;
    } catch {
      return '';
    }
  })();
  const proto = String(adres).split(':')[0].toLowerCase();
  if (proto === 'blob' || proto === 'data') {
    wc.downloadURL(adres); // will-download zapisze plik w Pobrane/Kamil i da notatkę „zapisano”
    return;
  }
  const poprzednio = ostatnioObce.get(karta);
  if (poprzednio && poprzednio.adres === adres && Date.now() - poprzednio.czas < 15000) return;
  ostatnioObce.set(karta, { adres, czas: Date.now() });
  const krotki = String(adres).slice(0, 160);
  const web = wersjaWPrzegladarce(adres);
  const tuz = web && web.split('#')[0] === wc.getURL().split('#')[0];
  if (web && !tuz) {
    notujStrone({ karta, strona: host, stan: 'aplikacja_w_przegladarce', aplikacja: APLIKACJE[proto] || proto, adres: krotki, web });
    if (wNowejKarcie) nowaKarta(web, null, przegladarkaKarty.get(v));
    else wc.loadURL(web).catch(() => {});
    return;
  }
  const aplikacja = APLIKACJE[proto];
  if (!aplikacja) {
    notujStrone({ karta, strona: host, stan: 'obcy_adres', adres: krotki });
    return;
  }
  notujStrone({ karta, strona: host, stan: 'aplikacja', aplikacja, adres: krotki, juzNaStronie: Boolean(tuz) });
  for (const p of prosbyOkna.values()) if (p.karta === karta && p.rodzaj === 'aplikacja') usunProsbe(p.id);
  let zegar = null;
  const nazwa = napisy().prosby.aplikacje[proto] || aplikacja;
  const id = dodajProsbe({
    karta,
    rodzaj: 'aplikacja',
    tytul: napisy().prosby.otworzyc(host || napisy().prosby.strona, nazwa),
    opis: krotki,
    przyciski: [
      { id: 'tak', etykieta: napisy().prosby.otworz(nazwa), glowny: true },
      { id: 'nie', etykieta: napisy().prosby.nie },
    ],
    wybierz: (wybor) => {
      clearTimeout(zegar);
      usunProsbe(id);
      if (wybor === 'tak') shell.openExternal(adres).catch(() => {});
      notujStrone({ karta, strona: host, stan: wybor === 'tak' ? 'aplikacja_otwarta' : 'aplikacja_odmowa', aplikacja });
    },
  });
  zegar = setTimeout(() => usunProsbe(id), 10 * 60 * 1000);
  zegar.unref?.();
}

// --- wydruk i klucze dostępu: strona_preload.js daje znać, że strona ich chciała -----------------------------------------
const ostatniWydruk = new Map(); // karta -> czas
ipcMain.on('kamil-strona', async (e, co) => {
  const karta = idKarty(e.sender);
  if (!karta) return;
  const wc = e.sender;
  let host = '';
  try {
    host = new URL(wc.getURL()).hostname;
  } catch {
    /* pusta karta */
  }
  if (co === 'passkey') {
    if (notatkiStron.some((n) => n.karta === karta && n.stan === 'passkey')) return undefined;
    return notujStrone({ karta, strona: host, stan: 'passkey' });
  }
  if (co !== 'drukuj') return;
  if (Date.now() - (ostatniWydruk.get(karta) || 0) < 10000) return;
  ostatniWydruk.set(karta, Date.now());
  try {
    const pdf = await wc.printToPDF(KARTKA);
    pobieranie().zapiszWydruk(karta, wc.getURL(), wc.getTitle(), pdf);
  } catch (blad) {
    notujStrone({ karta, strona: host, stan: 'wydruk_blad', powod: String(blad?.message || blad) });
  }
});

// Pole `prompt` na stronie: strona stoi (sendSync), dopóki nie dostanie odpowiedzi.
ipcMain.on('kamil-prompt', (e, tekst, domyslny) => {
  const karta = idKarty(e.sender);
  const gotowe = (t) => {
    e.returnValue = t;
  };
  if (!karta) return gotowe(null);
  return okienka.zapytaj(karta, { tekst, domyslny, adres: e.senderFrame?.url || e.sender.getURL() }, gotowe);
});

function idKarty(wc) {
  for (const [id, v] of karty) if (v.webContents === wc) return id;
  return null;
}

/** Co Kamil powinien wiedzieć o karcie poza treścią strony: pobrania, okienko „login i hasło”, przejęcie. */
async function uwagiKarty(karta) {
  const h = karta ? httpKarty.get(karta) : null;
  const p = karta ? przejecieKarty(karta) : null;
  return {
    pobrania: menedzerPobran ? menedzerPobran.notatki() : [],
    pobieraSie: menedzerPobran ? menedzerPobran.trwajace(karta) : [],
    uprawnienia: menedzerUprawnien ? menedzerUprawnien.notatki() : [],
    czekaUprawnienie: menedzerUprawnien ? menedzerUprawnien.czekajace(karta) : [],
    strona: notatkiStron.splice(0),
    http: h ? { host: h.host, realm: h.realm } : null,
    przejecie: p ? opisPrzejecia(p) : null,
    logowanie: karta && !h && !okienka.otwarte(karta) ? await logowanieNaKarcie(karta) : null,
  };
}

/** Formularz logowania na karcie i ile kont do tej strony jest w sejfie (bez loginów i haseł): Kamil loguje się sam. */
async function logowanieNaKarcie(karta) {
  const v = karty.get(karta);
  const u = adresKarty(karta);
  if (!v || v.webContents.isDestroyed() || !stronaDlaHasla(u)) return null;
  const w = await wSwiecie(v.webContents, SKRYPT_WYKRYJ(true), 1500).catch(() => null);
  if (!w || !(w.haslo || w.login)) return null;
  let konta = 0;
  let inne = 0; // konta przypisane do innej przeglądarki, z której korzysta zespół (o prywatnych nie mówimy)
  try {
    const wpisy = sejfy.sejf().doStrony(u.hostname, u.protocol, przegladarkaTej(karta));
    const wspolne = new Set(lista().lista().filter((w) => !w.prywatna).map((w) => w.id));
    konta = wpisy.filter((w) => w.tutaj).length;
    inne = wpisy.filter((w) => !w.tutaj && w.przegladarki.some((x) => wspolne.has(x))).length;
  } catch {
    konta = 0;
  }
  return { formularz: true, konta, inne, strona: domenaGlowna(u.hostname) };
}

// --- most dla Kamila --------------------------------------------------------------------------------------------------
function odpowiedz(res, kod, dane) {
  // Gdyby strona pokazała hasło albo klucz 2FA (pole „pokaż hasło”, adres, tekst strony), Kamil dostaje „[ukryte hasło]”.
  const tresc = JSON.stringify(sejfy.zakryjTajne(dane, tajneTeraz()));
  res.writeHead(kod, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
  res.end(tresc);
}

function czytajJson(req) {
  return new Promise((ok, zle) => {
    let rozmiar = 0;
    const kawalki = [];
    req.on('data', (k) => {
      rozmiar += k.length;
      if (rozmiar > 1024 * 1024) {
        zle(new Error('za duże zapytanie'));
        req.destroy();
      } else kawalki.push(k);
    });
    req.on('end', () => {
      try {
        ok(kawalki.length ? JSON.parse(Buffer.concat(kawalki).toString('utf8')) : {});
      } catch {
        zle(new Error('zły JSON'));
      }
    });
    req.on('error', zle);
  });
}

// Trasy, które same działają na stronie: gdy strona pyta w okienku, Kamil dostaje to pytanie zamiast czekać na nic.
const STAJE_NA_OKIENKU = new Set(['POST /sejf/wpisz', 'POST /sejf/zaloguj', 'POST /pobierz']);

async function obsluz(req, res, klucz, port) {
  // Tylko Kamil: dokładny host, bez nagłówka Origin (strony w przeglądarkach go wysyłają) i z kluczem.
  const podany = Buffer.from(String(req.headers['x-klucz'] || ''));
  if (
    req.headers.host !== `127.0.0.1:${port}` ||
    req.headers.origin !== undefined ||
    podany.length !== klucz.length ||
    !crypto.timingSafeEqual(podany, klucz)
  ) {
    return odpowiedz(res, 403, { blad: 'brak dostępu' });
  }
  const trasa = `${req.method} ${req.url}`;
  try {
    const d = req.method === 'POST' ? await czytajJson(req) : {};
    if (typeof d.karta === 'string') await zTelefonu.oddajKarte(d.karta);
    const blokada = blokadaPrzejecia(trasa, d);
    if (blokada) return odpowiedz(res, 409, { blad: blokada });
    await doUzycia(trasa, d);
    if (STAJE_NA_OKIENKU.has(trasa)) {
      const stoi = okienka.przeszkoda(String(d.karta));
      if (stoi) throw stoi;
    }
    switch (trasa) {
      case 'GET /karty':
        return odpowiedz(res, 200, { karty: listaKart(), aktywna });
      case 'POST /nowa': {
        const adres = typeof d.adres === 'string' && (zwyklyAdres(d.adres) || d.adres === 'about:blank') ? d.adres : 'about:blank';
        const id = nowaKarta(adres, null, wskazana(d), czlowiekPomaga());
        kartyKamila.add(id);
        poPracy = false;
        uspijNieuzywane().catch(() => {});
        return odpowiedz(res, 200, { id });
      }
      case 'POST /po-pracy': // Kamil skończył wszystkie zlecenia: jego przeczytane karty mogą zasnąć
        poPracy = true;
        return odpowiedz(res, 200, { ok: true });
      case 'GET /przegladarki':
        return odpowiedz(res, 200, { przegladarki: opisPrzegladarek(), kolory: przegladarki.KOLORY });
      case 'POST /przegladarki/dodaj': {
        const wpis = lista().dodaj({ nazwa: d.nazwa, kolor: d.kolor, prywatna: d.prywatna });
        wyslijStan();
        return odpowiedz(res, 200, wpis);
      }
      case 'POST /przegladarki/zmien': {
        const wpis = lista().zmien(d.id, { nazwa: d.nazwa, kolor: d.kolor, prywatna: d.prywatna });
        wyslijStan();
        return odpowiedz(res, 200, wpis);
      }
      case 'POST /przegladarki/usun':
        return odpowiedz(res, 200, await usunPrzegladarke(d.id));
      case 'POST /przelacz':
        przelacz(String(d.id));
        return odpowiedz(res, 200, { ok: true });
      case 'POST /trzymaj': {
        const karta = String(d.karta);
        if (!karty.has(karta)) throw new Error('nie ma takiej karty');
        trzymane.set(karta, Date.now() + usypianie.TRZYMAJ_MS);
        return odpowiedz(res, 200, { ok: true });
      }
      case 'POST /cdp':
        kamilCos();
        if (d.zmienia === true && karty.has(d.karta)) karty.get(d.karta).webContents.__ruszana = true;
        return odpowiedz(res, 200, { wynik: await polecenie(String(d.karta), String(d.metoda), d.parametry, d.czas) });
      case 'POST /okienko/odpowiedz': {
        const stoi = okienka.przeszkoda(String(d.karta));
        if (stoi?.kod === 409) throw stoi; // na okienko odpowiada człowiek, który ma teraz tę kartę
        ruchyKamila.set(String(d.karta), Date.now());
        return odpowiedz(res, 200, okienka.odpowiedz(String(d.karta), String(d.id), d.ok === true, d.tekst));
      }
      case 'POST /okienko/komunikaty':
        return odpowiedz(res, 200, { komunikaty: przejecieKarty(d.karta) ? [] : okienka.komunikaty(String(d.karta)) });
      case 'POST /pokaz': {
        const karta = typeof d.karta === 'string' && karty.has(d.karta) ? d.karta : aktywna;
        // Z sejfem: okno „Hasła” w aplikacji z wpisaną stroną karty (człowiek zapisuje tam login i hasło).
        if (d.sejf) {
          sejfy.pokaz(typeof d.strona === 'string' ? d.strona : hostKarty(karta));
          return odpowiedz(res, 200, { ok: true, pokazano: true });
        }
        // Do logowania: okno tylko z formularzem na karcie (człowiek ma trafić od razu na pola, nie na stronę główną).
        const formularz = d.logowanie && karta ? await maFormularzLogowania(karta) : null;
        if (d.logowanie && !formularz && !d.wymus) return odpowiedz(res, 200, { ok: true, pokazano: false, formularz: false });
        if (karta) wstrzymane.delete(karta);
        pokaz(typeof d.karta === 'string' ? d.karta : null);
        return odpowiedz(res, 200, { ok: true, pokazano: true, formularz });
      }
      case 'POST /sejf':
        return odpowiedz(res, 200, sejfKarty(String(d.karta)));
      case 'POST /sejf/strona': // czy jest konto do strony, o którą Kamil prosi w formularzu; bez loginów
        return odpowiedz(res, 200, { jest: sejfy.sejf().doStrony(String(d.strona || '')).length > 0 });
      case 'POST /sejf/wpisz': {
        const co = ['login', 'kod'].includes(d.co) ? d.co : 'haslo';
        tylkoTutaj(String(d.karta), d.id);
        return odpowiedz(res, 200, await wpiszZSejfu(String(d.karta), d.id, co, { zatwierdz: d.zatwierdz === true }));
      }
      case 'POST /przejecie': {
        const karta = typeof d.karta === 'string' && karty.has(d.karta) ? d.karta : aktywna;
        // Logowanie: najpierw formularz na karcie (człowiek ma trafić od razu na pola, nie na stronę główną).
        // Okienko systemowe „login i hasło” też się liczy.
        if (d.powod === 'logowanie' && d.sprawdz && karta && !httpKarty.has(karta) && !(await maFormularzLogowania(karta))) {
          return odpowiedz(res, 200, { id: null, karta, pokazano: false, formularz: false });
        }
        return odpowiedz(res, 200, zacznijPrzejecie({ karta, powod: String(d.powod || ''), opis: d.opis, pokazOkno: d.pokaz !== false }));
      }
      case 'POST /przejecie/stan': {
        const p = przejecia.get(String(d.id));
        if (!p) return odpowiedz(res, 200, { stan: 'nie_ma' });
        return odpowiedz(res, 200, opisPrzejecia(p));
      }
      case 'POST /przejecie/koniec': {
        const p = przejecia.get(String(d.id));
        zakonczPrzejecie(p, d.stan === 'zrobione' ? 'zrobione' : 'anulowane');
        return odpowiedz(res, 200, p ? opisPrzejecia(p) : { stan: 'nie_ma' });
      }
      case 'POST /przejecie/klatka':
        return odpowiedz(res, 200, await klatkaPodgladu(przejecieCzlowieka(d.id), Number(d.najwyzej) || 0));
      case 'POST /przejecie/wejscie':
        await wejscieCzlowieka(przejecieCzlowieka(d.id), { ...d, id: d.okienko }).catch((e) => {
          if (!(e instanceof okienkaStron.Zatrzymane)) throw e; // ruch doszedł, a strona odpowiedziała okienkiem
        });
        return odpowiedz(res, 200, { ok: true });
      case 'POST /przejecie/logowanie':
        return odpowiedz(res, 200, await zTelefonu.stan(przejecieCzlowieka(d.id)));
      case 'POST /przejecie/zaloguj':
        return odpowiedz(res, 200, await zTelefonu.zaloguj(przejecieCzlowieka(d.id), d));
      case 'POST /przejecie/zalogowanie':
        return odpowiedz(res, 200, await zTelefonu.przenies(przejecieCzlowieka(d.id), d));
      case 'GET /przejecia':
        return odpowiedz(res, 200, { przejecia: [...przejecia.values()].map(opisPrzejecia) });
      case 'GET /obecnosc':
        return odpowiedz(res, 200, { nieobecny: nieobecny(), widac: Boolean(okno && !okno.isDestroyed() && okno.isVisible()) });
      case 'POST /pobierz':
        kamilCos();
        return odpowiedz(res, 200, await pobierzNaZamowienie(String(d.karta), String(d.adres || ''), d.cel, d.maks));
      case 'POST /uwagi':
        return odpowiedz(res, 200, await uwagiKarty(typeof d.karta === 'string' ? d.karta : null));
      case 'POST /zaloguj-osobno': {
        const karta = typeof d.karta === 'string' && karty.has(d.karta) ? d.karta : aktywna;
        if (!adresKarty(karta) || !zwyklyAdres(adresKarty(karta).href)) throw new Error('na karcie nie ma strony do logowania');
        if (nieobecny()) return odpowiedz(res, 200, { ok: false, pokazano: false, nieobecny: true });
        zalogujWOsobnymOknie(karta).catch(() => {});
        return odpowiedz(res, 200, { ok: true, pokazano: true });
      }
      case 'POST /sejf/http':
        tylkoTutaj(String(d.karta), d.id);
        return odpowiedz(res, 200, zalogujHttpZSejfu(String(d.karta), d.id));
      case 'POST /sejf/zaloguj':
        tylkoTutaj(String(d.karta), d.id);
        return odpowiedz(res, 200, await zalogujZSejfu(String(d.karta), String(d.id)));
      case 'POST /napraw': {
        // „Napraw” w komunikatorze: okno aplikacji od razu w miejscu, gdzie człowiek łączy to, co się rozłączyło.
        const co = String(d.co || '').slice(0, 200);
        if (!naEkran || !co) return odpowiedz(res, 200, { ok: false });
        naEkran('napraw-pokaz', { co });
        return odpowiedz(res, 200, { ok: true });
      }
      case 'POST /ekran': {
        // „Otwórz panel” w komunikatorze: okno aplikacji od razu na tym panelu.
        const panel = Number(d.panel);
        if (!naEkran || d.strona !== 'panele' || !Number.isSafeInteger(panel) || panel < 1) return odpowiedz(res, 200, { ok: false });
        naEkran('ekran-pokaz', { strona: 'panele', panel });
        return odpowiedz(res, 200, { ok: true });
      }
      case 'POST /powiadom': {
        // Powiadomienie systemowe do właściciela od Kamila („skończyłem X”); kliknięcie pokazuje okno aplikacji.
        if (!Notification.isSupported()) return odpowiedz(res, 200, { ok: false, powod: 'system nie pokazuje powiadomień' });
        const n = new Notification({ title: String(d.tytul || 'Kamil').slice(0, 120), body: String(d.tekst || '').slice(0, 300) });
        raportProblemu.pilnujPowiadomienia(n, path.join(app.getPath('userData'), 'kamil.log'));
        n.on('click', () => app.emit('activate'));
        n.show();
        return odpowiedz(res, 200, { ok: true });
      }
      case 'POST /zamknij-karte':
        await zamknijKarteKamila(String(d.karta));
        return odpowiedz(res, 200, { ok: true });
      case 'POST /zamknij':
        zamknijKarty(d.przegladarka);
        return odpowiedz(res, 200, { ok: true });
      default:
        return odpowiedz(res, 404, { blad: 'nie ma takiej trasy' });
    }
  } catch (e) {
    if (e instanceof okienkaStron.Zatrzymane) return odpowiedz(res, e.kod, { blad: e.message, okienko: e.okienko });
    return odpowiedz(res, 400, { blad: String(e?.message || e) });
  }
}

/** Uruchamia most. Zwraca adres i klucz dla procesu `kamil` (zmienne OPENKAMIL_PRZEGLADARKA_MOST i _KLUCZ). */
function wlacz({ portyDoOchrony = [], pokazNaEkranie = null } = {}) {
  naEkran = pokazNaEkranie;
  setInterval(() => uspijNieuzywane().catch(() => {}), usypianie.CZASY.coIleMs).unref?.();
  lista().posprzataj(); // dane usuniętych przeglądarek, zanim ktoś otworzy ich sesje
  przypieteStrony = przypiete.utworz({ katalog: app.getPath('userData') });
  // Kafelki bez ikony (np. przypięte, zanim strona dała się pobrać): jedna spokojna próba po starcie, po kolei.
  setTimeout(async () => {
    for (const w of przypieteStrony.lista().filter((x) => !x.ikona)) await ikonaDlaWpisu(w, []).catch(() => {});
  }, 5000).unref?.();
  const klucz = crypto.randomBytes(32).toString('hex');
  const kluczB = Buffer.from(klucz);
  return new Promise((ok, zle) => {
    const serwer = http.createServer((req, res) => {
      obsluz(req, res, kluczB, serwer.address().port).catch(() => odpowiedz(res, 500, { blad: 'błąd mostu' }));
    });
    serwer.on('error', zle);
    serwer.listen(0, '127.0.0.1', () => {
      const { port } = serwer.address();
      for (const p of [port, ...portyDoOchrony]) chronionePorty.add(Number(p));
      ok({ adres: `http://127.0.0.1:${port}`, klucz });
    });
  });
}

// --- pasek w pokazanym oknie (człowiek) ---------------------------------------------------------------------------
const zPaska = (e) => pasek && e.sender === pasek.webContents;
const zdanie = (blad) => {
  const tekst = String(blad?.message || blad);
  return `${tekst.charAt(0).toUpperCase()}${tekst.slice(1)}.`;
};

ipcMain.on('pasek-idz', (e, tekst) => {
  if (!zPaska(e)) return;
  let a = String(tekst || '').trim();
  if (!a) return;
  if (!/^[a-z][a-z0-9+.-]*:/i.test(a)) {
    a = /^[^\s/]+\.[^\s/]{2,}(\/.*)?$/.test(a) ? `https://${a}` : `https://www.google.com/search?q=${encodeURIComponent(a)}`;
  }
  if (!zwyklyAdres(a)) return;
  if (!aktywna) nowaKarta(a);
  else {
    uzylCzlowiek(aktywna);
    karty.get(aktywna)?.webContents.loadURL(a).catch(() => {});
  }
});
/** Strona, na której człowiek właśnie nacisnął przycisk paska. */
function naPasku(e) {
  if (!zPaska(e) || !karty.has(aktywna)) return null;
  uzylCzlowiek(aktywna);
  return karty.get(aktywna).webContents;
}
ipcMain.on('pasek-wstecz', (e) => naPasku(e)?.navigationHistory.goBack());
ipcMain.on('pasek-dalej', (e) => naPasku(e)?.navigationHistory.goForward());
ipcMain.on('pasek-odswiez', (e) => naPasku(e)?.reload());
ipcMain.on('pasek-karta', (e, id) => {
  if (!zPaska(e) || !karty.has(id)) return;
  uzylCzlowiek(id);
  przelacz(id);
});
ipcMain.on('pasek-nowa', (e) => {
  if (!zPaska(e)) return;
  nowaKarta('about:blank');
  fokusAdresu();
});

// Przełącznik przeglądarek. Menu jest systemowe, bo pasek ma 80 punktów wysokości i lista by się w nim nie zmieściła.
const kropki = new Map();
function kropka(kolor) {
  if (!kropki.has(kolor)) {
    const bok = pasekPrzegladarek.KROPKA * 2;
    kropki.set(kolor, nativeImage.createFromBitmap(pasekPrzegladarek.pikseleKropki(kolor, bok), { width: bok, height: bok, scaleFactor: 2 }));
  }
  return kropki.get(kolor);
}

/** Formularz nazwy i koloru w pasku; bez id: nowa przeglądarka. */
function formularzPrzegladarki(id = null) {
  const wpis = id ? lista().znajdz(id) : null;
  pasek?.webContents.focus();
  pasek?.webContents.send('formularz-przegladarki', wpis || { id: null, kolor: lista().wolnyKolor() });
}

async function zapytajOUsuniecie(id) {
  const w = lista().znajdz(id);
  const { response } = await dialog.showMessageBox(okno, {
    type: 'warning',
    message: napisy().przegladarka.usunPytanie(w.nazwa),
    detail: napisy().przegladarka.usunOpis,
    buttons: [napisy().anuluj, napisy().przegladarka.usun],
    defaultId: 0,
    cancelId: 0,
  });
  if (response === 1) await usunPrzegladarke(id);
}

ipcMain.on('pasek-przegladarki-menu', (e, x, y) => {
  if (!zPaska(e)) return;
  const spokojnie = (f) => (id) => Promise.resolve().then(() => f(id)).catch(() => wyslijStan()); // wpis mógł zniknąć, gdy menu było otwarte
  const akcje = { wybierz: spokojnie(pokazPrzegladarke), dodaj: () => formularzPrzegladarki(), zmien: spokojnie(formularzPrzegladarki), usun: spokojnie(zapytajOUsuniecie) };
  const pozycje = pasekPrzegladarek.pozycjeMenu({ lista: lista().lista(), biezaca, akcje, ikona: kropka });
  Menu.buildFromTemplate(pozycje).popup({ window: okno, x: Math.round(Number(x) || 0), y: Math.round(Number(y) || 0) });
});
ipcMain.on('pasek-przegladarka-dodaj', (e) => zPaska(e) && formularzPrzegladarki());
ipcMain.on('pasek-formularz', (e, otwarty) => {
  if (!zPaska(e)) return;
  formularzPaska = Boolean(otwarty);
  if (formularzPaska) schowajPodpowiedz();
  ulozWidoki();
});
ipcMain.handle('pasek-przegladarka-zapisz', (e, d) => {
  if (!zPaska(e)) return { ok: false, blad: napisy().brakDostepu };
  try {
    const pola = { nazwa: String(d?.nazwa || ''), kolor: String(d?.kolor || ''), prywatna: d?.prywatna === true };
    if (d?.id) lista().zmien(String(d.id), pola);
    else pokazPrzegladarke(lista().dodaj(pola).id);
    wyslijStan();
    return { ok: true };
  } catch (blad) {
    return { ok: false, blad: zdanie(blad) };
  }
});
ipcMain.on('pasek-zamknij-karte', (e, id) => zPaska(e) && zamknijKarte(id));
ipcMain.on('pasek-sejf', (e) => zPaska(e) && sejfy.pokaz(hostKarty(aktywna)));
ipcMain.on('pasek-osobno', (e) => zPaska(e) && zalogujWOsobnymOknie(aktywna).catch(() => {}));
ipcMain.on('pasek-prosba', (e, id, przycisk, tekst) => {
  if (!zPaska(e)) return;
  const p = prosbyOkna.get(String(id));
  if (!p || !p.przyciski.some((b) => b.id === przycisk)) return;
  if (p.karta && p.karta !== aktywna && karty.has(p.karta)) przelacz(p.karta);
  p.wybierz(String(przycisk), typeof tekst === 'string' ? tekst : undefined);
});
ipcMain.on('pasek-prosba-pokaz', (e, id) => {
  if (!zPaska(e)) return;
  const p = prosbyOkna.get(String(id));
  if (p?.karta && karty.has(p.karta)) przelacz(p.karta);
});
ipcMain.handle('pasek-przypiete', (e) => (zPaska(e) && przypieteStrony ? przypieteStrony.lista() : []));
ipcMain.handle('pasek-przypnij', (e, d) => {
  if (!zPaska(e)) return { ok: false, blad: napisy().brakDostepu };
  try {
    const wpis = przypnij({ adres: String(d?.adres || ''), nazwa: String(d?.nazwa || ''), ikona: d?.ikona });
    return { ok: true, wpis };
  } catch (blad) {
    return { ok: false, blad: zdanie(blad) };
  }
});
ipcMain.handle('pasek-odepnij', (e, id) => {
  if (!zPaska(e) || !przypieteStrony) return [];
  przypieteStrony.usun(String(id));
  wyslijStan();
  return przypieteStrony.lista();
});
ipcMain.handle('pasek-kolejnosc', (e, ids) => (zPaska(e) && przypieteStrony ? przypieteStrony.kolejnosc(Array.isArray(ids) ? ids.map(String) : []) : []));
// „Przypnij tę stronę” na pasku: przełącznik dla strony w aktywnej karcie.
ipcMain.on('pasek-przypnij-te', (e) => {
  if (!zPaska(e) || !przypieteStrony) return;
  const v = karty.get(aktywna);
  const adres = v && !v.webContents.isDestroyed() ? v.webContents.getURL() : '';
  if (!zwyklyAdres(adres)) return;
  if (przypieteStrony.czyPrzypieta(adres)) {
    przypieteStrony.usunAdres(adres);
    wyslijPrzypiete();
    wyslijStan();
  } else {
    try {
      przypnij({ adres, nazwa: przypiete.krotkaNazwa(v.webContents.getTitle(), adres) });
    } catch {
      /* limit stron albo dziwny adres: przycisk po prostu nic nie zmieni */
    }
  }
});
// Kafelek na Nowej karcie: w tej karcie albo (Cmd/środkowy przycisk) w nowej.
ipcMain.on('pasek-otworz', (e, adres, wNowej) => {
  if (!zPaska(e)) return;
  const a = przypiete.adres(String(adres || ''));
  if (!a) return;
  if (wNowej || !aktywna) nowaKarta(a);
  else karty.get(aktywna)?.webContents.loadURL(a).catch(() => {});
});

/** Zamyka karty jednej przeglądarki albo (bez id) wszystkie. */
function zamknijKarty(przegladarka) {
  for (const [id, v] of [...karty]) if (przegladarka === undefined || przegladarkaKarty.get(v) === przegladarka) zamknijKarte(id);
}

function opisPrzegladarek() {
  const wKtorej = [...karty.values()].map((v) => przegladarkaKarty.get(v));
  return lista().lista().map((w) => ({ ...w, kart: wKtorej.filter((id) => id === w.id).length }));
}

const sesjaDoCzyszczenia = (id) => sesje.get(id) || session.fromPartition(przegladarki.partycja(id));

/** Usuwa przeglądarkę razem z jej logowaniami. Najpierw znika z listy, żeby nikt nie otworzył w niej nowej karty. */
async function usunPrzegladarke(id) {
  lista().usun(id);
  zamknijKarty(id);
  if (biezaca === id) biezaca = GLOWNA;
  ostatniaKarta.delete(id);
  const wynik = await profilPrzegladarki.wyczysc(sesjaDoCzyszczenia(id));
  sesje.delete(id);
  wyslijStan();
  return wynik; // czego nie udało się wyczyścić teraz, zniknie razem z katalogiem przy następnym starcie
}

/** „Usuń moje dane”: zamyka karty i czyści wszystkie przeglądarki (ciasteczka, dane stron, pamięć podręczna).
 * Zostaje jedna pusta, z domyślną nazwą. Zwraca jedno podsumowanie: krok udał się, gdy udał się w każdej. */
async function wyczyscProfil() {
  zamknijKarty();
  const wyniki = [];
  for (const id of lista().wszystkieId()) wyniki.push(await profilPrzegladarki.wyczysc(sesjaDoCzyszczenia(id)));
  lista().wyzeruj();
  for (const id of [...sesje.keys()]) if (id !== GLOWNA) sesje.delete(id);
  biezaca = GLOWNA;
  wyslijStan();
  return profilPrzegladarki.razem(wyniki);
}

function koniec() {
  konczymy = true;
}
// Zakończenie aplikacji (menu, SIGTERM, wylogowanie z systemu): okno przeglądarki ma się wtedy naprawdę zamknąć.
app.on('before-quit', koniec);

module.exports = {
  tutaj,
  przygotuj,
  wlacz,
  pokaz,
  koniec,
  wyczyscProfil,
  uaJakChrome,
  uaDla,
  logowanieGoogle,
  LOGOWANIE_GOOGLE,
  markiNaglowek,
  naglowkiZadania,
  zapiszProsbe,
  domenaGlowna,
  /** Człowiek zmienił język w aplikacji: pasek i tytuł okna od razu mówią nowym. */
  odswiezJezyk: wyslijStan,
};

// Samodzielnie (testy): `electron przegladarka.js --przegladarka-sam --dane=<katalog>` wypisuje adres i klucz mostu
// w pierwszej linii. (W Electronie require.main nie wskazuje skryptu startowego, stąd osobna flaga.)
if (process.argv.includes('--przegladarka-sam')) {
  const dane = process.argv.find((a) => a.startsWith('--dane='));
  if (dane) {
    app.setPath('userData', dane.slice(7));
    // Pobrania testu zostają w jego katalogu, nie w Pobranych człowieka.
    const pobrane = path.join(dane.slice(7), 'Pobrane');
    fs.mkdirSync(pobrane, { recursive: true });
    app.setPath('downloads', pobrane);
  }
  // Testy: `--usypiaj=<sekundy>` skraca czekanie na uśpienie.
  const usypiaj = Number(process.argv.find((a) => a.startsWith('--usypiaj='))?.slice(10)) * 1000;
  if (usypiaj) Object.assign(usypianie.CZASY, { dlugoMs: usypiaj, krotkoMs: usypiaj, coIleMs: 300 });
  // Testy i pomiary: `--pamiec=<MB>` ustawia limit stron, `--ciasno=<sekundy>` skraca czekanie kart Kamila.
  const flaga = (n) => Number(process.argv.find((a) => a.startsWith(`--${n}=`))?.slice(n.length + 3));
  if (flaga('pamiec')) limitMB = flaga('pamiec');
  const ciasno = flaga('ciasno') * 1000;
  if (ciasno) Object.assign(usypianie.CZASY, { ciasnoMs: ciasno, poPracyMs: ciasno, coIleMs: 300 });
  przygotuj();
  app.on('window-all-closed', () => {});
  app.whenReady().then(async () => {
    if (process.platform === 'darwin') app.dock?.hide();
    const m = await wlacz();
    process.stdout.write(`${JSON.stringify(m)}\n`);
    if (process.argv.includes('--pokaz')) {
      pokaz();
      setTimeout(() => process.stderr.write(`OKNO ${JSON.stringify(okno.getBounds())}\n`), 1500);
    }
  });
}
