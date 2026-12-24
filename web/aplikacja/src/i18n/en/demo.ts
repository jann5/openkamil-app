/*
 * Sample data in English (demo and screenshots). Same fictional company as ../pl/demo.ts; amounts in euros.
 */
import type { PrzykladZlecenia, Wynik } from '../../app/dane.ts';
import type { Slownik } from '../pl/index.ts';
import type { TaskId } from '../../onboarding/data.ts';

const MAIL_KONTO = 'ola@lipastudio.example';

const WYNIKI: Record<TaskId, Wynik> = {
  poranny: {
    sprawdzil: ['Email: 14 new messages', 'Calendar: 3 meetings today'],
    kroki: ['Reading overnight email', 'Checking today’s calendar', 'Drafting a reply'],
    wstep: 'Good morning. Two emails need a reply today, and you have three meetings.',
    sekcje: [
      {
        tytul: 'To reply',
        punkty: [
          'Marta Nowak, Acme Demo: asks when the project will be delivered. A draft reply is below.',
          'Accounting office: asks for two missing invoices from November.',
        ],
      },
      {
        tytul: 'Meetings',
        punkty: ['10:00 Status call with Acme Demo', '13:30 Campaign review, whole team', '16:00 Job interview'],
      },
    ],
    zgoda: {
      tytul: 'Reply to Marta Nowak',
      gdzie: `Email · ${MAIL_KONTO}`,
      pola: [
        { nazwa: 'To', wartosc: 'marta.nowak@acme.example' },
        { nazwa: 'Subject', wartosc: 'Re: Project delivery date' },
      ],
      tresc: [
        'Hi Marta,',
        'we’ll deliver the project on Friday, December 18, by noon. I’ll send you a preview to approve the day before.',
        'Best, Ola',
      ],
      przycisk: 'Send',
      potem: 'The message is in Sent.',
    },
  },
  faktury: {
    sprawdzil: ['“Invoices 2026” sheet: 46 rows', 'Email: 3 threads with clients'],
    kroki: ['Reading the invoice sheet', 'Counting days overdue', 'Drafting a reminder'],
    wstep: 'Three invoices are overdue, €3,460 in total.',
    sekcje: [
      {
        tytul: 'Overdue',
        punkty: ['INV 11/021, Acme Demo: €1,440, 9 days', 'INV 11/017, North Demo: €1,155, 6 days', 'INV 11/012, Cedar Demo: €865, 2 days'],
      },
    ],
    plik: { nazwa: 'overdue-invoices.xlsx', rodzaj: 'Excel spreadsheet' },
    pytanie: {
      tytul: 'Who should get a reminder?',
      opis: 'Cedar Demo is only 2 days overdue. Some companies pay a few days late.',
      opcje: [
        { nazwa: 'All three', meta: '3 drafts', pamiec: 'I send a reminder for every overdue invoice.', ile: 3 },
        { nazwa: 'Only more than 5 days overdue', meta: 'Acme and North, 2 drafts', pamiec: 'I send invoice reminders 5 days after the due date.', ile: 2 },
        { nazwa: 'Just Acme Demo for now', meta: '1 draft', ile: 1 },
      ],
    },
    zgoda: {
      tytul: 'Reminder to Acme Demo',
      gdzie: `Email · ${MAIL_KONTO}`,
      pola: [
        { nazwa: 'To', wartosc: 'accounts@acme.example' },
        { nazwa: 'Subject', wartosc: 'Reminder: invoice INV 11/021' },
      ],
      zalacznik: 'INV-11-021.pdf',
      tresc: [
        'Hello,',
        'this is a friendly reminder about invoice INV 11/021 for €1,440, which was due on December 1. If you’ve already paid, please ignore this message.',
        'Best, Ola',
      ],
      przycisk: 'Send',
      potem: 'The message is in Sent.',
    },
  },
  raport: {
    sprawdzil: ['Store dashboard in Kamil’s browser: this week’s orders and customers'],
    kroki: ['Opening the store dashboard', 'Adding up the week', 'Putting the report together'],
    wstep: 'The report for week 50 is ready.',
    sekcje: [
      {
        tytul: 'The week in numbers',
        punkty: ['New customers: 4', 'Deals won: 2, €8,900 in total', 'Longest without contact: North Demo, 12 days'],
      },
    ],
    plik: { nazwa: 'report-week-50.xlsx', rodzaj: 'Excel spreadsheet' },
    zgoda: {
      tytul: 'Post the report in #team',
      gdzie: 'Slack · Lipa Studio',
      pola: [{ nazwa: 'Channel', wartosc: '#team' }],
      zalacznik: 'report-week-50.xlsx',
      tresc: ['Weekly report: 4 new customers, 2 deals won (€8,900). Longest without contact: North Demo. Details in the file.'],
      przycisk: 'Post',
      potem: 'The post is live in #team.',
    },
  },
  maile: {
    sprawdzil: ['Email: 2 new emails from clients'],
    kroki: ['Reading new emails', 'Checking earlier conversations', 'Drafting replies'],
    wstep: 'Two new emails from clients. The first draft reply is waiting for you.',
    sekcje: [
      {
        tytul: 'New',
        punkty: ['Marta Nowak, Acme Demo: asks when the project will be delivered.', 'Jan Lis, Cedar Demo: asks for a quote for January. I’ll draft it after the first one.'],
      },
    ],
    zgoda: {
      tytul: 'Reply to Marta Nowak',
      gdzie: `Email · ${MAIL_KONTO}`,
      pola: [
        { nazwa: 'To', wartosc: 'marta.nowak@acme.example' },
        { nazwa: 'Subject', wartosc: 'Re: Project delivery date' },
      ],
      tresc: [
        'Hi Marta,',
        'we’ll deliver the project on Friday, December 18, by noon. I’ll send you a preview to approve the day before.',
        'Best, Ola',
      ],
      przycisk: 'Send',
      potem: 'The message is in Sent.',
    },
  },
};

