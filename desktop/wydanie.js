// Numer wydania i opis wydań dla przycisku „Aktualizuj” w aplikacji.
//   node wydanie.js zapisz                       → wydanie.json (czas budowania), trafia do aplikacji
//     OPENKAMIL_KANAL=test: wydanie testowe; aplikacja sprawdza i pobiera aktualizacje z /pobierz/test/
//   node wydanie.js opisz mac|windows <plik>     → dist/OpenKamil-<platforma>.json: {wydanie, sha256, url, baza}
//     baza: numer najnowszej migracji w tym kodzie
//   node wydanie.js sprawdzone <plik.dmg> <wymaganie podpisu>
//                                                → zapisuje, że ta paczka naprawdę wstała (woła to sprawdz_paczke_mac.sh)
//   node wydanie.js wolno-wydac <plik.dmg>       → odmawia, gdy tej samej paczki (SHA-256) nikt nie uruchomił albo nie ma
//                                                  ona stałego podpisu (podpis-mac.js): ludzie straciliby zgody w macOS
//   node wydanie.js podpisz <opis.json>…         → dopisuje podpis Ed25519 do każdej platformy w opisie
//     wpis mac podpisze tylko wtedy, gdy paczka z tą sumą SHA-256 przeszła sprawdz_paczke_mac.sh
//     klucz prywatny z OPENKAMIL_KLUCZ_PODPISU (ścieżka do pliku PEM albo sama treść PEM), nigdy z repozytorium
//   node wydanie.js scal <wersja.json> <opis>…   → dopisuje opisy platform do wersja.json (ten plik idzie do /pobierz/)
//     odmawia opisu bez poprawnego podpisu kluczem z klucze-aktualizacji.json: takiej wersji aplikacja nie zainstaluje
//     i wersji ze starszą bazą niż wydana: nie otworzyłaby danych ludzi (wycofanie = stary kod + nowsze migracje)
'use strict';

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const podpis = require('./podpis-aktualizacji');
const { czemuNieWydawac } = require('./podpis-mac');

const [polecenie, ...args] = process.argv.slice(2);
const PLIKI = { mac: 'OpenKamil-mac.dmg', windows: 'OpenKamil-windows.exe' };
const czytaj = (p) => JSON.parse(fs.readFileSync(p, 'utf8'));
const zapisz = (p, d) => fs.writeFileSync(p, `${JSON.stringify(d, null, 2)}\n`);
const klucze = () => podpis.kluczePubliczne(czytaj(path.join(__dirname, 'klucze-aktualizacji.json')).klucze);
const stop = (tekst) => {
  console.error(tekst);
  process.exit(1);
};

/** Klucz prywatny wydań ze zmiennej środowiskowej; musi pasować do jednego z kluczy publicznych w aplikacji. */
function kluczPrywatny() {
  const z = process.env.OPENKAMIL_KLUCZ_PODPISU || '';
  if (!z) stop('Brak OPENKAMIL_KLUCZ_PODPISU (ścieżka do klucza prywatnego wydań w PEM).');
  let klucz;
  try {
    klucz = crypto.createPrivateKey(z.includes('-----BEGIN') ? z : fs.readFileSync(z, 'utf8'));
  } catch {
    stop('Nie udało się wczytać klucza z OPENKAMIL_KLUCZ_PODPISU.');
  }
  if (klucz.asymmetricKeyType !== 'ed25519') stop('Klucz wydań musi być typu Ed25519.');
  const publiczny = podpis.zapisKlucza(klucz);
  if (!czytaj(path.join(__dirname, 'klucze-aktualizacji.json')).klucze.includes(publiczny))
    stop(`Tego klucza nie ma w klucze-aktualizacji.json, aplikacja odrzuci podpis. Klucz publiczny: ${publiczny}`);
  return klucz;
}

function sha256(plik) {
  const h = crypto.createHash('sha256');
  const fd = fs.openSync(plik, 'r');
  const bufor = Buffer.alloc(1 << 20);
  for (let n; (n = fs.readSync(fd, bufor, 0, bufor.length, null)) > 0; ) h.update(bufor.subarray(0, n));
  fs.closeSync(fd);
  return h.digest('hex');
}

