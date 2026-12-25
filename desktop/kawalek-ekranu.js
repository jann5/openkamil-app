'use strict';
// „Kawałek ekranu”: człowiek zaznacza to, co widzi (błąd w programie, tabelkę, fragment strony), a obraz trafia do pola
// wiadomości. Zaznacza systemowym celownikiem Maca, tym samym co ⌘⇧4 (spacja: całe okno, Esc: rezygnacja).
// Kamil dostaje tylko zaznaczony kawałek i tylko wtedy, gdy człowiek sam wyśle wiadomość.
// Bez Electrona: main.js podaje zgodę systemu, okno i okienka.

const { execFile } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const NAJDLUZEJ_MS = 5 * 60_000; // celownik zostawiony na ekranie nie blokuje następnej próby na zawsze

/**
 * Celownik systemu. Oddaje { dane } z obrazem PNG, { rezygnacja: true } albo { blad: tekst }.
 * Obraz leży na dysku tylko na chwilę, w folderze, który widzi jedynie ten użytkownik.
 */
async function zaznacz({ program = '/usr/sbin/screencapture', najdluzej = NAJDLUZEJ_MS } = {}) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'openkamil-ekran-'));
  const plik = path.join(folder, 'ekran.png');
  try {
    const blad = await new Promise((gotowe) => {
      execFile(program, ['-i', '-x', '-t', 'png', plik], { timeout: najdluzej }, (e, _out, err) =>
        gotowe(String(err || '').trim() || (e && typeof e.code === 'string' ? e.code : '')), // sam kod wyjścia to Esc
      );
    });
    if (fs.existsSync(plik) && fs.statSync(plik).size) return { dane: fs.readFileSync(plik) };
    return blad ? { blad } : { rezygnacja: true };
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
}

/**
 * Strona celownika na Windowsie: zamrożony obraz ekranu, przyciemniony poza zaznaczeniem. `zaznacz()` oddaje
 * { x, y, w, h } jako części ekranu (0–1) albo null po Esc i prawym przycisku. Obraz podaje aplikacja, strona nic nie wczytuje.
 */
const CELOWNIK = `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<style>
html,body{margin:0;height:100%;overflow:hidden;background:#000;cursor:crosshair;user-select:none}
img{position:fixed;inset:0;width:100vw;height:100vh;-webkit-user-drag:none}
#ramka{position:fixed;left:0;top:0;width:100vw;height:0;box-shadow:0 0 0 200vmax rgba(8,14,34,.45)}
#ramka.jest{outline:2px solid #6ea0ff}
p{position:fixed;left:50%;top:24px;transform:translateX(-50%);margin:0;padding:10px 18px;border-radius:12px;background:#101a3a;color:#fff;font:600 15px 'Segoe UI',system-ui,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.35)}
</style><img alt=""><div id="ramka"></div><p hidden></p>
<script>
const obraz = document.querySelector('img'), ramka = document.getElementById('ramka'), napis = document.querySelector('p');
const pokaz = (adres, tekst) => { obraz.src = adres; napis.textContent = tekst; napis.hidden = !tekst; return obraz.decode().catch(() => {}); };
const zaznacz = () => new Promise((gotowe) => {
  let od = null;
  const pole = (e) => ({ x: Math.min(od.x, e.clientX), y: Math.min(od.y, e.clientY), w: Math.abs(e.clientX - od.x), h: Math.abs(e.clientY - od.y) });
  addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return gotowe(null);
    od = { x: e.clientX, y: e.clientY };
    napis.hidden = true;
    document.body.setPointerCapture(e.pointerId);
  });
  addEventListener('pointermove', (e) => {
    if (!od) return;
    const p = pole(e);
    ramka.className = 'jest';
    Object.assign(ramka.style, { left: p.x + 'px', top: p.y + 'px', width: p.w + 'px', height: p.h + 'px' });
  });
  addEventListener('pointerup', (e) => {
    if (!od) return;
    const p = pole(e);
    od = null;
    if (p.w < 5 || p.h < 5) { ramka.className = ''; ramka.style.cssText = ''; napis.hidden = !napis.textContent; return; }
    gotowe({ x: p.x / innerWidth, y: p.y / innerHeight, w: p.w / innerWidth, h: p.h / innerHeight });
  });
  addEventListener('contextmenu', (e) => e.preventDefault());
  addEventListener('keydown', (e) => {
    if (e.key === 'Escape') gotowe(null);
    if (e.key === 'Enter') gotowe({ x: 0, y: 0, w: 1, h: 1 });
  });
});
</script>`;

/** Zaznaczenie (części ekranu) na punkty obrazu, zawsze w jego granicach i co najmniej 1×1. */
function wycinek({ x, y, w, h }, { width, height }) {
  const miedzy = (n, od, dla) => Math.min(dla, Math.max(od, Math.round(n)));
  const [lewy, gora] = [miedzy(x * width, 0, width - 1), miedzy(y * height, 0, height - 1)];
  return { x: lewy, y: gora, width: miedzy((x + w) * width, lewy + 1, width) - lewy, height: miedzy((y + h) * height, gora + 1, height) - gora };
}

