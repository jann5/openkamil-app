'use strict';
// Pasek na wierzchu, gdy Kamil pracuje tu na prośbę z drugiego komputera tej samej osoby: kto prosi i „Zatrzymaj”.
// Jest cały czas, dopóki zadanie trwa, i nie da się go zamknąć: człowiek przy tym komputerze ma wiedzieć, co się dzieje.

const { BrowserWindow, ipcMain, screen } = require('electron');
const path = require('node:path');
const { miejsce } = require('./drugi-komputer');

const SZEROKOSC = 480;
const WYSOKOSC = { min: 60, max: 420 };

/** `pilnuje`: z drugi-komputer.js; `teksty()`: napisy w bieżącym języku. */
function pasek({ pilnuje, teksty }) {
  let okno = null;
  let gotowe = false;
  let wysokosc = WYSOKOSC.min;

  const wyslij = () => {
    if (!gotowe || !okno || okno.isDestroyed()) return;
    const t = teksty();
    const { jezyk, pokaz, ukryj, zacznij, zatrzymaj, odrzuc, twojeSlowa, opisKamila } = t;
    okno.webContents.send('drugi-komputer-stan', { wiersze: pilnuje.wiersze(t), t: { jezyk, pokaz, ukryj, zacznij, zatrzymaj, odrzuc, twojeSlowa, opisKamila } });
  };
  const ustaw = () => {
    if (!okno || okno.isDestroyed()) return;
    const teraz = okno.isVisible() ? okno.getBounds() : null;
    const ekran = teraz ? screen.getDisplayMatching(teraz) : screen.getPrimaryDisplay();
    okno.setBounds(miejsce(teraz, ekran.workArea, { width: SZEROKOSC, height: wysokosc }));
  };
  const usun = () => {
    if (okno && !okno.isDestroyed()) okno.destroy();
    okno = null;
    gotowe = false;
    wysokosc = WYSOKOSC.min;
  };

  function zrob() {
    const nowe = new BrowserWindow({
      width: SZEROKOSC,
      height: wysokosc,
      type: 'panel',
      show: false,
      frame: false,
      transparent: true,
      hasShadow: false,
      resizable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      closable: false,
      skipTaskbar: true,
      acceptFirstMouse: true,
      title: 'OpenKamil',
      webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, preload: path.join(__dirname, 'drugi-komputer_preload.js') },
    });
    okno = nowe;
    nowe.setAlwaysOnTop(true, 'floating');
    nowe.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true, skipTransformProcessType: true });
    nowe.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
    nowe.webContents.on('will-navigate', (e) => e.preventDefault());
    // Pasek padł, a zadanie trwa: przy najbliższym odświeżeniu powstaje nowy.
    nowe.webContents.on('render-process-gone', () => okno === nowe && usun());
    void nowe.loadFile(path.join(__dirname, 'drugi-komputer.html')).catch(() => okno === nowe && usun());
  }

  const kanaly = {
    'drugi-komputer-gotowe': () => {
      gotowe = true;
      wyslij();
    },
    'drugi-komputer-wysokosc': (px) => {
      if (!Number.isFinite(px)) return;
      wysokosc = Math.round(Math.max(WYSOKOSC.min, Math.min(px, WYSOKOSC.max)));
      ustaw();
      if (!okno.isVisible()) okno.showInactive(); // nie zabiera klawiatury temu, kto tu pracuje
    },
    'drugi-komputer-zatrzymaj': (numer) => typeof numer === 'string' && void pilnuje.zatrzymaj(numer),
    'drugi-komputer-zacznij': (numer) => void pilnuje.zacznij(numer),
    'drugi-komputer-tresc': (numer) => void pilnuje.tresc(numer),
  };
  const nasluch = Object.entries(kanaly).map(([k, f]) => [k, (e, co) => okno && !okno.isDestroyed() && e.sender === okno.webContents && f(co)]);
  for (const [k, f] of nasluch) ipcMain.on(k, f);
  screen.on('display-metrics-changed', ustaw);
  screen.on('display-removed', ustaw);

  return {
    /** Po każdej zmianie zadań: pasek jest wtedy i tylko wtedy, gdy jest zadanie. */
    odswiez() {
      if (!pilnuje.wiersze(teksty()).length) return usun();
      if (!okno || okno.isDestroyed()) return zrob();
      wyslij();
    },
    /** W trakcie zadania: pasek schowany razem z aplikacją (Cmd+H) albo po awarii okienka wraca sam. */
    dopilnuj() {
      if (!okno || okno.isDestroyed()) zrob();
      else if (gotowe && !okno.isVisible()) okno.showInactive();
    },
    zakoncz() {
      for (const [k, f] of nasluch) ipcMain.removeListener(k, f);
      screen.removeListener('display-metrics-changed', ustaw);
      screen.removeListener('display-removed', ustaw);
      usun();
    },
  };
}

module.exports = { pasek };
