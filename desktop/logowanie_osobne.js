// Osobne okno logowania z czystym, tymczasowym profilem (tylko w pamięci).
// Niektóre strony nie pozwalają zalogować się w przeglądarce, w której ktoś już pracował (stare ciasteczka, wykrycie
// automatu). Człowiek loguje się tu jak w świeżej przeglądarce, klika „Gotowe”, a aplikacja przenosi ciasteczka tej strony
// (i jej localStorage) do przeglądarki Kamila, odświeża kartę i czyści tymczasowy profil. Haseł nikt tu nie czyta.
// Gdy Kamil pracuje na innym komputerze, to samo okno ma przycisk „Udostępnij Kamilowi” (zaloguj-tutaj.js): tutaj tylko
// czytamy (`zbierz`), a zapisuje tamten komputer (`przyjmij`), który sprawdza wszystko jeszcze raz.
'use strict';

const crypto = require('node:crypto');
const path = require('node:path');
const teksty = require('./teksty-aplikacji');

const SZEROKOSC = 520;
const WYSOKOSC = 760;
const PASEK = 52;
const NAJWIECEJ_CIASTEK = 150;
const DLUGOSC_CIASTKA = 4096;
const SESYJNE_DNI = 30;
const SWIAT = 1219;
const NAJWIECEJ_WPISOW = 1000;
const ROZMIAR_MAGAZYNU = 262144; // znaków
const NAJDLUZEJ_DNI = 400; // tyle najwyżej przyjmuje Chromium
const DO_IP = /^\d{1,3}(\.\d{1,3}){3}$/;
// Ciasteczka ochrony przed botami są związane z adresem i przeglądarką, w której powstały: nie przenosimy ich.
const ZWIAZANE_Z_ADRESEM = /^(?:__cf|cf_)/;
const STERUJACE = /[\u0000-\u001f\u007f]/;

/** Czy ciasteczko z domeną `domena` należy do strony `host`: ta sama domena główna (konto.olx.pl i www.olx.pl tak). */
function pasujeDoStrony(domena, host, domenaGlowna) {
  const d = String(domena || '').replace(/^\./, '').toLowerCase();
  const h = String(host || '').toLowerCase();
  if (!d || !h) return false;
  if (d === h) return true;
  if (DO_IP.test(h) || h === 'localhost' || DO_IP.test(d)) return false;
  const glowna = domenaGlowna(h);
  return Boolean(glowna) && domenaGlowna(d) === glowna;
}

/** Ciasteczka z tymczasowego profilu → szczegóły do cookies.set() w profilu Kamila. */
function doPrzeniesienia(ciastka, host, domenaGlowna, teraz = Date.now()) {
  const wynik = [];
  for (const c of ciastka) {
    if (wynik.length >= NAJWIECEJ_CIASTEK) break;
    if (!c || typeof c.name !== 'string' || typeof c.value !== 'string') continue;
    if (ZWIAZANE_Z_ADRESEM.test(c.name)) continue;
    if (c.name.length + c.value.length > DLUGOSC_CIASTKA || STERUJACE.test(c.name + c.value)) continue;
    const domena = String(c.domain || '');
    const gola = domena.replace(/^\./, '');
    const sciezka = String(c.path || '/');
    if (!gola || gola.length > 253 || sciezka.length > 1024 || !sciezka.startsWith('/') || STERUJACE.test(sciezka)) continue;
    if (!pasujeDoStrony(gola, host, domenaGlowna)) continue;
    const s = {
      url: `${c.secure ? 'https' : 'http'}://${gola}${sciezka}`,
      name: c.name,
      value: c.value,
      path: sciezka,
      secure: c.secure === true,
      httpOnly: c.httpOnly === true,
      // Sesyjne ciasteczko zniknęłoby po zamknięciu aplikacji: dajemy mu 30 dni, jak „zapamiętaj mnie”.
      expirationDate:
        c.session || !Number.isFinite(c.expirationDate)
          ? Math.floor(teraz / 1000) + SESYJNE_DNI * 86400
          : Math.min(Math.floor(c.expirationDate), Math.floor(teraz / 1000) + NAJDLUZEJ_DNI * 86400),
    };
    if (!c.hostOnly) s.domain = `.${gola}`; // ciasteczko na całą domenę; bez „domain” zostaje tylko dla tego hosta
    if (['no_restriction', 'lax', 'strict'].includes(c.sameSite)) s.sameSite = c.sameSite;
    wynik.push(s);
  }
  return wynik;
}

