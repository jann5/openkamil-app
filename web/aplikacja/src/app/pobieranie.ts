/*
 * Postęp pobierania programu dostawcy AI (pola `pobrano` i `rozmiar` ze stanu konta): procent, a gdy dostawca nie podał
 * rozmiaru, megabajty. Zanim przyjdą pierwsze dane, liczby nie ma: pasek mówi tylko, że coś się dzieje.
 */
export type Pobieranie = { pobrano: number; rozmiar: number | null };

export const postepPobierania = ({ pobrano, rozmiar }: Pobieranie): { procent: number | null; napis: string } => {
  // W dół: „100%” widać dopiero, gdy naprawdę jest już wszystko.
  const procent = rozmiar ? Math.min(100, Math.floor((pobrano / rozmiar) * 100)) : null;
  return { procent, napis: procent !== null ? `${procent}%` : pobrano > 0 ? `${Math.round(pobrano / 1e6)} MB` : '' };
};

/** Ze stanu konta: trwające pobieranie albo null. */
export const pobieranieZ = (k: { instalacja?: string | null; pobrano?: number | null; rozmiar?: number | null }): Pobieranie | null =>
  k.instalacja === 'trwa' ? { pobrano: k.pobrano ?? 0, rozmiar: k.rozmiar ?? null } : null;
