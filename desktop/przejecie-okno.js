// Kiedy po przejęciu okna (Kamil prosi człowieka o pomoc) chować okno przeglądarki Kamila.
// Zasada: okno, które pojawiło się na ekranie przez prośbę Kamila, znika, gdy przejęcie się skończy
// („Gotowe”, „Anuluj”, z paska, z czatu, po osobnym oknie logowania albo okienku „login i hasło”).
// Okno tylko chowamy: karty, zalogowania i praca Kamila w tle zostają.
// Wyjątki:
// - człowiek miał okno otwarte sam, zanim Kamil poprosił: zostaje na ekranie;
// - trwa jeszcze inne przejęcie: okno zostaje do końca ostatniego;
// - przejęcie wygasło (10 minut) w chwili, gdy człowiek pracuje w tym oknie (ma je na wierzchu): nie zabieramy mu go;
// - człowiek sam zamknął kartę, na której Kamil prosił: okno zostaje (człowiek w nim właśnie coś robi).
'use strict';

/**
 * @param {{ widac: () => boolean, skupione: () => boolean, schowaj: () => void }} o
 *   widac: okno jest na ekranie (widoczne, nie zminimalizowane); skupione: człowiek ma je teraz na wierzchu;
 *   schowaj: chowa okno.
 */
function utworz({ widac, skupione, schowaj }) {
  let schowacPoKoncu = false;
  return {
    /** Nowe przejęcie. `innychTrwa`: przed nim trwało już inne (wtedy zostaje decyzja pierwszego). */
    poczatek(innychTrwa) {
      if (!innychTrwa) schowacPoKoncu = !widac();
    },
    /**
     * Przejęcie się skończyło (`stan`: zrobione | anulowane | wygaslo). Zwraca true, gdy okno schowano.
     * `zostaw`: koniec przez samego człowieka w oknie (np. zamknął kartę): okno zostaje, jest teraz jego.
     */
    koniec(stan, innychTrwa, zostaw = false) {
      if (innychTrwa || !schowacPoKoncu) return false;
      schowacPoKoncu = false;
      if (zostaw || (stan === 'wygaslo' && widac() && skupione())) return false;
      schowaj();
      return true;
    },
  };
}

module.exports = { utworz };
