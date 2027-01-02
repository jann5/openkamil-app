// Laptop do próby „Zaloguj się tutaj” (test_zalogowanie_z_innego_komputera_na_zywo.py): to samo okno i te same
// wywołania co w desktop/main.js, tylko bez reszty aplikacji. Polecenia przychodzą po jednym w linii (JSON), odpowiedzi
// tak samo. Uruchomienie: electron laptop_probny.js --dane=<katalog> --ekran=<adres ekranu aplikacji>
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const readline = require('node:readline');
const { app, BaseWindow, BrowserWindow, ipcMain, nativeTheme, webContents } = require('electron');

const DESKTOP = path.join(__dirname, '..', 'desktop');
const arg = (n) => process.argv.find((a) => a.startsWith(`--${n}=`))?.slice(n.length + 3);
app.setPath('userData', arg('dane'));
const przegladarka = require(path.join(DESKTOP, 'przegladarka.js'));
const { ustawJezyk } = require(path.join(DESKTOP, 'teksty-aplikacji.js'));
przegladarka.przygotuj();
app.on('window-all-closed', () => {});

// Próba nie zabiera człowiekowi klawiatury: okienka pokazują się bez przechodzenia na wierzch.
BaseWindow.prototype.show = BaseWindow.prototype.showInactive;
BaseWindow.prototype.focus = () => {};

let okno;
const { tutaj } = przegladarka;
const zEkranu = (e) => okno && e.sender === okno.webContents;
ipcMain.handle('zaloguj-tutaj-otworz', (e, strona) => (zEkranu(e) ? tutaj.zacznij(e.sender, strona) : null));
ipcMain.handle('zaloguj-tutaj-paczka', (e, id, klucz) => (zEkranu(e) ? tutaj.paczka(id, klucz) : null));
ipcMain.on('zaloguj-tutaj-wynik', (e, id, w) => zEkranu(e) && tutaj.wynik(id, w));
ipcMain.on('zaloguj-tutaj-pokaz', (e, id) => zEkranu(e) && tutaj.pokaz(id));
ipcMain.on('zaloguj-tutaj-zamknij', (e, id) => zEkranu(e) && tutaj.zamknij(String(id)));

const inne = () => webContents.getAllWebContents().filter((w) => w !== okno.webContents && !w.isDestroyed());
/** aplikacja: okno OpenKamil; pasek: góra okienka logowania; strona: strona w okienku; drugie: okienko otwarte przez nią. */
function ktore(gdzie) {
  if (gdzie === 'aplikacja') return okno.webContents;
  if (gdzie === 'pasek') return inne().find((w) => w.getURL().includes('logowanie.html'));
  const strony = inne().filter((w) => /^https?:/.test(w.getURL()) || !w.getURL());
  const drugie = BrowserWindow.getAllWindows().filter((o) => o !== okno).map((o) => o.webContents);
  return gdzie === 'drugie' ? drugie[0] : strony.find((w) => !drugie.includes(w));
}

const POLECENIA = {
  async kod({ gdzie, kod }) {
    const w = ktore(gdzie);
    return w ? w.executeJavaScript(kod, true) : null;
  },
  async zrzut({ gdzie, plik }) {
    const w = ktore(gdzie);
    const o = await w.capturePage();
    fs.writeFileSync(plik, o.toPNG());
    return o.getSize();
  },
  async motyw({ ciemny }) {
    nativeTheme.themeSource = ciemny ? 'dark' : 'light';
    return true;
  },
  async jezyk({ jezyk }) {
    ustawJezyk(jezyk);
    return true;
  },
  /** Otwarte strony poza oknem aplikacji i tymczasowe profile na dysku. */
  async otwarte() {
    const naDysku = path.join(app.getPath('userData'), 'Partitions');
    return { strony: inne().map((w) => w.getURL().split('?')[0]), profile: fs.existsSync(naDysku) ? fs.readdirSync(naDysku) : [] };
  },
};

app.whenReady().then(async () => {
  if (process.platform === 'darwin') app.dock?.hide();
  okno = new BrowserWindow({
    width: 1180,
    height: 820,
    title: 'OpenKamil',
    show: false,
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, preload: path.join(DESKTOP, 'preload.js') },
  });
  okno.showInactive();
  // Błędy i dziennik okna aplikacji idą do pliku: próba sprawdza, że nie ma w nich zalogowania.
  okno.webContents.on('console-message', (e) => fs.appendFileSync(path.join(arg('dane'), 'konsola.log'), `${e.message}\n`));
  await okno.loadURL(arg('ekran'));
  process.stdout.write('{"gotowe":true}\n');
  readline.createInterface({ input: process.stdin }).on('line', async (l) => {
    const { co, ...reszta } = JSON.parse(l);
    let odp;
    try {
      odp = { wynik: (await POLECENIA[co](reszta)) ?? null };
    } catch (e) {
      odp = { blad: String(e?.message || e) };
    }
    process.stdout.write(`${JSON.stringify(odp)}\n`);
  }).on('close', () => app.exit(0));
});
