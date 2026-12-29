/*
 * Które gotowe zadania pokazać na ekranie głównym: najpierw te z podłączonych rzeczy (poczta, rozmowy zespołu, kalendarz, zadania, klienci, wpłaty),
 * reszta z takich, które Kamil zrobi bez niczego. Czysta logika (bez Reacta): testy/zadaniaStart.test.ts.
 */
import { T } from '../i18n/index.ts';

const Z = T.zadaniaStart.zadania;

export type IdZadania = keyof typeof Z;
export type ZadanieStartu = { id: IdZadania; nazwa: string; wynik: string; polecenie: string };
type Aplikacja = { nazwa: string; katalog: string | null; polaczona: boolean; wylaczona?: boolean; wygaslo: boolean };

/** Tyle widać od razu; reszta po „Więcej gotowych zadań”. */
export const ILE_ZADAN = 4;

/** Aplikacje z katalogu (src/openkamil/aplikacje/katalog.py), które pasują do zadania. */
const PASUJE: { id: 'zadania' | 'klienci' | 'wplaty'; katalog: string[] }[] = [
  { id: 'zadania', katalog: ['linear', 'atlassian', 'monday', 'clickup', 'todoist', 'asana'] },
  { id: 'klienci', katalog: ['hubspot', 'close', 'attio'] },
  { id: 'wplaty', katalog: ['stripe', 'paypal', 'square'] },
];

/** Wszystkie pasujące, od najlepiej dobranych. `zespol`: Kamil odbiera wiadomości ze Slacka albo Teams, więc widzi rozmowy zespołu. `kalendarz`: działa na Macu tej osoby, więc przeczyta jej Kalendarz. */
export function zadaniaNaStart(poczta: boolean, aplikacje: Aplikacja[], zespol = false, kalendarz = false): ZadanieStartu[] {
  const dzialaja = aplikacje.filter((a) => a.polaczona && !a.wygaslo && !a.wylaczona);
  const zAplikacji = PASUJE.flatMap(({ id, katalog }): ZadanieStartu[] => {
    const a = dzialaja.find((x) => x.katalog !== null && katalog.includes(x.katalog));
    return a ? [{ id, nazwa: Z[id].nazwa(a.nazwa), wynik: Z[id].wynik, polecenie: Z[id].polecenie(a.nazwa) }] : [];
  });
  const stale = (...ids: Exclude<IdZadania, 'zadania' | 'klienci' | 'wplaty'>[]) => ids.map((id) => ({ id, ...Z[id] }));
  return [...(poczta ? stale('przeglad') : []), ...(zespol ? stale('ominelo') : []), ...(kalendarz ? stale('spotkanie') : []), ...zAplikacji, ...(poczta ? stale('odpowiedzi', 'faktury') : []), ...stale('przypomnienie', 'porownanie', 'przepisy', 'wolne', 'lista', 'oferta', 'budzet'), ...(zespol ? stale('przekazanie', 'nowaOsoba') : [])];
}
