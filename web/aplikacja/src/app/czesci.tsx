/*
 * Wspólne klocki aplikacji: menu podręczne, lista wyboru, przełącznik, wiersze ustawień.
 * Wzór: menu i ustawienia ChatGPT (wiersz: nazwa i opis po lewej, kontrolka po prawej, linia między wierszami).
 */
import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { Check, W_dol } from '../ui/ikony';

/** Zamyka coś po kliknięciu obok albo Escape. Zwraca ref na element, w którym klik nie zamyka. */
export function useZamykanie<T extends HTMLElement = HTMLDivElement>(otwarte: boolean, zamknij: () => void): RefObject<T | null> {
  const ref = useRef<T>(null);
  useEffect(() => {
    if (!otwarte) return;
    const klik = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) zamknij();
    };
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && zamknij();
    document.addEventListener('mousedown', klik);
    document.addEventListener('keydown', esc);
    return () => {
      document.removeEventListener('mousedown', klik);
      document.removeEventListener('keydown', esc);
    };
  }, [otwarte, zamknij]);
  return ref;
}

/** Pozycja menu: ikona, nazwa, opcjonalny opis pod spodem i coś po prawej (skrót, strzałka, znacznik). */
export function MenuPoz({
  ikona,
  nazwa,
  opis,
  prawa,
  onClick,
  wybrane,
  niebezpieczne,
  rola = 'menuitem',
}: {
  ikona?: ReactNode;
  nazwa: ReactNode;
  opis?: ReactNode;
  prawa?: ReactNode;
  onClick?: () => void;
  wybrane?: boolean;
  niebezpieczne?: boolean;
  rola?: 'menuitem' | 'menuitemradio' | 'option';
}) {
  return (
    <button
      type="button"
      role={rola}
      aria-checked={rola === 'menuitemradio' ? !!wybrane : undefined}
      aria-selected={rola === 'option' ? !!wybrane : undefined}
      className={`km-i${opis ? ' has-desc' : ''}${niebezpieczne ? ' is-danger' : ''}`}
      onClick={onClick}
    >
      {ikona && <span className="km-ic">{ikona}</span>}
      <span className="km-txt">
        <b>{nazwa}</b>
        {opis && <small>{opis}</small>}
      </span>
      {prawa ?? (wybrane ? <Check size={16} className="km-ok" /> : null)}
    </button>
  );
}

export function MenuSep() {
  return <hr className="km-sep" />;
}

export function MenuNaglowek({ children }: { children: ReactNode }) {
  return <p className="km-h">{children}</p>;
}

export type Opcja<T extends string> = { id: T; nazwa: string; opis?: string };

/** Lista wyboru jak w ustawieniach ChatGPT: przycisk z wartością i strzałką, menu pod spodem. */
export function Wybor<T extends string>({ wartosc, opcje, onZmien, etykieta }: { wartosc: T; opcje: Opcja<T>[]; onZmien: (v: T) => void; etykieta: string }) {
  const [otwarte, setOtwarte] = useState(false);
  const ref = useZamykanie(otwarte, () => setOtwarte(false));
  const teraz = opcje.find((o) => o.id === wartosc);
  return (
    <div className="ks-wybor" ref={ref}>
      <button type="button" className="ks-select" aria-haspopup="listbox" aria-expanded={otwarte} aria-label={`${etykieta}: ${teraz?.nazwa ?? ''}`} onClick={() => setOtwarte(!otwarte)}>
        {teraz?.nazwa}
        <W_dol size={16} />
      </button>
      {otwarte && (
        <div className="km is-down is-right" role="listbox" aria-label={etykieta}>
          {opcje.map((o) => (
            <MenuPoz
              key={o.id}
              rola="option"
              nazwa={o.nazwa}
              opis={o.opis}
              wybrane={o.id === wartosc}
              onClick={() => {
                onZmien(o.id);
                setOtwarte(false);
              }}
            />
          ))}
        </div>
      )}
    </div>
  );
}

export function Przelacznik({ wl, onZmien, etykieta }: { wl: boolean; onZmien: (v: boolean) => void; etykieta: string }) {
  return (
    <button type="button" role="switch" aria-checked={wl} aria-label={etykieta} className="ka-switch" onClick={() => onZmien(!wl)}>
      <i />
    </button>
  );
}

export function Segmenty<T extends string>({ wartosc, opcje, onZmien, etykieta }: { wartosc: T; opcje: { id: T; nazwa: ReactNode }[]; onZmien: (v: T) => void; etykieta: string }) {
  return (
    <span className="ka-seg" role="radiogroup" aria-label={etykieta}>
      {opcje.map((o) => (
        <button key={o.id} type="button" role="radio" aria-checked={wartosc === o.id} tabIndex={wartosc === o.id || !opcje.some((x) => x.id === wartosc) ? 0 : -1} onClick={() => onZmien(o.id)}>
          {o.nazwa}
        </button>
      ))}
    </span>
  );
}

/** Strona ustawień: tytuł, opis, grupy wierszy. Szerokość jak w ChatGPT. */
export function UstStrona({ tytul, opis, sciezka, children }: { tytul: ReactNode; opis?: ReactNode; sciezka?: ReactNode; children: ReactNode }) {
  return (
    <div className="ka-scroll">
      <section className="ks-page">
        {sciezka && <nav className="ks-crumb">{sciezka}</nav>}
        <h1>{tytul}</h1>
        {opis && <p className="ks-lead">{opis}</p>}
        {children}
      </section>
    </div>
  );
}

export function UstGrupa({ tytul, opis, children, akcja, id, cel }: { cel?: string; tytul?: ReactNode; opis?: ReactNode; children: ReactNode; akcja?: ReactNode; id?: string }) {
  return (
    <section className="ks-group" id={id} data-cel={cel} tabIndex={cel ? -1 : undefined}>
      {(tytul || akcja) && (
        <header className="ks-group-head">
          <span>
            {tytul && <h2>{tytul}</h2>}
            {opis && <p>{opis}</p>}
          </span>
          {akcja}
        </header>
      )}
      <div className="ks-rows">{children}</div>
    </section>
  );
}

export function UstWiersz({
  ikona,
  nazwa,
  opis,
  children,
  onClick,
  wciecie,
  menu,
}: {
  ikona?: ReactNode;
  nazwa: ReactNode;
  opis?: ReactNode;
  children?: ReactNode;
  onClick?: () => void;
  /** Wiersz podrzędny pod poprzednim (np. lista pod licznikiem). */
  wciecie?: boolean;
  /** „…” (MenuElementu) w wierszu, który sam jest przyciskiem: stoi obok niego, nie w środku. */
  menu?: ReactNode;
}) {
  const tresc = (
    <>
      {ikona && <span className="ks-row-ic">{ikona}</span>}
      <span className="ks-row-txt">
        <b>{nazwa}</b>
        {opis && <small>{opis}</small>}
      </span>
      {children && <span className="ks-row-ctl">{children}</span>}
    </>
  );
  const przycisk = (
    <button type="button" className="ks-row is-link" onClick={onClick}>
      {tresc}
    </button>
  );
  if (onClick && menu)
    return (
      <div className="ks-row-menu">
        {przycisk}
        {menu}
      </div>
    );
  return onClick ? (
    przycisk
  ) : (
    <div className={`ks-row${wciecie ? ' is-sub' : ''}`}>{tresc}</div>
  );
}
