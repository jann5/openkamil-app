/*
 * Do której przeglądarki Kamila należy hasło: wybór w formularzu i podpis na liście. Sama logika, bez Reacta.
 * Pusta lista przy haśle znaczy „we wszystkich”. Id, którego nie ma na liście, to usunięta przeglądarka.
 */
export type Przegladarka = { id: string; nazwa: string; kolor: string };

/** Te same odcienie co kropka przy nazwie w oknie przeglądarki (desktop/przegladarki.js). */
export const BARWY: Record<string, string> = {
  niebieski: '#3b6cf0',
  zielony: '#2f9e5b',
  pomaranczowy: '#e8862e',
  fioletowy: '#8a5cf0',
  rozowy: '#e0559b',
  turkusowy: '#1f9aa8',
  czerwony: '#d9453c',
  szary: '#7d879f',
};

export const WSZYSTKIE = '';
/** Przypisanie, którego nie da się wybrać z listy (kilka przeglądarek albo usunięta): zostaje, póki ktoś go nie zmieni. */
export const OBECNE = 'obecne';

export type Podpis = { id: string; nazwa: string; barwa?: string; usunieta?: boolean };

/** Nazwy i kolory przeglądarek hasła. Pusta lista: hasło działa we wszystkich. */
export function podpisy(idy: string[] | undefined, przegladarki: Przegladarka[], usunieta: string): Podpis[] {
  const znane = (idy ?? []).flatMap((id) => {
    const p = przegladarki.find((x) => x.id === id);
    return p ? [{ id, nazwa: p.nazwa, barwa: BARWY[p.kolor] ?? BARWY.szary }] : [];
  });
  return (idy ?? []).length > znane.length ? [...znane, { id: OBECNE, nazwa: usunieta, usunieta: true }] : znane;
}

/**
 * Czy w ogóle mówić o przeglądarkach. Przy jednej nie ma czego wybierać, chyba że hasło należy do usuniętej: Kamil go
 * wtedy nie użyje, więc trzeba dać drogę do zmiany.
 */
export function pokazWybor(przegladarki: Przegladarka[], wpisy: { przegladarki?: string[] }[]): boolean {
  return przegladarki.length > 1 || (przegladarki.length > 0 && wpisy.some((w) => w.przegladarki?.some((id) => !przegladarki.some((p) => p.id === id))));
}

/** Co ma być zaznaczone w polu wyboru przy zmianie hasła. */
export function wybrana(idy: string[] | undefined, przegladarki: Przegladarka[]): string {
  if (!idy?.length) return WSZYSTKIE;
  return idy.length === 1 && przegladarki.some((p) => p.id === idy[0]) ? idy[0] : OBECNE;
}

/** Co wysłać do sejfu: `undefined` niczego nie zmienia. */
export const doZapisu = (wybor: string): string[] | undefined => (wybor === OBECNE ? undefined : wybor === WSZYSTKIE ? [] : [wybor]);
