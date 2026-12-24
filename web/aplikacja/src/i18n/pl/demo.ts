/*
 * Dane przykładowe aplikacji po polsku (pokaz i zrzuty). Firmy, osoby, kwoty, adresy i godziny są fikcyjne
 * (domena .example jest zarezerwowana). Typy są w src/app/dane.ts, wersja angielska w ../en/demo.ts.
 */
import type { PrzykladZlecenia, Wynik } from '../../app/dane.ts';
import type { TaskId, ToolId } from '../../onboarding/data.ts';

const MAIL_KONTO = 'ola@lipastudio.example';

const WYNIKI: Record<TaskId, Wynik> = {
  poranny: {
    sprawdzil: ['Poczta: 14 nowych wiadomości', 'Kalendarz: 3 spotkania dziś'],
    kroki: ['Czytam pocztę z nocy', 'Sprawdzam dzisiejszy kalendarz', 'Piszę szkic odpowiedzi'],
    wstep: 'Dzień dobry. Na dziś dwie sprawy do odpisania i trzy spotkania.',
    sekcje: [
      {
        tytul: 'Do odpisania',
        punkty: [
          'Marta Nowak, Acme Demo: pyta o termin oddania projektu. Szkic odpowiedzi jest niżej.',
          'Biuro rachunkowe: prosi o dwie brakujące faktury z listopada.',
        ],
      },
      {
        tytul: 'Spotkania',
        punkty: ['10:00 Status z Acme Demo', '13:30 Przegląd kampanii, cały zespół', '16:00 Rozmowa rekrutacyjna'],
      },
    ],
    zgoda: {
      tytul: 'Odpowiedź do Marty Nowak',
      gdzie: `Poczta · ${MAIL_KONTO}`,
      pola: [
        { nazwa: 'Do', wartosc: 'marta.nowak@acme.example' },
        { nazwa: 'Temat', wartosc: 'Re: Termin oddania projektu' },
      ],
      tresc: [
        'Dzień dobry, Pani Marto,',
        'projekt oddamy w piątek 18 grudnia do południa. Dzień wcześniej wyślę podgląd do akceptacji.',
        'Pozdrawiam, Ola',
      ],
      przycisk: 'Wyślij',
      potem: 'Wiadomość jest w Wysłanych.',
    },
  },
  faktury: {
    sprawdzil: ['Arkusz „Faktury 2026”: 46 pozycji', 'Poczta: 3 rozmowy z klientami'],
    kroki: ['Czytam arkusz z fakturami', 'Liczę dni po terminie', 'Piszę szkic przypomnienia'],
    wstep: 'Trzy faktury są po terminie, razem 14\u00a0760\u00a0zł.',
    sekcje: [
      {
        tytul: 'Po terminie',
        punkty: ['FV 11/021, Acme Demo: 6\u00a0150\u00a0zł, 9 dni', 'FV 11/017, North Demo: 4\u00a0920\u00a0zł, 6 dni', 'FV 11/012, Cedar Demo: 3\u00a0690\u00a0zł, 2 dni'],
      },
    ],
    plik: { nazwa: 'faktury-po-terminie.xlsx', rodzaj: 'Arkusz Excel' },
    pytanie: {
      tytul: 'Komu wysłać przypomnienie?',
      opis: 'Cedar Demo jest tylko 2 dni po terminie. Część firm płaci z kilkudniowym poślizgiem.',
      opcje: [
        { nazwa: 'Wszystkim trzem', meta: '3 szkice', pamiec: 'Przypominam o każdej fakturze po terminie.', ile: 3 },
        { nazwa: 'Tylko ponad 5 dni po terminie', meta: 'Acme i North, 2 szkice', pamiec: 'O fakturach przypominam po 5 dniach od terminu.', ile: 2 },
        { nazwa: 'Na razie tylko Acme Demo', meta: '1 szkic', ile: 1 },
      ],
    },
    zgoda: {
      tytul: 'Przypomnienie do Acme Demo',
      gdzie: `Poczta · ${MAIL_KONTO}`,
      pola: [
        { nazwa: 'Do', wartosc: 'ksiegowosc@acme.example' },
        { nazwa: 'Temat', wartosc: 'Przypomnienie o fakturze FV 11/021' },
      ],
      zalacznik: 'FV-11-021.pdf',
      tresc: [
        'Dzień dobry,',
        'przypominamy o fakturze FV 11/021 na 6\u00a0150\u00a0zł, której termin minął 1 grudnia. Jeśli płatność już wyszła, prosimy zignorować tę wiadomość.',
        'Pozdrawiam, Ola',
      ],
      przycisk: 'Wyślij',
      potem: 'Wiadomość jest w Wysłanych.',
    },
  },
  raport: {
    sprawdzil: ['Panel sklepu w przeglądarce Kamila: zamówienia i klienci z tygodnia'],
    kroki: ['Otwieram panel sklepu', 'Liczę wyniki tygodnia', 'Składam raport'],
    wstep: 'Raport za tydzień 50 jest gotowy.',
    sekcje: [
      {
        tytul: 'Tydzień w liczbach',
        punkty: ['Nowi klienci: 4', 'Wygrane umowy: 2, razem 38\u00a0000\u00a0zł', 'Najdłużej bez kontaktu: North Demo, 12 dni'],
      },
    ],
    plik: { nazwa: 'raport-tydzien-50.xlsx', rodzaj: 'Arkusz Excel' },
    zgoda: {
      tytul: 'Wpis z raportem na kanale #zespol',
      gdzie: 'Slack · Lipa Studio',
      pola: [{ nazwa: 'Kanał', wartosc: '#zespol' }],
      zalacznik: 'raport-tydzien-50.xlsx',
      tresc: ['Raport tygodniowy: 4 nowych klientów, 2 wygrane umowy (38\u00a0000\u00a0zł). Najdłużej bez kontaktu: North Demo. Szczegóły w pliku.'],
      przycisk: 'Opublikuj',
      potem: 'Wpis jest widoczny na #zespol.',
    },
  },
  maile: {
    sprawdzil: ['Poczta: 2 nowe maile od klientów'],
    kroki: ['Czytam nowe maile', 'Sprawdzam wcześniejsze rozmowy', 'Piszę szkice odpowiedzi'],
    wstep: 'Dwa nowe maile od klientów. Szkic pierwszej odpowiedzi czeka na Ciebie.',
    sekcje: [
      {
        tytul: 'Nowe',
        punkty: ['Marta Nowak, Acme Demo: pyta o termin oddania projektu.', 'Jan Lis, Cedar Demo: prosi o ofertę na styczeń. Szkic dam po pierwszym.'],
      },
    ],
    zgoda: {
      tytul: 'Odpowiedź do Marty Nowak',
      gdzie: `Poczta · ${MAIL_KONTO}`,
      pola: [
        { nazwa: 'Do', wartosc: 'marta.nowak@acme.example' },
        { nazwa: 'Temat', wartosc: 'Re: Termin oddania projektu' },
      ],
      tresc: [
        'Dzień dobry, Pani Marto,',
        'projekt oddamy w piątek 18 grudnia do południa. Dzień wcześniej wyślę podgląd do akceptacji.',
        'Pozdrawiam, Ola',
      ],
      przycisk: 'Wyślij',
      potem: 'Wiadomość jest w Wysłanych.',
    },
  },
};

