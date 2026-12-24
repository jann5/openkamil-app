/* Co Kamil obserwuje, słowami dla człowieka: z pól serwera (rodzaj, adres, nadawca, plik), w języku aplikacji. */
import type { ObserwujApi } from '../onboarding/apiAi';
import { T } from '../i18n/index.ts';

const O = T.zaplanowane.obserwuje;

const plikZ = (sciezka: string) => sciezka.split(/[\\/]/).filter(Boolean).pop() ?? sciezka;
const stronaZ = (adres: string) => adres.trim().replace(/^https?:\/\/(www\.)?/, '').replace(/\/+$/, '');

/** Krótko: „sklep.example/cennik”, „mail od Anna, temat: faktura”, „raport.xlsx”. Służy też jako nazwa zadania. */
export function coObserwuje(o: ObserwujApi): string {
  if (o.rodzaj === 'strona') return stronaZ(o.adres ?? '');
  if (o.rodzaj === 'plik') return plikZ(o.sciezka ?? '');
  return O.maile(o.od?.trim() ?? '', o.temat?.trim() ?? '');
}

/** Czy pola wystarczą, żeby zacząć; pusty nadawca i temat przy mailu znaczą „każdy nowy mail”. */
export function gotoweDoObserwowania(o: ObserwujApi): boolean {
  return o.rodzaj === 'strona' ? Boolean(o.adres?.trim()) : o.rodzaj === 'plik' ? Boolean(o.sciezka?.trim()) : true;
}
