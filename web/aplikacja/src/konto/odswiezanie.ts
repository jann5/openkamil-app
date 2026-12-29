/* Kiedy ekrany konta pytają od nowa. Bez Reacta: testy w testy/odswiezanieKonta.test.ts. */

/**
 * Po każdej decyzji na ekranie konta. Konto odpowiada od razu, a wyłączony komputer milczy kilkanaście sekund, więc karta po
 * „Odwołaj” znika bez czekania na niego. Wynik komputera i tak dojdzie. Czekamy na niego tylko tam, gdzie z nim pracujemy.
 */
export async function poDecyzji(o: { komputer: () => Promise<unknown>; konto: (() => Promise<unknown>)[]; czekajNaKomputer: boolean }): Promise<void> {
  const komputer = o.komputer();
  for (const pytaj of o.konto) await pytaj();
  if (o.czekajNaKomputer) await komputer;
}

/**
 * „Twoje konto” na telefonie bez Kamila. Prośbę o usunięcie mógł w tym czasie ruszyć komputer albo inne okno, więc pytamy
 * przy otwarciu ekranu i po każdym powrocie do niego. Nieudane odświeżenie zostawia to, co widać. Oddaje sprzątanie.
 */
export function pilnujKonta<K>(o: { odRazu: boolean; wczytaj: () => Promise<K>; ustaw: (konto: K) => void; zalogowany: () => boolean; wylogowano: () => void; strona: Pick<Document, 'hidden' | 'addEventListener' | 'removeEventListener'> }): () => void {
  const odswiez = () => {
    if (!o.strona.hidden) void o.wczytaj().then(o.ustaw, () => void (o.zalogowany() || o.wylogowano()));
  };
  if (o.odRazu) odswiez();
  o.strona.addEventListener('visibilitychange', odswiez);
  return () => o.strona.removeEventListener('visibilitychange', odswiez);
}
