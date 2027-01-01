'use strict';
// Windows w aplikacji. Większość z podstawionym systemem (działa też na Macu); testy „na prawdziwym Windowsie” są na końcu
// i przy błędzie wypisują, co dokładnie zostało, żeby dało się poprawić bez dostępu do tego komputera.
const test = require('node:test');
require('./miejsce-testow');
const assert = require('node:assert/strict');
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const w = require('./windows');
const menu = require('./menu-aplikacji');
const { SLOWNIKI, SLOWNIKI_WINDOWS } = require('./teksty-aplikacji');

const czytaj = (plik) => fs.readFileSync(path.join(__dirname, plik), 'utf8');
const DOM = 'C:\\Users\\Żaneta Łoś';
const ENV = { SystemDrive: 'C:', SystemRoot: 'C:\\Windows', ProgramFiles: 'C:\\Program Files', ProgramData: 'C:\\ProgramData' };

test('środowisko Kamila: to, czego potrzebuje system, bez kluczy i reszty z powłoki', () => {
  const s = w.srodowisko({ Path: 'C:\\x', SystemRoot: 'C:\\Windows', 'ProgramFiles(x86)': 'C:\\Program Files (x86)', PSModulePath: 'C:\\m', OneDrive: `${DOM}\\OneDrive`, OPENAI_API_KEY: 'sk-x', NODE_OPTIONS: '--inspect' });
  assert.deepEqual(s, {
    PATH: 'C:\\x', SYSTEMROOT: 'C:\\Windows', 'PROGRAMFILES(X86)': 'C:\\Program Files (x86)', PSMODULEPATH: 'C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\Modules;C:\\m', ONEDRIVE: `${DOM}\\OneDrive`,
    OPENKAMIL_DYSK_FOLDERY: 'desktop',
  });
});

test('PowerShell szuka poleceń najpierw w modułach systemu, a modułów PowerShella 7 nie dostaje', () => {
  const SYSTEM = 'C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\Modules';
  const wynik = (PSModulePath, reszta = { SystemRoot: 'C:\\Windows' }) => w.srodowisko({ PSModulePath, ...reszta }).PSMODULEPATH;
  const wspolne = 'C:\\Program Files\\WindowsPowerShell\\Modules';
  // Tak ma zwykły człowiek z Eksploratora: Program Files przed systemem.
  assert.equal(wynik(`${wspolne};C:\\WINDOWS\\system32\\WindowsPowerShell\\v1.0\\Modules\\`), `${SYSTEM};${wspolne}`);
  // A tak po uruchomieniu z PowerShella 7; własne foldery zostają w swojej kolejności.
  assert.equal(
    wynik(`${DOM}\\Documents\\PowerShell\\Modules;C:\\Program Files\\PowerShell\\Modules;c:\\program files\\powershell\\7\\Modules;D:\\moje;;${wspolne};${SYSTEM};${DOM}\\Documents\\WindowsPowerShell\\Modules`),
    `${SYSTEM};D:\\moje;${wspolne};${DOM}\\Documents\\WindowsPowerShell\\Modules`,
  );
  assert.equal(wynik('C:\\m', {}), 'C:\\m');
  assert.equal(wynik(undefined), undefined);
});

