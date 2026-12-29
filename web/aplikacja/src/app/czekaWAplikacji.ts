/**
 * Co na ekranie głównym czeka na decyzję. Decyzję podejmuje się tam, gdzie toczy się rozmowa: karty, która dotarła do
 * komunikatora, aplikacja nie powtarza, a karta z rozmowy w aplikacji stoi w tej rozmowie. Ekran główny tylko mówi, że
 * coś czeka, i tam prowadzi. Karta bez rozmowy otwiera się na miejscu, żeby żadna nie zniknęła bez śladu.
 */
export type Karta = { id: number; w_komunikatorze?: boolean };
export type Rozmowa = { id: string; msgs: readonly { kto: string; szkice?: readonly number[] }[] };
export type Pozycja = { rozmowa?: string; karty: number[] };

/** Starszy komputer za telefonem nie podaje, czy karta dotarła: wtedy ją pokazujemy. */
export const tylkoWAplikacji = <K extends Karta>(karty: readonly K[]): K[] => karty.filter((k) => k.w_komunikatorze !== true);

const maKarte = (r: Rozmowa, id: number) => r.msgs.some((m) => m.kto === 'kamil' && m.szkice?.includes(id));

/** Karty z jednej rozmowy to jedno miejsce do otwarcia; karta bez rozmowy jest osobno. Kolejność jak na liście. */
export function pozycje(karty: readonly number[], rozmowy: readonly Rozmowa[]): Pozycja[] {
  const lista: Pozycja[] = [];
  for (const id of karty) {
    const rozmowa = rozmowy.find((r) => maKarte(r, id))?.id;
    const jest = rozmowa !== undefined && lista.find((p) => p.rozmowa === rozmowa);
    if (jest) jest.karty.push(id);
    else lista.push({ rozmowa, karty: [id] });
  }
  return lista;
}

const slowa = (t: string) => t.toLowerCase().split(/[\s?!.,:;„”“"()]+/u).filter(Boolean);

/** Czy opis karty mówi coś, czego nie ma w tytule. Kwota albo odbiorca, których tytuł nie podaje, zawsze zostają na karcie. */
export function mowiWiecej(opis: string, tytul: string): boolean {
  const znane = new Set(slowa(tytul));
  return slowa(opis).some((s) => !znane.has(s));
}