/** To, co wychodzi z tego komputera: ciasteczka jednej strony, te same, które przyjąłby odbiorca. */
function doWyslania(ciastka, host, domenaGlowna) {
  return ciastka
    .filter((c) => doPrzeniesienia([c], host, domenaGlowna).length)
    .slice(0, NAJWIECEJ_CIASTEK)
    .map((c) => ({
      name: c.name, value: c.value, domain: c.domain, path: c.path || '/', secure: c.secure === true, httpOnly: c.httpOnly === true,
      hostOnly: c.hostOnly === true, session: c.session === true,
      ...(c.sameSite ? { sameSite: c.sameSite } : {}),
      ...(Number.isFinite(c.expirationDate) ? { expirationDate: c.expirationDate } : {}),
    }));
}

/**
 * Zalogowanie z innego komputera, sprawdzone od nowa: nie ufamy temu, co przyszło. `strona`: URL karty Kamila teraz.
 * Zwraca { ciastka: do cookies.set(), magazyn: [[klucz, wartość]], cel: adres po zalogowaniu albo '' }, albo null.
 */
function przyjmij(d, strona, domenaGlowna, teraz = Date.now()) {
  if (!d || !Array.isArray(d.ciastka) || d.ciastka.length > NAJWIECEJ_CIASTEK) return null;
  const ciastka = doPrzeniesienia(d.ciastka, strona.hostname, domenaGlowna, teraz);
  let magazyn = [];
  if (d.magazyn) {
    const w = d.magazyn.wpisy;
    if (d.magazyn.zrodlo !== strona.origin || !Array.isArray(w) || w.length > NAJWIECEJ_WPISOW) return null;
    if (!w.every((x) => Array.isArray(x) && x.length === 2 && typeof x[0] === 'string' && typeof x[1] === 'string')) return null;
    if (w.reduce((n, [k, v]) => n + k.length + v.length, 0) > ROZMIAR_MAGAZYNU) return null;
    magazyn = w.map(([k, v]) => [k, v]);
  }
  if (!ciastka.length && !magazyn.length) return null;
  return { ciastka, magazyn, cel: celPo(d.cel, strona, domenaGlowna) };
}

/** Strona, na której człowiek stanął po zalogowaniu: bez zapytania i kotwicy, na tej samej stronie. Inna: ''. */
function celPo(adres, strona, domenaGlowna) {
  try {
    const u = new URL(typeof adres === 'string' && adres.length <= 2048 ? adres : '');
    if (u.protocol !== strona.protocol || u.username || u.password || !pasujeDoStrony(u.hostname, strona.hostname, domenaGlowna)) return '';
    // Strona główna wygląda tak samo z kontem i bez niego, więc niczego by nie dowiodła.
    return u.pathname === '/' ? '' : u.origin + u.pathname;
  } catch {
    return '';
  }
}

/** Ciasteczka do profilu Kamila. Zwraca, ile przyjął. */
async function zapiszCiastka(sesja, ciastka) {
  let ile = 0;
  for (const c of ciastka) {
    try {
      await sesja.cookies.set(c);
      ile += 1;
    } catch {
      /* pojedyncze ciasteczko odrzucone (np. zła domena): reszta zostaje */
    }
  }
  await sesja.cookies.flushStore().catch(() => {});
  return ile;
}

const CZYTAJ_MAGAZYN = `(() => {
  const wpisy = [];
  let rozmiar = 0;
  for (let i = 0; i < localStorage.length && wpisy.length < ${NAJWIECEJ_WPISOW}; i += 1) {
    const k = localStorage.key(i);
    const v = localStorage.getItem(k) || '';
    rozmiar += k.length + v.length;
    if (rozmiar > ${ROZMIAR_MAGAZYNU}) break;
    wpisy.push([k, v]);
  }
  return { zrodlo: location.origin, wpisy };
})()`;

const ZAPISZ_MAGAZYN = (wpisy) => `(() => {
  const w = ${JSON.stringify(wpisy)};
  for (const [k, v] of w) { try { localStorage.setItem(k, v); } catch {} }
  return w.length;
})()`;

function czyStrona(adres) {
  return /^https?:\/\//i.test(adres || '');
}

