/*
 * Bardzo długi tekst w polu wpisu i w rozmowie. Wklejona umowa idzie do Kamila cała, a tekst ponad limit wiadomości
 * staje się dołączonym plikiem, więc niczego nie trzeba dzielić ręcznie. Bez Reacta: testy w testy/.
 */
import { nazwaZData } from './plikiDoPola.ts';

/** Tyle mieści jedna wiadomość (serwer: `dlugie.MAX_WIADOMOSC`, z zapasem na dopiski wybranych narzędzi). */
export const MAX_WIADOMOSC = 90_000;
/** Tyle mieści opis stałego zadania (serwer: `rutyny_api.MAX_ZADANIE`). */
export const MAX_ZADANIE = 20_000;

const ZNAKOW_ZWINIETEJ = 1500;
const LINII_ZWINIETEJ = 20;

/** Czy własna wiadomość jest tak długa, że w rozmowie pokazujemy jej początek i „Pokaż więcej”. */
export function doZwiniecia(tekst: string): boolean {
  if (tekst.length > ZNAKOW_ZWINIETEJ) return true;
  let linii = 1;
  for (let i = tekst.indexOf('\n'); i >= 0; i = tekst.indexOf('\n', i + 1)) if (++linii > LINII_ZWINIETEJ) return true;
  return false;
}

/** Tekst jako plik, który Kamil przeczyta jak każdy dołączony dokument. */
export const plikZTekstu = (tekst: string, slowa: string, d: Date): File => new File([tekst], nazwaZData(slowa, d, '.txt'), { type: 'text/plain' });