test('koniec Kamila: najpierw prośba i czas na zapis, potem pomocnik, na końcu sam Kamil', () => {
  const POMOC = { pomoc: ['kamil.exe', 'zamknij'], env: { PATH: 'x' } };
  // `pada`: po ilu sprawdzeniach Kamil znika; null: zawiesił się.
  const proba = (pada, opcje = {}, wejscie = true) => {
    const co = [];
    const p = { pid: 42, exitCode: null, signalCode: null, stdin: wejscie ? { destroy: () => co.push('prośba') } : null, kill: () => co.push('koniec') };
    const uruchom = (program, argumenty, o) => (co.push([program, ...argumenty, o.env.PATH].join(' ')), opcje.wynik || { status: 0 });
    const zyje = () => (co.at(-1) === 'żyje' || co.push('żyje'), pada === null || pada-- > 0);
    const zamknij = () => w.zamknijDrzewo(p, { ...POMOC, uruchom, zyje, zapisMs: 80, ...opcje });
    zamknij();
    zamknij(); // drugi raz nic nie robi
    assert.equal(p.zamkniety, true);
    return co;
  };
  assert.deepEqual(proba(2, { zapisMs: 5000 }), ['prośba', 'żyje']); // zdążył: nikt go nie zabija
  assert.deepEqual(proba(null), ['prośba', 'żyje', 'kamil.exe zamknij 42 x']);
  assert.deepEqual(proba(null, {}, false), ['kamil.exe zamknij 42 x']); // tryb deweloperski: bez wejścia
  for (const wynik of [{ error: new Error('ENOENT') }, { status: 1 }, { status: null, signal: 'SIGTERM' }])
    assert.deepEqual(proba(null, { wynik }), ['prośba', 'żyje', 'kamil.exe zamknij 42 x', 'koniec']);
  assert.deepEqual(proba(null, { pomoc: undefined }), ['prośba', 'żyje', 'koniec']);
  const zle = () => assert.fail('ten proces już nie działa');
  for (const martwy of [null, undefined, { pid: 1, exitCode: 1, signalCode: null, kill: zle }, { pid: 1, exitCode: null, signalCode: 'SIGTERM', kill: zle }]) w.zamknijDrzewo(martwy, { uruchom: zle });
});

test('foldery: wielkość liter i ukośnik na końcu nie robią różnicy, a podobna nazwa to inny folder', () => {
  assert.ok(w.tenSam(`${DOM}\\`, DOM.toUpperCase().replace('ŻANETA ŁOŚ', 'żaneta łoś')));
  assert.ok(w.wewnatrz(`${DOM.toLowerCase()}\\Documents`, DOM));
  assert.ok(!w.wewnatrz(`${DOM} 2\\Documents`, DOM));
  assert.ok(w.wewnatrz('D:\\Dane', 'D:\\'));
  assert.deepEqual(w.domyslneFoldery(DOM, [`${DOM}\\OneDrive\\Pulpit`, 'D:\\Dokumenty', 'd:\\dokumenty\\', null, '']), [DOM, 'D:\\Dokumenty']);
});

test('nie da się udostępnić dysku z Windowsem ani folderów systemu, a inny dysk i folder sieciowy tak', () => {
  for (const f of ['C:\\', 'c:\\', 'C:\\Windows\\Temp', 'C:\\Users', 'C:\\Users\\', 'C:\\Program Files\\X', 'C:\\Program Files (x86)', 'C:\\ProgramData', 'C:\\Users\\Marek', 'c:\\users\\marek\\Documents', 'C:\\Users\\Default', `${DOM} 2`])
    assert.ok(w.zakazanyFolder(f, ENV, DOM), f);
  for (const f of [DOM, 'D:\\', 'D:\\Faktury', '\\\\serwer\\wspolny', 'C:\\Projekty', 'C:\\Windows stare', `${DOM}\\Documents`, 'C:\\Users\\Public\\Skany']) assert.ok(!w.zakazanyFolder(f, ENV, DOM), f);
  // Konta na innym dysku niż Windows.
  const naD = { ...ENV, PUBLIC: 'D:\\Users\\Public' };
  for (const [f, zakaz] of [['D:\\Users', true], ['D:\\Users\\Marek', true], ['D:\\Users\\Ola\\Desktop', false], ['D:\\Users\\Public', false], ['D:\\Faktury', false]])
    assert.equal(w.zakazanyFolder(f, naD, 'D:\\Users\\Ola'), zakaz, f);
  assert.equal(w.zakazanyFolder('D:\\Faktury', { ...ENV, PUBLIC: 'D:\\Public' }, DOM), false); // publiczny wprost na dysku nie zamyka całego dysku
});

