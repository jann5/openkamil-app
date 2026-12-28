// Skrzynka na kod jednorazowy: człowiek stawia Kamila na własnym serwerze, a okno aplikacji widzi, jak idzie instalacja.
// Kod powstaje w oknie i nigdy tu nie trafia. Przekaźnik zna tylko skrót kodu (id skrzynki w adresie) i szyfrogram.
//
//   POST /przekaznik/skrzynka/<id>          okno zakłada skrzynkę, od tej chwili 15 minut na rozpoczęcie instalacji
//   GET  /przekaznik/skrzynka/<id>          okno czyta ostatni stan (niczego nie kasuje)
//   POST /przekaznik/skrzynka/<id>/stan     instalator: {proba, nr, dane}; pierwszy wpis wiąże skrzynkę z jego `proba`
//   POST /przekaznik/skrzynka/<id>/koniec   okno zapisało adres u siebie albo człowiek kasuje polecenie
//
// Skrzynka to obiekt `skrzynka:<id>` klasy Przekaznik (bez nowej klasy, więc bez migracji Workera). Po terminie znika cała.
// Okno pyta z innego adresu niż ta strona, więc odpowiedzi mają Access-Control-Allow-Origin: *. Ciasteczek tu nie ma, a
// wszystko, co daje dostęp, jest w id: 256 bitów, których bez kodu nikt nie zgadnie.
import { adresIp, policz, zaDuzo } from './limity.js';
import { wUe } from './ue.js';

export const KOD_MS = 15 * 60 * 1000; // na rozpoczęcie instalacji
export const ZYCIE_MS = 24 * 3600 * 1000; // od założenia albo ostatniego wpisu
export const NOWE_NA_IP = 20; // na godzinę
export const ODCZYTY = 600; // na 10 minut na skrzynkę
export const WPISY = 300; // na całe życie skrzynki
export const MAX_WPIS = 4096;
const GODZINA_MS = 3600 * 1000;
const DZIESIEC_MIN_MS = 10 * 60 * 1000;
const ADRES = /^\/przekaznik\/skrzynka\/([0-9a-f]{64})(\/stan|\/koniec)?$/;
const PROBA = /^[0-9a-f]{32}$/;
const DANE = /^[A-Za-z0-9_-]{64,2000}$/;

function odpowiedz(status, tresc) {
  return new Response(tresc === undefined ? null : JSON.stringify(tresc), { status, headers: { 'content-type': 'application/json; charset=utf-8' } });
}

function zNaglowkami(r) {
  r.headers.set('access-control-allow-origin', '*');
  r.headers.set('cache-control', 'no-store');
  r.headers.set('x-robots-tag', 'noindex');
  return r;
}

/** Obsługa adresów skrzynki w Workerze. `czytajDo`: treść zapytania z limitem bajtów, `sha256`: skrót tekstu. */
export async function skrzynka(req, env, { czytajDo, sha256 }) {
  const m = new URL(req.url).pathname.match(ADRES);
  if (!m) return zNaglowkami(odpowiedz(404, { powod: 'nieznana' }));
  if (!env.PRZEKAZNIK) return zNaglowkami(odpowiedz(503, { powod: 'wylaczony' }));
  const [, id, co = ''] = m;
  if (req.method !== 'POST' && !(req.method === 'GET' && !co)) return zNaglowkami(odpowiedz(405, { powod: 'zla_metoda' }));
  let wpis = null;
  if (co === '/stan') {
    const tresc = await czytajDo(req, MAX_WPIS);
    if (tresc === null) return zNaglowkami(odpowiedz(413, { powod: 'za_duzy' }));
    try {
      wpis = JSON.parse(tresc);
    } catch {
      /* zły wpis: odmowa niżej */
    }
    const dobry = PROBA.test(wpis?.proba) && Number.isSafeInteger(wpis?.nr) && wpis.nr > 0 && DANE.test(wpis?.dane);
    if (!dobry) return zNaglowkami(odpowiedz(400, { powod: 'zly_wpis' }));
  }
  const ip = adresIp(req);
  const licznik = async () => wUe(env.PRZEKAZNIK, `limity:${(await sha256(ip))[0]}`).policzLimit(`skrzynka:${ip}`, GODZINA_MS, NOWE_NA_IP);
  if (req.method === 'POST' && !co) {
    const s = await licznik();
    if (s) return zNaglowkami(zaDuzo('Z tego adresu powstało ostatnio za dużo poleceń.', s));
  }
  const dzialanie = req.method === 'GET' ? 'czytaj' : { '': 'zaloz', '/stan': 'wpisz', '/koniec': 'zamknij' }[co];
  const w = await wUe(env.PRZEKAZNIK, `skrzynka:${id}`).skrzynka(dzialanie, wpis);
  return zNaglowkami(w.czekaj ? zaDuzo('Za dużo zapytań do tej skrzynki.', w.czekaj) : odpowiedz(w.status, w.tresc));
}

