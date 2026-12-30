'use strict';
// Próba okien w prawdziwym Electronie, bez Kamila i bez człowieka:  npx electron windows-proba.js [katalog na zrzuty]
// Na Windowsie robi prawdziwe zdjęcie ekranu, gdzie indziej podstawiony obraz. Kod wyjścia 0 = wszystko się udało.
const { app, BrowserWindow, desktopCapturer, Menu, nativeImage, powerSaveBlocker, screen } = require('electron');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const windows = require('./windows');
const { zaznaczWOknie } = require('./kawalek-ekranu');
const { szablonMenuWindows } = require('./menu-aplikacji');
const { SLOWNIKI_WINDOWS } = require('./teksty-aplikacji');

const NA_WINDOWS = process.platform === 'win32';
const katalog = path.resolve(process.argv[2] || fs.mkdtempSync(path.join(os.tmpdir(), 'okna-')));
fs.mkdirSync(katalog, { recursive: true });
const wyniki = [];
const spij = (ms) => new Promise((r) => setTimeout(r, ms));
async function proba(nazwa, f) {
  let zegar;
  try {
    const opis = await Promise.race([f(), new Promise((_, nie) => (zegar = setTimeout(() => nie(new Error('za długo (20 s)')), 20_000)))]);
    wyniki.push(true);
    console.log(`OK    ${nazwa}${opis ? `: ${opis}` : ''}`);
  } catch (e) {
    wyniki.push(false);
    console.log(`BŁĄD  ${nazwa}: ${e.stack}`);
  } finally {
    clearTimeout(zegar);
  }
}
const sprawdz = (warunek, opis) => {
  if (!warunek) throw new Error(opis);
};

app.setPath('userData', path.join(katalog, 'profil'));
app.on('window-all-closed', () => {});
windows.przygotuj({ app, koniecSystemu: () => {} });
app.whenReady().then(async () => {
  console.log(`${os.version()} ${process.getSystemVersion()} ${process.arch}, electron ${process.versions.electron}`);
  console.log('ekrany:', JSON.stringify(screen.getAllDisplays().map((e) => ({ id: e.id, bounds: e.bounds, workArea: e.workArea, scaleFactor: e.scaleFactor }))));

  await proba('okno: rozmiar, ukryte menu, liczba na pasku zadań', async () => {
    Menu.setApplicationMenu(Menu.buildFromTemplate(szablonMenuWindows({ akcje: {}, t: SLOWNIKI_WINDOWS.en.menu })));
    const { workAreaSize } = screen.getPrimaryDisplay();
    const okno = new BrowserWindow({ ...windows.rozmiarOkna(workAreaSize, { width: 1180, height: 820, minWidth: 820, minHeight: 600 }), title: 'OpenKamil' });
    await okno.loadURL('data:text/html,<h1>OpenKamil</h1><textarea autofocus></textarea>');
    const [w, h] = okno.getSize();
    sprawdz(w <= workAreaSize.width && h <= workAreaSize.height, `okno ${w}×${h} nie mieści się w ${JSON.stringify(workAreaSize)}`);
    if (NA_WINDOWS) sprawdz(!okno.isMenuBarVisible(), 'widać pasek menu');
    for (const n of [1, 10, 0]) {
      if (n) fs.writeFileSync(path.join(katalog, `liczba-${n}.png`), nativeImage.createFromBitmap(windows.obrazekLiczby(n), { width: 32, height: 32 }).toPNG());
      if (NA_WINDOWS) windows.pokazLiczbe(okno, n, `Waiting for you: ${n}`, nativeImage);
    }
    okno.destroy();
    return `${w}×${h}`;
  });

  await proba('kawałek ekranu: zaznaczenie myszą', async () => {
    const podstawiony = {
      getSources: async ({ thumbnailSize: { width, height } }) => {
        const b = Buffer.alloc(width * height * 4, 0xff);
        for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) b.writeUInt32LE((0xff000000 | (Math.floor((x * 255) / width) << 16) | (Math.floor((y * 255) / height) << 8)) >>> 0, (y * width + x) * 4);
        return [{ display_id: '', thumbnail: nativeImage.createFromBitmap(b, { width, height }) }];
      },
    };
    const zrodlo = NA_WINDOWS ? desktopCapturer : podstawiony;
    const ekran = screen.getPrimaryDisplay();
    const jeden = { getAllDisplays: () => [ekran], getCursorScreenPoint: () => screen.getCursorScreenPoint(), getDisplayNearestPoint: () => ekran };
    const zaznacz = async (ruch) => {
      const wynik = zaznaczWOknie({ screen: jeden, desktopCapturer: zrodlo, BrowserWindow, wskazowka: SLOWNIKI_WINDOWS.pl.ekran.wskazowka, najdluzej: 15_000, najwyzej: NA_WINDOWS });
      let okno;
      while (!(okno = BrowserWindow.getAllWindows()[0])?.isVisible()) await spij(50);
      await spij(500);
      const [w, h] = okno.getContentSize();
      const mysz = (type, x, y) => okno.webContents.sendInputEvent({ type, x: Math.round(x * w), y: Math.round(y * h), button: 'left', clickCount: 1 });
      await ruch({ mysz, okno });
      const r = await wynik;
      sprawdz(!BrowserWindow.getAllWindows().length, 'celownik został na ekranie');
      return { r, w, h };
    };
    const { r, w, h } = await zaznacz(async ({ mysz, okno }) => {
      fs.writeFileSync(path.join(katalog, 'celownik-poczatek.png'), (await okno.webContents.capturePage()).toPNG());
      mysz('mouseDown', 0.25, 0.25);
      mysz('mouseMove', 0.5, 0.6);
      mysz('mouseMove', 0.75, 0.75);
      await spij(200);
      fs.writeFileSync(path.join(katalog, 'celownik-zaznaczenie.png'), (await okno.webContents.capturePage()).toPNG());
      mysz('mouseUp', 0.75, 0.75);
    });
    sprawdz(r.dane, `brak obrazu: ${JSON.stringify(r)}`);
    fs.writeFileSync(path.join(katalog, 'kawalek.png'), r.dane);
    const ma = nativeImage.createFromBuffer(r.dane).getSize();
    const chce = { width: (ekran.size.width * ekran.scaleFactor) / 2, height: (ekran.size.height * ekran.scaleFactor) / 2 };
    sprawdz(Math.abs(ma.width - chce.width) < 12 && Math.abs(ma.height - chce.height) < 12, `kawałek ma ${JSON.stringify(ma)}, miał mieć ${JSON.stringify(chce)}, okno ${w}×${h}`);
    const esc = await zaznacz(async ({ okno }) => okno.webContents.sendInputEvent({ type: 'keyDown', keyCode: 'Escape' }));
    sprawdz(esc.r.rezygnacja, `Esc: ${JSON.stringify(Object.keys(esc.r))}`);
    return `${ma.width}×${ma.height}, okno ${w}×${h}`;
  });

  await proba('komputer nie usypia w trakcie pracy', async () => {
    let pracuje = true;
    const c = windows.czuwanie({ blokada: powerSaveBlocker, pracuje: async () => pracuje, coIleMs: 1e6 });
    await c.puls();
    sprawdz(c.trwa(), 'blokada nie wstała');
    pracuje = false;
    await c.puls();
    sprawdz(!c.trwa(), 'blokada została po pracy');
  });

  const zle = wyniki.filter((w) => !w).length;
  console.log(zle ? `Nieudane: ${zle}` : 'Wszystko działa', `(zrzuty: ${katalog})`);
  app.exit(zle ? 1 : 0);
});
