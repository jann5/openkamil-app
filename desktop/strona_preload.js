// Uruchamia się w każdej stronie przeglądarki Kamila, zanim ruszą jej skrypty. Wygładza miejsca, po których
// strony rozpoznają przeglądarkę wbudowaną w aplikację, i wyłącza okna, których ukryta karta nie umie pokazać:
//  - window.chrome (loadTimes, csi, app) jak w zwykłym Chrome,
//  - rozmiar okna liczony z paskiem narzędzi (karta w aplikacji go nie ma) i położenie ukrytego okna,
//  - window.print nie otwiera okna drukarki: aplikacja zapisuje stronę jako PDF w Pobrane/Kamil i mówi o tym Kamilowi,
//  - window.prompt (Electron go nie ma) pyta przez aplikację: Kamila albo człowieka w pasku okna,
//  - plakietka aplikacji nic nie robi,
//  - na Macu prośba o klucz dostępu (passkey) od razu kończy się „nie”, więc strona proponuje hasło
//    (Electron nie ma tu okna kluczy i strona by wisiała); Kamil dostaje notatkę, jak zalogować się inaczej.
//    Klucze sprzętowe (USB, NFC) działają dalej.
// Podmienione funkcje wyglądają dla strony jak wbudowane („[native code]”).
'use strict';

const { contextBridge, ipcRenderer } = require('electron');

// Sygnał ze świata strony do tego skryptu: zdarzenie o losowej nazwie (strona jej nie zna), stąd wiadomość do aplikacji.
const SYGNAL = `kamil-${Math.random().toString(36).slice(2)}${Date.now().toString(36)}`;
for (const co of ['drukuj', 'passkey']) {
  globalThis.addEventListener(`${SYGNAL}-${co}`, (e) => {
    e.stopImmediatePropagation();
    ipcRenderer.send('kamil-strona', co);
  }, true);
}

// Strona stoi do odpowiedzi, jak przy zwykłym okienku. Null: Anuluj.
const zapytaj = (tekst, domyslny) => ipcRenderer.sendSync('kamil-prompt', tekst, domyslny);

