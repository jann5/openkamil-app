/*
 * Człowiek wyszedł z okna do przeglądarki (logowanie, „Dodaj do Slacka”) i wrócił, a połączenia dalej nie ma. Zamkniętej
 * karty nie da się zauważyć wprost, ale taki powrót tak: wtedy okno samo pokazuje, jak otworzyć stronę jeszcze raz.
 */
type Okno = Pick<Window, 'addEventListener' | 'removeEventListener'>;

/** Woła `wrocil`, gdy okno było w tle co najmniej `najmniejMs`, a po powrocie minęło `spokojMs` (czas na „połączono”).
 *  Zwraca funkcję, która kończy pilnowanie. */
export function pilnujPowrotu(okno: Okno, wrocil: () => void, { najmniejMs = 3000, spokojMs = 5000 } = {}): () => void {
  let wyszedl: number | null = null;
  let potem: ReturnType<typeof setTimeout> | undefined;
  const wyjscie = () => {
    clearTimeout(potem);
    wyszedl = Date.now();
  };
  const powrot = () => {
    if (wyszedl !== null && Date.now() - wyszedl >= najmniejMs) potem = setTimeout(wrocil, spokojMs);
    wyszedl = null;
  };
  okno.addEventListener('blur', wyjscie);
  okno.addEventListener('focus', powrot);
  return () => {
    clearTimeout(potem);
    okno.removeEventListener('blur', wyjscie);
    okno.removeEventListener('focus', powrot);
  };
}
