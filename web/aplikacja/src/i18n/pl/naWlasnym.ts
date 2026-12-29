import type { Nakladka } from './naSerwerze.ts';

const POLACZ = 'Jeśli to Twój serwer, połącz tę przeglądarkę poleceniem sudo openkamil polacz.';

/* Dopisek do naSerwerze.ts dla serwera, który człowiek prowadzi sam: nie ma go w „Twój serwer” i nie my go pilnujemy. */
export const naWlasnym: Nakladka = {
  telefon: {
    pilot: {
      nieznany: { dlugo: 'Serwer jeszcze się nie odezwał. Próbuję dalej sam. Jeśli to trwa, sprawdź, czy jest włączony i ma internet.' },
      offline: { dlugo: 'Zlecenia poczekają, a Kamil zrobi je, gdy serwer wróci. Sprawdź, czy jest włączony i ma internet.' },
      odlaczPytanie: 'Odłączyć to urządzenie? Połączysz je znowu, gdy wpiszesz na serwerze sudo openkamil polacz.',
    },
    pytanie: { niedostepny: 'Serwer jest teraz niedostępny. Sprawdź, czy jest włączony i ma internet, a potem spróbuj jeszcze raz.' },
  },
  email: { tylkoWAplikacji: `E-mail jako drogę do Kamila ustawia tu właściciel serwera. ${POLACZ}` },
  poczta: { tylkoWAplikacji: `Skrzynki podłącza tu właściciel serwera. ${POLACZ}` },
  wiedzaIDane: { tylkoWAplikacji: `Notion, Confluence i bazy danych podłącza tu właściciel serwera. ${POLACZ}` },
  komunikatory: { problem: { aktualizacja: { opis: 'Na serwerze jest starsza wersja Kamila. Wpisz na nim sudo openkamil aktualizuj, a Kamil połączy się sam.' } } },
  ustawienia: { dane: { serwer: { nazwa: 'Na Twoim własnym serwerze', opis: 'Kamil i jego dane są na Twoim sprzęcie. Kopie zapasowe robisz Ty.' } } },
};
