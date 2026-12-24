/** Skrypt Cloudflare Turnstile: wczytujemy go tylko wtedy, gdy centrala go wymaga (Czlowiek.tsx, SerwerWkrotce.tsx). */
export type Turnstile = {
  render: (gdzie: HTMLElement, o: Record<string, unknown>) => string | null | undefined;
  execute: (id: string) => void;
  reset: (id?: string) => void;
  remove: (id: string) => void;
};
declare global {
  interface Window {
    turnstile?: Turnstile;
  }
}

const SKRYPT = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
const CISZA_MS = 20_000;

let wczytywanie: Promise<Turnstile> | null = null;
export function wczytajTurnstile(): Promise<Turnstile> {
  if (window.turnstile) return Promise.resolve(window.turnstile);
  wczytywanie ??= new Promise<Turnstile>((ok, zle) => {
    const s = document.createElement('script');
    s.src = SKRYPT;
    s.async = true;
    const koniec = () => {
      window.clearTimeout(t);
      if (window.turnstile) return ok(window.turnstile);
      // Zablokowane albo bez sieci: następna próba wczytuje od nowa.
      s.remove();
      wczytywanie = null;
      zle(new Error('turnstile'));
    };
    const t = window.setTimeout(koniec, CISZA_MS);
    s.onload = koniec;
    s.onerror = koniec;
    document.head.append(s);
  });
  return wczytywanie;
}
