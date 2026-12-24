/*
 * Na którym koncie AI Kamil pracuje. Wybór leży na komputerze (Slack, Teams, telefon i każde okno biorą ten sam), a zmienia
 * go tylko człowiek: kliknięciem konta, modelu albo poziomu „Thinking”. Okno go pokazuje i nigdy nie poprawia po cichu.
 */

export type WyborZKomputera = { dostawca: string; konto: string | null; model: string | null; wysilek: string | null };
type Konto = { id: string; dostawca: string };

/** Konto z wyboru zapisanego na komputerze. Bez numeru konta: pierwsze konto tej firmy. Konta, którego już nie ma, nie zamieniamy na inne. */
export const idWybranego = (konta: Konto[], w: WyborZKomputera): string =>
  w.konto ? `${w.dostawca}/${w.konto}` : (konta.find((k) => k.dostawca === w.dostawca)?.id ?? `${w.dostawca}/glowne`);

/**
 * Konto, które pokazuje okno po wczytaniu listy. `zapisany`: wybór z komputera, null: komputer jeszcze żadnego nie ma,
 * undefined: nie wiadomo (serwer nie podał). `zapisz`: pierwszy wybór na tym komputerze, trzeba go zapamiętać.
 */
export function kontoOkna<K extends Konto>(
  konta: K[],
  zapisany: WyborZKomputera | null | undefined,
  obecne: string,
  zapamietane: string | null,
  polaczone: (k: K) => boolean,
): { id: string; zapisz: boolean } {
  if (zapisany) return { id: idWybranego(konta, zapisany), zapisz: false };
  const k =
    konta.find((x) => x.id === obecne) ??
    konta.find((x) => x.id === zapamietane) ??
    // Najpierw połączone konto, nie to, którego logowanie przerwano.
    konta.find(polaczone) ??
    konta[0];
  return { id: k?.id ?? '', zapisz: zapisany === null && !!k && polaczone(k) };
}

/** Co jest nie tak z wybranym kontem: „brak” (odłączone) albo „wylogowane”. Null: można pracować. */
export function klopotKonta<K extends Konto>(konta: K[], id: string, polaczone: (k: K) => boolean): 'brak' | 'wylogowane' | null {
  if (!id || !konta.length) return null; // jeszcze się wczytuje albo nie ma żadnego konta (wtedy jest ekran „Połącz swoje konto”)
  const k = konta.find((x) => x.id === id);
  return !k ? 'brak' : polaczone(k) ? null : 'wylogowane';
}

/**
 * Odczyt i zapis wyboru po kolei. Odczyt czeka na zapisy w toku, a gdy w jego trakcie człowiek coś kliknął, daje undefined:
 * starsza odpowiedź nie cofa świeżego kliknięcia.
 */
export function kolejkaWyboru<W>(api: { czytaj: () => Promise<W | null>; zapisz: (w: W) => Promise<unknown> }) {
  let zapisy: Promise<unknown> = Promise.resolve();
  let nr = 0;
  return {
    czytaj: async (): Promise<W | null | undefined> => {
      const moj = nr;
      try {
        await zapisy;
        const w = await api.czytaj();
        return moj === nr ? w : undefined;
      } catch {
        return undefined;
      }
    },
    zapisz: (w: W): Promise<unknown> => {
      nr += 1;
      const p = zapisy.then(() => api.zapisz(w));
      zapisy = p.catch(() => undefined);
      return p;
    },
  };
}
