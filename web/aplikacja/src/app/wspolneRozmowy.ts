/**
 * Rozmowy z listy w oknie aplikacji i na sparowanym telefonie, zawsze te same co w bazie Kamila na komputerze. Tu tylko
 * kiedy pytać i zapisywać; łączenie zmian i kolejność są w synchronizacjaRozmow.ts.
 */
import { useCallback, useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { flushSync } from 'react-dom';

import { apiAi } from '../onboarding/apiAi';
import { sluchajOkna, type PiszeTeraz } from '../onboarding/naZywo';
import { pilot } from '../onboarding/telefon';
import { CZAS_NA_COFNIECIE, type DaneWatku, type WatekZapisu } from './historiaRozmow';
import { SynchronizacjaRozmow, type PamiecSynchronizacji } from './synchronizacjaRozmow';

/** Tyle najnowszych rozmów trzyma telefon; starsze zostają na komputerze. */
export const ROZMOWY_NA_TELEFONIE = 60;

type Opcje<W> = {
  watki: W[];
  ustaw: Dispatch<SetStateAction<W[]>>;
  /** Ta strona to telefon sparowany z komputerem (inaczej: okno aplikacji na komputerze). */
  telefon: boolean;
  /** Komputer odpowiada i zna wspólne rozmowy (okno aplikacji: zawsze). */
  gotowe: boolean;
  /** Wątek z bazy przed pokazaniem; `przerwany`: praca urwała się razem z Kamilem. */
  pokaz: (w: W, przerwany: boolean) => W;
  /** Stan zapamiętany przy poprzednim otwarciu strony na telefonie. */
  pamiec?: PamiecSynchronizacji | null;
  poPobraniu: (watki: DaneWatku[]) => void;
  poPierwszym: (watki: W[]) => void;
  komunikat: (tekst: string) => void;
  nieZapisano: () => void;
  /** Odpowiedź w miejscu pracy, której nikt już nie dokończy. */
  przerwane: string;
  /** „Usuń moje dane” zrobione na innym urządzeniu (ms) i rozmowy, które przez to stąd zniknęły. */
  poWyczyszczeniu: (kiedy: number, ids: string[]) => void;
  /** Telefon: co Kamil robi teraz w rozmowie podanej w `otwartaRozmowa`, najwyżej raz na sekundę. */
  pisze?: (p: PiszeTeraz) => void;
};

export function useWspolneRozmowy<W extends WatekZapisu>(o: Opcje<W>) {
  const opcje = useRef(o);
  opcje.current = o;
  const [razem, setRazem] = useState(0);
  const [wczytane, setWczytane] = useState(false);
  const [uzgodnione, setUzgodnione] = useState(0); // rośnie po każdym zapisie i odczycie (telefon zapamiętuje wtedy wersje)
  const [sync] = useState(() => {
    const s = new SynchronizacjaRozmow<W>({
      serwer: { spis: apiAi.spisRozmow, tresc: apiAi.trescRozmow, zapisz: apiAi.zapiszRozmowy, usun: apiAi.usunRozmowe },
      czytaj: () => opcje.current.watki,
      zmien: (f) => flushSync(() => opcje.current.ustaw(f)),
      ile: o.telefon ? ROZMOWY_NA_TELEFONIE : 5000,
      naRaz: o.telefon ? 25 : 200, // na telefonie cały adres pytania ma limit długości
      maksZapis: o.telefon ? 150_000 : 20_000_000, // jedna wiadomość przez przekaźnik
      czekaNaPrzyjecie: o.telefon,
      pokaz: (w, przerwany) => opcje.current.pokaz(w, przerwany && !o.telefon),
      poPobraniu: (w) => opcje.current.poPobraniu(w),
      komunikat: (t) => opcje.current.komunikat(t),
      przerwane: o.przerwane,
      poWyczyszczeniu: (kiedy, ids) => opcje.current.poWyczyszczeniu(kiedy, ids),
    });
    if (o.pamiec) s.przywroc(o.pamiec, o.watki);
    return s;
  });

  const [naZywo, setNaZywo] = useState(false); // komputer sam mówi o zmianach; pytanie zostaje jako bezpiecznik
  const trwa = useRef<Promise<unknown> | null>(null);
  /** Pyta komputer o zmiany i odsyła swoje. Wołane w trakcie poprzedniego pytania nic nie dokłada. */
  const teraz = useCallback(async (): Promise<boolean> => {
    if (!opcje.current.gotowe || trwa.current) return false;
    let koniec = () => {};
    trwa.current = new Promise<void>((r) => (koniec = r));
    try {
      await sync.uzgodnij();
      setRazem(sync.razem);
      setUzgodnione((n) => n + 1);
      setWczytane((bylo) => {
        if (!bylo) queueMicrotask(() => opcje.current.poPierwszym(opcje.current.watki));
        return true;
      });
      return true;
    } catch {
      return false; // Kamil jeszcze wstaje, komputer zasnął albo sieć zniknęła: następna próba zaczyna od nowa
    } finally {
      trwa.current = null;
      koniec();
    }
  }, [sync]);
  /** Po znaku od komputera: pytanie, które już trwa, mogło wyjść przed zmianą, więc po nim idzie następne. */
  const poZmianie = useCallback(async () => {
    while (trwa.current) await trwa.current;
    return teraz();
  }, [teraz]);

  const { gotowe, telefon, watki } = o;
  useEffect(() => {
    if (!gotowe) return;
    let zyje = true;
    let t = 0;
    let bledy = 0;
    const petla = async () => {
      window.clearTimeout(t);
      const ok = await teraz();
      if (!zyje) return;
      bledy = ok ? 0 : bledy + 1;
      const widac = document.visibilityState === 'visible';
      const co = naZywo ? (telefon ? 600_000 : 60_000) : telefon ? 10_000 : widac ? 3000 : 10_000;
      window.clearTimeout(t);
      if (telefon && !widac) return; // strona w tle: pytamy po powrocie
      t = window.setTimeout(() => void petla(), bledy ? Math.min(30_000, 1000 * 2 ** (bledy - 1)) : co);
    };
    const wraca = () => {
      if (document.visibilityState === 'visible') void petla();
    };
    void petla();
    document.addEventListener('visibilitychange', wraca);
    window.addEventListener('focus', wraca);
    return () => {
      zyje = false;
      window.clearTimeout(t);
      document.removeEventListener('visibilitychange', wraca);
      window.removeEventListener('focus', wraca);
    };
  }, [gotowe, telefon, naZywo, teraz]);

  useEffect(() => {
    if (!gotowe) return;
    let zyje = true;
    const przerwij = telefon
      ? pilot.sluchajZmian({
          zmiana: (z) => void sync.przyjmij(z).then(() => (setRazem(sync.razem), setUzgodnione((n) => n + 1)), () => void poZmianie()),
          pisze: (p) => opcje.current.pisze?.(p),
          niepewne: () => void poZmianie(),
          stan: setNaZywo,
        })
      : undefined;
    if (!telefon)
      void sluchajOkna({ czekaj: apiAi.czekajNaRozmowy, odswiez: poZmianie, stan: setNaZywo, pauza: (ms) => new Promise((r) => setTimeout(r, ms)), zyje: () => zyje });
    return () => {
      zyje = false;
      przerwij?.();
      setNaZywo(false);
    };
  }, [gotowe, telefon, sync, poZmianie]);

  // Swoje zmiany chwilę po zmianie na ekranie, a usunięte rozmowy po czasie na „Cofnij”.
  useEffect(() => {
    if (!gotowe || !wczytane) return;
    const zapisz = () => void sync.zapisz().then(() => setUzgodnione((n) => n + 1), () => (telefon ? undefined : opcje.current.nieZapisano()));
    const t = window.setTimeout(zapisz, telefon ? 1200 : 400);
    const usuwanie = window.setTimeout(zapisz, CZAS_NA_COFNIECIE + 500);
    return () => {
      window.clearTimeout(t);
      window.clearTimeout(usuwanie);
    };
  }, [watki, gotowe, wczytane, telefon, sync]);

  /** Rozmowa na ekranie (null: żadna). */
  const otwartaRozmowa = useCallback((id: string | null) => pilot.nasluch.otwarta(id), []);

  return { sync, teraz, razem, uzgodnione, wczytane, naZywo, otwartaRozmowa };
}