function wygladajJakChrome(sygnal, zapytajAplikacje) {
  const dajZnac = (swiat, co) => {
    try {
      swiat.dispatchEvent(new swiat.Event(`${sygnal}-${co}`));
    } catch {
      /* okno w trakcie zamykania */
    }
  };
  const ua = navigator.userAgent;
  const windows = ua.includes('Windows');
  const bezOknaKluczy = ua.includes('Macintosh') || ua.includes('Linux');
  const ramkaBoczna = windows ? 16 : 0;
  const paskiOkna = windows ? 87 : 85;
  const wbudowane = new WeakMap(); // nasza funkcja -> nazwa, którą pokaże toString

  const toGlobalneOkno = (x) => {
    try {
      return x !== null && typeof x === 'object' && typeof x.Function === 'function';
    } catch {
      return false; // okno innej domeny
    }
  };

  // Błąd rzucony przez oryginał przechodzi przez naszą pułapkę Proxy; usuwamy jej linię ze stosu.
  const bezNaszejLinii = (blad) => {
    try {
      if (!blad || typeof blad !== 'object' || typeof blad.stack !== 'string') return;
      const linie = blad.stack.split('\n');
      const i = linie.findIndex((l, n) => n > 0 && /^\s+at Object\.(?:apply|setPrototypeOf) \(<anonymous>:\d+:\d+\)$/.test(l));
      if (i > 0) {
        linie.splice(i, 1);
        blad.stack = linie.join('\n');
      }
    } catch {
      /* stos tylko do odczytu: zostawiamy */
    }
  };

  // Proxy na oryginalnej funkcji: ta sama nazwa, długość i prototyp, a pętla w __proto__ daje ten sam błąd co w Chrome.
  const zastepca = (swiat, oryginal, apply) => {
    const p = new Proxy(oryginal, {
      apply,
      setPrototypeOf(cel, proto) {
        for (let n = proto, krok = 0; n !== null && krok < 10000; krok += 1, n = Object.getPrototypeOf(n)) {
          if (n === p || n === cel) {
            const blad = new swiat.TypeError('Cyclic __proto__ value');
            bezNaszejLinii(blad);
            throw blad;
          }
        }
        return Reflect.setPrototypeOf(cel, proto);
      },
    });
    return p;
  };

  const podmienMetode = (swiat, wlasciciel, klucz, apply) => {
    const opis = Object.getOwnPropertyDescriptor(wlasciciel, klucz);
    if (!opis || typeof opis.value !== 'function') return;
    const nowa = zastepca(swiat, opis.value, apply);
    wbudowane.set(nowa, klucz);
    Object.defineProperty(wlasciciel, klucz, { ...opis, value: nowa });
  };

  const podmienOdczyt = (swiat, wlasciciel, klucz, popraw) => {
    const opis = Object.getOwnPropertyDescriptor(wlasciciel, klucz);
    if (!opis || typeof opis.get !== 'function') return;
    const nowy = zastepca(swiat, opis.get, (oryginal, ten) => {
      let wartosc;
      try {
        wartosc = oryginal.call(ten);
      } catch (blad) {
        bezNaszejLinii(blad);
        throw blad;
      }
      return popraw(wartosc);
    });
    wbudowane.set(nowy, `get ${klucz}`);
    Object.defineProperty(wlasciciel, klucz, { ...opis, get: nowy });
  };

  // Czy ta prośba o klucz otworzyłaby okno kluczy dostępu (którego tu nie ma)? Klucze sprzętowe zostawiamy.
  const SPRZETOWE = new Set(['usb', 'nfc', 'ble', 'smart-card']);
  const otworzyOknoKluczy = (opcje) => {
    try {
      const klucz = opcje && opcje.publicKey;
      if (!klucz || opcje.mediation === 'conditional' || (opcje.signal && opcje.signal.aborted)) return false;
      if (Array.isArray(klucz.hints) && klucz.hints.includes('security-key')) return false;
      const dozwolone = Array.from(klucz.allowCredentials || []);
      return !dozwolone.some((k) => {
        const drogi = Array.from(k.transports || []);
        return drogi.length === 0 || drogi.some((d) => SPRZETOWE.has(d));
      });
    } catch {
      return false;
    }
  };

  const daneChrome = (swiat) => {
    const perf = swiat.performance;
    const nawigacja = () => {
      const w = perf.getEntriesByType('navigation')[0];
      return w instanceof swiat.PerformanceNavigationTiming ? w : undefined;
    };
    const sekundy = (ms) => (ms ? (perf.timeOrigin + ms) / 1000 : 0);
    function loadTimes() {
      const n = nawigacja();
      const protokol = (n && n.nextHopProtocol) || '';
      const wiele = protokol === 'h2' || protokol === 'h3';
      const malowanie = perf.getEntriesByName('first-paint')[0];
      const typ = n && n.type === 'reload' ? 'Reload' : n && n.type === 'back_forward' ? 'BackForward' : 'Other';
      return {
        requestTime: perf.timeOrigin / 1000,
        startLoadTime: perf.timeOrigin / 1000,
        commitLoadTime: sekundy(n && n.responseStart),
        finishDocumentLoadTime: sekundy(n && n.domContentLoadedEventEnd),
        finishLoadTime: sekundy(n && n.loadEventEnd),
        firstPaintTime: sekundy(malowanie && malowanie.startTime),
        firstPaintAfterLoadTime: 0,
        navigationType: typ,
        wasFetchedViaSpdy: wiele,
        wasNpnNegotiated: wiele,
        npnNegotiatedProtocol: wiele ? protokol : 'unknown',
        wasAlternateProtocolAvailable: false,
        connectionInfo: protokol || 'http/1.1',
      };
    }
    function csi() {
      const n = nawigacja();
      return {
        startE: Math.round(perf.timeOrigin),
        onloadT: Math.round(perf.timeOrigin + ((n && n.domContentLoadedEventEnd) || 0)),
        pageT: perf.now(),
        tran: 15,
      };
    }
    const aplikacja = {
      isInstalled: false,
      InstallState: { DISABLED: 'disabled', INSTALLED: 'installed', NOT_INSTALLED: 'not_installed' },
      RunningState: { CANNOT_RUN: 'cannot_run', READY_TO_RUN: 'ready_to_run', RUNNING: 'running' },
      getDetails() {
        return null;
      },
      getIsInstalled() {
        return false;
      },
      installState(gotowe) {
        if (typeof gotowe === 'function') gotowe('not_installed');
      },
      runningState() {
        return 'cannot_run';
      },
    };
    for (const f of ['getDetails', 'getIsInstalled', 'installState', 'runningState']) wbudowane.set(aplikacja[f], f);
    wbudowane.set(loadTimes, 'loadTimes');
    wbudowane.set(csi, 'csi');
    return { loadTimes, csi, app: aplikacja };
  };

  const urzadz = (swiat) => {
    const obecne = swiat.chrome && typeof swiat.chrome === 'object' ? swiat.chrome : null;
    if (obecne && typeof obecne.loadTimes === 'function') return; // już urządzone

    podmienMetode(swiat, swiat.Function.prototype, 'toString', (oryginal, ten, argumenty) => {
      const nazwa = typeof ten === 'function' ? wbudowane.get(ten) : undefined;
      if (nazwa !== undefined) return `function ${nazwa}() { [native code] }`;
      try {
        return Reflect.apply(oryginal, ten, argumenty);
      } catch (blad) {
        bezNaszejLinii(blad);
        throw blad;
      }
    });

    if (bezOknaKluczy && swiat.CredentialsContainer) {
      podmienMetode(swiat, swiat.CredentialsContainer.prototype, 'get', (oryginal, ten, argumenty) => {
        if (ten instanceof swiat.CredentialsContainer && otworzyOknoKluczy(argumenty[0])) {
          dajZnac(swiat, 'passkey');
          return swiat.Promise.reject(
            new swiat.DOMException(
              'The operation either timed out or was not allowed. See: https://www.w3.org/TR/webauthn-2/#sctn-privacy-considerations-client.',
              'NotAllowedError',
            ),
          );
        }
        try {
          return Reflect.apply(oryginal, ten, argumenty);
        } catch (blad) {
          bezNaszejLinii(blad);
          throw blad;
        }
      });
    }
    podmienMetode(swiat, swiat, 'print', () => {
      dajZnac(swiat, 'drukuj');
      return undefined;
    });
    podmienMetode(swiat, swiat, 'prompt', (_oryginal, _ten, [tekst = '', domyslny = '']) => zapytajAplikacje(`${tekst}`, `${domyslny}`));
    for (const f of ['setAppBadge', 'clearAppBadge']) podmienMetode(swiat, swiat.Navigator.prototype, f, () => swiat.Promise.resolve());

    const chrome = obecne || {};
    for (const [k, v] of Object.entries(daneChrome(swiat))) {
      Object.defineProperty(chrome, k, { value: v, writable: true, enumerable: true, configurable: true });
    }
    if (!obecne) Object.defineProperty(swiat, 'chrome', { value: chrome, writable: true, enumerable: true, configurable: true });

    const wnetrze = (k) => {
      try {
        return swiat.top?.[k] ?? swiat[k];
      } catch {
        return swiat[k];
      }
    };
    podmienOdczyt(swiat, swiat, 'outerWidth', (w) => (w < wnetrze('innerWidth') ? wnetrze('innerWidth') + ramkaBoczna : w));
    podmienOdczyt(swiat, swiat, 'outerHeight', (h) => (h <= wnetrze('innerHeight') ? wnetrze('innerHeight') + paskiOkna : h));
    for (const k of ['screenX', 'screenY', 'screenLeft', 'screenTop']) podmienOdczyt(swiat, swiat, k, (x) => (x <= -10000 ? 0 : x));

    // Ramki tej samej strony (np. pusta ramka do sprawdzenia window.chrome) też dostają to samo.
    const ramka = swiat.HTMLIFrameElement.prototype;
    podmienOdczyt(swiat, ramka, 'contentWindow', (okno) => {
      if (toGlobalneOkno(okno)) {
        try {
          urzadz(okno);
        } catch {
          /* ramka w trakcie zamykania */
        }
      }
      return okno;
    });
    podmienOdczyt(swiat, ramka, 'contentDocument', (dok) => {
      const okno = dok ? dok.defaultView : null;
      if (toGlobalneOkno(okno)) {
        try {
          urzadz(okno);
        } catch {
          /* ramka w trakcie zamykania */
        }
      }
      return dok;
    });
  };

  urzadz(globalThis);
}

contextBridge.executeInMainWorld({ func: wygladajJakChrome, args: [SYGNAL, zapytaj] });
