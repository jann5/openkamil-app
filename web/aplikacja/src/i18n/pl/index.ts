/*
 * Słownik polski: źródło kształtu. Każdy obszar to jeden plik (ekran albo grupa ekranów).
 * Ten sam obszar po angielsku jest w ../en/ pod tą samą nazwą; brak klucza tam to błąd budowania.
 */
import { pasekStrony, start } from './start.ts';
import { serwer } from './serwer.ts';
import { demo } from './demo.ts';
import { ustawienia } from './ustawienia.ts';
import { bledy } from './bledy.ts';
import { wspolne } from './wspolne.ts';
import { kreator } from './kreator.ts';
import { komunikatory } from './komunikatory.ts';
import { wiedzaIDane } from './wiedzaIDane.ts';
import { wiedzaKamila } from './wiedzaKamila.ts';
import { menuElementow } from './menuElementow.ts';
import { specjalistaPola } from './specjalistaPola.ts';
import { umiejetnosci } from './umiejetnosci.ts';
import { aplikacja } from './aplikacja.ts';
import { polaczKonto } from './polaczKonto.ts';
import { telefon } from './telefon.ts';
import { ui } from './ui.ts';
import { pole } from './pole.ts';
import { konta } from './konta.ts';
import { pliki } from './pliki.ts';
import { przejmij } from './przejmij.ts';
import { szukaj } from './szukaj.ts';
import { poczta } from './poczta.ts';
import { polaczenia } from './polaczenia.ts';
import { email } from './email.ts';
import { zgody } from './zgody.ts';
import { odpowiedzi } from './odpowiedzi.ts';
import { oknaKamila } from './oknaKamila.ts';
import { udostepnione } from './udostepnione.ts';
import { aplikacjePodlaczone } from './aplikacjePodlaczone.ts';
import { zaplanowane } from './zaplanowane.ts';
import { przypomnieniaZListy } from './przypomnieniaZListy.ts';
import { pytanieDoOsob } from './pytanieDoOsob.ts';
import { wysylkaOPorze } from './wysylkaOPorze.ts';
import { zadaniaStart } from './zadaniaStart.ts';
import { fragment } from './fragment.ts';
import { menuTresci } from './menuTresci.ts';
import { znajdz } from './znajdz.ts';
import { listy } from './listy.ts';
import { naprawy } from './naprawy.ts';
import { mojeZadania } from './mojeZadania.ts';

export const pl = {
  zaplanowane,
  przypomnieniaZListy,
  pytanieDoOsob,
  wysylkaOPorze,
  zadaniaStart,
  fragment,
  menuTresci,
  znajdz,
  listy,
  naprawy,
  mojeZadania,
  aplikacjePodlaczone,
  udostepnione,
  oknaKamila,
  odpowiedzi,
  zgody,
  poczta,
  polaczenia,
  email,
  szukaj,
  przejmij,
  pliki,
  konta,
  pole,
  ui,
  telefon,
  polaczKonto,
  kreator,
  wspolne,
  bledy,
  start,
  serwer,
  pasekStrony,
  ustawienia,
  demo,
  komunikatory,
  wiedzaIDane,
  wiedzaKamila,
  menuElementow,
  specjalistaPola,
  umiejetnosci,
  aplikacja,
};

export type Slownik = typeof pl;
