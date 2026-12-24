// Przekaźnik logowania „serwer z aplikacją”.
//
// Kamil działa na serwerze zespołu, a człowiek ma przeglądarkę na swoim komputerze. ChatGPT i Gemini po „Zezwól” wracają
// na adres lokalny (http://127.0.0.1:1455/... albo http://localhost:<port>/...), którego serwer nie odbierze. Strona
// serwera otwiera więc openkamil://polacz?serwer=<https://…>&bilet=<jednorazowy>, a ta aplikacja:
//  1. pyta raz o zgodę na ten serwer (ktoś obcy mógłby podsunąć link do swojego serwera),
//  2. odbiera bilet z serwera (adres logowania i port, tylko znani dostawcy, tylko pętla zwrotna),
//  3. nasłuchuje na tym porcie tylko na tym komputerze i otwiera logowanie w przeglądarce człowieka,
//  4. po powrocie odsyła samo zapytanie (code i state) szyfrowanym połączeniem do tej sesji na serwerze.
// Niczego nie zapisuje poza listą zaufanych serwerów i niczego nie loguje.

const fs = require('node:fs');
const http = require('node:http');
const https = require('node:https');
const path = require('node:path');

// Dostawca -> dozwolone hosty strony logowania. Inny adres z serwera aplikacja odrzuca.
const HOSTY_LOGOWANIA = {
  chatgpt: ['auth.openai.com'],
  gemini: ['accounts.google.com'],
};
const PETLA = ['127.0.0.1', 'localhost'];
const BILET = /^[A-Za-z0-9_-]{40,64}$/;
const MAX_ODPOWIEDZ = 64 * 1024;
const MAX_CZEKANIE_MS = 15 * 60 * 1000;

const lokalny = (host) => ['127.0.0.1', 'localhost', '[::1]', '::1'].includes(host);

/** openkamil://polacz?serwer=…&bilet=… -> { serwer (origin), bilet }. Rzuca błąd przy czymkolwiek innym. */
function parsujPolacz(adres) {
  const u = new URL(adres);
  if (u.protocol !== 'openkamil:' || u.hostname !== 'polacz') throw new Error('To nie jest link logowania Kamila.');
  const bilet = u.searchParams.get('bilet') || '';
  if (!BILET.test(bilet)) throw new Error('Link logowania jest niepełny.');
  const s = new URL(u.searchParams.get('serwer') || '');
  // Kod logowania idzie tylko szyfrowanym połączeniem. Wyjątek: Kamil na tym samym komputerze (testy, http://localhost).
  if (!(s.protocol === 'https:' || (s.protocol === 'http:' && lokalny(s.hostname)))) {
    throw new Error('Serwer Kamila musi mieć adres https.');
  }
  if (s.username || s.password) throw new Error('Nieprawidłowy adres serwera.');
  return { serwer: s.origin, bilet };
}

/** Sprawdza odpowiedź serwera na odbiór biletu: znany dostawca, jego strona logowania, powrót na pętlę zwrotną. */
function sprawdzBilet(info) {
  const hosty = info && HOSTY_LOGOWANIA[info.dostawca];
  if (!hosty) throw new Error('Nieznany dostawca logowania.');
  const adres = new URL(info.adres);
  if (adres.protocol !== 'https:' || !hosty.includes(adres.hostname)) {
    throw new Error('Serwer podał nieoczekiwaną stronę logowania.');
  }
  const powrot = new URL(adres.searchParams.get('redirect_uri') || '');
  const port = Number(info.port);
  if (
    powrot.protocol !== 'http:' ||
    !PETLA.includes(powrot.hostname) ||
    powrot.hostname !== info.host ||
    Number(powrot.port) !== port ||
    powrot.pathname !== '/auth/callback' ||
    info.sciezka !== '/auth/callback' ||
    !Number.isInteger(port) ||
    port < 1024 ||
    port > 65535
  ) {
    throw new Error('Serwer podał nieoczekiwany adres powrotu.');
  }
  return { dostawca: info.dostawca, nazwa: String(info.nazwa || info.dostawca), adres: adres.href, host: powrot.hostname, port, sciezka: powrot.pathname, limitMs: Math.min(MAX_CZEKANIE_MS, Math.max(1, Number(info.limit_s) || 600) * 1000) };
}

