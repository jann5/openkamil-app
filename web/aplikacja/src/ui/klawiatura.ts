/*
 * Wspólna obsługa klawiatury dla menu, list wyboru i grup opcji (wzorce WAI-ARIA):
 * - strzałki, Home i End przesuwają fokus po pozycjach; w grupie opcji (radiogroup) wybór idzie za fokusem;
 * - Enter, spacja albo strzałka w dół na przycisku menu otwiera je i stawia fokus na pierwszej pozycji;
 * - po zamknięciu menu (Escape albo wybór) fokus wraca na przycisk, z którego menu otwarto.
 * Jeden nasłuch na dokumencie w fazie przechwytywania (przed Reactem), więc działa w każdym menu bez zmian w komponentach.
 */

import { maKlawiszCmd } from './system.ts';

const KONTENER = '[role="menu"],[role="listbox"],[role="radiogroup"]';
const POZYCJE: Record<string, string> = {
  menu: '[role="menuitem"],[role="menuitemradio"],[role="menuitemcheckbox"]',
  listbox: '[role="option"]',
  radiogroup: '[role="radio"]',
};

function pozycje(kontener: Element): HTMLElement[] {
  const rola = kontener.getAttribute('role') ?? '';
  return [...kontener.querySelectorAll<HTMLElement>(POZYCJE[rola] ?? '')].filter(
    (el) => el.closest(KONTENER) === kontener && !el.hasAttribute('disabled') && el.getAttribute('aria-disabled') !== 'true',
  );
}

/** Menu, które otwiera dany przycisk: aria-controls albo pierwsze menu obok przycisku. */
function menuPrzycisku(przycisk: HTMLElement): HTMLElement | null {
  const id = przycisk.getAttribute('aria-controls');
  if (id) return document.getElementById(id);
  return przycisk.parentElement?.querySelector<HTMLElement>(':scope > [role="menu"], :scope > [role="listbox"]') ?? null;
}

function przyciskMenu(kontener: Element): HTMLElement | null {
  const zdalny = kontener.id && document.querySelector<HTMLElement>(`[aria-expanded="true"][aria-controls="${CSS.escape(kontener.id)}"]`);
  if (zdalny) return zdalny;
  return kontener.parentElement?.querySelector<HTMLElement>(':scope > [aria-haspopup][aria-expanded="true"]') ?? null;
}

/** Po zamknięciu menu fokus wraca na przycisk, jeśli nic innego go nie przejęło. */
function wrocFokus(przycisk: HTMLElement | null) {
  if (!przycisk) return;
  requestAnimationFrame(() => {
    const a = document.activeElement;
    if (a && a !== document.body && a.isConnected) return;
    if (!przycisk.isConnected) return;
    // Pozycja otworzyła podmenu w tym samym miejscu: fokus na jego pierwszą pozycję.
    const m = przycisk.getAttribute('aria-expanded') === 'true' ? menuPrzycisku(przycisk) : null;
    const p = m ? pozycje(m) : [];
    (p[0] ?? przycisk).focus();
  });
}

/** Spacja klika dopiero przy puszczeniu klawisza, więc menu może pojawić się kilka klatek później. */
function pierwszaPozycja(przycisk: HTMLElement, ostatnia = false, proby = 20) {
  requestAnimationFrame(() => {
    const m = menuPrzycisku(przycisk);
    if (!m) {
      if (proby > 0) pierwszaPozycja(przycisk, ostatnia, proby - 1);
      return;
    }
    const p = pozycje(m);
    const wybrana = p.find((el) => el.getAttribute('aria-checked') === 'true' || el.getAttribute('aria-selected') === 'true');
    (wybrana ?? (ostatnia ? p[p.length - 1] : p[0]))?.focus();
  });
}

let wlaczone = false;

/** Przycisk menu, z którego ostatnio coś wybrano. Okno otwarte z pozycji menu oddaje fokus właśnie tu, bo pozycji już nie ma. */
let ostatniPrzycisk: { el: HTMLElement; kiedy: number } | null = null;
export function przyciskOstatniegoMenu(): HTMLElement | null {
  if (!ostatniPrzycisk || Date.now() - ostatniPrzycisk.kiedy > 1500 || !ostatniPrzycisk.el.isConnected) return null;
  return ostatniPrzycisk.el;
}

