/*
 * Menu elementu (rozmowy, projektu, wiadomości, pliku…): jeden spis czynności, trzy wejścia.
 * „…” przy elemencie, prawy przycisk myszy (także Shift+F10) i długie przytrzymanie na telefonie pokazują to samo.
 *
 *   <li className="ka-item">
 *     …
 *     <MenuElementu etykieta="Więcej: Umowa" pozycje={() => [
 *       { id: 'przypnij', nazwa: 'Przypnij', ikona: <Pin size={16} />, onClick: przypnij },
 *       mozna && { id: 'przenies', nazwa: 'Przenieś do', podmenu: [...] },
 *       { id: 'usun', nazwa: 'Usuń', niebezpieczne: true, onClick: usunZCofnij },
 *     ]} />
 *   </li>
 *
 * Obszar prawego przycisku to rodzic menu; inny podaje `obszar`. Układ, „Więcej” i usuwanie na dole: menuLogika.ts.
 */
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent as Klawisz, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { T } from '../i18n';
import { CaretRight, Kropki } from '../ui/ikony';
import { poWyborzeZMenu } from '../ui/klawiatura';
import { MenuNaglowek, MenuPoz, MenuSep } from './czesci';
import { polozenie, ulozMenu, wejdz, type Kotwica, type ListaMenu } from './menuLogika';

const DLUGO = 500; // ms przytrzymania palca
const DRGNIECIE = 10; // px, o tyle palec może się przesunąć

/** Tu zostaje menu systemu: wklejanie w polu, kopiowanie adresu odnośnika. */
const SYSTEMOWE = 'input,textarea,select,[contenteditable]:not([contenteditable="false"]),a[href]';

