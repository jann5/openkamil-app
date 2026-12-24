/*
 * Specjalista wybrany w polu rozmowy. Kamil rozpoznaje go po nazwie na początku wiadomości („Księgowość: …”), tak samo
 * jak w Slacku i Teams, więc wybór z menu dopisuje właśnie ją: w rozmowie widać, do kogo poszła wiadomość.
 */
const PRZEDROSTEK = 'sp-';

export const idSpecjalisty = (nazwa: string) => `${PRZEDROSTEK}${nazwa}`;
export const czySpecjalista = (x: { id: string }) => x.id.startsWith(PRZEDROSTEK);
/** Nazwa wybranego specjalisty albo null. */
export const wybranySpecjalista = (wybor: { id: string }[]): string | null => wybor.find(czySpecjalista)?.id.slice(PRZEDROSTEK.length) ?? null;

/** Wiadomość zaczęta od nazwy specjalisty. Kto wpisał ją sam, nie dostaje jej drugi raz. */
export function doSpecjalisty(tekst: string, nazwa: string | null): string {
  if (!nazwa) return tekst;
  const poczatek = `${nazwa}:`;
  if (tekst.toLocaleLowerCase('pl').startsWith(poczatek.toLocaleLowerCase('pl'))) return tekst;
  return tekst ? `${poczatek} ${tekst}` : poczatek;
}
