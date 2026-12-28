// Kolor pod stroną w głównym oknie. Gdy okno rośnie, Mac pokazuje go w nowym kawałku, zanim strona zdąży go narysować,
// więc musi być taki sam jak brzeg aplikacji (jasnej albo ciemnej). Ekran startu ma ten sam kolor: zapamiętany z ostatniego
// razu, żeby przy ciemnej aplikacji start nie błysnął na jasno. Przy motywie „Jak system” liczy się to, co system ma teraz.
'use strict';
const fs = require('node:fs');

/** Kolor przed pierwszym uruchomieniem aplikacji (ekran_startu.html, --tlo; w aplikacji TLO_JASNE). */
const TLO_STARTU = '#f3f3f3';
/** Brzeg ciemnej aplikacji (w aplikacji TLO_CIEMNE). */
const TLO_CIEMNE = '#0f0f0f';

const dobry = (kolor) => typeof kolor === 'string' && /^#[0-9a-f]{6}$/i.test(kolor);

/**
 * Pilnuje koloru okna. `plik` pamięta kolor i to, czy motyw idzie za systemem (`system`), między uruchomieniami.
 * `systemCiemny()`: czy system ma teraz ciemny wygląd.
 */
function tloOkna(plik, systemCiemny = () => false) {
  let teraz = null; // { kolor, system }; system undefined: zapis wcześniejszej wersji albo żaden
  const wczytaj = () => {
    try {
      const { kolor, system } = JSON.parse(fs.readFileSync(plik(), 'utf8'));
      if (dobry(kolor)) return { kolor, system: typeof system === 'boolean' ? system : undefined };
    } catch {
      // jeszcze nie zapisany albo uszkodzony
    }
    return { kolor: TLO_STARTU };
  };
  const stan = () => (teraz ??= wczytaj());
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
      teraz = { kolor: motyw === 'ciemny' ? TLO_CIEMNE : TLO_STARTU, system: motyw === 'system' };
    },
    /** Kolor od strony aplikacji i czy jej motyw idzie za systemem. Zły zapis jest pomijany. */
    odStrony(win, kolor, system) {
      if (!dobry(kolor)) return;
      if (win && !win.isDestroyed()) win.setBackgroundColor(kolor);
      teraz = { kolor, system: typeof system === 'boolean' ? system : undefined };
      const zapisany = wczytaj();
      if (zapisany.kolor === kolor && zapisany.system === teraz.system) return;
      try {
        fs.writeFileSync(plik(), JSON.stringify(teraz));
      } catch {
        // pełny dysk: następny start będzie w poprzednim kolorze, reszta działa
      }
    },
  };
}

module.exports = { TLO_STARTU, TLO_CIEMNE, tloOkna };