const PAMIEC: Slownik['demo']['PAMIEC'] = [
  { kto: 'twoje', tekst: 'I sign client replies “Ola”, without the company name.', skad: 'From a chat, December 10' },
  { kto: 'twoje', tekst: 'Keep reports short, most important first.', skad: 'From a chat, December 10' },
  { kto: 'zespol', tekst: 'Our invoices are due in 14 days.', skad: 'Added by Marek, December 8' },
  { kto: 'zespol', tekst: 'Marek looks after the Acme Demo account.', skad: 'Added by Marek, December 8' },
];

const KATALOG: Slownik['demo']['KATALOG'] = [
  { id: 'gmail', nazwa: 'Gmail', co: 'Email' },
  { id: 'outlook', nazwa: 'Outlook', co: 'Email' },
];

const ZESPOL: Slownik['demo']['ZESPOL'] = [
  { id: 'marek', imie: 'Marek Wiśniewski', krotko: 'Marek', ai: 'ChatGPT' },
  { id: 'ania', imie: 'Ania Nowak', krotko: 'Ania', ai: 'Claude' },
  { id: 'tomek', imie: 'Tomek Zieliński', krotko: 'Tomek', ai: 'Claude' },
];

const LIMIT = { okno: 38, oknoReset: 'at 5:40 PM', tydzien: 61, tydzienReset: 'on Monday' };

const TYDZIEN: Slownik['demo']['TYDZIEN'] = [
  { tytul: 'Leads from the Poznań trade fair', kanal: 'aplikacja', kiedy: 'Tuesday', zuzycie: 9 },
  { tytul: 'Inbox summary for Monday', kanal: 'slack', kiedy: 'Monday', zuzycie: 5 },
  { tytul: 'Hosting quotes compared', kanal: 'aplikacja', kiedy: 'Wednesday', zuzycie: 3 },
];