/**
 * Celownik na Windowsie: system nie ma polecenia, które od razu oddaje zaznaczony kawałek, więc robi to aplikacja.
 * Najpierw zdjęcie każdego ekranu, potem okno z nim na tym samym ekranie. Wynik jak w `zaznacz`.
 */
async function zaznaczWOknie({ screen, desktopCapturer, BrowserWindow, wskazowka = '', najdluzej = NAJDLUZEJ_MS, najwyzej = true }) {
  const okna = [];
  let zegar = null;
  try {
    const ekrany = [];
    for (const e of screen.getAllDisplays()) {
      const thumbnailSize = { width: Math.round(e.size.width * e.scaleFactor), height: Math.round(e.size.height * e.scaleFactor) };
      const zrodla = await desktopCapturer.getSources({ types: ['screen'], thumbnailSize });
      const z = zrodla.find((s) => s.display_id === String(e.id)) ?? (zrodla.length === 1 ? zrodla[0] : null);
      if (z && !z.thumbnail.isEmpty()) ekrany.push({ ekran: e, obraz: z.thumbnail });
    }
    if (!ekrany.length) return { blad: 'brak obrazu ekranu' };
    const zMysza = screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).id;
    const wybory = [];
    for (const { ekran, obraz } of ekrany) {
      const okno = new BrowserWindow({
        ...ekran.bounds,
        frame: false, thickFrame: false, show: false, resizable: false, movable: false, minimizable: false, maximizable: false, skipTaskbar: true,
        hasShadow: false, roundedCorners: false, enableLargerThanScreen: true, backgroundColor: '#000000', title: 'OpenKamil',
        webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false },
      });
      okna.push(okno);
      if (najwyzej) okno.setAlwaysOnTop(true, 'screen-saver');
      await okno.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(CELOWNIK)}`);
      const adres = `data:image/jpeg;base64,${obraz.toJPEG(92).toString('base64')}`;
      await okno.webContents.executeJavaScript(`pokaz(${JSON.stringify(adres)}, ${JSON.stringify(wskazowka)}).then(() => null)`);
      okno.setBounds(ekran.bounds); // drugi raz, bo ekrany z różnym powiększeniem przeliczają rozmiar po przeniesieniu okna
      wybory.push(
        new Promise((gotowe) => {
          okno.once('closed', () => gotowe({ rezygnacja: true })); // np. Alt+F4
          okno.webContents.executeJavaScript('zaznacz()').then(
            (z) => gotowe(z ? { dane: obraz.crop(wycinek(z, obraz.getSize())).toPNG() } : { rezygnacja: true }),
            () => gotowe({ rezygnacja: true }),
          );
        }),
      );
      okno.show();
      if (ekran.id === zMysza) okno.focus();
    }
    const koniec = new Promise((gotowe) => (zegar = setTimeout(() => gotowe({ rezygnacja: true }), najdluzej)));
    okna[ekrany.findIndex((e) => e.ekran.id === zMysza)]?.focus();
    return await Promise.race([...wybory, koniec]);
  } finally {
    clearTimeout(zegar);
    for (const o of okna) if (!o.isDestroyed()) o.destroy();
  }
}

const dwie = (n) => String(n).padStart(2, '0');
/** „Kawałek ekranu 2026-12-22 09.05.07.png” */
const nazwaObrazu = (poczatek, d = new Date()) =>
  `${poczatek} ${d.getFullYear()}-${dwie(d.getMonth() + 1)}-${dwie(d.getDate())} ${dwie(d.getHours())}.${dwie(d.getMinutes())}.${dwie(d.getSeconds())}.png`;

/**
 * `wez(zOkna)`: całe zaznaczanie. Wywołane w oknie Kamila najpierw je chowa, żeby było widać to, co pod nim,
 * a po rezygnacji albo błędzie oddaje je z powrotem. Drugie kliknięcie w trakcie niczego nie dubluje.
 */
function kawalekEkranu({ wolno, popros, schowaj, pokaz, oddaj, powiedzBlad, obraz = zaznacz }) {
  let trwa = false;
  return async function wez(zOkna = false) {
    if (trwa) return;
    trwa = true;
    try {
      if (!wolno()) return await popros();
      if (zOkna) await schowaj();
      const w = await obraz().catch((e) => ({ blad: e.message }));
      if (w.dane) return oddaj(w.dane);
      if (zOkna) pokaz();
      if (w.blad) await powiedzBlad(w.blad);
    } finally {
      trwa = false;
    }
  };
}

module.exports = { kawalekEkranu, zaznacz, zaznaczWOknie, wycinek, nazwaObrazu };
