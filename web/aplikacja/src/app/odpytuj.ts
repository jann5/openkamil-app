/*
 * Pytanie serwera co jakiś czas (logowanie w innym oknie, stan połączenia). Następne pytanie wychodzi dopiero po odpowiedzi
 * na poprzednie, a po zatrzymaniu żadna spóźniona odpowiedź już nic nie robi. Dzięki temu „Połączono” widać raz.
 */
export type Odpytywanie<T> = {
  coMs: number;
  pobierz: () => Promise<T>;
  /** Tylko odpowiedzi, które przyszły przed zatrzymaniem. */
  wynik: (odpowiedz: T) => void;
  /** Nieudane pytanie; bez tego po prostu pytamy dalej. */
  blad?: () => void;
  /** Najdłużej tyle czekamy na człowieka; potem koniec pytań i `poCzasie`. */
  najdluzejMs?: number;
  poCzasie?: () => void;
};

/** Zaczyna pytać; zwraca funkcję, która kończy. */
export function odpytuj<T>({ coMs, pobierz, wynik, blad, najdluzejMs, poCzasie }: Odpytywanie<T>): () => void {
  let koniec = false;
  let nastepne: ReturnType<typeof setTimeout> | undefined;
  let limit: ReturnType<typeof setTimeout> | undefined;

  const stop = () => {
    koniec = true;
    clearTimeout(nastepne);
    clearTimeout(limit);
  };
  const zapytaj = async () => {
    try {
      const odpowiedz = await pobierz();
      if (!koniec) wynik(odpowiedz);
    } catch {
      if (!koniec) blad?.();
    }
    if (!koniec) nastepne = setTimeout(zapytaj, coMs);
  };

  nastepne = setTimeout(zapytaj, coMs);
  if (najdluzejMs)
    limit = setTimeout(() => {
      stop();
      poCzasie?.();
    }, najdluzejMs);
  return stop;
}