function menuFolderow(foldery, { odpowiedz = 1, wybrane = [] } = {}) {
  const zapisane = [];
  const bledy = [];
  const okienka = { pytaj: async (o) => (zapisane.pytanie = o, odpowiedz), wybierz: async () => wybrane, blad: (...a) => bledy.push(a) };
  const m = w.menuPlikow({ dom: DOM, znane: [`${DOM}\\Desktop`, 'D:\\Dokumenty'], foldery, zapisz: (l) => zapisane.push(l), okienka, t: SLOWNIKI_WINDOWS.pl.pliki, env: ENV });
  const kliknij = (napis) => m.submenu.find((p) => p.label === napis).click();
  return { m, zapisane, bledy, kliknij, t: SLOWNIKI_WINDOWS.pl.pliki };
}

test('menu folderów: folder domowy razem z przeniesionymi Dokumentami, w obie strony', async () => {
  const wyl = menuFolderow(['E:\\Archiwum']);
  await wyl.kliknij(wyl.t.domIPodfoldery);
  assert.deepEqual(wyl.zapisane[0], [DOM, 'D:\\Dokumenty', 'E:\\Archiwum']);
  assert.match(wyl.zapisane.pytanie.detail, /D:\\Dokumenty/);
  const wl = menuFolderow([DOM, 'D:\\Dokumenty', 'E:\\Archiwum']);
  assert.equal(wl.m.submenu.find((p) => p.type === 'checkbox').checked, true);
  await wl.kliknij(wl.t.domIPodfoldery);
  assert.deepEqual(wl.zapisane[0], ['E:\\Archiwum']);
  const rezygnacja = menuFolderow([], { odpowiedz: 0 });
  await rezygnacja.kliknij(rezygnacja.t.domIPodfoldery);
  assert.deepEqual([...rezygnacja.zapisane], []);
});

test('menu folderów: dodawanie, zakazany folder, cofanie jednego i wszystkich', async () => {
  const d = menuFolderow([DOM], { wybrane: ['E:\\R&D', 'e:\\r&d'] });
  await d.kliknij(d.t.dodaj);
  assert.deepEqual(d.zapisane[0], [DOM, 'E:\\R&D']);
  for (const zly of ['C:\\', 'C:\\Users\\Marek']) {
    const z = menuFolderow([DOM], { wybrane: ['E:\\Dobry', zly] });
    await z.kliknij(z.t.dodaj);
    assert.deepEqual([z.zapisane.length, z.bledy.length], [0, 1], zly);
  }
  const c = menuFolderow(['E:\\R&D', 'F:\\B']);
  c.m.submenu.find((p) => p.label === 'E:\\R&&D').submenu[0].click();
  c.kliknij(c.t.cofnijWszystko);
  assert.deepEqual([...c.zapisane], [['F:\\B'], []]);
});

test('okno mieści się na małym laptopie przy powiększeniu 200% i nie rośnie na dużym ekranie', () => {
  const chce = { width: 1180, height: 820, minWidth: 820, minHeight: 600 };
  assert.deepEqual(w.rozmiarOkna({ width: 960, height: 492 }, chce), { width: 960, height: 492, minWidth: 820, minHeight: 492 });
  assert.deepEqual(w.rozmiarOkna({ width: 2560, height: 1392 }, chce), chce);
});

test('nazwa systemu: Windows 11 rozpoznany po numerze kompilacji', () => {
  assert.equal(w.nazwaSystemu('10.0.19045'), 'Windows 10 (10.0.19045)');
  assert.equal(w.nazwaSystemu('10.0.26100'), 'Windows 11 (10.0.26100)');
  assert.deepEqual(['10.0.17763', '10.0.19045', '10.0.22631', '10.0.26100', 'x'].map(w.wersjaDlaStron), ['7.0.0', '10.0.0', '15.0.0', '19.0.0', null]);
});

