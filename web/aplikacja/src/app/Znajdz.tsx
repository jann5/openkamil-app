/*
 * „Znajdź” w tym, co jest na wierzchu: w otwartej rozmowie albo w podglądzie pliku. ⌘F, lupa w nagłówku albo menu Edycja.
 * Zaznacza wszystkie miejsca z szukanym tekstem i przechodzi po nich Enterem albo strzałkami. Aplikacja na komputer nie ma
 * własnego szukania w oknie jak przeglądarka.
 *
 * `Znajdz` szuka w tekście, który jest na stronie. `useZnajdzPoza` ma ten sam pasek, a szuka i zaznacza ten, kto go użył:
 * strony PDF-a są obrazami, a dokument stoi w zamkniętej ramce.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { CaretDown, CaretUp, MagnifyingGlass, X } from '../ui/ikony';
import { T } from '../i18n';
import { blokiTekstu, ktoreNajblizej, odslon, trafienia, zakres, type Blok } from './szukaneWRozmowie';

const Z = T.znajdz;
const PROSBA = 'ka-znajdz';
/** Tyle okna zostaje nad znalezionym miejscem. */
const NAD = 0.25;

const okienka = () => [...document.querySelectorAll('[role="dialog"][aria-modal="true"]')];

/** Prosi to, co jest na wierzchu, o pasek szukania. Fałsz: nie ma tam czego przeszukać. */
export const otworzZnajdz = () => !window.dispatchEvent(new Event(PROSBA, { cancelable: true }));

/** Prośba o pasek dla tego miejsca. Rozmowa pod otwartym oknem jej nie bierze. */
function useProsba(miejsce: RefObject<Element | null>, naProsbe: (el: Element) => void) {
  const f = useRef(naProsbe);
  useEffect(() => {
    f.current = naProsbe;
  });
  useEffect(() => {
    const g = (e: Event) => {
      const el = miejsce.current;
      const wierzch = okienka().at(-1);
      if (!el || (wierzch && !wierzch.contains(el))) return;
      e.preventDefault();
      f.current(el);
    };
    window.addEventListener(PROSBA, g);
    return () => window.removeEventListener(PROSBA, g);
  }, [miejsce]);
}

/** Kursor wraca tam, skąd otwarto pasek. */
function wroc(skad: Element | null) {
  const w = skad as HTMLElement | null;
  const okienko = okienka().at(-1) as HTMLElement | undefined;
  if (w?.isConnected && w !== document.body) w.focus({ preventScroll: true });
  else (okienko ?? document.querySelector<HTMLElement>('.ka-comp textarea'))?.focus({ preventScroll: true });
}

const podswietl = (nazwa: string, zakresy: Range[], pierwszenstwo = 0) => {
  if (typeof Highlight === 'undefined') return; // starsza przeglądarka: samo przewinięcie
  if (!zakresy.length) return void CSS.highlights.delete(nazwa);
  const h = new Highlight(...zakresy);
  h.priority = pierwszenstwo;
  CSS.highlights.set(nazwa, h);
};

/** Zaznaczone w rozmowie słowo od razu staje się szukanym. */
function zaznaczone(obszar: Element): string {
  const s = document.getSelection();
  const t = s && !s.isCollapsed && obszar.contains(s.anchorNode) ? s.toString().trim() : '';
  return t.length <= 80 && !t.includes('\n') ? t : '';
}

type PasekProps = {
  etykieta: string;
  pole: RefObject<HTMLInputElement | null>;
  q: string;
  onQ: (q: string) => void;
  ile: number;
  /** Jest ich więcej, niż da się przejść po kolei. */
  wiecej?: boolean;
  nr: number;
  onIdz: (o: number) => void;
  /** Jeszcze szuka: zamiast „Nie ma” pusto. */
  czeka?: boolean;
  onZamknij: () => void;
  /** Pod paskiem: czego tu nie przeszukano i co dalej. */
  dopisek?: ReactNode;
};

