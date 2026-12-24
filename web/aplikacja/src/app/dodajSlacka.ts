/*
 * „Dodaj do Slacka”: na czym stoimy i co pokazać. Slack mówi nam o zgodzie i o „Anuluj”. Prośby do administratora nie
 * zgłasza, więc człowiek może to zaznaczyć sam, a my pamiętamy o tym na tym komputerze. Czysta logika, bez Reacta.
 */
export type NieDodano = 'anulowane' | 'zgoda_admina' | 'blad' | 'wygaslo';
export type EtapSlacka = 'podlaczony' | 'czeka' | NieDodano;

type Stan = { polaczony: boolean; czeka?: boolean; sposob?: string | null; problem?: string | null; nie_dodano?: NieDodano | null };

/** `prosba`: człowiek zaznaczył, że czeka na administratora. Podłączenie wygrywa zawsze, potem administrator. */
export function etapDodawania(st: Stan, prosba = false): EtapSlacka {
  if (st.polaczony && st.sposob === 'przycisk' && !st.czeka && !st.nie_dodano && st.problem !== 'inny_komputer') return 'podlaczony';
  if (prosba) return 'zgoda_admina';
  return st.nie_dodano ?? 'czeka';
}

type Pamiec = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
const KLUCZ = 'ok-slack-administrator';
const WAZNE_MS = 14 * 24 * 60 * 60 * 1000;

/** Prośba do administratora wysłana: przy następnym otwarciu przypominamy, co zrobić po zgodzie. */
export function zapamietajProsbe(pamiec: Pamiec = localStorage): void {
  try {
    pamiec.setItem(KLUCZ, String(Date.now()));
  } catch {
    /* pamięć okna zablokowana: bez przypomnienia, reszta działa */
  }
}

export function zapomnijProsbe(pamiec: Pamiec = localStorage): void {
  try {
    pamiec.removeItem(KLUCZ);
  } catch {
    /* jak wyżej */
  }
}

export function prosbaWyslana(pamiec: Pamiec = localStorage): boolean {
  try {
    const od = Number(pamiec.getItem(KLUCZ));
    return od > 0 && Date.now() - od < WAZNE_MS;
  } catch {
    return false;
  }
}
