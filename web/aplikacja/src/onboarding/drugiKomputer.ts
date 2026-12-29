/* Drugi komputer tej samej osoby (Ustawienia › Urządzenia): kształt odpowiedzi serwera i zwykłe decyzje ekranu. */

export type StanZadania =
  | 'wysylane'
  | 'przyjete'
  | 'pytanie'
  | 'trwa'
  | 'czeka_na_zgode'
  | 'gotowe'
  | 'blad'
  | 'zatrzymane'
  | 'wygaslo'
  | 'przerwane';

/** Ten komputer przyjmuje zadania. Kodu nie ma w stanie: widać go tylko w oknie, które o niego poprosiło. */
export type Przyjmuje = {
  parowanie: { stan: 'brak' | 'czeka' | 'cyfry'; zostalo_s: number; laptop: string; cyfry: string };
  komputery: { id: string; nazwa: string; dodano: number; ostatnio: number; do_potwierdzenia: boolean; dziala: boolean }[];
  pytaj_zawsze: boolean;
  zadania: { numer: string; laptop: string; stan: StanZadania; przyjeto: number }[];
};

/** Ten komputer prosi drugi o wykonanie zadania. */
export type Zleca = {
  parowanie: ParowanieLaptopa;
  komputery: { id: string; nazwa: string; dodano: number; wlaczony: boolean; dziala: boolean }[];
  zadania: { numer: string; komputer: string; opis: string; stan: StanZadania; postep: string; utworzono: number }[];
};
export type ParowanieLaptopa = {
  stan: 'brak' | 'laczy' | 'cyfry' | 'czeka_na_dom' | 'gotowe' | 'blad';
  dom: string;
  cyfry: string;
  blad: string;
};

export type StanDrugiegoKomputera = { wlaczone: boolean; nazwa: string; przyjmuje: Przyjmuje | null; zleca: Zleca | null };
export type TrescZadania = { slowa: string[]; opis: string; tekst: string };

const W_TOKU: readonly StanZadania[] = ['wysylane', 'przyjete', 'pytanie', 'trwa'];
export const wToku = (s: StanZadania) => W_TOKU.includes(s);
/** Karta zgody jeszcze czeka na człowieka, więc i takie zadanie da się zatrzymać. */
export const daSieZatrzymac = (s: StanZadania) => wToku(s) || s === 'czeka_na_zgode';

/** „123 456”: tak łatwiej porównać z drugim ekranem. */
export const cyfryNaEkran = (c: string) => c.replace(/^(\d{3})(\d{3})$/, '$1 $2');

/** Co ile pytać serwer: przy łączeniu człowiek patrzy na oba ekrany naraz, więc częściej. */
export function coIlePytac(s: StanDrugiegoKomputera | null): number {
  const laczy = s?.przyjmuje?.parowanie.stan === 'czeka' || s?.przyjmuje?.parowanie.stan === 'cyfry' || ['laczy', 'cyfry', 'czeka_na_dom'].includes(s?.zleca?.parowanie.stan ?? 'brak');
  const pracuje = [...(s?.przyjmuje?.zadania ?? []), ...(s?.zleca?.zadania ?? [])].some((z) => wToku(z.stan));
  return laczy ? 1000 : pracuje ? 2000 : 5000;
}

/** Minuty do końca kodu, zaokrąglone w górę: „1 min” do samego końca zamiast „0 min”. */
export const minutDoKonca = (sekundy: number) => Math.max(1, Math.ceil(sekundy / 60));
