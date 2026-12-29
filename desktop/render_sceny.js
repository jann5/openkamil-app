// Rysowanie sceny filmu: osobny proces tej samej aplikacji, bez okna na ekranie, bez kont i danych człowieka.
// Kamil (sceny/silnik.py) uruchamia go z --rysuj-scene, podaje adres strony i czasy klatek, a dostaje surowe obrazy.
// Osobny proces, bo scenę pisze model: jej błąd albo zawieszenie nie może ruszyć aplikacji ani przeglądarki z kontami.
'use strict';

const { app, BrowserWindow, session } = require('electron');
const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');

const PORT = Number(process.env.OPENKAMIL_SCENA_PORT);
const KLUCZ = process.env.OPENKAMIL_SCENA_KLUCZ || '';
const MAX_UWAG = 40;

function uruchom() {
  // Pusty profil na jedno rysowanie: żadnych ciasteczek ani ustawień aplikacji.
  const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'kamil-scena-'));
  app.setPath('userData', profil);
  app.setPath('sessionData', profil);
  if (process.platform === 'darwin') {
    app.setActivationPolicy('prohibited');
    app.dock?.hide();
  }
  for (const [k, w] of [
    ['force-color-profile', 'srgb'],
    ['ignore-gpu-blocklist'],
    ['autoplay-policy', 'no-user-gesture-required'],
    ['disable-features', 'HardwareMediaKeyHandling,MediaSessionService'],
    ['disable-renderer-backgrounding'],
    ['disable-accelerated-video-decode'], // sprzętowy dekoder Maca rozjaśnia klipy względem reszty sceny
    ['mute-audio'],
  ]) app.commandLine.appendSwitch(k, ...(w ? [w] : []));
  const koniec = (kod = 0) => {
    try {
      fs.rmSync(profil, { recursive: true, force: true });
    } catch {
      /* system posprząta */
    }
    app.exit(kod);
  };
  app.on('window-all-closed', () => {});
  if (!PORT || !KLUCZ) return koniec(2);

  const gniazdo = net.connect(PORT, '127.0.0.1');
  gniazdo.setNoDelay(true);
  gniazdo.on('error', () => koniec(1));
  gniazdo.on('close', () => koniec(0)); // Kamil skończył, przerwał albo zniknął
  const wyslij = (wiadomosc, dane) => {
    const t = Buffer.from(JSON.stringify(wiadomosc));
    const g = Buffer.alloc(8);
    g.writeUInt32BE(t.length, 0);
    g.writeUInt32BE(dane ? dane.length : 0, 4);
    gniazdo.write(g);
    const wolne = gniazdo.write(t);
    return dane ? gniazdo.write(dane) : wolne;
  };
  const oproznione = () => new Promise((ok) => gniazdo.once('drain', ok));
  gniazdo.on('connect', () => wyslij({ klucz: KLUCZ }));

  let okno = null;
  let ostatni = null;
  let kadr = null;
  let naObraz = null;
  let uwagi = [];
  let padlo = null;
  const uwaga = (t) => {
    if (uwagi.length < MAX_UWAG && !uwagi.includes(t)) uwagi.push(String(t).slice(0, 600));
  };
  const wStronie = (kod) => Promise.race([okno.webContents.executeJavaScript(kod, true), padlo]);

  async function otworz({ adres, host, siec, szer, wys, pasek, skala, skrypt, limit }) {
    okno?.destroy();
    uwagi = [];
    skala ||= 1; // podgląd: ten sam układ strony, mniej pikseli
    kadr = { szer: Math.round(szer * skala), wys: Math.round(wys * skala) };
    const s = session.fromPartition(`scena-${Date.now()}`); // bez „persist:”, więc tylko w pamięci
    // Sieć jak u programów Kamila: tylko przez pośrednika, który nie wpuszcza na ten komputer ani do sieci lokalnej.
    await s.setProxy({ proxyRules: siec, proxyBypassRules: `<-loopback>;${host}` });
    s.setPermissionRequestHandler((_w, _p, odp) => odp(false));
    s.setPermissionCheckHandler(() => false);
    s.on('will-download', (e) => e.preventDefault());
    // Przeglądarka sama przerywa pobieranie klipów i pyta o krój najpierw swoją pamięć: to nie są braki.
    const zwykle = (d) => ['net::ERR_ABORTED', 'net::ERR_CACHE_MISS'].includes(d.error) || (d.resourceType === 'media' && d.error === 'net::ERR_FAILED');
    s.webRequest.onErrorOccurred((d) => {
      if (!zwykle(d)) uwaga(`nie wczytało się: ${d.url.replace(`http://${host}/`, '')} (${d.error})`);
    });
    s.webRequest.onCompleted((d) => {
      if (d.statusCode >= 400 && !d.url.endsWith('/favicon.ico')) uwaga(`nie wczytało się: ${d.url.replace(`http://${host}/`, '')} (${d.statusCode})`);
    });
    okno = new BrowserWindow({
      show: false, frame: false, width: kadr.szer, height: Math.round((wys + pasek) * skala), useContentSize: true, enableLargerThanScreen: true,
      webPreferences: {
        offscreen: true, zoomFactor: skala, session: s, sandbox: true, contextIsolation: true, nodeIntegration: false,
        backgroundThrottling: false, spellcheck: false,
      },
    });
    const wc = okno.webContents;
    wc.setFrameRate(240);
    wc.setWebRTCIPHandlingPolicy('disable_non_proxied_udp');
    wc.setWindowOpenHandler(() => ({ action: 'deny' }));
    wc.on('will-navigate', (e) => e.preventDefault());
    wc.on('login', (e) => e.preventDefault());
    wc.on('console-message', (e) => {
      if (e.level === 'error') uwaga(`${e.message}${e.lineNumber ? ` (${String(e.sourceId).replace(`http://${host}/`, '')}:${e.lineNumber})` : ''}`);
    });
    wc.on('paint', (_e, _z, obraz) => {
      ostatni = obraz;
      naObraz?.();
    });
    padlo = new Promise((_ok, zle) => wc.on('render-process-gone', (_e, d) => zle(new Error(`strona padła (${d.reason})`))));
    padlo.catch(() => {});
    await wc.loadURL('about:blank'); // bez strony narzędzia strony jeszcze nie odpowiadają
    wc.debugger.attach();
    await wc.debugger.sendCommand('Page.enable');
    await wc.debugger.sendCommand('Page.addScriptToEvaluateOnNewDocument', { source: skrypt });
    const czas = new Promise((ok) => setTimeout(() => ok('czas'), limit));
    let zle = null;
    const wynik = await Promise.race([wc.loadURL(adres).catch((e) => { zle = e; }), czas, padlo]);
    if (zle) throw new Error(`strona się nie otworzyła (${zle.code || zle.message})`);
    if (wynik === 'czas') uwaga('strona nie skończyła się wczytywać na czas');
    for (const u of await wStronie(`zegar().gotowe(${limit})`)) uwaga(u);
    return { zCzasu: await wStronie('zegar().zCzasu()'), gpu: app.getGPUFeatureStatus().webgl };
  }

  // Kolor paska pod sceną mówi, której klatki jest obraz. Bierzemy tylko ten właściwy, choćby przyszły po drodze starsze.
  const znak = (nr) => [nr & 31, (nr >> 5) & 31, (nr >> 10) & 31].map((x) => x * 8 + 4);
  function wlasciwy(nr) {
    const { width, height } = ostatni?.getSize() || {};
    if (width !== kadr.szer || !(height > kadr.wys)) return null;
    const b = ostatni.toBitmap();
    const m = ((height - 2) * width + (width >> 1)) * 4;
    return znak(nr).every((x, i) => Math.abs(b[m + 2 - i] - x) < 4) ? b.subarray(0, kadr.szer * kadr.wys * 4) : null;
  }
  async function obraz(nr) {
    const kres = Date.now() + 20000;
    for (let b; Date.now() < kres;) {
      if ((b = wlasciwy(nr))) return b;
      let zegar;
      await Promise.race([
        new Promise((ok) => {
          naObraz = ok;
          zegar = setTimeout(() => { okno.webContents.invalidate(); ok(); }, 1000);
        }),
        padlo,
      ]);
      clearTimeout(zegar);
      naObraz = null;
    }
    const r = ostatni?.getSize();
    throw new Error(`klatka się nie narysowała (${r ? `obraz ${r.width}×${r.height}, scena ${kadr.szer}×${kadr.wys}` : 'strona nic nie pokazała'})`);
  }

  // Karta graficzna dopiero się rozgrzewa i pierwszy obraz bywa niepełny (np. biało zamiast klipu). Czas sceny stoi,
  // więc dwa kolejne malowania mają być takie same: powtarzamy, aż będą.
  let rozgrzane = false;
  async function pierwszy(nr) {
    let b = Buffer.from(await obraz(nr));
    for (let i = 0; i < 10 && !rozgrzane; i++) {
      await new Promise((ok) => setTimeout(ok, 120));
      ostatni = null;
      okno.webContents.invalidate();
      const n = Buffer.from(await obraz(nr));
      rozgrzane = n.equals(b);
      b = n;
    }
    rozgrzane = true;
    return b;
  }

  // `kroki`: [numer, ms, czy oddać obraz, czy opisać napisy]
  async function klatki({ kroki }) {
    for (const [nr, ms, oddaj, opisz] of kroki) {
      const { blad, teksty } = await wStronie(`krok(${ms}, ${nr}, [${znak(nr)}], ${Boolean(opisz)})`);
      if (blad) throw new Error(blad);
      if (oddaj && !wyslij({ klatka: nr, ...kadr, teksty }, await (rozgrzane ? obraz : pierwszy)(nr))) await oproznione();
    }
    return {};
  }

  let kolejka = app.whenReady();
  let reszta = '';
  gniazdo.setEncoding('utf8');
  gniazdo.on('data', (d) => {
    const linie = (reszta + d).split('\n');
    reszta = linie.pop();
    for (const l of linie) {
      const p = JSON.parse(l);
      kolejka = kolejka.then(async () => {
        try {
          wyslij({ gotowe: p.id, ...(await (p.co === 'otworz' ? otworz(p) : klatki(p))), uwagi });
        } catch (e) {
          wyslij({ gotowe: p.id, blad: String(e?.message || e).slice(0, 2000), uwagi });
        }
      });
    }
  });
}

module.exports = { uruchom };
