// Renderuje plik HTML do PNG (Electron offscreen). Użycie:
//   electron render.js <plik.html> <wyjscie.png> <szer> <wys> [skala] [klatki:fps:sekundy katalog]
const { app, BrowserWindow } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const [plik, wyj, sz, wy, skala = '1', klatki] = process.argv.slice(2).filter((a) => !a.startsWith('--'));
app.disableHardwareAcceleration();
app.whenReady().then(async () => {
  const w = new BrowserWindow({ show: false, width: Math.round(+sz * +skala), height: Math.round(+wy * +skala), useContentSize: true, frame: false,
    webPreferences: { offscreen: true, backgroundThrottling: false } });
  w.webContents.setFrameRate(60);
  if (/^https?:/.test(plik)) await w.loadURL(plik); else await w.loadFile(path.resolve(plik.split('#')[0]), { hash: plik.split('#')[1] || '' });
  w.webContents.setZoomFactor(+skala);
  await w.webContents.executeJavaScript('document.fonts.ready.then(()=>true)');
  await new Promise((r) => setTimeout(r, 400));
  if (klatki) {
    const [fps, sek] = klatki.split(':').map(Number);
    fs.mkdirSync(wyj, { recursive: true });
    const n = Math.round(fps * sek);
    for (let i = 0; i <= n; i++) {
      await w.webContents.executeJavaScript(`window.ustawCzas(${(i * 1000) / fps})`);
      await new Promise((r) => setTimeout(r, 60));
      const img = await w.webContents.capturePage();
      fs.writeFileSync(path.join(wyj, `k${String(i).padStart(4, '0')}.png`), img.toPNG());
    }
  } else {
    const img = await w.webContents.capturePage();
    fs.writeFileSync(wyj, img.toPNG());
    console.log('ok', img.getSize());
  }
  app.quit();
});