export function MenuElementu({
  etykieta,
  pozycje,
  obszar,
  przycisk = true,
  zaznaczenie = false,
  klasa = 'ka-item-more',
  naOtwarcie,
}: {
  /** Nazwa dla czytnika ekranu i podpowiedź, np. „Więcej: Umowa z drukarnią”. */
  etykieta: string;
  /** Spis czynności, czytany dopiero przy otwartym menu. */
  pozycje: () => ListaMenu;
  /** Gdzie działa prawy przycisk: selektor najbliższego rodzica albo ref. Domyślnie rodzic. */
  obszar?: string | RefObject<HTMLElement | null>;
  /** Bez widocznego „…” (te same czynności muszą być wtedy dostępne inaczej). */
  przycisk?: boolean;
  /** Menu zaznaczonego tekstu: otwiera się tylko na zaznaczeniu, a zwykłe menu mu wtedy ustępuje. */
  zaznaczenie?: boolean;
  klasa?: string;
  /** Chwila otwarcia, np. żeby zapamiętać zaznaczenie albo doczytać podmenu. */
  naOtwarcie?: () => void;
}) {
  const id = useId();
  const [kotwica, setKotwica] = useState<Kotwica | null>(null);
  const [sciezka, setSciezka] = useState<string[]>([]);
  const korzen = useRef<HTMLSpanElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const powrot = useRef<HTMLElement | null>(null);
  const zKlawiatury = useRef(false);
  const palec = useRef(false); // palec, który otworzył menu, jeszcze leży na ekranie
  const otwarte = !!kotwica;
  const jest = useRef(false);
  jest.current = otwarte;
  const przed = useRef(naOtwarcie);
  przed.current = naOtwarcie;

  const dajObszar = useCallback(
    () => (typeof obszar === 'string' ? korzen.current?.closest<HTMLElement>(obszar) : obszar ? obszar.current : korzen.current?.parentElement) ?? null,
    [obszar],
  );
  const otworz = useCallback((k: Kotwica, klawiatura: boolean) => {
    const a = document.activeElement;
    powrot.current = korzen.current?.querySelector('button') ?? (a instanceof HTMLElement && a !== document.body ? a : null);
    zKlawiatury.current = klawiatura;
    setSciezka([]);
    przed.current?.();
    setKotwica(k);
  }, []);
  const zamknij = useCallback((oddajFokus = false) => {
    setKotwica(null);
    if (oddajFokus) powrot.current?.focus({ preventScroll: true });
  }, []);

  // Trzy wejścia na obszarze elementu: prawy przycisk, klawiatura, długie przytrzymanie.
  useEffect(() => {
    const el = dajObszar();
    if (!el) return;
    let bylo = false; // zaznaczenie sprzed kliknięcia: Mac sam zaznacza słowo pod prawym przyciskiem
    let zegar = 0;
    let start: Touch | null = null;
    const zaznaczone = (cel: Node) => {
      const s = document.getSelection();
      return !!s && !s.isCollapsed && !!s.toString().trim() && s.containsNode(cel, true) && el.contains(s.anchorNode);
    };
    const moje = (e: Event) => !e.defaultPrevented && e.target instanceof Element && !e.target.closest(SYSTEMOWE);
    const naWcisniecie = (e: PointerEvent) => {
      bylo = e.target instanceof Node && zaznaczone(e.target);
    };
    const naMenu = (e: MouseEvent) => {
      if (!moje(e)) return;
      const mysz = e.button === 2 || e.ctrlKey;
      if (jest.current && (!mysz || palec.current)) return e.preventDefault(); // Android i Windows zgłaszają to samo drugi raz
      if (bylo !== zaznaczenie) return;
      window.clearTimeout(zegar);
      e.preventDefault();
      if (!zaznaczenie) document.getSelection()?.removeAllRanges();
      palec.current = !!start;
      const zMyszy = e.clientX || e.clientY;
      otworz(zMyszy ? { x: e.clientX, y: e.clientY } : (e.target as Element).getBoundingClientRect(), !zMyszy);
    };
    const naKlawisz = (e: KeyboardEvent) => {
      if (e.key !== 'ContextMenu' && !(e.key === 'F10' && e.shiftKey)) return;
      if (!moje(e) || zaznaczone(el) !== zaznaczenie) return;
      e.preventDefault();
      otworz((e.target as Element).getBoundingClientRect(), true);
    };
    const pusc = () => {
      window.clearTimeout(zegar);
      start = null;
    };
    const naDotyk = (e: TouchEvent) => {
      pusc();
      if (zaznaczenie || e.touches.length !== 1 || !moje(e)) return;
      const t = e.touches[0];
      start = t;
      zegar = window.setTimeout(() => {
        palec.current = true;
        otworz({ x: t.clientX, y: t.clientY }, false);
      }, DLUGO);
    };
    const naRuch = (e: TouchEvent) => {
      const t = e.touches[0];
      if (start && !palec.current && Math.hypot(t.clientX - start.clientX, t.clientY - start.clientY) > DRGNIECIE) pusc();
    };
    const naKoniec = (e: TouchEvent) => {
      pusc();
      if (!palec.current) return;
      palec.current = false;
      if (e.cancelable) e.preventDefault(); // puszczenie palca nie klika w to, co jest pod nim
    };
    el.addEventListener('pointerdown', naWcisniecie, true);
    el.addEventListener('contextmenu', naMenu);
    el.addEventListener('keydown', naKlawisz);
    el.addEventListener('touchstart', naDotyk, { passive: true });
    el.addEventListener('touchmove', naRuch, { passive: true });
    el.addEventListener('touchend', naKoniec);
    el.addEventListener('touchcancel', naKoniec);
    return () => {
      window.clearTimeout(zegar);
      el.removeEventListener('pointerdown', naWcisniecie, true);
      el.removeEventListener('contextmenu', naMenu);
      el.removeEventListener('keydown', naKlawisz);
      el.removeEventListener('touchstart', naDotyk);
      el.removeEventListener('touchmove', naRuch);
      el.removeEventListener('touchend', naKoniec);
      el.removeEventListener('touchcancel', naKoniec);
    };
  }, [dajObszar, otworz, zaznaczenie]);

  // Klik obok, przewijanie, zmiana okna i Escape zamykają menu.
  useEffect(() => {
    if (!otwarte) return;
    const el = dajObszar();
    el?.setAttribute('data-menu-otwarte', '');
    const obok = (e: Event) => {
      const cel = e.target as Node;
      if (palec.current || menu.current?.contains(cel) || (e.type === 'mousedown' && korzen.current?.contains(cel))) return;
      zamknij();
    };
    const inne = () => zamknij();
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && zamknij(true);
    document.addEventListener('mousedown', obok);
    document.addEventListener('wheel', obok, { passive: true });
    document.addEventListener('touchmove', obok, { passive: true });
    document.addEventListener('keydown', esc);
    window.addEventListener('resize', inne);
    window.addEventListener('blur', inne);
    return () => {
      el?.removeAttribute('data-menu-otwarte');
      document.removeEventListener('mousedown', obok);
      document.removeEventListener('wheel', obok);
      document.removeEventListener('touchmove', obok);
      document.removeEventListener('keydown', esc);
      window.removeEventListener('resize', inne);
      window.removeEventListener('blur', inne);
    };
  }, [otwarte, dajObszar, zamknij]);

  const { tytul, lista } = otwarte ? wejdz(ulozMenu(pozycje(), T.aplikacja.menu.wiecej), sciezka) : { tytul: undefined, lista: [] };
  const klucz = sciezka.join('/');

  // Miejsce liczymy po narysowaniu, bo wysokość zależy od pozycji.
  useLayoutEffect(() => {
    const m = menu.current;
    if (!m || !kotwica) return;
    const p = polozenie(kotwica, { w: m.offsetWidth, h: m.offsetHeight }, { w: document.documentElement.clientWidth, h: window.innerHeight });
    const rama = m.offsetParent?.getBoundingClientRect(); // tylko gdy okno dialogowe jest przesunięte przez transform
    m.style.left = `${p.left - (rama?.left ?? 0)}px`;
    m.style.top = `${p.top - (rama?.top ?? 0)}px`;
  }, [kotwica, klucz, lista.length]);

  useEffect(() => {
    const m = menu.current;
    if (!m || !otwarte) return;
    const pierwsza = m.querySelector<HTMLElement>('[data-poz] [role=menuitem]') ?? m;
    (klucz || zKlawiatury.current ? pierwsza : m).focus({ preventScroll: true });
  }, [otwarte, klucz]);

  const wstecz = () => setSciezka((s) => s.slice(0, -1));
  const naKlawisz = (e: Klawisz<HTMLDivElement>) => {
    const poz = lista.find((x) => x !== '-' && x.id === (e.target as HTMLElement).closest<HTMLElement>('[data-poz]')?.dataset.poz);
    if (e.key === 'Tab') zamknij(true);
    else if (e.key === 'ArrowRight' && poz && poz !== '-' && poz.podmenu) setSciezka([...sciezka, poz.id]);
    else if (sciezka.length && (e.key === 'ArrowLeft' || e.key === 'Escape')) wstecz();
    else if (e.key === 'Escape') zamknij(true);
    else return;
    e.preventDefault();
    e.stopPropagation(); // Escape zamyka tylko menu, nie szufladę ani okno pod nim
  };

  return (
    <span className={`${klasa}${otwarte ? ' is-open' : ''}`} ref={korzen} hidden={!przycisk || undefined}>
      {przycisk && (
        <button
          type="button"
          className="ka-ib is-sm"
          aria-label={etykieta}
          aria-haspopup="menu"
          aria-expanded={otwarte}
          aria-controls={id}
          onClick={(e) => (otwarte ? zamknij() : otworz(e.currentTarget.getBoundingClientRect(), e.detail === 0))}
        >
          <Kropki size={16} />
        </button>
      )}
      {otwarte &&
        createPortal(
          <div id={id} ref={menu} className="km is-fixed" role="menu" aria-label={tytul ?? etykieta} tabIndex={-1} onKeyDown={naKlawisz} onContextMenu={(e) => e.preventDefault()}>
            {tytul && (
              <>
                <MenuPoz ikona={<CaretRight size={16} style={{ transform: 'scaleX(-1)' }} />} nazwa={T.aplikacja.menu.wstecz} onClick={wstecz} />
                <MenuSep />
                <MenuNaglowek>{tytul}</MenuNaglowek>
              </>
            )}
            {lista.map((x, i) =>
              x === '-' ? (
                <MenuSep key={`-${i}`} />
              ) : (
                <div key={x.id} data-poz={x.id} role="none">
                  <MenuPoz
                    ikona={x.ikona ?? (x.podmenu ? <Kropki size={16} /> : undefined)}
                    nazwa={x.nazwa}
                    opis={x.opis}
                    wybrane={x.wybrane}
                    niebezpieczne={x.niebezpieczne}
                    prawa={x.podmenu ? <CaretRight size={14} /> : undefined}
                    onClick={() => {
                      if (x.podmenu) return setSciezka([...sciezka, x.id]);
                      poWyborzeZMenu(powrot.current);
                      zamknij();
                      x.onClick?.();
                    }}
                  />
                </div>
              ),
            )}
          </div>,
          korzen.current?.closest('[role=dialog]') ?? document.querySelector('.ka') ?? document.body,
        )}
    </span>
  );
}
