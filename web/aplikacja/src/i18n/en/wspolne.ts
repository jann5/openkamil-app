import type { Slownik } from '../pl/index.ts';

export const wspolne: Slownik['wspolne'] = {
  anuluj: 'Cancel',
  zapisz: 'Save',
  zamknij: 'Close',
  wroc: 'Back',
  gotowe: 'Done',
  dalej: 'Next',
  dodaj: 'Add',
  usun: 'Remove',
  kopiuj: 'Copy',
  skopiowano: 'Copied',
  wczytuje: 'Loading…',
  zapisuje: 'Saving…',
  odlacz: 'Disconnect',
  otworz: 'Open',
  polacz: 'Connect',
  laczy: 'Connecting…',
  sprobujPonownie: 'Try again',
  pokazWiecej: 'Show more',
  zwin: 'Show less',
  czesciGotowe: (gotowe, razem) => `${gotowe} of ${razem} parts done`,
};