function Pasek({ etykieta, pole, q, onQ, ile, wiecej = false, nr, onIdz, czeka = false, onZamknij, dopisek }: PasekProps) {
  return (
    <div className="ka-znajdz-miejsce">
      <div
        className="ka-znajdz"
        role="search"
        aria-label={etykieta}
        onKeyDown={(e) => {
          if (e.key !== 'Escape') return;
          e.stopPropagation();
          onZamknij();
        }}
      >
        <div className="ka-znajdz-rzad">
          <MagnifyingGlass size={16} aria-hidden="true" />
          <input
            ref={pole}
            autoFocus
            value={q}
            onChange={(e) => onQ(e.target.value)}
            placeholder={etykieta}
            aria-label={etykieta}
            maxLength={200}
            enterKeyHint="search"
            autoComplete="off"
            spellCheck={false}
            onKeyDown={(e) => {
              if (e.key !== 'Enter' || e.nativeEvent.isComposing) return;
              e.preventDefault();
              onIdz(e.shiftKey ? -1 : 1);
            }}
          />
          <span className="ka-znajdz-ile" role="status">
            {!q.trim() || czeka ? '' : ile ? Z.ktory(nr + 1, ile, wiecej) : Z.brak}
          </span>
          <button type="button" className="ka-ib is-sm" onClick={() => onIdz(-1)} disabled={!ile} aria-label={Z.poprzednie} title={Z.poprzednie}>
            <CaretUp size={18} />
          </button>
          <button type="button" className="ka-ib is-sm" onClick={() => onIdz(1)} disabled={!ile} aria-label={Z.nastepne} title={Z.nastepne}>
            <CaretDown size={18} />
          </button>
          <button type="button" className="ka-ib is-sm" onClick={onZamknij} aria-label={T.wspolne.zamknij} title={T.wspolne.zamknij}>
            <X size={18} />
          </button>
        </div>
        {q.trim() && !czeka && dopisek}
      </div>
    </div>
  );
}

/**
 * @param okno przewijane okno z rozmową
 * @param obszar treść, w której szukamy
 * @param ostatnio tekst, z którym rozmowę otwarto z wyszukiwarki: „Znajdź” zaczyna od niego
 * @param znak nazwa podświetlenia. Podgląd pliku ma własną, bo pod nim może być rozmowa z otwartym paskiem
 * @param dopisek co powiedzieć pod paskiem, gdy znaleziono tyle miejsc
 */
export function Znajdz({
  okno,
  obszar,
  ostatnio = '',
  etykieta = Z.etykieta,
  znak = 'ka-znalezione',
  dopisek,
}: {
  okno: RefObject<HTMLElement | null>;
  obszar: RefObject<HTMLElement | null>;
  ostatnio?: string;
  etykieta?: string;
  znak?: 'ka-znalezione' | 'pp-znalezione';
  dopisek?: (q: string, ile: number) => ReactNode;
}) {
  const [otwarte, setOtwarte] = useState(false);
  const [q, setQ] = useState('');
  const [ile, setIle] = useState(0);
  const [nr, setNr] = useState(0);
  const pole = useRef<HTMLInputElement>(null);
  const tresc = useRef<Blok[]>([]);
  const zakresy = useRef<Range[]>([]);
  /** Skąd zaczęto szukać. Kolejne litery liczą się od tego miejsca, a nie od poprzedniego trafienia. */
  const start = useRef(0);
  const wraca = useRef<Element | null>(null);

  useProsba(obszar, (o) => {
    if (!pole.current) {
      wraca.current = document.activeElement;
      start.current = okno.current?.scrollTop ?? 0;
    }
    const z = zaznaczone(o);
    setOtwarte(true);
    setQ((bylo) => z || bylo || ostatnio);
    requestAnimationFrame(() => pole.current?.select());
  });

  const pokaz = useCallback(
    (ktory: number, przewin: boolean) => {
      const z = zakresy.current[ktory];
      podswietl(`${znak}-to`, z ? [z] : [], 1);
      setNr(ktory);
      const o = okno.current;
      const el = z?.startContainer.parentElement;
      if (!z || !o || !el || !przewin) return;
      odslon(z);
      el.scrollIntoView({ block: 'nearest', inline: 'nearest' }); // szeroka tabela przewija się też w bok
      const r = z.getBoundingClientRect();
      const w = o.getBoundingClientRect();
      if (r.top < w.top + w.height * NAD || r.bottom > w.bottom - 48) o.scrollTop += r.top - w.top - w.height * NAD;
    },
    [okno, znak],
  );

  /** Liczy trafienia od nowa. `ktory`: przy zmianie rozmowy zostajemy na tym samym, przy nowym tekście idziemy do najbliższego. */
  const policz = useCallback(
    (tekst: string, ktory?: number) => {
      zakresy.current = trafienia(tresc.current.map((b) => b.tekst), tekst).map((t) => zakres(tresc.current[t.wpis].czesci, t.miejsce));
      podswietl(znak, zakresy.current);
      setIle(zakresy.current.length);
      const o = okno.current;
      if (ktory !== undefined) return pokaz(Math.min(ktory, Math.max(0, zakresy.current.length - 1)), false);
      const gora = o ? o.getBoundingClientRect().top - o.scrollTop : 0;
      pokaz(ktoreNajblizej(zakresy.current.map((z) => z.getBoundingClientRect().top - gora), start.current), true);
    },
    [okno, pokaz, znak],
  );

  const teraz = useRef({ q, nr });
  teraz.current = { q, nr };
  useEffect(() => {
    const o = obszar.current;
    if (!otwarte || !o) return;
    tresc.current = blokiTekstu(o);
    policz(q);
  }, [otwarte, q, obszar, policz]);
  // Kamil pisze dalej, a pasek jest otwarty: liczba i zaznaczenia nadążają, ale okno się nie przesuwa.
  useEffect(() => {
    const o = obszar.current;
    if (!otwarte || !o) return;
    let czeka = 0;
    const m = new MutationObserver(() => {
      window.clearTimeout(czeka);
      czeka = window.setTimeout(() => {
        tresc.current = blokiTekstu(o);
        policz(teraz.current.q, teraz.current.nr);
      }, 200);
    });
    m.observe(o, { childList: true, subtree: true, characterData: true });
    return () => {
      window.clearTimeout(czeka);
      m.disconnect();
      podswietl(znak, []);
      podswietl(`${znak}-to`, []);
    };
  }, [otwarte, obszar, policz, znak]);

  if (!otwarte) return null;
  const idz = (o: number) => {
    if (!ile) return;
    const n = (nr + o + ile) % ile;
    start.current = okno.current?.scrollTop ?? 0;
    pokaz(n, true);
  };
  const zamknij = () => {
    setOtwarte(false);
    wroc(wraca.current);
  };
  return <Pasek etykieta={etykieta} pole={pole} q={q} onQ={setQ} ile={ile} nr={nr} onIdz={idz} onZamknij={zamknij} dopisek={dopisek?.(q.trim(), ile)} />;
}

