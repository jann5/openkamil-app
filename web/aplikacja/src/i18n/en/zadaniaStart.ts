/* Gotowe zadania na ekranie głównym: kształt i opis w ../pl/zadaniaStart.ts. */
import type { zadaniaStart as wzor } from '../pl/zadaniaStart.ts';

export const zadaniaStart: typeof wzor = {
  naglowek: 'Start with a ready-made task',
  wToku: 'Kamil is working on',
  zobacz: 'View',
  wiecej: 'More ready-made tasks',
  mniej: 'Show less',
  zadania: {
    przeglad: { nazwa: 'Check my inbox', wynik: 'What’s new and what needs a reply today', polecenie: 'Go through my inbox from the last 24 hours and tell me what’s new and what needs a reply today.' },
    ominelo: { nazwa: 'What did I miss?', wynik: 'Who’s waiting for your reply and what was agreed', polecenie: 'Check what I missed in the team’s conversations since the previous working day. Tell me who’s waiting for my reply, what was agreed and what changed in my work.' },
    spotkanie: { nazwa: 'Prepare me for my meeting', wynik: 'Who’s coming, what was agreed and what’s open', polecenie: 'Prepare me for the next meeting in my calendar: when and where it is, who’s coming, what we agreed last time and what’s still open. Keep it short, with links. If something isn’t there, don’t guess.' },
    odpowiedzi: { nazwa: 'Prepare email replies', wynik: 'Drafts to review, nothing goes out without you', polecenie: 'Draft replies to unread emails from customers. Don’t send anything without my approval.' },
    faktury: { nazwa: 'Collect invoices from email', wynik: 'An Excel table: who, how much and when it’s due', polecenie: 'Find invoices in my email from the past month and put them in an Excel table: who sent them, the amount and when they’re due.' },
    zadania: {
      nazwa: (gdzie) => `My tasks in ${gdzie}`,
      wynik: 'What’s urgent, what’s overdue and where to start',
      polecenie: (gdzie) => `Check my tasks for this week in ${gdzie}. Tell me what’s urgent, what’s overdue and where to start.`,
    },
    klienci: {
      nazwa: (gdzie) => `Customers to contact: ${gdzie}`,
      wynik: 'Who to contact and what about',
      polecenie: (gdzie) => `Check in ${gdzie} which customers nobody has contacted for two weeks. List who to get in touch with and what about.`,
    },
    wplaty: {
      nazwa: (gdzie) => `Payments in ${gdzie}`,
      wynik: 'A summary of the week in Excel',
      polecenie: (gdzie) => `Summarise the payments in ${gdzie} from the last seven days and put them in an Excel table.`,
    },
    przypomnienie: { nazwa: 'Write an invoice reminder', wynik: 'A polite email to a customer, ready to copy', polecenie: 'Write a polite email to a customer reminding them about an unpaid invoice. Just the text, don’t send anything.' },
    porownanie: { nazwa: 'Compare invoicing apps', wynik: 'An Excel table with prices and links', polecenie: 'Compare five popular invoicing apps for small businesses. Make an Excel table with the price, main features and a link to the pricing page.' },
    przepisy: { nazwa: 'Check for rule changes', wynik: 'Five points with links to sources', polecenie: 'Search the internet for what changed last month in US regulations for small businesses. Summarise it in five points with links to sources.' },
    wolne: { nazwa: 'Make a public holiday calendar', wynik: 'An Excel file with holidays and long weekends', polecenie: 'Make an Excel calendar of public holidays in the United States for the next 12 months. Mark the long weekends and suggest the best days to take off.' },
    przekazanie: { nazwa: 'Hand over work before time off', wynik: 'Your open items and what to pass on', polecenie: 'I’m going on leave soon. Collect my open items and suggest what to hand over to the person covering for me. Show me the list and don’t send anything yet.' },
    nowaOsoba: { nazwa: 'Prepare a page for a new teammate', wynik: 'One page: who, what, where and how', polecenie: 'Prepare a one-page starting guide for a new person on our team: who does what, how we work, what’s in progress and where the files are. Don’t send anything.' },
    lista: { nazwa: 'Start a to-do list', wynik: 'A table that Kamil keeps up to date', polecenie: 'Create a list called “To do” with columns for the task, who does it, the due date and whether it’s done. Then tell me how to add more items to it.' },
    oferta: { nazwa: 'Make a quote template', wynik: 'A Word document with places to fill in', polecenie: 'Make a one-page Word template of a quote for a customer: description of the service, scope, price, deadline and payment terms. Highlight the places to fill in.' },
    budzet: { nazwa: 'Make a budget for the next 12 months', wynik: 'An Excel file that adds itself up', polecenie: 'Make a simple Excel budget for a small business for the next 12 months: income and costs for each month. The totals and the result should calculate themselves.' },
  },
};
