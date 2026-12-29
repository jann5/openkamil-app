#!/usr/bin/env node
// Czy przeglądarka Kamila nie ma za starego silnika. Coraz więcej stron (Slack, banki, Google) sprawdza numer wersji
// i starszą nazywa „nieobsługiwaną”. Numer w UA jest u nas zawsze prawdziwy (przegladarka.js: uaJakChrome), więc jedyną
// naprawą jest nowszy Electron. Pilnuje tego budowanie, a nie lista stron z ich wymaganiami.
//
// Granica: Electron wspiera i łata trzy ostatnie główne wersje. Starsza traci też poprawki bezpieczeństwa.
//
// Użycie: node silnik.js     porównuje package-lock.json z najnowszym Electronem; za stary kończy się błędem.
//         OPENKAMIL_STARY_SILNIK=1 przepuszcza go raz (pilna poprawka). Bez sieci zostaje ostrzeżenie.
const NAJNOWSZY = 'https://registry.npmjs.org/electron/latest';
const WSPIERANE = 3;

const glowna = (wersja) => Number.parseInt(String(wersja).replace(/^\D+/, ''), 10);
const wPaczce = () => require('./package-lock.json').packages['node_modules/electron'].version;

/** Pusty tekst: silnik jest dość nowy. Inaczej: co jest nie tak i co zrobić. */
function zaStary(nasz, najnowszy) {
  const [n, o] = [glowna(nasz), glowna(najnowszy)];
  if (!n || !o) throw new Error(`nie rozumiem numeru Electrona („${nasz}”, „${najnowszy}”)`);
  if (n > o - WSPIERANE) return '';
  return (
    `Electron ${nasz} jest za stary: najnowszy to ${najnowszy}, a wspierane są tylko wersje od ${o - WSPIERANE + 1}. ` +
    'Strony zaczną pisać, że przeglądarka jest nieobsługiwana. Podnieś „electron” w desktop/package.json ' +
    '(npm install --package-lock-only electron@^WERSJA), przejrzyj electronjs.org/docs/latest/breaking-changes i puść testy przeglądarki na żywo.'
  );
}

async function main() {
  const nasz = wPaczce();
  let najnowszy;
  try {
    const r = await fetch(NAJNOWSZY, { signal: AbortSignal.timeout(15000) });
    if (!r.ok) throw new Error(`odpowiedź ${r.status}`);
    najnowszy = (await r.json()).version;
  } catch (e) {
    return void console.warn(`UWAGA  nie wiem, czy Electron ${nasz} jest dość nowy: ${e.message}`);
  }
  const powod = zaStary(nasz, najnowszy);
  if (!powod) return void console.log(`OK  Electron ${nasz} (najnowszy: ${najnowszy})`);
  if (process.env.OPENKAMIL_STARY_SILNIK === '1') return void console.warn(`UWAGA  ${powod}`);
  throw new Error(powod);
}

module.exports = { glowna, wPaczce, zaStary };

if (require.main === module) {
  main().catch((e) => {
    console.error(`BŁĄD  ${e.message}`);
    process.exit(1);
  });
}
