// Czym podpisana jest aplikacja na Maca: wybór przed budową i kontrola po niej (zmiana podpisu kasuje zgody macOS, więc musi być stały).
//   node podpis-mac.js wybierz [--do-publikacji]   → wypisuje: staly | developer-id | ad-hoc; bez stałego podpisu budowa
//                                                    do publikacji staje tutaj, zanim cokolwiek zbuduje
//   node podpis-mac.js wymaganie <aplikacja>       → po czym macOS poznaje aplikację (z tym zapisuje każdą zgodę)
//   node podpis-mac.js sprawdz <aplikacja> <sha1>  → błąd, gdy wymaganie nie jest dokładnie tym certyfikatem
// electron-builder używa tego pliku jako własnego podpisywania (-c.mac.sign), bo sam bierze tylko certyfikaty zaufane
// w systemie, a nasz własny taki nie jest. Kolejność plików i uprawnienia zostają z electron-buildera.
//
// Stały własny certyfikat przychodzi z zewnątrz; klucza i hasła ten kod nie widzi:
//   OPENKAMIL_PODPIS_ODCISK  SHA-1 certyfikatu
//   OPENKAMIL_PODPIS_PEK     ścieżka odblokowanego pęku kluczy (bez niej: pęki z listy systemu)
'use strict';