/** Żądanie do serwera Kamila: { status, dane }. Tylko https (albo http na tym komputerze), bez przekierowań. */
function zapytaj(serwer, metoda, sciezka, cialo, limitMs = 20000) {
  return new Promise((ok, blad) => {
    const u = new URL(sciezka, serwer);
    const modul = u.protocol === 'https:' ? https : http;
    const tresc = cialo === undefined ? null : Buffer.from(JSON.stringify(cialo));
    const naglowki = { 'X-OpenKamil': '1', Accept: 'application/json' };
    if (tresc) Object.assign(naglowki, { 'Content-Type': 'application/json', 'Content-Length': tresc.length });
    const req = modul.request(u, { method: metoda, headers: naglowki, timeout: limitMs }, (res) => {
      const kawalki = [];
      let dlugosc = 0;
      res.on('data', (k) => {
        dlugosc += k.length;
        if (dlugosc > MAX_ODPOWIEDZ) req.destroy(new Error('Za duża odpowiedź serwera.'));
        else kawalki.push(k);
      });
      res.on('end', () => {
        let dane = null;
        try {
          dane = JSON.parse(Buffer.concat(kawalki).toString('utf8'));
        } catch {
          dane = null;
        }
        ok({ status: res.statusCode, dane });
      });
    });
    req.on('timeout', () => req.destroy(new Error('Serwer Kamila nie odpowiada.')));
    req.on('error', blad);
    if (tresc) req.write(tresc);
    req.end();
  });
}

// Skrypt czyści z paska adresu i historii przeglądarki zużyty już kod logowania (zostaje sama ścieżka).
const strona = (tytul, tekst) =>
  `<!doctype html><html lang="pl"><meta charset="utf-8"><title>${tytul}</title>` +
  '<script>history.replaceState(null, "", location.pathname)</script>' +
  '<body style="font-family:-apple-system,Segoe UI,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1rem;color:#1d1d1f">' +
  `<h1 style="font-size:1.4rem">${tytul}</h1><p style="font-size:1.05rem;line-height:1.5">${tekst}</p></body></html>`;