test('liczba na pasku zadań: czytelny obrazek, zero go zdejmuje, brak okna nic nie psuje', () => {
  const bialych = (n) => {
    const b = w.obrazekLiczby(n);
    assert.equal(b.length, 32 * 32 * 4);
    let ile = 0;
    for (let i = 0; i < b.length; i += 4) {
      assert.ok(b[i] <= b[i + 3] && b[i + 1] <= b[i + 3] && b[i + 2] <= b[i + 3], 'kolor większy niż przezroczystość');
      if (b.readUInt32BE(i) === 0xffffffff) ile += 1;
    }
    return ile;
  };
  for (let n = 1; n <= 12; n++) assert.ok(bialych(n) > 60, String(n));
  assert.deepEqual(w.obrazekLiczby(10), w.obrazekLiczby(250));
  const co = [];
  const okno = { isDestroyed: () => false, setOverlayIcon: (...a) => co.push(a) };
  const obrazy = { createFromBitmap: (_b, o) => `obraz ${o.width}/${o.scaleFactor}` };
  w.pokazLiczbe(okno, 3, 'Czeka na Ciebie: 3', obrazy);
  w.pokazLiczbe(okno, 0, 'Czeka na Ciebie: 0', obrazy);
  w.pokazLiczbe(null, 3, '', obrazy);
  w.pokazLiczbe({ isDestroyed: () => true }, 3, '', obrazy);
  assert.deepEqual(co, [['obraz 32/2', 'Czeka na Ciebie: 3'], [null, '']]);
});

test('komputer nie usypia w trakcie pracy, a po niej usypia jak zwykle', async () => {
  const co = [];
  let pracuje = false;
  const c = w.czuwanie({ blokada: { start: (r) => (co.push(r), 7), stop: (id) => co.push(id) }, pracuje: async () => pracuje, coIleMs: 1e6 });
  await c.puls();
  pracuje = true;
  await c.puls();
  await c.puls();
  assert.equal(c.trwa(), true);
  pracuje = null; // Kamil nie odpowiada
  await c.puls();
  assert.deepEqual(co, ['prevent-app-suspension', 7]);
});

test('okna bez paska menu, a wyłączenie systemu kończy Kamila', () => {
  const app = { isPackaged: true, znak: null, setAppUserModelId: (z) => (app.znak = z), on: (_z, f) => (app.nowe = f) };
  let koniec = 0;
  w.przygotuj({ app, koniecSystemu: () => koniec++ });
  const okno = { setAutoHideMenuBar: (x) => (okno.auto = x), setMenuBarVisibility: (x) => (okno.pasek = x), on: (z, f) => (okno[z] = f) };
  app.nowe({}, okno);
  okno['session-end']();
  assert.deepEqual([app.znak, okno.auto, okno.pasek, koniec], ['com.openkamil.komputer', false, false, 1]);
  assert.equal(require('./package.json').build.appId, w.ZNAK_APLIKACJI);
});

test('menu na Windowsie: te same skróty, bez pozycji Maca i narzędzi deweloperskich', () => {
  const nic = () => {};
  const akcje = { sprawdzAktualizacje: nic, coNowego: nic, oknoInternetowe: nic, znajdz: nic, hasla: nic, pokazOkno: nic, zapiszRaport: nic, pokazDziennik: nic };
  const pozycje = (s) => s.flatMap((p) => [p, ...(p.submenu ? pozycje(p.submenu) : [])]);
  for (const j of ['pl', 'en']) {
    const t = SLOWNIKI_WINDOWS[j].menu;
    const s = menu.szablonMenuWindows({ akcje, t });
    assert.deepEqual(s.map((p) => p.label), [t.plik, t.edycja, t.widok, t.okno, t.pomoc]);
    const p = pozycje(s).filter((x) => x.type !== 'separator');
    assert.ok(p.every((x) => x.label));
    for (const rola of ['about', 'services', 'hide', 'unhide', 'zoom', 'front', 'window', 'help', 'toggleDevTools']) assert.ok(!p.some((x) => x.role === rola), rola);
    for (const rola of ['copy', 'paste', 'undo', 'close', 'zoomIn', 'zoomOut', 'togglefullscreen']) assert.ok(p.some((x) => x.role === rola), rola);
    assert.ok(p.some((x) => x.accelerator === 'CmdOrCtrl+F'));
  }
});

