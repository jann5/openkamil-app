/*
 * Dane przykładowe aplikacji OpenKamil: typy tutaj, treść w słowniku (src/i18n/pl/demo.ts i en/demo.ts),
 * więc pokaz mówi językiem aplikacji. Firmy, osoby, kwoty, adresy i godziny są fikcyjne.
 */
import { T } from '../i18n';

/** Kto widzi zlecenie. Domyślnie tylko autor; zespół albo wybrane osoby po udostępnieniu. */
export type Dostep = 'ja' | 'wybrane' | 'zespol';
export type Status = 'w-toku' | 'czeka' | 'gotowe';

/** Wynik pierwszego zadania. Każde zadanie z onboardingu ma swój. */
export interface Wynik {
  /** Co Kamil sprawdził, zanim odpisał. */
  sprawdzil: string[];
  /** Kroki pokazywane w trakcie pracy. */
  kroki: string[];
  wstep: string;
  sekcje: { tytul: string; punkty: string[] }[];
  plik?: { nazwa: string; rodzaj: string };
  /** Pytanie Kamila przed szkicem, gdy sprawa nie jest oczywista. */
  pytanie?: Pytanie;
  zgoda?: Zgoda;
}

/** Pytanie z wyborem: kilka odpowiedzi i własna. */
export interface Pytanie {
  tytul: string;
  opis?: string;
  /** pamiec: co Kamil zapamięta po tej odpowiedzi; ile: ile szkiców przygotuje. */
  opcje: { nazwa: string; meta?: string; pamiec?: string; ile?: number }[];
}

export interface Zgoda {
  tytul: string;
  /** Konto i narzędzie, na którym nastąpi zapis. */
  gdzie: string;
  /** Do kogo, temat, kanał: pokazywane nad treścią. */
  pola: { nazwa: string; wartosc: string }[];
  zalacznik?: string;
  tresc: string[];
  przycisk: string;
  /** Co Kamil sprawdził po zapisie. */
  potem: string;
}

/** Wiadomość w zleceniu: Twoja, Kamila, innej osoby z zespołu albo stan pracy. */
export interface Wspolna {
  autor: string;
  tekst: string;
  /** Plik oddany przez Kamila w tej wiadomości. */
  plik?: { nazwa: string; rodzaj: string };
}

/** Zlecenie zespołu w przykładzie: skąd przyszło, kto w nim jest i co już padło. */
export interface PrzykladZlecenia {
  id: string;
  tytul: string;
  kanal: 'slack' | 'teams' | 'aplikacja';
  gdzie: string;
  kiedy: string;
  wlasciciel: string;
  osoby: string[];
  dostep: Dostep;
  status: Status;
  zuzycie: number;
  /** autor 'kamil' to odpowiedź Kamila, reszta to osoby z ZESPOL. */
  wiadomosci: Wspolna[];
}

export const { WYNIKI, PAMIEC, KATALOG, ZESPOL, LIMIT, TYDZIEN, OFERTA, ZESPOLOWE, KOSZTY, PLIKI } = T.demo;
