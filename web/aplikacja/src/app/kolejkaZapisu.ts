/*
 * Ustawienia, które zapisują się same po wyborze. Zapisy idą po kolei, więc zostaje ostatni wybór, a na ekran trafia tylko
 * wynik najnowszego: starszy zapis nie powie „Zapisano”, gdy nowszy jeszcze trwa. Czysta logika, sprawdzana testem.
 */
export type StanZapisu = { co: 'nic' | 'trwa' | 'zapisano' } | { co: 'blad'; blad: unknown };

export function kolejkaZapisu(pokaz: (s: StanZapisu) => void) {
  let nr = 0;
  let ostatni: Promise<void> = Promise.resolve();
  return {
    zapisz(praca: () => Promise<unknown>): Promise<void> {
      const moj = ++nr;
      pokaz({ co: 'trwa' });
      ostatni = ostatni.then(praca).then(
        () => { if (moj === nr) pokaz({ co: 'zapisano' }); },
        (blad: unknown) => { if (moj === nr) pokaz({ co: 'blad', blad }); },
      );
      return ostatni;
    },
    /** Inny ekran albo nowy wybór, którego jeszcze nie wysyłamy: rozpoczęte zapisy się kończą, ale już nic nie pokazują. */
    wyczysc() {
      nr++;
      pokaz({ co: 'nic' });
    },
  };
}
