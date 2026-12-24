/* Słowa bez własnego kontekstu, wspólne dla wielu ekranów (przyciski, krótkie stany). */
export const wspolne = {
  anuluj: 'Anuluj',
  zapisz: 'Zapisz',
  zamknij: 'Zamknij',
  wroc: 'Wróć',
  gotowe: 'Gotowe',
  dalej: 'Dalej',
  dodaj: 'Dodaj',
  usun: 'Usuń',
  kopiuj: 'Kopiuj',
  skopiowano: 'Skopiowano',
  wczytuje: 'Wczytuję…',
  zapisuje: 'Zapisuję…',
  odlacz: 'Odłącz',
  otworz: 'Otwórz',
  polacz: 'Połącz',
  laczy: 'Łączę…',
  sprobujPonownie: 'Spróbuj jeszcze raz',
  pokazWiecej: 'Pokaż więcej',
  zwin: 'Zwiń',
  /** Duże zlecenie robione w częściach: ile już jest. */
  czesciGotowe: (gotowe: number, razem: number) => `gotowe ${gotowe} z ${razem} części`,
};
