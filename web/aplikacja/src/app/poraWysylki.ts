/* Dzień i godzina wysyłki między polem kalendarza a serwerem Kamila. Bez Reacta: testy w testy/. */

const dwie = (n: number) => String(n).padStart(2, '0');

/** Chwila w kształcie pola `datetime-local`, w czasie tego komputera. */
export const naPole = (d: Date): string => `${d.getFullYear()}-${dwie(d.getMonth() + 1)}-${dwie(d.getDate())}T${dwie(d.getHours())}:${dwie(d.getMinutes())}`;

/** Serwer rozumie pory zapisane tak, jak pisze je człowiek: „23.12.2026 o 8:05”. */
export function zPola(v: string): string {
  const [dzien, godzina] = v.split('T');
  const [r, m, d] = dzien.split('-').map(Number);
  const [g, min] = godzina.split(':');
  return `${d}.${m}.${r} o ${Number(g)}:${min}`;
}

export const minela = (kiedy: string | null, teraz: Date = new Date()): boolean => kiedy !== null && new Date(kiedy).getTime() <= teraz.getTime();
