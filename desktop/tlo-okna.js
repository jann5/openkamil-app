// Kolor pod stroną w głównym oknie. Gdy okno rośnie, Mac pokazuje go w nowym kawałku, zanim strona zdąży go narysować,
// więc musi być taki sam jak brzeg aplikacji (jasnej albo ciemnej). Ekran startu ma ten sam kolor: zapamiętany z ostatniego
// razu, żeby przy ciemnej aplikacji start nie błysnął na jasno. Przy motywie „Jak system” liczy się to, co system ma teraz.
// Ten sam plik pamięta dzień ostatniego startu z całym filmem (ekran_startu.html): kolejne starty tego dnia są krótkie,
// oraz to, że komputer nie nadąża z filmem: wtedy przez tydzień, najdłużej do aktualizacji, jest sama ikona.
'use strict';
const fs = require('node:fs');

/** Kolor przed pierwszym uruchomieniem aplikacji (ekran_startu.html, --tlo; w aplikacji TLO_JASNE). */
const TLO_STARTU = '#f3f3f3';
/** Brzeg ciemnej aplikacji (w aplikacji TLO_CIEMNE). */
const TLO_CIEMNE = '#0f0f0f';

/** Dzień na tym komputerze: RRRR-MM-DD. */
const dzis = (d = new Date()) => [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, '0')).join('-');

/** Po tylu dniach wolny komputer dostaje film jeszcze raz: może wtedy tylko był czymś zajęty. */
const FILM_PONOWNIE_DNI = 7;

const dobry = (kolor) => typeof kolor === 'string' && /^#[0-9a-f]{6}$/i.test(kolor);

/**
 * Pilnuje koloru okna. `plik` pamięta kolor i to, czy motyw idzie za systemem (`system`), między uruchomieniami.
 * `systemCiemny()`: czy system ma teraz ciemny wygląd. `wersja` aplikacji: po aktualizacji film dostaje nową szansę.
 */
function tloOkna(plik, systemCiemny = () => false, wersja = '') {
  let teraz = null; // { kolor, system, film, wolny: { dzien, wersja } }; system undefined: zapis wcześniejszej wersji albo żaden
  const wczytaj = () => {
    try {
      const { kolor, system, film, wolny } = JSON.parse(fs.readFileSync(plik(), 'utf8'));
      if (dobry(kolor)) return { kolor, system: typeof system === 'boolean' ? system : undefined, film, wolny };
    } catch {
      // jeszcze nie zapisany albo uszkodzony
    }
    return { kolor: TLO_STARTU };
  };
  const stan = () => (teraz ??= wczytaj());
  const zapisz = () => {
    try {
      fs.writeFileSync(plik(), JSON.stringify(teraz));
    } catch {
      // pełny dysk: następny start będzie w poprzednim kolorze i z całym filmem, reszta działa
    }
  };
  return {
    kolor: () => (!stan().system ? stan().kolor : systemCiemny() ? TLO_CIEMNE : TLO_STARTU),
    /**
     * Pierwszy start po aktualizacji: wcześniejsza wersja nie zapisała tu motywu, więc pytamy o ten wybrany w aplikacji.
     * `zapytaj()` oddaje 'jasny', 'ciemny', 'system' albo null. Potem wystarcza plik i nikt nie pyta.
     */
    async przypomnij(zapytaj) {
      if (stan().system !== undefined) return;
      const motyw = await zapytaj();
      if (stan().system !== undefined || !['jasny', 'ciemny', 'system'].includes(motyw)) return;
      teraz = { ...stan(), kolor: motyw === 'ciemny' ? TLO_CIEMNE : TLO_STARTU, system: motyw === 'system' };
    },
    /** Kolor od strony aplikacji i czy jej motyw idzie za systemem. Zły zapis jest pomijany. */
    odStrony(win, kolor, system) {
      if (!dobry(kolor)) return;
      if (win && !win.isDestroyed()) win.setBackgroundColor(kolor);
      teraz = { ...stan(), kolor, system: typeof system === 'boolean' ? system : undefined };
      const zapisany = wczytaj();
      if (zapisany.kolor === kolor && zapisany.system === teraz.system) return;
      zapisz();
    },
    /**
     * Co na start: 'pelny' film przy pierwszym oknie danego dnia, potem 'krotki'; na wolnym komputerze sama 'ikona'.
     * Od razu zapamiętuje dzień całego filmu.
     */
    film(dzien = dzis()) {
      const { wolny } = stan();
      const dni = (Date.parse(dzien) - Date.parse(wolny?.dzien)) / 86400000; // bez zapisu NaN, czyli film
      if (wolny?.wersja === wersja && dni >= 0 && dni < FILM_PONOWNIE_DNI) return 'ikona';
      if (stan().film === dzien) return 'krotki';
      teraz = { ...stan(), film: dzien };
      zapisz();
      return 'pelny';
    },
    /** Film się ciął: następne starty będą z samą ikoną. */
    nieNadaza(dzien = dzis()) {
      teraz = { ...stan(), wolny: { dzien, wersja } };
      zapisz();
    },
  };
}

module.exports = { TLO_STARTU, TLO_CIEMNE, dzis, tloOkna };
