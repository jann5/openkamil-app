/* Powrót z logowania do aplikacji podłączanej na serwerze (powrotLogowania.ts): co jest w adresie strony. */
export type PowrotLogowania = { state: string; code?: string; iss?: string; error?: string };

/** Z czym dostawca odesłał przeglądarkę; null, gdy to zwykłe wejście na stronę. */
export function czytajPowrot(szukaj: string): PowrotLogowania | null {
  const q = new URLSearchParams(szukaj);
  const wez = (k: string) => q.get(k) || undefined;
  const state = wez('state');
  const code = wez('code');
  const error = wez('error');
  return state && (code || error) ? { state, code, iss: wez('iss'), error } : null;
}