const OFERTA: PrzykladZlecenia = {
  id: 'oferta',
  tytul: 'January quote for Cedar Demo',
  kanal: 'slack',
  gdzie: '#sales',
  kiedy: 'yesterday 3:20 PM',
  wlasciciel: 'ania',
  osoby: ['ania', 'ty'],
  dostep: 'wybrane',
  status: 'gotowe',
  zuzycie: 4,
  wiadomosci: [
    { autor: 'ania', tekst: '@Kamil prepare a January quote for Cedar Demo. Base it on November’s and add 5% for the extra hours.' },
    {
      autor: 'kamil',
      tekst: 'Done. Price: €4,420 net, €210 more than in November.',
      plik: { nazwa: 'quote-cedar-january.docx', rodzaj: 'Word document' },
    },
    { autor: 'ania', tekst: 'Ola, could you check the price before I send it?' },
  ],
};

const ZESPOLOWE: PrzykladZlecenia[] = [
  {
    id: 'kampania',
    tytul: 'November campaign report',
    kanal: 'aplikacja',
    gdzie: 'App',
    kiedy: 'today 10:05 AM',
    wlasciciel: 'tomek',
    osoby: ['tomek', 'marek'],
    dostep: 'zespol',
    status: 'gotowe',
    zuzycie: 6,
    wiadomosci: [
      { autor: 'tomek', tekst: 'Pull together November’s campaign results: spend, clicks and leads, by channel.' },
      { autor: 'kamil', tekst: 'Done. LinkedIn brought the most leads (23), and the newsletter was cheapest: €9.60 per lead. Details in campaign-report-november.xlsx.' },
      { autor: 'marek', tekst: 'Thanks. Could you add a comparison with October?' },
    ],
  },
  {
    id: 'crm',
    tytul: 'HubSpot cleanup: duplicate contacts',
    kanal: 'slack',
    gdzie: '#sales',
    kiedy: 'today 11:40 AM',
    wlasciciel: 'marek',
    osoby: ['marek'],
    dostep: 'zespol',
    status: 'czeka',
    zuzycie: 3,
    wiadomosci: [
      { autor: 'marek', tekst: '@Kamil find duplicate contacts in HubSpot and suggest which ones to merge.' },
      { autor: 'kamil', tekst: 'I found 17 pairs of duplicates. The list is in hubspot-duplicates.csv. I won’t merge anything until you approve.' },
    ],
  },
];

const KOSZTY: Slownik['demo']['KOSZTY'] = {
  id: 'koszty',
  tytul: 'Purchase invoices into the cost sheet',
  kiedy: 'Every day at 8:00 AM',
  opis: 'Add new purchase invoices from the “Purchase invoices” folder in Google Drive to the “Costs 2026” sheet.',
  skad: 'Scheduled task, today 8:00 AM',
  zuzycie: 1,
  blad: {
    narzedzie: 'googledrive',
    tytul: 'The Google Drive connection expired',
    tekst: 'Google signed OpenKamil out, so I can’t open the “Purchase invoices” folder. Reconnect and I’ll finish today’s update.',
    szczegol: 'Google Drive replied: invalid_grant, token has been expired or revoked.',
  },
  krok: 'Reading the “Purchase invoices” folder',
  potem: 'Connected. There were 3 new purchase invoices in the folder, and I added them to the “Costs 2026” sheet.',
  pominiete: 'OK, skipping today. I’ll try again tomorrow at 8:00 AM. You can also reconnect in Settings, under Apps.',
};

const PLIKI: Slownik['demo']['PLIKI'] = [
  { nazwa: 'quote-cedar-january.docx', rozmiar: 48_300, skad: 'January quote for Cedar Demo', kiedy: 'yesterday', od: 'kamil', zlecenie: 'oferta' },
  { nazwa: 'Costs 2026.xlsx', rozmiar: 212_000, skad: 'Purchase invoices into the cost sheet', kiedy: 'Monday', od: 'kamil', zlecenie: 'koszty' },
  { nazwa: 'leads-poznan-fair.csv', rozmiar: 18_400, skad: 'Leads from the Poznań trade fair', kiedy: 'Tuesday', od: 'kamil' },
  { nazwa: 'hosting-prices-2026.pdf', rozmiar: 391_000, skad: 'Hosting quotes compared', kiedy: 'Wednesday', od: 'ty' },
];

export const demo: Slownik['demo'] = { WYNIKI, PAMIEC, KATALOG, ZESPOL, LIMIT, TYDZIEN, OFERTA, ZESPOLOWE, KOSZTY, PLIKI };