const { execFileSync, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

// Certyfikat, którym podpisujemy wydania (odcisk jest jawny: widać go w każdej podpisanej aplikacji). Inny certyfikat to
// dla macOS inny program i utrata zgód u wszystkich, więc zmiana tej linii wymaga decyzji, a nie poprawki.
const CERTYFIKAT_WYDAN = 'DE57B9E641F318BB2ED0E5500CDB01313CCD4376';
const { appId: IDENTYFIKATOR } = require('./package.json').build;

const problem = (tekst) => Object.assign(new Error(tekst), { dlaCzlowieka: true });

/** Certyfikat podany z zewnątrz albo null, gdy nikt żadnego nie podał. */
function podany(env = process.env) {
  const odcisk = (env.OPENKAMIL_PODPIS_ODCISK || '').toUpperCase();
  const pek = env.OPENKAMIL_PODPIS_PEK || '';
  if (!odcisk && !pek) return null;
  if (!/^[0-9A-F]{40}$/.test(odcisk)) throw problem('OPENKAMIL_PODPIS_ODCISK musi być odciskiem SHA-1 certyfikatu (40 znaków, bez dwukropków).');
  return { odcisk, pek };
}

/**
 * Rodzaj podpisu tej budowy. `developerId`: czy jest certyfikat Apple. Podanego certyfikatu nigdy nie zastępuje inny
 * podpis, a budowa do publikacji bez stałego podpisu staje: po takiej aktualizacji ludzie traciliby zgody w macOS.
 */
function wybierz({ env = process.env, doPublikacji = false, developerId = false } = {}) {
  const staly = podany(env);
  if (staly && env.MAC_CERT_P12_BASE64)
    throw problem('Podane są dwa certyfikaty: OPENKAMIL_PODPIS_ODCISK i MAC_CERT_P12_BASE64. Zostaw jeden.');
  if (staly && doPublikacji && staly.odcisk !== CERTYFIKAT_WYDAN)
    throw problem(
      `Budowa do publikacji zatrzymana: certyfikat ${staly.odcisk} to nie certyfikat wydań (${CERTYFIKAT_WYDAN}).\n` +
        'Aktualizacja z innym podpisem zabrałaby ludziom zgody w macOS.',
    );
  if (staly) return 'staly';
  if (env.MAC_CERT_P12_BASE64 || developerId) return 'developer-id';
  if (doPublikacji)
    throw problem(
      'Budowa do publikacji zatrzymana: brakuje stałego certyfikatu do podpisu.\n' +
        'Bez niego każda aktualizacja zabiera ludziom zgody w macOS (Dostępność, nagrywanie ekranu, pliki).\n' +
        'Podaj OPENKAMIL_PODPIS_ODCISK i OPENKAMIL_PODPIS_PEK albo zbuduj wersję próbną bez --do-publikacji.',
    );
  return 'ad-hoc';
}

const jestDeveloperId = () => {
  const w = spawnSync('security', ['find-identity', '-v', '-p', 'codesigning'], { encoding: 'utf8' });
  return /"Developer ID Application:/.test(w.stdout || '');
};

/** Próbny podpis małego pliku: brak klucza albo zamknięty pęk wychodzi od razu, a nie po całej budowie. */
function sprobuj({ odcisk, pek }) {
  const katalog = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-podpis-'));
  const plik = path.join(katalog, 'proba');
  try {
    fs.copyFileSync('/usr/bin/true', plik);
    const w = spawnSync('codesign', ['--force', '--sign', odcisk, ...(pek ? ['--keychain', pek] : []), '--timestamp=none', plik], {
      encoding: 'utf8',
      timeout: 30000,
    });
    if (w.status !== 0)
      throw problem(
        `Podanym certyfikatem ${odcisk} nie da się podpisać (nie ma go w pęku kluczy albo pęk jest zamknięty).\n` +
          `Nie zastępuję go podpisem ad hoc. codesign: ${(w.stderr || w.error?.message || '').trim()}`,
      );
  } finally {
    fs.rmSync(katalog, { recursive: true, force: true });
  }
}

/** Wymaganie z wyniku `codesign -d -r-`; przy podpisie ad hoc codesign poprzedza je znakiem „#”. */
const zWyniku = (tekst) => /^(?:# )?designated => (.+)$/m.exec(tekst)?.[1].trim() || '';
const wymaganie = (aplikacja) =>
  zWyniku(execFileSync('codesign', ['-d', '-r-', aplikacja], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }));

const stale = (odcisk) => `identifier "${IDENTYFIKATOR}" and certificate leaf = H"${odcisk.toLowerCase()}"`;

/** Dlaczego aplikacji z tym wymaganiem nie wolno wydać; null, gdy wolno (stały certyfikat wydań albo Developer ID). */
function czemuNieWydawac(w) {
  if (w === stale(CERTYFIKAT_WYDAN)) return null;
  if (String(w).startsWith(`identifier "${IDENTYFIKATOR}" and anchor apple generic and `) && /certificate leaf\[subject\.OU\] = /.test(w)) return null;
  const co = !w ? 'nie ma zapisanego podpisu' : /^cdhash /.test(w) ? 'ma podpis ad hoc' : `ma inny podpis niż wydania (${w})`;
  return `Ta paczka ${co}, więc po aktualizacji ludzie straciliby zgody w macOS. Zbuduj ją z certyfikatem wydań: ./buduj.sh --do-publikacji`;
}

/** Po budowie: aplikacja ma ważny podpis, a jej wymaganie to dokładnie podany certyfikat. */
function sprawdz(aplikacja, odcisk) {
  execFileSync('codesign', ['--verify', '--deep', '--strict', aplikacja], { stdio: ['ignore', 'pipe', 'pipe'] });
  const jest = wymaganie(aplikacja);
  if (jest !== stale(odcisk)) throw problem(`Zły podpis aplikacji.\n  jest:     ${jest}\n  ma być:   ${stale(odcisk)}`);
  return jest;
}

/** Podpisywanie dla electron-buildera: te same pliki i uprawnienia, tylko certyfikat podany z zewnątrz. */
async function sign(opcje) {
  const { odcisk, pek } = podany() || {};
  if (!odcisk) throw problem('Brak OPENKAMIL_PODPIS_ODCISK.');
  await require('@electron/osx-sign').signAsync({
    ...opcje,
    identity: odcisk,
    identityValidation: false, // sprawdzanie zna tylko certyfikaty zaufane w systemie
    ...(pek && { keychain: pek }),
    // Znacznik czasu Apple jest tylko dla certyfikatów Apple.
    optionsForFile: (plik) => ({ ...opcje.optionsForFile?.(plik), timestamp: 'none' }),
  });
}

module.exports = { CERTYFIKAT_WYDAN, IDENTYFIKATOR, podany, wybierz, zWyniku, wymaganie, stale, czemuNieWydawac, sprawdz, sign };

if (require.main === module) {
  const [polecenie, ...args] = process.argv.slice(2);
  try {
    if (polecenie === 'wybierz') {
      const rodzaj = wybierz({ doPublikacji: args.includes('--do-publikacji'), developerId: jestDeveloperId() });
      if (rodzaj === 'staly') sprobuj(podany());
      console.log(rodzaj);
    } else if (polecenie === 'wymaganie' && args[0]) {
      console.log(wymaganie(args[0]));
    } else if (polecenie === 'sprawdz' && args[1]) {
      console.log(`OK  podpis: ${sprawdz(args[0], args[1])}`);
    } else {
      console.error('Użycie: node podpis-mac.js wybierz [--do-publikacji] | wymaganie <aplikacja> | sprawdz <aplikacja> <sha1>');
      process.exit(2);
    }
  } catch (e) {
    console.error(e.dlaCzlowieka ? e.message : e);
    process.exit(1);
  }
}
