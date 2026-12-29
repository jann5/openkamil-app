/** Numer panelu z adresu (`?panel=12`, przycisk „Otwórz panel” w komunikatorze) albo null. */
export function panelZAdresu(szukaj: string): number | null {
  const nr = new URLSearchParams(szukaj).get('panel') ?? '';
  return /^[1-9]\d{0,8}$/.test(nr) ? Number(nr) : null;
}

export const PANEL_Z_LINKU = typeof location === 'undefined' ? null : panelZAdresu(location.search);
