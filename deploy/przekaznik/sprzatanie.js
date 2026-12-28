// Budzenie pokoi, do których nic już nie przychodzi. Pokój sam kasuje kolejkę po terminie (przekaznik.js alarm), ale
// budzik nastawia dopiero, gdy coś go uruchomi. Pokoje sprzed budzika trzeba więc raz obudzić z listy obiektów, którą
// daje API Cloudflare (obudz_pokoje.mjs). Pokoju nie da się tędy założyć, przeczytać ani nic z niego wysłać: odpowiedź
// to same liczby. Bez sekretu SPRZATANIE_KLUCZ adres nie istnieje, dlatego po użyciu sekret się usuwa.
const OBIEKT = /^[0-9a-f]{64}$/;
export const MAX_OBIEKTOW = 100; // na jedno zapytanie
const NARAZ = 10;

async function skrot(tekst) {
  return [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(tekst)))].join();
}

/** POST /przekaznik/sprzatanie z listą numerów obiektów: {"obiekty": ["<64 znaki>", …]}. */
export async function sprzatanie(req, env) {
  const klucz = String(env.SPRZATANIE_KLUCZ || '');
  const podany = (req.headers.get('authorization') || '').replace(/^Bearer /, '');
  if (req.method !== 'POST' || klucz.length < 32 || !env.PRZEKAZNIK || (await skrot(podany)) !== (await skrot(klucz))) {
    return new Response('Nieznany pokój.', { status: 404 }); // to samo co przy każdym innym złym adresie
  }
  const { obiekty } = (await req.json().catch(() => null)) || {};
  if (!Array.isArray(obiekty) || obiekty.length > MAX_OBIEKTOW || !obiekty.every((o) => OBIEKT.test(o))) {
    return new Response(`Podaj najwyżej ${MAX_OBIEKTOW} numerów obiektów.`, { status: 400 });
  }
  const razem = { obiekty: obiekty.length, pokoje: 0, skasowane: 0, czeka: 0, bez_budzika: 0, bledy: 0 };
  const jeden = async (o) => {
    try {
      const w = await env.PRZEKAZNIK.get(env.PRZEKAZNIK.idFromString(o)).posprzataj();
      if (!w) return;
      razem.pokoje += 1;
      razem.skasowane += w.skasowane;
      razem.czeka += w.czeka;
      if (w.czeka && !w.budzik) razem.bez_budzika += 1;
    } catch {
      razem.bledy += 1; // ten pokój sprawdzi następne uruchomienie
    }
  };
  for (let i = 0; i < obiekty.length; i += NARAZ) await Promise.all(obiekty.slice(i, i + NARAZ).map(jeden));
  return Response.json(razem, { headers: { 'cache-control': 'no-store' } });
}