/** Jedno działanie na skrzynce, w obiekcie `skrzynka:<id>`. Odmowa niczego nie zapisuje. */
export async function dzialaj(ctx, dzialanie, wpis, teraz = Date.now()) {
  const sql = ctx.storage.sql;
  const odmowa = (status, powod) => ({ status, tresc: { powod } });
  const jest = sql.exec("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'kod'").toArray().length > 0;
  let s = jest ? sql.exec('SELECT * FROM kod').toArray()[0] : null;
  if (s && teraz >= s.do_kiedy) s = null; // budzik jeszcze nie posprzątał

  if (dzialanie === 'zaloz') {
    if (s) return odmowa(409, 'zajeta');
    sql.exec('DROP TABLE IF EXISTS kod');
    sql.exec('CREATE TABLE kod (kod_do INTEGER, do_kiedy INTEGER, proba TEXT, nr INTEGER, dane TEXT, wpisow INTEGER, zamknieta INTEGER)');
    sql.exec('INSERT INTO kod VALUES (?, ?, NULL, 0, NULL, 0, 0)', teraz + KOD_MS, teraz + ZYCIE_MS);
    await ctx.storage.setAlarm(teraz + ZYCIE_MS);
    return { status: 201, tresc: { teraz, kod_do: teraz + KOD_MS } };
  }
  if (!s) return odmowa(404, 'nieznana');

  if (dzialanie === 'zamknij') {
    // Zostaje sam ślad, że ten kod już był: drugi raz nikt nim niczego nie zacznie.
    sql.exec('UPDATE kod SET zamknieta = 1, dane = NULL');
    return { status: 204 };
  }
  if (s.zamknieta) return odmowa(410, 'zamknieta');

  if (dzialanie === 'czytaj') {
    const czekaj = policz(sql, 'odczyty', DZIESIEC_MIN_MS, ODCZYTY, teraz);
    if (czekaj) return { czekaj };
    return { status: 200, tresc: { teraz, kod_do: s.kod_do, zajeta: s.proba !== null, nr: s.nr, dane: s.dane } };
  }

  if (s.proba === null && teraz >= s.kod_do) return odmowa(410, 'wygasl');
  if (s.proba !== null && s.proba !== wpis.proba) return odmowa(409, 'zuzyty');
  if (wpis.nr <= s.nr) return odmowa(409, 'stary');
  if (s.wpisow >= WPISY) return { czekaj: Math.ceil((s.do_kiedy - teraz) / 1000) };
  sql.exec('UPDATE kod SET proba = ?, nr = ?, dane = ?, wpisow = wpisow + 1, do_kiedy = ?', wpis.proba, wpis.nr, wpis.dane, teraz + ZYCIE_MS);
  await ctx.storage.setAlarm(teraz + ZYCIE_MS);
  return { status: 200, tresc: { teraz } };
}
