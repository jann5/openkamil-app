/* „Własny serwer” ma osobny wyłącznik, niezależny od konta. Budowa bez VITE_WLASNY_SERWER=1 nie pokazuje żadnego wejścia
 * ani polecenia do wpisania na serwerze: pakiet do instalacji nie jest jeszcze publiczny, więc ta droga by nie zadziałała. */
export const WLASNY_SERWER = import.meta.env?.VITE_WLASNY_SERWER === '1';
/** Adres `?sciezka=wlasny` z linku albo ze starej karty. */
export const wlasnyZAdresu = (szukaj: string, wlaczony = WLASNY_SERWER) => wlaczony && new URLSearchParams(szukaj).get('sciezka') === 'wlasny';
