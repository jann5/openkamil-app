import type { Nakladka } from './naSerwerze.ts';

/* Zdania dla okna na Windowsie zamiast tych o Macu (składa je i18n/index.ts). */
export const naWindows: Nakladka = {
  menuElementow: { plik: { pokaz: 'Pokaż w Eksploratorze' } },
  zaplanowane: {
    obserwuje: { sciezkaPrzyklad: 'Np. C:\\Users\\Anna\\Documents\\raport.xlsx' },
    spotkania: {
      kiedyIDokad: (chat: string | null) => `Przed każdym spotkaniem z kalendarza Kamil napisze Ci ${chat ? `w ${chat}` : 'w aplikacji'}: z kim, co ustalono i co jest otwarte.`,
      ileOpis: 'Kamil co kilka minut zagląda do kalendarza. Gdy działa na tym komputerze, komputer musi być wtedy włączony.',
    },
  },
  wiedzaIDane: {
    obsidian: {
      sciezkaPrzyklad: 'C:\\Users\\…\\Notatki',
      bezZgody: 'Windows nie wpuścił OpenKamil do tego folderu. Kliknij folder prawym przyciskiem › Właściwości › Zabezpieczenia i daj swojemu kontu odczyt.',
    },
    formularz: { plikPrzyklad: 'C:\\Users\\Ty\\Documents\\sklep.db' },
  },
  udostepnione: { przykladSciezki: 'C:\\Users\\Ty\\Documents\\Oferty' },
  oknaKamila: {
    hasla: { bezSzyfrowania: 'Windows nie pozwala teraz szyfrować haseł, więc ich nie zapiszemy. Wyloguj się ze swojego konta Windows i zaloguj ponownie.' },
  },
  aplikacja: {
    dyktowanie: {
      brakZgody:
        'OpenKamil nie ma dostępu do mikrofonu. Otwórz Ustawienia Windows › Prywatność i zabezpieczenia › Mikrofon i włącz dostęp, także dla aplikacji klasycznych.',
      brakMikrofonu: 'Nie widzę mikrofonu. Podłącz go albo wybierz w Ustawieniach Windows › System › Dźwięk › Wejście.',
    },
  },
  polaczKonto: {
    kroki: {
      wklejKodOpis: 'Wklej kod na otwartej stronie (Ctrl+V) i zatwierdź. Kamil sam zauważy, że się udało.',
      wklejAdresPole: 'Wklej adres (Ctrl+V)',
      wklejKodPole: 'Wklej kod (Ctrl+V)',
    },
  },
};
