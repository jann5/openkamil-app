/* „Pytanie do osób”: liczenie i kolejność, bez ekranu (testy/pytanieDane.test.ts). */
import type { OdpowiedziOsob, OsobaPytania } from '../onboarding/apiAi';

const KOLEJNOSC: OsobaPytania['stan'][] = ['odpowiedz', 'czeka', 'nowa', 'nie_doszlo', 'odmowa'];

/** Najpierw odpowiedzi, potem osoby, na które Kamil czeka. W grupie zostaje kolejność z pytania. */
export const poKolei = (osoby: OsobaPytania[]): OsobaPytania[] =>
  osoby
    .map((o, i) => ({ o, i }))
    .sort((a, b) => KOLEJNOSC.indexOf(a.o.stan) - KOLEJNOSC.indexOf(b.o.stan) || a.i - b.i)
    .map(({ o }) => o);

/** Kto kliknął którą gotową odpowiedź. */
export const glosy = (d: Pick<OdpowiedziOsob, 'opcje' | 'osoby'>): { opcja: string; kto: string[] }[] =>
  d.opcje.map((opcja) => ({ opcja, kto: d.osoby.filter((o) => o.stan === 'odpowiedz' && o.wybor === opcja).map((o) => o.imie) }));

export type StanPytania = 'zaplanowane' | 'wstrzymane' | 'zbiera' | 'stoi' | 'wysyla' | 'wyslane' | 'nieudane';

/** Co się teraz dzieje z pokazanym pytaniem. Wstrzymane zadanie nie przypomina i nie wysyła podsumowania. */
export function stanPytania(runda: OdpowiedziOsob['runda'], dziala: boolean): StanPytania {
  if (!runda) return dziala ? 'zaplanowane' : 'wstrzymane';
  if (runda.stan === 'wyslane' || runda.stan === 'nieudane') return runda.stan;
  return dziala ? runda.stan : 'stoi';
}
