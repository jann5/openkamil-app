/** Adres e-mail wpisany przez człowieka: prosta kontrola przed wysłaniem, dokładną robi centrala. */
export function poprawnyEmail(email: string): boolean {
  const e = email.trim();
  return e.length > 3 && e.length <= 254 && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e);
}