/**
 * Otwiera okno logowania. Zwraca { pokaz(), zamknij(), wynik: Promise<{ ok, przeniesiono, magazyn, anulowano }> }.
 * `docelowa`: sesja przeglądarki Kamila; `naglowki(url, strona, naglowki)`: te same nagłówki co w przeglądarce Kamila.
 * `udostepnij(zbierz)` zamiast `docelowa`: Kamil jest na innym komputerze. Dostaje funkcję, która czyta zalogowanie tuż
 * przed wysłaniem, i zwraca { ok } albo { ok: false, tekst }; wtedy okno zostaje, żeby człowiek nie logował się od nowa.
 */
function otworz({ electron, adres, host, docelowa, udostepnij, ua, jezyki, naglowki, chronionePorty, preloady, domenaGlowna, preferencje }) {
  const { BaseWindow, BrowserWindow, WebContentsView, session } = electron;
  const tymczasowa = session.fromPartition(`kamil-logowanie-${crypto.randomUUID()}`, { cache: false });
  tymczasowa.setUserAgent(ua, jezyki);
  for (const p of preloady) tymczasowa.registerPreloadScript(p);
  tymczasowa.setPermissionRequestHandler((_wc, _u, odp) => odp(false));
  tymczasowa.on('will-download', (e) => e.preventDefault());
  tymczasowa.webRequest.onBeforeRequest({ urls: ['*://127.0.0.1/*', '*://localhost/*', '*://[::1]/*'] }, (d, odp) => {
    let port = 0;
    try {
      port = Number(new URL(d.url).port);
    } catch {
      /* zły adres: odrzuci go przeglądarka */
    }
    odp({ cancel: chronionePorty.has(port) });
  });
  tymczasowa.webRequest.onBeforeSendHeaders({ urls: ['http://*/*', 'https://*/*'] }, (d, odp) => {
    const wc = d.webContents && !d.webContents.isDestroyed() ? d.webContents : null;
    const strona = d.resourceType === 'mainFrame' ? d.url : wc?.getURL() || '';
    odp({ requestHeaders: naglowki(d.url, strona, d.requestHeaders) });
  });

  const okno = new BaseWindow({
    width: SZEROKOSC,
    height: WYSOKOSC + PASEK,
    minWidth: 420,
    minHeight: 520,
    title: teksty.t().przegladarka.logowanie.oknoHosta(host),
    backgroundColor: '#ffffff',
    show: false,
  });
  const pasek = new WebContentsView({
    webPreferences: { ...preferencje, preload: path.join(__dirname, 'logowanie_preload.js') },
  });
  const strona = new WebContentsView({ webPreferences: { ...preferencje, session: tymczasowa } });
  okno.contentView.addChildView(pasek);
  okno.contentView.addChildView(strona);
  const uloz = () => {
    const [w, h] = okno.getContentSize();
    pasek.setBounds({ x: 0, y: 0, width: w, height: PASEK });
    strona.setBounds({ x: 0, y: PASEK, width: w, height: Math.max(0, h - PASEK) });
  };
  okno.on('resize', uloz);
  uloz();

  let magazyn = null; // ostatni odczyt localStorage strony, na którą się logujemy
  const czytajMagazyn = async () => {
    const wc = strona.webContents;
    if (wc.isDestroyed()) return;
    try {
      if (new URL(wc.getURL()).hostname !== host) return;
      const m = await Promise.race([
        wc.executeJavaScriptInIsolatedWorld(SWIAT, [{ code: CZYTAJ_MAGAZYN }]),
        new Promise((r) => setTimeout(() => r(null), 2000)),
      ]);
      if (m && Array.isArray(m.wpisy) && typeof m.zrodlo === 'string') magazyn = m;
    } catch {
      /* strona się zmienia: zostaje poprzedni odczyt */
    }
  };

  // Strona w okienku: tylko http(s); okienka stron (np. „Zaloguj przez Google”) w tym samym czystym profilu.
  const pilnuj = (wc) => {
    wc.on('will-navigate', (e, url) => {
      if (!czyStrona(url)) e.preventDefault();
    });
    wc.on('will-redirect', (e, url) => {
      if (!czyStrona(url)) e.preventDefault();
    });
    wc.on('login', (e, _d, _i, odp) => {
      e.preventDefault();
      odp();
    });
    wc.setWindowOpenHandler(({ url }) =>
      czyStrona(url)
        ? {
            action: 'allow',
            overrideBrowserWindowOptions: { width: 500, height: 680, autoHideMenuBar: true, webPreferences: { ...preferencje, session: tymczasowa } },
          }
        : { action: 'deny' },
    );
    wc.on('did-create-window', (dziecko) => pilnuj(dziecko.webContents));
  };
  pilnuj(strona.webContents);
  for (const zd of ['did-navigate', 'did-stop-loading']) strona.webContents.on(zd, () => setTimeout(czytajMagazyn, 800));
  strona.webContents.on('did-navigate-in-page', (_e, _u, glowna) => glowna && setTimeout(czytajMagazyn, 800));

  let koniec;
  const wynik = new Promise((r) => {
    koniec = r;
  });
  let skonczone = false;

  const sprzatnij = async () => {
    for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed() && w.webContents.session === tymczasowa) w.destroy();
    if (!okno.isDestroyed()) okno.destroy();
    // Zamknięte okno nie zamyka stron, które w nim były: bez tego zalogowana strona działałaby dalej, tylko niewidoczna.
    for (const { webContents: w } of [strona, pasek]) if (w && !w.isDestroyed()) w.close();
    await tymczasowa.clearStorageData().catch(() => {});
    await tymczasowa.clearCache().catch(() => {});
  };

  const zakoncz = async (dane) => {
    if (skonczone) return;
    skonczone = true;
    koniec(dane);
    await sprzatnij();
  };

  const zbierz = async () => {
    await czytajMagazyn();
    return { ciastka: await tymczasowa.cookies.get({}), magazyn, cel: strona.webContents.isDestroyed() ? '' : strona.webContents.getURL() };
  };

  const powiedz = (s) => !pasek.webContents.isDestroyed() && pasek.webContents.send('logowanie-pasek', s);
  let wysyla = false;
  const gotowe = async () => {
    if (skonczone || wysyla) return;
    if (udostepnij) {
      wysyla = true;
      powiedz({ wysyla: true });
      const w = await udostepnij(zbierz).catch(() => ({ ok: false }));
      wysyla = false;
      if (w.ok) return void (await zakoncz({ ok: true, przeniesiono: 0, anulowano: false }));
      return powiedz({ wysyla: false, blad: w.tekst || teksty.t().przegladarka.logowanie.nieDoszlo });
    }
    let przeniesiono = 0;
    try {
      const z = await zbierz();
      przeniesiono = await zapiszCiastka(docelowa, doPrzeniesienia(z.ciastka, host, domenaGlowna));
    } catch {
      /* odczyt się nie udał: przeniesiono 0 */
    }
    await zakoncz({ ok: przeniesiono > 0 || Boolean(magazyn?.wpisy?.length), przeniesiono, magazyn, anulowano: false });
  };

  // Pasek pokazuje, na jakiej stronie człowiek jest teraz: okno nie ma paska adresu, a wpisuje się tu hasło.
  const hostTeraz = () => {
    try {
      return new URL(strona.webContents.getURL()).host || host;
    } catch {
      return host;
    }
  };
  if (udostepnij) strona.webContents.on('did-navigate', () => powiedz({ host: hostTeraz() }));
  const { ipc } = pasek.webContents; // tylko wiadomości z tego paska
  ipc.handle('logowanie-stan', () => ({ host: udostepnij ? hostTeraz() : host, udostepnij: Boolean(udostepnij) }));
  ipc.on('logowanie-gotowe', () => gotowe());
  ipc.on('logowanie-anuluj', () => zakoncz({ ok: false, przeniesiono: 0, anulowano: true }));
  okno.on('closed', () => zakoncz({ ok: false, przeniesiono: 0, anulowano: true }));

  pasek.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  pasek.webContents.on('will-navigate', (e) => e.preventDefault());
  pasek.webContents.loadFile(path.join(__dirname, 'logowanie.html'), { query: { jezyk: teksty.jezyk() } });
  strona.webContents.loadURL(adres).catch(() => {});
  okno.show();
  okno.focus();

  return {
    wynik,
    pokaz: () => {
      if (!okno.isDestroyed()) {
        okno.show();
        okno.focus();
      }
    },
    zamknij: () => zakoncz({ ok: false, przeniesiono: 0, anulowano: true }),
  };
}

module.exports = { otworz, doPrzeniesienia, doWyslania, przyjmij, zapiszCiastka, pasujeDoStrony, ZAPISZ_MAGAZYN, NAJWIECEJ_CIASTEK };