/** Wybór z menu bez widocznego przycisku (prawy przycisk myszy): fokus wraca tam, gdzie był przed otwarciem. */
export function poWyborzeZMenu(el: HTMLElement | null) {
  if (!el) return;
  ostatniPrzycisk = { el, kiedy: Date.now() };
  wrocFokus(el);
}

export function wlaczKlawiature() {
  if (wlaczone || typeof document === 'undefined') return;
  wlaczone = true;

  document.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
    const cel = e.target as HTMLElement | null;
    if (!cel || !(cel instanceof HTMLElement)) return;
    if (cel.matches('input:not([type="radio"]),textarea,select,[contenteditable="true"]')) return;

    // Przycisk otwierający menu.
    if (cel.matches('[aria-haspopup="menu"],[aria-haspopup="listbox"]')) {
      const otwarte = cel.getAttribute('aria-expanded') === 'true';
      if (e.key === 'Enter' || e.key === ' ') {
        if (!otwarte) pierwszaPozycja(cel);
        return; // klik zrobi resztę
      }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!otwarte) cel.click();
        pierwszaPozycja(cel, e.key === 'ArrowUp');
        return;
      }
    }

    const kontener = cel.closest(KONTENER);
    if (!kontener) return;
    const rola = kontener.getAttribute('role');

    if (e.key === 'Escape' && rola !== 'radiogroup') {
      wrocFokus(przyciskMenu(kontener));
      return;
    }
    if (e.key === 'Tab' && rola !== 'radiogroup') {
      // Tab z menu zamyka je po cichu; nie zatrzymujemy fokusu.
      return;
    }

    const lista = pozycje(kontener);
    const i = lista.indexOf(cel);
    // Menu otwarte myszą ma fokus na sobie, a nie na pozycji: strzałka wchodzi na listę.
    const naMenu = i < 0 && cel === kontener;
    if ((i < 0 && !naMenu) || !lista.length) return;

    const poziomo = rola === 'radiogroup';
    const dalej = e.key === 'ArrowDown' || (poziomo && e.key === 'ArrowRight');
    const wstecz = e.key === 'ArrowUp' || (poziomo && e.key === 'ArrowLeft');
    let nowy = -1;
    if (dalej) nowy = (i + 1) % lista.length;
    else if (wstecz) nowy = naMenu ? lista.length - 1 : (i - 1 + lista.length) % lista.length;
    else if (e.key === 'Home') nowy = 0;
    else if (e.key === 'End') nowy = lista.length - 1;
    if (nowy < 0) return;

    e.preventDefault();
    const el = lista[nowy];
    el.focus();
    if (rola === 'radiogroup') el.click();
  }, true);

  // Wybór pozycji zamyka menu: fokus wraca na przycisk zamiast przepadać.
  document.addEventListener(
    'click',
    (e) => {
      const cel = e.target as HTMLElement | null;
      const poz = cel?.closest?.('[role="menuitem"],[role="menuitemradio"],[role="option"]');
      const kontener = poz?.closest('[role="menu"],[role="listbox"]');
      if (!kontener) return;
      const p = przyciskMenu(kontener);
      if (p) ostatniPrzycisk = { el: p, kiedy: Date.now() };
      wrocFokus(p);
    },
    true,
  );
}

/** Klawisz skrótów do pokazania: ⌘ na Macu i iPadzie, Ctrl na Windows i Linuksie (skróty i tak przyjmują oba). */
export const MOD = typeof navigator !== 'undefined' && maKlawiszCmd(navigator) ? '⌘' : 'Ctrl';
/** Skrót do wyświetlenia, np. skrot('K') → „⌘K” albo „Ctrl+K”. */
export const skrot = (...klawisze: string[]) => (MOD === '⌘' ? `⌘${klawisze.join('')}` : ['Ctrl', ...klawisze.map((k) => (k === '⇧' ? 'Shift' : k))].join('+'));