/** Pamięć: Twoja (prywatna) i zespołu. */
const PAMIEC: { kto: 'twoje' | 'zespol'; tekst: string; skad: string }[] = [
  { kto: 'twoje', tekst: 'Odpowiedzi do klientów podpisuję „Ola”, bez nazwy firmy.', skad: 'Z rozmowy, 10 grudnia' },
  { kto: 'twoje', tekst: 'Raporty krótko, najważniejsze na górze.', skad: 'Z rozmowy, 10 grudnia' },
  { kto: 'zespol', tekst: 'Faktury wystawiamy z 14-dniowym terminem płatności.', skad: 'Dodał Marek, 8 grudnia' },
  { kto: 'zespol', tekst: 'Klienta Acme Demo prowadzi Marek.', skad: 'Dodał Marek, 8 grudnia' },
];

/** Poczta, którą Kamil naprawdę obsługuje. Inne usługi: Ustawienia › Aplikacje i poczta (serwery MCP), Wiedza i dane, przeglądarka Kamila. */
const KATALOG: { id: ToolId; nazwa: string; co: string }[] = [
  { id: 'gmail', nazwa: 'Gmail', co: 'Poczta' },
  { id: 'outlook', nazwa: 'Outlook', co: 'Poczta' },
];

/** Zespół w przykładowej firmie. Każda osoba pracuje na swoim koncie AI. */
const ZESPOL: { id: string; imie: string; krotko: string; ai: string }[] = [
  { id: 'marek', imie: 'Marek Wiśniewski', krotko: 'Marek', ai: 'ChatGPT' },
  { id: 'ania', imie: 'Ania Nowak', krotko: 'Ania', ai: 'Claude' },
  { id: 'tomek', imie: 'Tomek Zieliński', krotko: 'Tomek', ai: 'Claude' },
];