test('napisy na Windowsie: bez nazw z Maca, w obu językach te same podmiany', () => {
  const napisy = (o, k = '') => Object.entries(o).flatMap(([n, v]) => (typeof v === 'object' && v ? napisy(v, `${k}${n}.`) : [[`${k}${n}`, typeof v === 'function' ? v(...Array(v.length).fill(2)) : v]]));
  // Klucze, których Windows nie pokazuje: zgody Maca i przenoszenie do folderu Aplikacje.
  const pominiete = new Set(['ekran.zgoda', 'ekran.zgodaOpis', 'aktualizacje.przenies']);
  for (const j of ['pl', 'en']) {
    for (const [k, s] of napisy(SLOWNIKI_WINDOWS[j])) {
      if (!pominiete.has(k) && !k.startsWith('zgodyMaca.') && !k.startsWith('doProgramow.')) assert.doesNotMatch(s, /\bMac|macOS|Finder|⌘|⌥|Dock\b|pask(u|a) menu|menu bar|Ustawienia(ch)? systemow|System Settings|Library/, `${j} ${k}`);
    }
  }
  const ksztalt = (o) => napisy(o).map(([k]) => k);
  assert.deepEqual(ksztalt(SLOWNIKI_WINDOWS.en).sort(), ksztalt(SLOWNIKI_WINDOWS.pl).sort());
  assert.equal(SLOWNIKI.pl.pliki.tytul, 'Pliki na Macu'); // Mac bez zmian
});