const bezHtml = (t) => String(t).replace(/[<>&"]/g, (z) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' })[z]);

/** Nasłuch tylko na tym komputerze. „localhost” w przeglądarce bywa IPv4 albo IPv6, więc dla niego oba. */
async function nasluchuj(host, port, obsluz) {
  const adresy = host === 'localhost' ? ['127.0.0.1', '::1'] : [host];
  const serwery = [];
  for (const a of adresy) {
    const s = http.createServer(obsluz);
    try {
      await new Promise((ok, blad) => {
        s.once('error', blad);
        s.listen({ host: a, port, exclusive: true }, ok);
      });
      serwery.push(s);
    } catch (e) {
      if (a === adresy[0]) {
        for (const x of serwery) x.close();
        if (e.code === 'EADDRINUSE') {
          throw new Error(`Port ${port} na tym komputerze jest zajęty (może trwa inne logowanie). Zamknij je i kliknij „Połącz” jeszcze raz.`);
        }
        throw e;
      }
      // brak IPv6 na tym komputerze: wystarczy 127.0.0.1
    }
  }
  return () => serwery.forEach((s) => s.close());
}

// --- zaufane serwery ---------------------------------------------------------------------------------------------------
function zaufaneSerwery(katalog) {
  const plik = path.join(katalog, 'zaufane-serwery.json');
  const wczytaj = () => {
    try {
      const l = JSON.parse(fs.readFileSync(plik, 'utf8'));
      return Array.isArray(l) ? l.filter((x) => typeof x === 'string') : [];
    } catch {
      return [];
    }
  };
  return {
    znany: (serwer) => wczytaj().includes(serwer),
    dodaj: (serwer) => {
      const l = wczytaj();
      if (!l.includes(serwer)) {
        fs.mkdirSync(katalog, { recursive: true });
        fs.writeFileSync(plik, JSON.stringify([...l, serwer].slice(-20)), { mode: 0o600 });
      }
    },
  };
}

let trwa = null; // jedno logowanie przez aplikację naraz

/**
 * Obsługa openkamil://polacz. `ui` to funkcje Electron: zapytaj(serwer) -> {zgoda, zapamietaj}, otworz(adres), powiadom(tytul, tekst).
 * Zwraca Promise, który kończy się po zakończeniu logowania (sukces, błąd albo limit czasu).
 */
async function polacz(adres, ui, katalog) {
  let serwer;
  let bilet;
  try {
    ({ serwer, bilet } = parsujPolacz(adres));
  } catch (e) {
    ui.powiadom('Nie można połączyć konta', e.message);
    return { ok: false };
  }
  const zaufane = zaufaneSerwery(katalog);
  if (!zaufane.znany(serwer)) {
    const { zgoda, zapamietaj } = await ui.zapytaj(serwer);
    if (!zgoda) return { ok: false };
    if (zapamietaj) zaufane.dodaj(serwer);
  }
  if (trwa) trwa();
  let zamknij = () => {};
  try {
    const odp = await zapytaj(serwer, 'GET', `/ai/przekaznik/${bilet}`);
    if (odp.status !== 200) throw new Error((odp.dane && odp.dane.detail) || 'Serwer Kamila nie przyjął linku logowania.');
    const info = sprawdzBilet(odp.dane);
    const wynik = await new Promise((koniec) => {
      let zalatwione = false;
      const czas = setTimeout(() => koniec({ ok: false, tekst: 'Logowanie trwało za długo. Kliknij „Połącz” jeszcze raz.' }), info.limitMs);
      trwa = () => {
        clearTimeout(czas);
        koniec({ ok: false, przerwane: true });
      };
      nasluchuj(info.host, info.port, async (req, res) => {
        const u = new URL(req.url, `http://${info.host}:${info.port}`);
        if (req.method !== 'GET' || u.pathname !== info.sciezka || !u.search || zalatwione) {
          res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' }).end('Nie znaleziono.');
          return;
        }
        zalatwione = true;
        clearTimeout(czas);
        let r;
        try {
          r = await zapytaj(serwer, 'POST', `/ai/przekaznik/${bilet}`, { zapytanie: u.search.slice(1) }, 60000);
        } catch {
          r = { status: 0, dane: null };
        }
        const ok = r.status === 200 && r.dane && r.dane.zalogowany;
        const tekst = ok
          ? `Konto ${bezHtml(info.nazwa)} jest połączone z Kamilem. Możesz zamknąć tę kartę i wrócić do strony Kamila.`
          : bezHtml((r.dane && r.dane.detail) || 'Serwer Kamila nie odpowiedział. Kliknij „Połącz” jeszcze raz.');
        res
          .writeHead(ok ? 200 : 502, {
            'Content-Type': 'text/html; charset=utf-8',
            'Cache-Control': 'no-store',
            'Referrer-Policy': 'no-referrer',
          })
          .end(strona(ok ? 'Gotowe' : 'Nie udało się połączyć', tekst));
        koniec({ ok, tekst: ok ? `Konto ${info.nazwa} jest połączone.` : (r.dane && r.dane.detail) || 'Nie udało się.' });
      })
        .then((z) => {
          zamknij = z;
          ui.otworz(info.adres);
        })
        .catch((e) => {
          clearTimeout(czas);
          koniec({ ok: false, tekst: e.message });
        });
    });
    if (!wynik.przerwane) ui.powiadom(wynik.ok ? 'Konto połączone' : 'Nie udało się połączyć konta', wynik.tekst);
    return { ok: wynik.ok };
  } catch (e) {
    ui.powiadom('Nie udało się połączyć konta', e.message);
    return { ok: false };
  } finally {
    zamknij();
    trwa = null;
  }
}

module.exports = { polacz, parsujPolacz, sprawdzBilet, zaufaneSerwery, HOSTY_LOGOWANIA };
