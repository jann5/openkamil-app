/** Do logu trafia tylko kod błędu: bez maili, nazw urządzeń i treści. */
export function zaloguj(gdzie, e) {
  const kod = String((e && (e.kod || e.code || e.name)) || 'blad').replace(/[^\w.-]/g, '').slice(0, 60);
  console.error(`konto: ${gdzie}: ${kod}`);
}
