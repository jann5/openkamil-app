/* Pole wpisu: model, wysiłek myślowy i narzędzia z menu „+” (app/drobiazgi.ts, app/kontekst.ts, app/kontaAi.ts, app/pierwszeKonto.ts). */
export const pole = {
  /** Wysiłek w menu modelu. Nieznany poziom pokazujemy tak, jak nazywa go CLI. */
  wysilek: {
    low: 'Low',
    medium: 'Medium',
    high: 'High',
    xhigh: 'xHigh',
    max: 'Max',
    ultra: 'Ultra',
    persistent: 'Persistent',
  } as Record<string, string>,
  /** Wysiłek w podglądzie (bez katalogu modeli). */
  wysilekPodgladu: { niski: 'Low', sredni: 'Medium', wysoki: 'High', bardzo: 'xHigh' },
  jakZwykle: 'Domyślny',
  modelZPlanu: 'Model z planu',
  /** Narzędzia z menu „+”. Dopisek trafia do Kamila razem ze zleceniem, więc jest w języku okna. */
  narzedzia: {
    siec: { nazwa: 'Sieć', dopisek: 'Sprawdź aktualne informacje w internecie i podaj źródła (linki).' },
    badanie: {
      nazwa: 'Głębokie badanie',
      dopisek: 'To głębokie badanie: przeszukaj wiele źródeł w internecie, porównaj je i oddaj uporządkowany raport z linkami do źródeł.',
    },
  },
  /** Umiejętność z „+” albo z przycisku „Użyj”. */
  umiejetnosc: {
    przedrostek: 'Umiejętność: ',
    samo: (nazwa: string) => `Użyj umiejętności „${nazwa}”.`,
    dopisek: (nazwa: string) => `Zrób to według umiejętności „${nazwa}”: najpierw ją przeczytaj (procedura_czytaj), potem trzymaj się jej kroków.`,
  },
};
