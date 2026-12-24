/* Drobne klocki onboardingu: ruch, opóźnienia, stan łączenia, okno zgody. */
import { useEffect, useRef, useState, type MouseEvent } from 'react';
import { przyciskOstatniegoMenu } from '../ui/klawiatura';
import { Check, Lock, X } from '@phosphor-icons/react';
import { T } from '../i18n';

/** Ruch wyłączony przy ograniczonym ruchu, chyba że adres ma ?ruch (przeglądarka testowa). */
export function useMotion() {
  const [ok] = useState(() => {
    if (typeof window === 'undefined') return false;
    if (document.documentElement.classList.contains('force-motion')) return true;
    return !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  });
  return ok;
}

/** Opóźnienie, które znika razem z komponentem. Przy wyłączonym ruchu skraca się do zera. */
export function useLater() {
  const timers = useRef<number[]>([]);
  const motion = useMotion();
  useEffect(() => () => timers.current.forEach(clearTimeout), []);
  return (fn: () => void, ms: number) => {
    timers.current.push(window.setTimeout(fn, motion ? ms : 0));
  };
}

/* Otwarte okna, od najstarszego. Escape i Tab obsługuje tylko to na wierzchu. */
const okna: symbol[] = [];

/** Czy jakieś okno jest otwarte (wtedy skróty aplikacji milczą). */
export const oknoOtwarte = () => okna.length > 0;

/** Pełny ekran nad aplikacją liczy się jak okno: jej skróty milczą, a Escape i Tab nie sterują tym, co pod spodem. */
export function useWarstwa() {
  useEffect(() => {
    const id = Symbol('warstwa');
    okna.push(id);
    return () => void okna.splice(okna.indexOf(id), 1);
  }, []);
}

/**
 * Wspólne zachowanie okien: fokus wchodzi do środka i nie ucieka Tabem, Escape zamyka (najpierw otwarte menu w oknie),
 * a po zamknięciu fokus wraca tam, skąd okno otwarto.
 */
export function useOkno<T extends HTMLElement = HTMLDivElement>(onClose: () => void, start?: { current: HTMLElement | null }) {
  const ref = useRef<T>(null);
  const zamknij = useRef(onClose);
  useEffect(() => {
    zamknij.current = onClose;
  });
  useEffect(() => {
    const id = Symbol('okno');
    okna.push(id);
    // Skąd otwarto okno. Gdy z pozycji menu (np. „Więcej › Udostępnij”), wracamy na przycisk tego menu.
    const aktywny = document.activeElement as HTMLElement | null;
    const skad = !aktywny || aktywny === document.body || aktywny.closest('[role="menu"]') ? (przyciskOstatniegoMenu() ?? aktywny) : aktywny;
    if (start?.current) start.current.focus();
    else if (!ref.current?.contains(document.activeElement)) ref.current?.focus();
    const klawisz = (e: KeyboardEvent) => {
      const el = ref.current;
      if (okna[okna.length - 1] !== id || !el) return;
      if (e.key === 'Escape') {
        if (el.querySelector('.km')) return; // otwarte menu w oknie zamyka się samo
        e.preventDefault();
        zamknij.current();
        return;
      }
      if (e.key !== 'Tab') return;
      const f = [...el.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])')].filter((x) => x.offsetParent !== null);
      if (!f.length) return e.preventDefault();
      const [pierwszy, ostatni] = [f[0], f[f.length - 1]];
      if (e.shiftKey && (document.activeElement === pierwszy || document.activeElement === el)) {
        e.preventDefault();
        ostatni.focus();
      } else if (!e.shiftKey && document.activeElement === ostatni) {
        e.preventDefault();
        pierwszy.focus();
      }
    };
    document.addEventListener('keydown', klawisz);
    return () => {
      document.removeEventListener('keydown', klawisz);
      okna.splice(okna.indexOf(id), 1);
      if (skad?.isConnected) skad.focus();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return ref;
}

/** Klik w tło zamyka okno, ale tylko gdy i wciśnięcie, i puszczenie były na tle (zaznaczanie tekstu nie zamyka). */
export function tloZamyka(onClose: () => void) {
  let naTle = false;
  return {
    onMouseDown: (e: MouseEvent) => {
      naTle = e.target === e.currentTarget;
    },
    onMouseUp: (e: MouseEvent) => {
      if (naTle && e.target === e.currentTarget) onClose();
      naTle = false;
    },
  };
}

/** Okno zgody, takie jak otworzy Slack albo Microsoft. W makiecie rysujemy je sami. */
export function Consent({
  host,
  title,
  items,
  onAllow,
  onClose,
}: {
  host: string;
  title: string;
  items: string[];
  onAllow: () => void;
  onClose: () => void;
}) {
  const allow = useRef<HTMLButtonElement>(null);
  const ref = useOkno(onClose, allow);
  return (
    <div className="ob-modal" {...tloZamyka(onClose)}>
      <div className="ob-popup" role="dialog" aria-modal="true" aria-labelledby="ob-popup-title" ref={ref} tabIndex={-1}>
        <div className="ob-popup-bar">
          <Lock size={12} weight="bold" />
          {host}
          <button type="button" className="ob-popup-x" onClick={onClose} aria-label={T.wspolne.zamknij}>
            <X size={14} />
          </button>
        </div>
        <div className="ob-popup-body">
          <h2 id="ob-popup-title">{title}</h2>
          <p className="ob-popup-lead">{T.polaczKonto.bedzieMogl}</p>
          <ul className="ob-popup-list">
            {items.map((t) => (
              <li key={t}>
                <Check size={14} weight="bold" />
                {t}
              </li>
            ))}
          </ul>
          <div className="ob-popup-actions">
            <button type="button" className="ok-ghost is-line" onClick={onClose}>
              {T.wspolne.anuluj}
            </button>
            <button type="button" className="ok-save is-small" ref={allow} onClick={onAllow}>
              {T.polaczKonto.zezwol}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
