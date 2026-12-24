/** Drobne elementy z src/ui: aktualizacja aplikacji, powitanie, kopiowanie, nazwy usług Google. */
export const ui = {
  aktualizacja: {
    dostepna: 'Jest nowa wersja OpenKamil.',
    pobieram: (postep: number) => `Pobieram nową wersję… ${postep}%`,
    czeka: 'Nowa wersja jest pobrana. Zainstaluję ją, gdy Kamil skończy pracę.',
    teraz: 'Zainstaluj teraz',
    instaluje: 'Instaluję. Aplikacja zaraz uruchomi się ponownie.',
    nieUdalo: 'Aktualizacja się nie udała. Zostaje obecna wersja.',
    aktualizuj: 'Aktualizuj',
  },
  pomin: 'Pomiń',
  nieSkopiowano: 'Nie udało się skopiować. Zaznacz tekst i skopiuj go ręcznie.',
  zapiszJako: { przycisk: 'Zapisz jako', word: 'Dokument Word', excel: 'Excel, same tabele', gotowe: 'Zapisane. Plik jest niżej.' },
  tabela: 'Tabela',
  marki: {
    googlecalendar: 'Kalendarz Google',
    googlesheets: 'Arkusze Google',
    googledrive: 'Dysk Google',
  },
};
