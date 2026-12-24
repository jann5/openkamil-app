// Podpis opisu aktualizacji (Ed25519). Suma SHA-256 chroni przed uszkodzonym plikiem, ale nie przed podmianą
// wersja.json: kto zmieni opis, zmieni też sumę. Dlatego każdy wpis platformy ma podpis kluczem wydań, a aplikacja
// sprawdza go kluczem publicznym z klucze-aktualizacji.json. Klucz prywatny jest tylko u osoby, która wydaje,
// nigdy w repozytorium. Wpis bez poprawnego podpisu aplikacja pomija i zostaje przy obecnej wersji.
'use strict';

const crypto = require('node:crypto');

const WERSJA = 'openkamil-aktualizacja-v1';

/** Podpisywana treść: platforma, numer, suma i adres dokładnie tak, jak stoją w wersja.json. */
function tresc(platforma, wpis) {
  return Buffer.from([WERSJA, platforma, String(wpis.wydanie), String(wpis.sha256), String(wpis.url)].join('\n'));
}

/** Klucze publiczne z listy SPKI DER base64 (format pliku klucze-aktualizacji.json). Inne niż Ed25519 pomija. */
function kluczePubliczne(lista) {
  const wynik = [];
  for (const k of Array.isArray(lista) ? lista : []) {
    try {
      const klucz = crypto.createPublicKey({ key: Buffer.from(String(k), 'base64'), format: 'der', type: 'spki' });
      if (klucz.asymmetricKeyType === 'ed25519') wynik.push(klucz);
    } catch { /* uszkodzony wpis: pomijamy */ }
  }
  return wynik;
}

/** Klucz publiczny w formacie pliku klucze-aktualizacji.json. */
function zapisKlucza(klucz) {
  const publiczny = klucz instanceof crypto.KeyObject && klucz.type === 'public' ? klucz : crypto.createPublicKey(klucz);
  return publiczny.export({ format: 'der', type: 'spki' }).toString('base64');
}

function podpisz(kluczPrywatny, platforma, wpis) {
  return crypto.sign(null, tresc(platforma, wpis), kluczPrywatny).toString('base64');
}

/** Czy wpis ma poprawny podpis którymkolwiek z kluczy. */
function sprawdz(klucze, platforma, wpis) {
  if (!wpis || typeof wpis.podpis !== 'string' || !/^[A-Za-z0-9+/]{86}==$/.test(wpis.podpis)) return false;
  const podpis = Buffer.from(wpis.podpis, 'base64');
  return klucze.some((k) => {
    try {
      return crypto.verify(null, tresc(platforma, wpis), k, podpis);
    } catch {
      return false;
    }
  });
}

module.exports = { WERSJA, tresc, kluczePubliczne, zapisKlucza, podpisz, sprawdz };
