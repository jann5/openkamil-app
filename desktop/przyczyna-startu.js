'use strict';
// Dlaczego Kamil nie wstał. Serwer kończy się kodem z KODY (src/openkamil/przyczyna_startu.py), a tu powstaje okienko,
// które mówi, co zrobić. Kilka takich samych zakończeń z rzędu to pewna przyczyna: nie ma na co czekać całą minutę.
const fs = require('node:fs');
const path = require('node:path');
const teksty = require('./teksty-aplikacji');

const KODY = { nowsze_dane: 71, brak_miejsca: 72, uszkodzone_dane: 73, zajety_port: 74, brak_kopii: 75, migracja: 76 };
// Raz może zdarzyć się bez winy człowieka, np. poprzedni Kamil jeszcze zwalnia port.
const PEWNA_PO = 3;
// Przyczyny, których czas nie naprawi: ta sama wersja na tych samych danych padnie tak samo. Brak miejsca, zajęty port
// i brak kopii mogą zniknąć same, więc tam Kamil próbuje dalej.
const NIE_PONAWIAJ = ['migracja'];

// Plik, który serwer trzyma w katalogu danych tylko na czas zmiany układu bazy (TRWA w src/openkamil/kopia_danych.py).
const TRWA = 'migracja-trwa';
// Tak kończą program człowiek i system (zamknięcie, wylogowanie, restart), a nie zepsuta migracja.
const NA_PROSBE = ['SIGTERM', 'SIGINT', 'SIGHUP'];

/** Kod, z którym liczy się koniec Kamila. Gdy zmiana układu bazy zabiła cały proces, serwer nie zdążył podać powodu,
 *  więc mówi o tym plik TRWA. Liczenie jest w pamięci aplikacji, więc zanik prądu i jej zamknięcie zaczynają od nowa. */
function kodKonca(kod, sygnal, katalogDanych) {
  const plik = path.join(katalogDanych, TRWA);
  try {
    if (!fs.existsSync(plik)) return kod;
    fs.rmSync(plik, { force: true }); // następny koniec opisuje już tylko następny start
  } catch {
    return kod;
  }
  if (kod === 0 || NA_PROSBE.includes(sygnal) || Object.values(KODY).includes(kod)) return kod;
  return KODY.migracja;
}

function dziennikStartow() {
  let klucz = null;
  let razy = 0;
  return {
    /** Kamil zakończył się z kodem `kod`. */
    koniec(kod) {
      const nowy = Object.keys(KODY).find((k) => KODY[k] === kod) || null;
      razy = nowy && nowy === klucz ? razy + 1 : 1;
      klucz = nowy;
    },
    odNowa() {
      klucz = null;
      razy = 0;
    },
    /** Klucz przyczyny, gdy powtórzyła się dość razy, albo null. */
    pewna: () => (klucz && razy >= PEWNA_PO ? klucz : null),
    /** Dalsze próby nic nie dadzą: Kamil czeka na decyzję człowieka. */
    dosc: () => razy >= PEWNA_PO && NIE_PONAWIAJ.includes(klucz),
  };
}

/** Okienko „Kamil nie wystartował”; `akcje[numer przycisku]` mówi, co kliknięto. `blad`: czemu nie udało się
 *  zaktualizować. `poprzednia`: poprzednia wersja jest jeszcze na dysku, więc da się do niej wrócić jednym kliknięciem. */
function okienko(klucz, { blad = null, poprzednia = false, t = teksty.t().start } = {}) {
  const wroc = klucz === 'migracja' && poprzednia;
  const [message, detail] = klucz ? t.przyczyny[wroc ? 'migracja_wroc' : klucz] : [t.nieWstal, t.nieWstalOpis];
  const pomoc = { nowsze_dane: ['aktualizuj'], migracja: wroc ? ['wroc', 'ponow'] : ['ponow', 'aktualizuj'] }[klucz] || ['ponow'];
  const akcje = [...pomoc, 'raport', 'zamknij'];
  const napisy = { aktualizuj: t.zaktualizuj, wroc: t.wroc, ponow: t.sprobuj, raport: t.raport, zamknij: t.zamknij };
  return {
    akcje,
    opcje: {
      type: 'warning',
      title: 'OpenKamil',
      message,
      detail: blad ? `${blad}\n\n${detail}` : detail,
      buttons: akcje.map((a) => napisy[a]),
      defaultId: 0,
      cancelId: akcje.length - 1,
    },
  };
}

/** Aktualizacja, gdy Kamil nie działa: null, gdy nowa wersja się instaluje, albo zdanie, czemu nie. */
async function zaktualizuj(aktualizacje, t = teksty.t()) {
  const a = await aktualizacje.sprawdz();
  if (!aktualizacje.udane()) return t.aktualizacje.bladSprawdzania;
  if (!a.nowe) return t.start.brakNowszej;
  const po = await aktualizacje.aktualizuj();
  if (po.faza === 'instaluje') return null;
  return po.blad || '';
}

module.exports = { KODY, PEWNA_PO, TRWA, kodKonca, dziennikStartow, okienko, zaktualizuj };
