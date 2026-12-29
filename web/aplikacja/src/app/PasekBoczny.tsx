/*
 * Wąski pasek ikon po lewej: górne miejsca, „…” z pełną listą, a na dole komunikatory i telefon.
 * Prawy przycisk (Shift+F10, długie przytrzymanie) na każdej ikonie daje to samo menu co w reszcie aplikacji.
 * Kolejność i ukryte ikony pamięta to urządzenie (ukladPaska.ts). Ukrycie zdejmuje ikonę i niczego nie wyłącza.
 */
import { Children, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent as Klawisz, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { T } from '../i18n';
import { ArrowUp, Kropki, OkoZamkniete, Pin, Przywroc } from '../ui/ikony';
import { MenuSep } from './czesci';
import { zIkonami } from './ikonyMenu';
import { MenuElementu } from './MenuElementu';
import { polozenie, type ListaMenu } from './menuLogika';
import { czytajUklad, DOMYSLNY, KLUCZ_PASKA, pokaz, przesun, sasiad, ukryj, ulozMiejsca, zmieniony, zmiesc, type Grupa, type Uklad } from './ukladPaska';

const tp = T.aplikacja.pasek;

export type Miejsce = {
  id: string;
  grupa: Grupa;
  nazwa: string;
  ikona: ReactNode;
  otwarte: boolean;
  otworz: () => void;
  /** Znaczek na ikonie: ptaszek, plus, wykrzyknik, kropka. */
  znaczek?: ReactNode;
  /** Coś, czego nie wolno przegapić. Gdy ikony nie widać, znaczek przechodzi na „…”. */
  wazne?: { rodzaj: 'problem' | 'nowe'; opis: string };
  /** Czynności tego miejsca. Zaczynają się od „Otwórz”. */
  menu: () => ListaMenu;
  /** W niskim oknie najpierw schodzą ikony o wyższej wadze. */
  waga: number;
};

export type Pasek = { uklad: Uklad; zmien: (f: (u: Uklad) => Uklad) => void; zmieniony: boolean; przywroc: () => void };

function wczytaj(): Uklad {
  try {
    return czytajUklad(localStorage.getItem(KLUCZ_PASKA));
  } catch {
    return czytajUklad(null);
  }
}

export function useUkladPaska(toast: (t: string, cofnij?: () => void) => void): Pasek {
  const [uklad, setUklad] = useState(wczytaj);
  const teraz = useRef(uklad);
  const zmien = useCallback((f: (u: Uklad) => Uklad) => {
    const nowy = f(teraz.current);
    if (nowy === teraz.current) return;
    teraz.current = nowy;
    setUklad(nowy);
    try {
      localStorage.setItem(KLUCZ_PASKA, JSON.stringify(nowy));
    } catch {
      /* magazyn zablokowany: układ działa do zamknięcia okna */
    }
  }, []);
  const przywroc = useCallback(() => {
    const stary = teraz.current;
    zmien(() => ({ gora: [...DOMYSLNY.gora], dol: [...DOMYSLNY.dol], ukryte: [] }));
    toast(tp.przywrocono, () => zmien(() => stary));
  }, [toast, zmien]);
  return useMemo(() => ({ uklad, zmien, zmieniony: zmieniony(uklad), przywroc }), [uklad, zmien, przywroc]);
}

export const pozPrzywroc = (pasek: Pasek): ListaMenu => (pasek.zmieniony ? ['-', { id: 'domyslny', nazwa: tp.domyslny, ikona: <Przywroc size={16} />, onClick: pasek.przywroc }] : []);

/** Sama ikona; nazwa w etykiecie dla czytnika i w podpowiedzi po najechaniu. */
export function IkonaPaska({ nazwa, otwarte = false, onClick, children }: { nazwa: string; otwarte?: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" className={`ka-rail-btn${otwarte ? ' is-on' : ''}`} onClick={onClick} aria-current={otwarte ? 'page' : undefined} aria-label={nazwa} data-tip={nazwa}>
      {children}
    </button>
  );
}

/** Ikona paska z menu pod prawym przyciskiem. Menu stoi obok przycisku, bo klik w pozycję nie może kliknąć ikony. */
export function ZMenu({ nazwa, menu, id, children }: { nazwa: string; menu: () => ListaMenu; id?: string; children: ReactNode }) {
  return (
    <span className="ka-rail-poz" data-miejsce={id}>
      {children}
      <MenuElementu przycisk={false} etykieta={T.aplikacja.menuZlecenia.wiecej(nazwa)} pozycje={() => zIkonami(menu())} />
    </span>
  );
}

const znak = (rodzaj?: 'problem' | 'nowe') => rodzaj && <i className={rodzaj === 'problem' ? 'ka-rail-uwaga' : 'ka-rail-nowy'} aria-hidden="true" />;
const opisane = (m: Miejsce) => (m.wazne ? `${m.nazwa}: ${m.wazne.opis}` : m.nazwa);

export function PasekBoczny({ pasek, miejsca, logo, toast, children }: { pasek: Pasek; miejsca: Miejsce[]; logo: ReactNode; toast: (t: string, cofnij?: () => void) => void; children: ReactNode }) {
  const { uklad, zmien } = pasek;
  const nav = useRef<HTMLElement>(null);
  const [miejsc, setMiejsc] = useState(99);
  const stalych = Children.toArray(children).length;

  // Ile ikon się mieści: wysokość paska bez logo, „…”, ustawień i profilu. Te zostają zawsze.
  const zmierz = useCallback(() => {
    const el = nav.current;
    if (!el?.clientHeight) return;
    const styl = getComputedStyle(el);
    const odstep = parseFloat(styl.rowGap) || 0;
    let zajete = parseFloat(styl.paddingTop) + parseFloat(styl.paddingBottom);
    let ikona = 40;
    for (const d of el.children) {
      if (!(d instanceof HTMLElement) || d.dataset.miejsce) continue;
      zajete += odstep;
      if (d.classList.contains('ka-rail-gap')) continue;
      const s = getComputedStyle(d);
      zajete += d.offsetHeight + parseFloat(s.marginTop) + parseFloat(s.marginBottom);
      if (d.dataset.wiecej !== undefined) ikona = d.offsetHeight;
    }
    setMiejsc(Math.max(0, Math.floor((el.clientHeight - zajete + odstep) / (ikona + odstep))));
  }, []);
  useLayoutEffect(zmierz, [zmierz, stalych]);
  useEffect(() => {
    const o = new ResizeObserver(zmierz);
    if (nav.current) o.observe(nav.current);
    return () => o.disconnect();
  }, [zmierz]);

  const gora = ulozMiejsca(miejsca.filter((m) => m.grupa === 'gora'), uklad.gora);
  const dol = ulozMiejsca(miejsca.filter((m) => m.grupa === 'dol'), uklad.dol);
  const przypiete = (m: Miejsce) => !uklad.ukryte.includes(m.id);
  const naPasku = zmiesc([...gora, ...dol].filter(przypiete), miejsc);
  const widac = (m: Miejsce) => naPasku.includes(m.id);

  // Ikona, na której był fokus, zniknęła albo zmieniła miejsce: fokus przechodzi na nią lub na „…”, nie na początek strony.
  const zFokusem = (id: string) =>
    requestAnimationFrame(() => {
      if (document.activeElement && document.activeElement !== document.body) return;
      const el = nav.current;
      (el?.querySelector<HTMLElement>(`[data-miejsce="${id}"] button`) ?? el?.querySelector<HTMLElement>('[data-wiecej] button'))?.focus({ preventScroll: true });
    });
  const schowaj = (m: Miejsce) => {
    zmien((u) => ukryj(u, m.id));
    toast(tp.ukryto(m.nazwa), () => zmien((u) => pokaz(u, m.id)));
    zFokusem(m.id);
  };
  const przestaw = (m: Miejsce, o: -1 | 1) => {
    if (!sasiad(uklad, m.id, o, naPasku)) return undefined;
    return () => {
      zmien((u) => przesun(u, m.id, o, naPasku));
      zFokusem(m.id);
    };
  };

  const ikona = (m: Miejsce) => (
    <ZMenu
      key={m.id}
      id={m.id}
      nazwa={m.nazwa}
      menu={() => [
        ...m.menu(),
        '-',
        { id: 'wyzej', nazwa: tp.wyzej, ikona: <ArrowUp size={16} />, onClick: przestaw(m, -1) },
        { id: 'nizej', nazwa: tp.nizej, ikona: <ArrowUp size={16} style={{ transform: 'scaleY(-1)' }} />, onClick: przestaw(m, 1) },
        { id: 'ukryj', nazwa: tp.ukryj, ikona: <OkoZamkniete size={16} />, onClick: () => schowaj(m) },
        ...pozPrzywroc(pasek),
      ]}
    >
      <IkonaPaska nazwa={opisane(m)} otwarte={m.otwarte} onClick={m.otworz}>
        {m.ikona}
        {m.znaczek}
      </IkonaPaska>
    </ZMenu>
  );

  return (
    <nav className="ka-rail" aria-label={T.aplikacja.rail.aplikacja} ref={nav}>
      {logo}
      {gora.filter(widac).map(ikona)}
      <WszystkieMiejsca pasek={pasek} gora={gora} dol={dol} widac={widac} przypiete={przypiete} onUkryj={schowaj} />
      <span className="ka-rail-gap" />
      {dol.filter(widac).map(ikona)}
      {children}
    </nav>
  );
}

/** „…”: wszystkie miejsca z nazwą. Klik w nazwę otwiera, pinezka pokazuje ikonę na pasku albo ją zdejmuje. */
function WszystkieMiejsca({ pasek, gora, dol, widac, przypiete, onUkryj }: { pasek: Pasek; gora: Miejsce[]; dol: Miejsce[]; widac: (m: Miejsce) => boolean; przypiete: (m: Miejsce) => boolean; onUkryj: (m: Miejsce) => void }) {
  const [otwarta, setOtwarta] = useState(false);
  const przycisk = useRef<HTMLButtonElement>(null);
  const lista = useRef<HTMLDivElement>(null);
  const zKlawiatury = useRef(false);

  const schowane = [...gora, ...dol].filter((m) => !widac(m));
  const wazne = schowane.filter((m) => m.wazne);
  const otwarte = schowane.find((m) => m.otwarte);
  const nazwa = [tp.wszystkie, otwarte && tp.otwarte(otwarte.nazwa), ...wazne.map(opisane)].filter(Boolean).join('. ');

  const otworz = (klawiatura: boolean) => {
    zKlawiatury.current = klawiatura;
    setOtwarta(true);
  };
  const zamknij = useCallback((oddajFokus = false) => {
    setOtwarta(false);
    if (oddajFokus) przycisk.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    if (!otwarta) return;
    const obok = (e: MouseEvent) => {
      const cel = e.target as Node;
      if (!lista.current?.contains(cel) && !przycisk.current?.contains(cel)) zamknij();
    };
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && zamknij(true);
    const inne = () => zamknij();
    document.addEventListener('mousedown', obok);
    document.addEventListener('keydown', esc);
    window.addEventListener('resize', inne);
    return () => {
      document.removeEventListener('mousedown', obok);
      document.removeEventListener('keydown', esc);
      window.removeEventListener('resize', inne);
    };
  }, [otwarta, zamknij]);

  useLayoutEffect(() => {
    const l = lista.current;
    const p = przycisk.current?.getBoundingClientRect();
    if (!otwarta || !l || !p) return;
    // Po pierwszej zmianie dochodzi wiersz „Przywróć”. Miejsce na niego jest od razu: lista nie skacze pod kursorem i nie wychodzi z okna.
    const wiersz = l.querySelector('[data-wiersz]')?.clientHeight ?? 0;
    const zapas = l.querySelector('[data-przywroc]') ? 0 : wiersz + 13;
    const m = polozenie({ x: p.right + 8, y: p.top }, { w: l.offsetWidth, h: l.offsetHeight + zapas }, { w: document.documentElement.clientWidth, h: window.innerHeight });
    l.style.left = `${m.left}px`;
    l.style.top = `${m.top}px`;
    l.style.maxHeight = `${window.innerHeight - m.top - 8}px`;
    (zKlawiatury.current ? l.querySelector<HTMLElement>('button') : l)?.focus({ preventScroll: true });
  }, [otwarta]);

  // Góra i dół chodzą po wierszach, prawo i lewo między nazwą a pinezką. Tab zostaje w liście, Escape ją zamyka.
  const naKlawisz = (e: Klawisz<HTMLDivElement>) => {
    const l = lista.current;
    if (!l) return;
    const przyciski = [...l.querySelectorAll<HTMLElement>('button')];
    const teraz = document.activeElement as HTMLElement;
    const wiersze = [...l.querySelectorAll<HTMLElement>('[data-wiersz]')];
    const w = wiersze.findIndex((x) => x.contains(teraz));
    const pinezka = teraz.matches('.ka-miejsce-pin');
    const wejdz = (i: number, pin: boolean) => {
      const b = wiersze[(i + wiersze.length) % wiersze.length].querySelectorAll<HTMLElement>('button');
      (pin && b[1] ? b[1] : b[0]).focus();
    };
    if (e.key === 'Escape') zamknij(true);
    else if (e.key === 'ArrowDown') wejdz(w + 1, pinezka);
    else if (e.key === 'ArrowUp') wejdz(w < 0 ? -1 : w - 1, pinezka);
    else if (e.key === 'Home') wejdz(0, pinezka);
    else if (e.key === 'End') wejdz(-1, pinezka);
    else if (e.key === 'ArrowRight' && w >= 0) wejdz(w, true);
    else if (e.key === 'ArrowLeft' && w >= 0) wejdz(w, false);
    else if (e.key === 'Tab') przyciski[(przyciski.indexOf(teraz) + (e.shiftKey ? (teraz === l ? 0 : -1) : 1) + przyciski.length) % przyciski.length].focus();
    else return;
    e.preventDefault();
    e.stopPropagation(); // Escape zamyka tylko listę, nie szufladę pod nią
  };

  const wiersz = (m: Miejsce) => {
    const jest = przypiete(m);
    const opis = m.wazne?.opis ?? (jest && !widac(m) ? tp.brakMiejsca : undefined);
    return (
      <li key={m.id} className="ka-miejsce" data-wiersz>
        <button
          type="button"
          className={`ka-miejsce-nazwa${m.otwarte ? ' is-on' : ''}`}
          aria-current={m.otwarte ? 'page' : undefined}
          onClick={() => {
            zamknij(true);
            m.otworz();
          }}
        >
          <span className="ka-miejsce-ikona">
            {m.ikona}
            {m.znaczek}
          </span>
          <span>
            <b>{m.nazwa}</b>
            {opis && <small>{opis}</small>}
          </span>
        </button>
        <button
          type="button"
          className="ka-miejsce-pin"
          aria-pressed={jest}
          aria-label={tp.naPasku(m.nazwa)}
          title={jest ? tp.zdejmij : tp.pokaz}
          onClick={() => (jest ? onUkryj(m) : pasek.zmien((u) => pokaz(u, m.id)))}
        >
          <Pin size={16} weight={jest ? 'fill' : 'regular'} />
        </button>
      </li>
    );
  };

  return (
    <span className="ka-rail-poz" data-wiecej data-menu-otwarte={otwarta ? '' : undefined}>
      <button
        type="button"
        ref={przycisk}
        className={`ka-rail-btn${otwarte || otwarta ? ' is-on' : ''}`}
        aria-label={nazwa}
        aria-haspopup="dialog"
        aria-expanded={otwarta}
        data-tip={wazne.length ? wazne.map(opisane).join('. ') : tp.wszystkie}
        onClick={(e) => (otwarta ? zamknij() : otworz(e.detail === 0))}
        onContextMenu={(e) => {
          e.preventDefault();
          otworz(!e.clientX && !e.clientY);
        }}
      >
        <Kropki size={20} />
        {znak(wazne.some((m) => m.wazne?.rodzaj === 'problem') ? 'problem' : wazne[0]?.wazne?.rodzaj)}
      </button>
      {otwarta &&
        createPortal(
          <div ref={lista} className="km is-fixed ka-miejsca" role="dialog" aria-label={tp.wszystkie} tabIndex={-1} onKeyDown={naKlawisz} onContextMenu={(e) => e.preventDefault()}>
            <ul>{gora.map(wiersz)}</ul>
            {dol.length > 0 && <MenuSep />}
            {dol.length > 0 && <ul>{dol.map(wiersz)}</ul>}
            {pasek.zmieniony && (
              <>
                <MenuSep />
                <div data-wiersz data-przywroc>
                  <button
                    type="button"
                    className="ka-miejsce-nazwa"
                    onClick={() => {
                      zamknij(true);
                      pasek.przywroc();
                    }}
                  >
                    <span className="ka-miejsce-ikona">
                      <Przywroc size={18} />
                    </span>
                    <span>
                      <b>{tp.domyslny}</b>
                    </span>
                  </button>
                </div>
              </>
            )}
          </div>,
          document.querySelector('.ka') ?? document.body,
        )}
    </span>
  );
}
