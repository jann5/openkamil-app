'use strict';
// Menu aplikacji na Macu i okienka startu (serwer nie wstał, pytanie o autostart). Bez Electrona: main.js podaje akcje,
// a ten plik buduje szablony, więc test (menu-aplikacji.test.js) sprawdza, że każda pozycja ma nazwę w obu językach.
// Napisy są w teksty-aplikacji.js (polski i angielski, zgodnie z językiem okna).
// Domyślne menu Electrona (role fileMenu/editMenu/viewMenu) jest po angielsku, dlatego każda pozycja ma tu własny napis.

const teksty = require('./teksty-aplikacji');

/**
 * Menu systemu pod prawym przyciskiem w oknie: tylko w polu tekstowym i na odnośniku. Gdzie indziej menu ma ekran
 * (web/aplikacja, MenuElementu), a puste miejsce nie ma żadnego. `p`: parametry „context-menu” z Electrona.
 */
function szablonPrawegoPrzycisku(p, { kopiujOdnosnik, popraw }, t = teksty.t().menu) {
  if (p.isEditable) {
    const m = p.editFlags ?? {};
    const slowa = (p.dictionarySuggestions ?? []).slice(0, 4).map((x) => ({ label: x, click: () => popraw(x) }));
    return [
      ...slowa,
      ...(slowa.length ? [{ type: 'separator' }] : []),
      { role: 'cut', label: t.wytnij, enabled: !!m.canCut },
      { role: 'copy', label: t.kopiuj, enabled: !!m.canCopy },
      { role: 'paste', label: t.wklej, enabled: !!m.canPaste },
      { role: 'pasteAndMatchStyle', label: t.wklejBezFormatu, enabled: !!m.canPaste },
      { type: 'separator' },
      { role: 'selectAll', label: t.zaznaczWszystko },
    ];
  }
  return /^(https?|mailto):/.test(p.linkURL ?? '') ? [{ label: t.kopiujOdnosnik, click: () => kopiujOdnosnik(p.linkURL.replace(/^mailto:/, '')) }] : [];
}

/**
 * Menu aplikacji na Macu. akcje: { sprawdzAktualizacje, coNowego, oknoInternetowe?, znajdz?, hasla, pokazOkno, zapiszRaport, pokazDziennik },
 * menuPlikow: gotowa pozycja „Pliki na Macu”, deweloper: czy pokazać narzędzia deweloperskie (tylko poza wydaniem).
 */
function szablonMenuMac({ nazwa = 'OpenKamil', akcje, menuPlikow = null, deweloper = false, t = teksty.t().menu }) {
  const sep = { type: 'separator' };
  return [
    {
      label: nazwa,
      submenu: [
        { role: 'about', label: t.oAplikacji },
        { label: t.sprawdzAktualizacje, click: akcje.sprawdzAktualizacje },
        { label: t.coNowego, click: akcje.coNowego },
        sep,
        { role: 'services', label: t.uslugi },
        sep,
        { role: 'hide', label: t.ukryj },
        { role: 'hideOthers', label: t.ukryjPozostale },
        { role: 'unhide', label: t.pokazWszystkie },
        sep,
        { role: 'quit', label: t.zakoncz },
      ],
    },
    { label: t.plik, submenu: [{ role: 'close', label: t.zamknijOkno }] },
    ...(menuPlikow ? [menuPlikow] : []),
    {
      label: t.edycja,
      submenu: [
        { role: 'undo', label: t.cofnij },
        { role: 'redo', label: t.powtorz },
        sep,
        { role: 'cut', label: t.wytnij },
        { role: 'copy', label: t.kopiuj },
        { role: 'paste', label: t.wklej },
        { role: 'pasteAndMatchStyle', label: t.wklejBezFormatu },
        { role: 'delete', label: t.usun },
        { role: 'selectAll', label: t.zaznaczWszystko },
        ...(akcje.znajdz ? [sep, { label: t.znajdz, accelerator: 'CmdOrCtrl+F', click: akcje.znajdz }] : []),
      ],
    },
    {
      label: t.widok,
      submenu: [
        { role: 'reload', label: t.wczytajPonownie },
        ...(deweloper ? [{ role: 'toggleDevTools', label: t.narzedziaDeweloperskie }] : []),
        sep,
        { role: 'resetZoom', label: t.rzeczywistyRozmiar },
        { role: 'zoomIn', label: t.powieksz },
        { role: 'zoomOut', label: t.pomniejsz },
        sep,
        { role: 'togglefullscreen', label: t.pelnyEkran },
      ],
    },
    {
      label: t.okno,
      role: 'window', // macOS dopisuje tu listę otwartych okien
      submenu: [
        // Podgląd pracy Kamila i logowanie na stronach: hasła wpisuje człowiek, nie Kamil.
        ...(akcje.oknoInternetowe ? [{ label: t.oknoInternetowe, accelerator: 'CmdOrCtrl+Shift+B', click: akcje.oknoInternetowe }] : []),
        { label: t.hasla, accelerator: 'CmdOrCtrl+Shift+H', click: akcje.hasla },
        { label: t.openkamil, click: akcje.pokazOkno },
        sep,
        { role: 'minimize', label: t.minimalizuj },
        { role: 'zoom', label: t.powiekszOkno },
        sep,
        { role: 'front', label: t.wszystkoNaWierzch },
      ],
    },
    { label: t.pomoc, role: 'help', submenu: [{ label: t.zapiszRaport, click: akcje.zapiszRaport }, { label: t.pokazDziennik, click: akcje.pokazDziennik }] },
  ];
}

/**
 * Menu na Windowsie. Paska menu nie widać (okna go chowają), ale stąd działają skróty: Ctrl+C, Ctrl+F, powiększanie, F11.
 * Bez własnego menu Electron podstawia angielskie, a w nim narzędzia deweloperskie i linki do swojej strony.
 */
function szablonMenuWindows({ akcje, deweloper = false, t = teksty.t().menu }) {
  const [, plik, edycja, widok, okno, pomoc] = szablonMenuMac({ akcje, deweloper, t });
  const tylkoMac = ['zoom', 'front'];
  return [
    { ...plik, submenu: [...plik.submenu, { type: 'separator' }, { label: t.sprawdzAktualizacje, click: akcje.sprawdzAktualizacje }, { label: t.coNowego, click: akcje.coNowego }] },
    edycja,
    {
      ...widok,
      submenu: [
        ...widok.submenu,
        // Klawisz „+” bez Shift to na wielu klawiaturach „=”: ma powiększać tak samo jak w przeglądarce.
        { role: 'zoomIn', label: t.powieksz, accelerator: 'CmdOrCtrl+=', visible: false, acceleratorWorksWhenHidden: true },
      ],
    },
    { label: okno.label, submenu: okno.submenu.filter((p) => !tylkoMac.includes(p.role)) },
    { label: pomoc.label, submenu: pomoc.submenu },
  ];
}

/** Pytanie o start razem z komputerem przy pierwszym uruchomieniu (wcześniej autostart włączał się bez pytania). */
const pytanieAutostart = (t = teksty.t().start) => ({
  type: 'question',
  title: 'OpenKamil',
  message: t.autostart,
  detail: t.autostartOpis,
  buttons: [t.tak, t.nieTeraz],
  defaultId: 0,
  cancelId: 1,
});
const AUTOSTART_TAK = 0;

module.exports = { szablonMenuMac, szablonMenuWindows, szablonPrawegoPrzycisku, pytanieAutostart, AUTOSTART_TAK };
