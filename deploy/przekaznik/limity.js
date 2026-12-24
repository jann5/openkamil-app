// Limity przekaźnika: ile nowych pokoi i kodów Teams może założyć jeden adres IP, i ile połączeń przyjmuje jeden pokój.
// Licznik to stałe okno czasu (klucz, początek okna, ile prób) w SQLite obiektu, który liczy: pokój liczy swoje
// połączenia, rejestr Teams swoje kody, a nowe pokoje na adres IP liczy jeden z 16 obiektów `limity:<0-f>` (podział
// po skrócie adresu, żeby jeden obiekt nie liczył całego świata). Odpowiedź ponad limit to 429 z Retry-After.

const DOBA_MS = 24 * 3600 * 1000; // stare liczniki znikają przy zakładaniu nowych (najdłuższe okno to godzina)

/** Jedna próba pod kluczem. 0: wolno; liczba: ile sekund trzeba poczekać. */
export function policz(sql, klucz, oknoMs, max, teraz = Date.now()) {
  sql.exec('CREATE TABLE IF NOT EXISTS limity (klucz TEXT PRIMARY KEY, od INTEGER NOT NULL, ile INTEGER NOT NULL)');
  const w = sql.exec('SELECT od, ile FROM limity WHERE klucz = ?', klucz).toArray()[0];
  if (!w || teraz - w.od >= oknoMs) {
    if (!w) sql.exec('DELETE FROM limity WHERE od < ?', teraz - DOBA_MS);
    sql.exec('INSERT OR REPLACE INTO limity (klucz, od, ile) VALUES (?, ?, 1)', klucz, teraz);
    return 0;
  }
  if (w.ile >= max) return Math.max(1, Math.ceil((w.od + oknoMs - teraz) / 1000));
  sql.exec('UPDATE limity SET ile = ile + 1 WHERE klucz = ?', klucz);
  return 0;
}

/** Adres osoby z nagłówka Cloudflare. IPv6 liczymy po sieci /64 (tyle dostaje jedno łącze). */
export function adresIp(req) {
  const ip = (req.headers.get('cf-connecting-ip') || '').trim().toLowerCase();
  if (!ip) return 'nieznany';
  if (!ip.includes(':')) return ip;
  const [lewa, prawa = ''] = ip.split('::');
  const l = lewa ? lewa.split(':') : [];
  const p = prawa ? prawa.split(':') : [];
  const grupy = ip.includes('::') ? [...l, ...Array(Math.max(0, 8 - l.length - p.length)).fill('0'), ...p] : l;
  return `${grupy
    .slice(0, 4)
    .map((g) => g.replace(/^0+(?=.)/, ''))
    .join(':')}::/64`;
}

/** Za ile czasu, po ludzku. */
export function zaIle(sekundy) {
  return sekundy < 60 ? `${sekundy} s` : `${Math.ceil(sekundy / 60)} min`;
}

/** Odpowiedź 429: co się stało i kiedy spróbować ponownie. */
export function zaDuzo(tekst, sekundy) {
  return new Response(`${tekst} Spróbuj ponownie za ${zaIle(sekundy)}.`, {
    status: 429,
    headers: { 'content-type': 'text/plain; charset=utf-8', 'retry-after': String(sekundy), 'cache-control': 'no-store' },
  });
}
