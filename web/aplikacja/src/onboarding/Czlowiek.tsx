/*
 * „Jestem człowiekiem” przy zakupie serwera (Cloudflare Turnstile). Jest tylko wtedy, gdy oferta poda klucz, bez niego nic tu nie działa
 * i nic się nie wczytuje. Sprawdzamy dopiero po kliknięciu przycisku. Większość osób nic nie zobaczy, pole pokazuje się, gdy trzeba coś zaznaczyć.
 * Każda porażka kończy się zdaniem i następne kliknięcie zaczyna sprawdzanie od nowa.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { T, jezyk } from '../i18n';
import type { Sprawdzenie } from './serwery';
import { wczytajTurnstile } from './turnstile';

/** Tyle czekamy na wynik, dopóki człowiek nie musi nic zrobić sam. */
const CISZA_MS = 20_000;
/** Pełna szerokość pola to co najmniej 300 px, na wąskim telefonie bierzemy małe. */
const SZEROKIE_PX = 300;

export class BladCzlowieka extends Error {}

export function useCzlowiek(s: Sprawdzenie | null, ciemny: boolean): { pole: ReactNode; /** Trzeba coś zaznaczyć w polu. */ czekaNaCzlowieka: boolean; zeton: () => Promise<string | null> } {
  const C = T.serwer.plan.czlowiek;
  const miejsce = useRef<HTMLDivElement>(null);
  const sprzatnij = useRef<(() => void) | null>(null);
  const [czeka, setCzeka] = useState(false);
  const klucz = s?.klucz ?? null;
  const czynnosc = s?.czynnosc ?? null;
  useEffect(() => {
    // Wczytujemy wcześniej, żeby po kliknięciu nie czekać. Kłopot powiemy dopiero wtedy.
    if (klucz) wczytajTurnstile().catch(() => {});
    return () => sprzatnij.current?.();
  }, [klucz]);

  const zeton = useCallback(async () => {
    if (!klucz) return null;
    const w = await wczytajTurnstile().catch(() => {
      throw new BladCzlowieka(C.nieWczytano);
    });
    const tu = miejsce.current;
    if (!tu) throw new BladCzlowieka(C.nieWyszlo);
    sprzatnij.current?.();
    // Żeton działa raz i pięć minut, więc na każde kliknięcie jest nowe pole.
    return new Promise<string>((ok, zle) => {
      const div = document.createElement('div');
      tu.append(div);
      let id: string | null | undefined;
      let koniec = false;
      const zamknij = () => {
        if (koniec) return false;
        koniec = true;
        window.clearTimeout(t);
        sprzatnij.current = null;
        setCzeka(false);
        // Turnstile sam jeszcze pisze w swoim polu po wywołaniu nas.
        window.setTimeout(() => {
          if (id) w.remove(id);
          div.remove();
        });
        return true;
      };
      const porazka = () => {
        if (zamknij()) zle(new BladCzlowieka(C.nieWyszlo));
        return true; // błąd obsłużony, Turnstile nie wypisuje go w konsoli
      };
      const t = window.setTimeout(porazka, CISZA_MS);
      sprzatnij.current = porazka;
      try {
        id = w.render(div, {
          sitekey: klucz,
          action: czynnosc ?? undefined,
          language: jezyk,
          theme: ciemny ? 'dark' : 'light',
          size: tu.clientWidth >= SZEROKIE_PX ? 'flexible' : 'compact',
          appearance: 'interaction-only',
          execution: 'execute',
          retry: 'never',
          'refresh-expired': 'never',
          callback: (x: string) => zamknij() && ok(x),
          'before-interactive-callback': () => {
            window.clearTimeout(t);
            setCzeka(true);
            tu.focus(); // następny Tab wchodzi do pola
          },
          'error-callback': porazka,
          'timeout-callback': porazka,
          'expired-callback': porazka,
          'unsupported-callback': porazka,
        });
        if (id) w.execute(id);
        else porazka();
      } catch {
        porazka();
      }
    });
  }, [klucz, czynnosc, ciemny, C]);

  return { pole: klucz ? <div ref={miejsce} className="ok-zakup-czlowiek" role="group" aria-label={C.nazwa} tabIndex={-1} /> : null, czekaNaCzlowieka: czeka, zeton };
}