export type Znalezione<M> = { miejsca: M[]; wiecej?: boolean; dopisek?: ReactNode };
/** Tyle czekamy na kolejną literę, zanim zaczniemy szukać. */
const PRZERWA = 180;

/**
 * Pasek „Znajdź” dla treści, której nie ma na stronie jako tekstu.
 * @param miejsce element w tym samym oknie co treść: po nim pasek wie, czy jest na wierzchu
 * @param szukaj miejsca z tekstem, po kolei. Kolejne pytanie unieważnia poprzednie
 * @param od od którego miejsca zacząć
 */
export function useZnajdzPoza<M>(miejsce: RefObject<Element | null>, szukaj: (q: string) => Promise<Znalezione<M>>, od?: (miejsca: M[]) => number) {
  const [otwarte, setOtwarte] = useState(false);
  const [q, setQ] = useState('');
  const [wynik, setWynik] = useState<Znalezione<M> & { q: string }>({ miejsca: [], q: '' });
  const [nr, setNr] = useState(0);
  const pole = useRef<HTMLInputElement>(null);
  const wraca = useRef<Element | null>(null);
  const f = useRef({ szukaj, od });
  useEffect(() => {
    f.current = { szukaj, od };
  });
  useProsba(miejsce, () => {
    if (!pole.current) wraca.current = document.activeElement;
    setOtwarte(true);
    requestAnimationFrame(() => pole.current?.select());
  });
  const co = q.trim();
  useEffect(() => {
    if (!otwarte) return;
    let aktualne = true;
    const daj = (w: Znalezione<M>) => {
      if (!aktualne) return;
      setWynik({ ...w, q: co });
      setNr(Math.max(0, f.current.od?.(w.miejsca) ?? 0));
    };
    const czeka = window.setTimeout(() => (co ? void f.current.szukaj(co).then(daj) : daj({ miejsca: [] })), co ? PRZERWA : 0);
    return () => {
      aktualne = false;
      window.clearTimeout(czeka);
    };
  }, [otwarte, co]);
  const { miejsca } = wynik;
  const pasek = otwarte && (
    <Pasek
      etykieta={Z.wPliku}
      pole={pole}
      q={q}
      onQ={setQ}
      ile={miejsca.length}
      wiecej={wynik.wiecej}
      nr={nr}
      czeka={wynik.q !== co}
      onIdz={(o) => miejsca.length && setNr((n) => (n + o + miejsca.length) % miejsca.length)}
      onZamknij={() => {
        setOtwarte(false);
        wroc(wraca.current);
      }}
      dopisek={wynik.dopisek}
    />
  );
  return { otwarte, pasek, q: wynik.q, miejsca, nr, setNr };
}