/** Stan limitu subskrypcji AI (przykład). Kamil pracuje na koncie AI osoby, która zleca. */
const LIMIT = { okno: 38, oknoReset: 'o 17:40', tydzien: 61, tydzienReset: 'w poniedziałek' };

/** Twoje zakończone zlecenia z tego tygodnia i ile limitu zużyły (przykład). */
const TYDZIEN: { tytul: string; kanal: 'slack' | 'teams' | 'aplikacja'; kiedy: string; zuzycie: number }[] = [
  { tytul: 'Lista leadów z targów w Poznaniu', kanal: 'aplikacja', kiedy: 'wtorek', zuzycie: 9 },
  { tytul: 'Podsumowanie skrzynki na poniedziałek', kanal: 'slack', kiedy: 'poniedziałek', zuzycie: 5 },
  { tytul: 'Porównanie ofert hostingu', kanal: 'aplikacja', kiedy: 'środa', zuzycie: 3 },
];

/** Zlecenie, w którym już jesteś: Ania z kanału prosi o ofertę i o Twoje zdanie. */
const OFERTA: PrzykladZlecenia = {
  id: 'oferta',
  tytul: 'Oferta dla Cedar Demo na styczeń',
  kanal: 'slack',
  gdzie: '#sprzedaz',
  kiedy: 'wczoraj 15:20',
  wlasciciel: 'ania',
  osoby: ['ania', 'ty'],
  dostep: 'wybrane',
  status: 'gotowe',
  zuzycie: 4,
  wiadomosci: [
    { autor: 'ania', tekst: '@Kamil przygotuj ofertę dla Cedar Demo na styczeń. Bazuj na listopadowej i dolicz 5% za dodatkowe godziny.' },
    {
      autor: 'kamil',
      tekst: 'Gotowe. Cena: 18\u00a0900\u00a0zł netto, o 900\u00a0zł więcej niż w listopadzie.',
      plik: { nazwa: 'oferta-cedar-styczen.docx', rodzaj: 'Dokument Word' },
    },
    { autor: 'ania', tekst: 'Ola, rzucisz okiem na cenę, zanim wyślę?' },
  ],
};