// Dowód startu leży obok opisu wydania i jest ważny tylko dla paczki z tą samą sumą.
const dowod = (katalog) => path.join(katalog, 'OpenKamil-mac.sprawdzone.json');
function wymagajSprawdzonej(katalog, suma) {
  let d = {};
  try {
    d = czytaj(dowod(katalog));
  } catch {
    /* brak dowodu */
  }
  if (d.sha256 !== suma) stop('Ta paczka nie była uruchomiona. Najpierw: ./sprawdz_paczke_mac.sh dist/OpenKamil-mac.dmg');
  const czemu = czemuNieWydawac(d.wymaganie);
  if (czemu) stop(czemu);
}

function numerBazy() {
  const katalog = path.join(__dirname, '..', 'migrations', 'versions');
  const pliki = fs.existsSync(katalog) ? fs.readdirSync(katalog) : [];
  return Math.max(0, ...pliki.map((p) => Number(/^(\d+)_.*\.py$/.exec(p)?.[1] ?? 0)));
}

const kanal = process.env.OPENKAMIL_KANAL || '';
if (kanal && !/^[a-z0-9-]{1,32}$/.test(kanal)) {
  console.error('OPENKAMIL_KANAL: tylko małe litery, cyfry i myślnik');
  process.exit(2);
}

if (polecenie === 'zapisz') {
  zapisz(path.join(__dirname, 'wydanie.json'), { wydanie: Math.floor(Date.now() / 1000), ...(kanal && { kanal }) });
} else if (polecenie === 'opisz' && PLIKI[args[0]] && args[1]) {
  const { wydanie, kanal: kanalWydania } = czytaj(path.join(__dirname, 'wydanie.json'));
  const cel = path.join(path.dirname(args[1]), `OpenKamil-${args[0]}.json`);
  const katalog = kanalWydania ? `/pobierz/${kanalWydania}/` : '/pobierz/';
  zapisz(cel, { [args[0]]: { wydanie, sha256: sha256(args[1]), url: `${katalog}${PLIKI[args[0]]}`, baza: numerBazy() } });
  console.log(`opis wydania: ${cel}`);
} else if (polecenie === 'sprawdzone' && args[0]) {
  zapisz(dowod(path.dirname(args[0])), { sha256: sha256(args[0]), wymaganie: args[1] || '', kiedy: new Date().toISOString() });
} else if (polecenie === 'wolno-wydac' && args[0]) {
  wymagajSprawdzonej(path.dirname(args[0]), sha256(args[0]));
} else if (polecenie === 'podpisz' && args.length >= 1) {
  const klucz = kluczPrywatny();
  for (const o of args) {
    const opis = czytaj(o);
    for (const [platforma, wpis] of Object.entries(opis)) {
      if (!PLIKI[platforma]) stop(`${o}: nieznana platforma ${platforma}`);
      if (platforma === 'mac') wymagajSprawdzonej(path.dirname(o), wpis.sha256);
      const { podpis: _stary, ...bez } = wpis;
      opis[platforma] = { ...bez, podpis: podpis.podpisz(klucz, platforma, bez) };
    }
    zapisz(o, opis);
    console.log(`podpisane: ${o} (${Object.keys(opis).join(', ')})`);
  }
} else if (polecenie === 'scal' && args.length >= 2) {
  const [cel, ...opisy] = args;
  const wynik = fs.existsSync(cel) ? czytaj(cel) : {};
  const znane = klucze();
  for (const o of opisy) {
    const opis = czytaj(o);
    for (const [platforma, wpis] of Object.entries(opis)) {
      if (!podpis.sprawdz(znane, platforma, wpis))
        stop(`${o}: ${platforma} bez poprawnego podpisu. Najpierw: node wydanie.js podpisz ${o}`);
      const wydana = wynik[platforma]?.baza ?? 0;
      if ((wpis.baza ?? 0) < wydana)
        stop(`${o}: ${platforma} zna bazę ${wpis.baza ?? 0}, a wydana wersja ma ${wydana}. Nie otworzyłaby danych ludzi: dołóż brakujące migracje.`);
    }
    Object.assign(wynik, opis);
  }
  zapisz(cel, wynik);
} else {
  console.error('Użycie: node wydanie.js zapisz | opisz mac|windows <plik> | sprawdzone <dmg> <wymaganie podpisu> | wolno-wydac <dmg> | podpisz <opis.json>… | scal <wersja.json> <opis.json>…');
  process.exit(2);
}