test('main.js: na Windowsie Kamil nigdy nie kończy się samym sygnałem', () => {
  const kod = czytaj('main.js');
  assert.equal(kod.match(/\.kill\('SIGTERM'\)/g).length, 1); // tylko w zakonczProces, dla Maca i Linuxa
  assert.match(kod, /if \(NA_WINDOWS\) windows\.zamknijDrzewo\(proces, pomocPrzyZamykaniu\(\)\);\n {2}else proces\.kill\('SIGTERM'\);/);
  assert.match(kod, /stdio: \[NA_WINDOWS && !DEV \? 'pipe' : 'ignore', log, log\]/); // bez wejścia Kamil nie usłyszy prośby o koniec
  assert.doesNotMatch(kod + czytaj('windows.js'), /taskkill/); // /T zabija też Excela i przeglądarkę człowieka
  assert.match(kod, /windows\.przygotuj\(\{ app, koniecSystemu/);
});

test('okno na Windowsie dostaje celownik i ustawienia mikrofonu, na Macu bez zmian', () => {
  const most = (platform) => {
    let m;
    const wyslane = [];
    const electron = { contextBridge: { exposeInMainWorld: (_n, x) => (m = x) }, ipcRenderer: { send: (...a) => wyslane.push(a) } };
    new Function('require', 'process', czytaj('preload.js'))(() => electron, { platform, env: {} });
    m.mikrofon?.ustawienia('zgoda');
    return ['kawalekEkranu' in m, wyslane];
  };
  assert.deepEqual(most('win32'), [true, [['mikrofon-ustawienia', 'zgoda']]]);
  assert.deepEqual(most('darwin'), [false, [['mikrofon-ustawienia', 'zgoda']]]);
  assert.deepEqual(most('linux'), [false, []]);
});

// --- na prawdziwym Windowsie ------------------------------------------------------------------------------------------
const naWindowsie = { skip: process.platform !== 'win32' && 'tylko na Windowsie', timeout: 60_000 };
const system = () => `${os.version?.()} ${os.release()} ${process.arch}, node ${process.version}`;
const zyje = (pid) => {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
};
const czekaj = async (warunek, ms) => {
  for (const koniec = Date.now() + ms; Date.now() < koniec; await new Promise((r) => setTimeout(r, 100))) if (warunek()) return true;
  return warunek();
};

// Prawdziwy serwer Kamila z programem człowieka i własnym: tests/windows/test_zamykanie.py. Tu sprawdzamy stronę aplikacji.
test('prawdziwy Windows: Kamil dostaje prośbę o koniec i kończy zapis, choć aplikacja stoi i czeka', naWindowsie, async () => {
  const katalog = fs.mkdtempSync(path.join(os.tmpdir(), 'kamil żółw '));
  const plik = (n) => path.join(katalog, n);
  const kamil = (poProsbie) => spawn(process.execPath, ['-e', `const fs=require('fs');process.stdin.on('end',()=>{${poProsbie}}).resume();setInterval(()=>{},1e3);fs.writeFileSync('gotowy.txt','')`],
    { cwd: katalog, env: w.srodowisko(), stdio: ['pipe', 'ignore', 'ignore'], windowsHide: true });
  const zamknij = async (p, opcje) => {
    assert.ok(await czekaj(() => fs.existsSync(plik('gotowy.txt')), 20_000), `Kamil nie wstał (${system()})`);
    fs.rmSync(plik('gotowy.txt'));
    const start = Date.now();
    w.zamknijDrzewo(p, opcje);
    return Date.now() - start;
  };
  const grzeczny = kamil(`setTimeout(()=>{fs.writeFileSync('zapis.txt','cały');process.exit(0)},700)`);
  const zawieszony = [];
  try {
    const trwalo = await zamknij(grzeczny, { uruchom: () => assert.fail('nie było czego kończyć siłą') });
    assert.equal(zyje(grzeczny.pid), false, `Kamil dalej działa po ${trwalo} ms (${system()})`);
    assert.equal(fs.readFileSync(plik('zapis.txt'), 'utf8'), 'cały');
    assert.ok(trwalo >= 600 && trwalo < 4000, `zamykanie trwało ${trwalo} ms (${system()})`);
    zawieszony.push(kamil(''));
    const dlugo = await zamknij(zawieszony[0], { zapisMs: 500 });
    assert.ok(await czekaj(() => !zyje(zawieszony[0].pid), 5000), `zawieszony Kamil dalej działa po ${dlugo} ms (${system()})`);
  } finally {
    for (const p of [grzeczny, ...zawieszony]) p.kill();
  }
  // Windows puszcza folder roboczy zakończonego procesu dopiero po chwili.
  const skasowany = () => {
    try {
      fs.rmSync(katalog, { recursive: true, force: true });
      return true;
    } catch {
      return false;
    }
  };
  assert.ok(await czekaj(skasowany, 10_000), `po zamknięciu Kamila coś dalej trzyma jego folder (${system()})`);
});

test('prawdziwy Windows: PowerShell działa w środowisku, które dostaje Kamil', naWindowsie, (t) => {
  const p = path.join(process.env.SystemRoot, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe');
  const start = Date.now();
  const r = spawnSync(p, ['-NoProfile', '-NonInteractive', '-Command', 'Write-Output ("ok " + (Get-Date).Year)'], { env: w.srodowisko(), encoding: 'utf8', timeout: 45_000, windowsHide: true });
  const czas = `${Date.now() - start} ms, moduły: ${w.srodowisko().PSMODULEPATH}`;
  t.diagnostic(`PowerShell: ${czas}`);
  assert.match(String(r.stdout), /^ok 20\d\d/, `${czas}, kod ${r.status}, błąd ${r.error?.code}, ${system()}\n${r.stdout}\n${r.stderr}\nzmienne: ${Object.keys(w.srodowisko())}`);
});

test('prawdziwy Windows: katalog domowy wolno udostępnić, a dysku systemowego i Windowsa nie', naWindowsie, () => {
  const opis = `${system()}, dom ${os.homedir().length} znaków, dysk ${process.env.SystemDrive}, system ${process.env.SystemRoot}`;
  assert.equal(w.zakazanyFolder(os.homedir()), false, opis);
  for (const f of [`${process.env.SystemDrive}\\`, path.dirname(os.homedir()), path.join(path.dirname(os.homedir()), 'Default'), process.env.SystemRoot, process.env.ProgramFiles]) assert.equal(w.zakazanyFolder(f), true, `${f}: ${opis}`);
  assert.match(w.nazwaSystemu(os.release()), /^Windows (10|11) \(10\.0\.\d+\)$/, opis);
});
