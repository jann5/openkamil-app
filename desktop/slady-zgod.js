'use strict';
// Aktualizacja, po której macOS nie uznaje dawnych zgód. System wiąże zgodę z podpisem aplikacji, więc gdy podpis się
// zmienia, pyta od nowa, a przełącznik w Ustawieniach może dalej wyglądać na włączony. Tu ustalamy, które zgody
// działały wcześniej: z zapisu zgody-maca.json, a gdy poprzednia wersja go nie prowadziła, ze śladów w danych aplikacji.
// Wynik czyta też Kamil (src/openkamil/dostepy.py), żeby przy pierwszej potrzebie powiedzieć prawdę o aktualizacji.
// Bez Electrona i bez zapisywania czegokolwiek, żeby dało się to sprawdzić testem.

const fs = require('node:fs');
const path = require('node:path');

/** Zgody Kamila: id w src/openkamil/dostepy.py → id na ekranie aplikacji (null: aplikacja nie sprawdza jej po cichu). */
const ZGODY_KAMILA = {
  dostepnosc: 'sterowanie',
  nagrywanie: 'ekran',
  kalendarz: 'kalendarz',
  kontakty: 'kontakty',
  zaproszenia: null,
  automatyzacja: null,
  pliki: null,
  dysk: 'dysk',
};
const BYLA = 'byla'; // na pewno działała przed aktualizacją; bez dowodu nie mówimy, że coś przepadło

const MAX_DZIENNIKA = 64 * 1024 * 1024;
const PO_ODCZYCIE = ['ekran_kliknij', 'ekran_wpisz', 'ekran_wybierz_plik']; // działają na oknie z udanego ekran_drzewo

/** Narzędzia z każdego zlecenia w dzienniku. */
function zlecenia(katalog) {
  const lista = [];
  for (const nazwa of ['kamil.log.1', 'kamil.log']) {
    const plik = path.join(katalog, nazwa);
    try {
      if (fs.statSync(plik).size > MAX_DZIENNIKA) continue;
      for (const l of fs.readFileSync(plik, 'utf8').split('\n')) {
        const m = / INFO openkamil\.\w+: zlecenie na [^:]+: narzędzia (.+)$/.exec(l);
        if (m && m[1] !== 'żadne') lista.push(m[1].split(', ').map((n) => n.replace(/×\d+$/, '').trim()));
      }
    } catch {
      // bez dziennika nie ma śladów
    }
  }
  return lista;
}

/** Działania wykonane po „Zatwierdź”: ostatni krok na ekranie i zmiana w kalendarzu udają się tylko ze zgodą macOS. */
function wykonane(katalog) {
  const plik = path.join(katalog, 'dane', 'openkamil.db');
  if (!fs.existsSync(plik)) return [];
  let baza;
  try {
    const { DatabaseSync } = require('node:sqlite');
    baza = new DatabaseSync(plik, { readOnly: true });
    return baza.prepare("SELECT DISTINCT narzedzie FROM szkice WHERE stan = 'wykonany'").all().map((w) => String(w.narzedzie));
  } catch {
    return []; // nie da się odczytać: brak dowodu
  } finally {
    baza?.close();
  }
}

/** Zgoda Kamila → „byla”, tylko z pewnych śladów wersji, która sama tego nie zapisywała. Użycie narzędzia to nie dowód. */
function zeSladow(katalog) {
  const kroki = wykonane(katalog);
  const wynik = {};
  const klikal = zlecenia(katalog).some((l) => l.includes('ekran_drzewo') && l.some((n) => PO_ODCZYCIE.includes(n)));
  if (klikal || kroki.some((n) => n.startsWith('ekran_zatwierdz_'))) wynik.dostepnosc = BYLA;
  if (kroki.includes('mac_kalendarz_zmien')) wynik.kalendarz = BYLA;
  // Folder na zrzuty powstaje dopiero po sprawdzeniu, że zgoda jest.
  if (fs.existsSync(path.join(katalog, 'dane', 'ekran'))) wynik.nagrywanie = BYLA;
  return wynik;
}

/**
 * Pierwszy start tej wersji. null: ta wersja już tu była albo to nowa instalacja bez niczego do powiedzenia.
 *  zapis       zgody-maca.json
 *  dawniej     { zgody, staly } sprzed tej aktualizacji, to samo, co oddajemy w `kamil`
 *  aktualizacja  aplikacja była tu uruchamiana przed tą wersją
 *  podpisStaly()  podpis tej wersji zostanie taki sam w następnych, więc zgody przejdą przez aktualizacje
 *  slady()     zeSladow() dla danych tej aplikacji
 *  teraz       w `kamil` jako `od`: wcześniejsze prośby Kamila o zgody, które mogły przepaść, już się nie liczą
 */
function przejscie({ zapis, dawniej = {}, wydanie, aktualizacja, podpisStaly, slady, teraz = Date.now() / 1000 }) {
  if (!wydanie || zapis.wydanie === wydanie) return null;
  const staly = podpisStaly();
  const nowy = { ...zapis, wydanie, staly };
  const znany = Boolean(zapis.wydanie || zapis.mial);
  if (!znany && !aktualizacja) return { zapis: nowy, kamil: null };
  let zgody = Object.fromEntries(Object.entries(dawniej.zgody || {}).filter(([, s]) => s === BYLA));
  const bezZmian = znany && zapis.staly && staly;
  if (!znany) {
    zgody = slady();
    // 0: działała w wersji, która nie zapisywała numeru.
    const mial = Object.entries(zgody).filter(([id]) => ZGODY_KAMILA[id]);
    nowy.mial = Object.fromEntries(mial.map(([id]) => [ZGODY_KAMILA[id], 0]));
  } else if (!bezZmian) {
    for (const [id, swoja] of Object.entries(ZGODY_KAMILA)) if (zapis.mial?.[swoja] !== undefined) zgody[id] = BYLA;
  }
  return { zapis: nowy, kamil: { zgody, staly, od: (bezZmian && dawniej.od) || teraz } };
}

/** Czy wymaganie z `codesign -d -r-` przetrwa następną budowę: certyfikat zostaje, a cdhash to jedna konkretna wersja. */
const stalyPodpis = (wymaganie) => /^(?:# )?designated => .*\bcertificate (?:leaf|1)\b/m.test(wymaganie) && !/\bcdhash\b/.test(wymaganie);

module.exports = { zeSladow, przejscie, stalyPodpis, ZGODY_KAMILA };