/** Zlecenia otwarte dla zespołu, do których możesz dołączyć. */
const ZESPOLOWE: PrzykladZlecenia[] = [
  {
    id: 'kampania',
    tytul: 'Raport kampanii z listopada',
    kanal: 'aplikacja',
    gdzie: 'Aplikacja',
    kiedy: 'dziś 10:05',
    wlasciciel: 'tomek',
    osoby: ['tomek', 'marek'],
    dostep: 'zespol',
    status: 'gotowe',
    zuzycie: 6,
    wiadomosci: [
      { autor: 'tomek', tekst: 'Zbierz wyniki kampanii z listopada: wydatki, kliknięcia i zapytania, w podziale na kanały.' },
      { autor: 'kamil', tekst: 'Gotowe. Najwięcej zapytań dał LinkedIn (23), najtaniej wyszedł newsletter: 41\u00a0zł za zapytanie. Szczegóły w pliku raport-kampanii-listopad.xlsx.' },
      { autor: 'marek', tekst: 'Dzięki. Dorzuć proszę porównanie z październikiem.' },
    ],
  },
  {
    id: 'crm',
    tytul: 'Porządki w HubSpocie: duplikaty kontaktów',
    kanal: 'slack',
    gdzie: '#sprzedaz',
    kiedy: 'dziś 11:40',
    wlasciciel: 'marek',
    osoby: ['marek'],
    dostep: 'zespol',
    status: 'czeka',
    zuzycie: 3,
    wiadomosci: [
      { autor: 'marek', tekst: '@Kamil znajdź zdublowane kontakty w HubSpocie i zaproponuj, które połączyć.' },
      { autor: 'kamil', tekst: 'Znalazłem 17 par duplikatów. Lista jest w pliku duplikaty-hubspot.csv. Niczego nie łączę, dopóki nie zatwierdzisz.' },
    ],
  },
];

/** Twoja rutyna, która stanęła: wygasło połączenie z Dyskiem Google (przykład). */
const KOSZTY = {
  id: 'koszty',
  tytul: 'Faktury zakupowe do arkusza kosztów',
  kiedy: 'Codziennie o 8:00',
  opis: 'Dopisz nowe faktury zakupowe z folderu „Faktury zakupowe” na Dysku Google do arkusza „Koszty 2026”.',
  skad: 'Stałe zadanie, dziś 8:00',
  zuzycie: 1,
  blad: {
    narzedzie: 'googledrive' as const,
    tytul: 'Połączenie z Dyskiem Google wygasło',
    tekst: 'Google wylogował OpenKamil, więc nie otworzę folderu „Faktury zakupowe”. Połącz ponownie, a dokończę dzisiejsze zestawienie.',
    szczegol: 'Odpowiedź Dysku Google: invalid_grant, token has been expired or revoked.',
  },
  krok: 'Czytam folder „Faktury zakupowe”',
  potem: 'Połączone. W folderze były 3 nowe faktury zakupowe, dopisałem je do arkusza „Koszty 2026”.',
  pominiete: 'Dobrze, dziś pomijam. Jutro o 8:00 spróbuję znowu. Połączenie odnowisz też w Ustawieniach, w części Aplikacje.',
};

/** Pliki w bibliotece (przykład): co Kamil oddał w zleceniach i co do niego wysłałeś. */
const PLIKI: { nazwa: string; rozmiar: number; skad: string; kiedy: string; od: 'kamil' | 'ty'; zlecenie?: string }[] = [
  { nazwa: 'oferta-cedar-styczen.docx', rozmiar: 48_300, skad: 'Oferta dla Cedar Demo na styczeń', kiedy: 'wczoraj', od: 'kamil', zlecenie: 'oferta' },
  { nazwa: 'Koszty 2026.xlsx', rozmiar: 212_000, skad: 'Faktury zakupowe do arkusza kosztów', kiedy: 'poniedziałek', od: 'kamil', zlecenie: 'koszty' },
  { nazwa: 'leady-targi-poznan.csv', rozmiar: 18_400, skad: 'Lista leadów z targów w Poznaniu', kiedy: 'wtorek', od: 'kamil' },
  { nazwa: 'cennik-hostingu-2026.pdf', rozmiar: 391_000, skad: 'Porównanie ofert hostingu', kiedy: 'środa', od: 'ty' },
];

export const demo = { WYNIKI, PAMIEC, KATALOG, ZESPOL, LIMIT, TYDZIEN, OFERTA, ZESPOLOWE, KOSZTY, PLIKI };
