/*
 * Sekcja „Wiedza” w kolumnie ikon: wszystko, co Kamil wie o Tobie, zespole i firmie, w jednym miejscu.
 * Pamięć, ustalenia, listy, umiejętności, firma i cennik oraz źródła wiedzy (Obsidian, Notion, Confluence, bazy danych).
 * Strony mają identyfikatory ze starych Ustawień (`StronaUst`), więc dawne odnośniki (`idz('pamiec')`, wyszukiwarka,
 * menu profilu) trafiają tutaj: Aplikacja.tsx pyta `stronaWiedzy()`, do której sekcji prowadzi odnośnik.
 */
import type { ReactNode } from 'react';
import { Baza, Brain, Receipt, Rozdzka, Tabela, Uscisk } from '../ui/ikony';
import { T } from '../i18n';
import { UstStrona } from './czesci';
import { naZywo, Personalizacja, type StronaUst, type UstCtx } from './Ustawienia';
import { FirmaKamila, PamiecKamila } from './WiedzaKamila';
import { Umiejetnosci } from './Umiejetnosci';
import { Listy } from './Listy';
import { WiedzaIDane } from './WiedzaIDane';

const t = T.wiedzaKamila.sekcja;

export type StronaWiedzy = Extract<StronaUst, 'pamiec' | 'ustalenia' | 'listy' | 'instrukcje' | 'firma' | 'wiedza'>;

/** Ikona sekcji w kolumnie ikon. */
export const IKONA_WIEDZY = <Brain size={20} />;

type PozWiedzy ={ id: StronaWiedzy; nazwa: string; krotko: string; opis: string; slowa: string; ikona: ReactNode };

/** Spis w panelu obok kolumny ikon (i trafienia w wyszukiwarce). */
export const WIEDZA_NAV: PozWiedzy[] = [
  { id: 'pamiec', ...t.strony.pamiec, ikona: <Brain size={18} /> },
  { id: 'ustalenia', ...t.strony.ustalenia, ikona: <Uscisk size={18} /> },
  { id: 'listy', ...t.strony.listy, ikona: <Tabela size={18} /> },
  { id: 'instrukcje', ...t.strony.instrukcje, ikona: <Rozdzka size={18} /> },
  { id: 'firma', ...t.strony.firma, ikona: <Receipt size={18} /> },
  { id: 'wiedza', ...t.strony.wiedza, ikona: <Baza size={18} /> },
];

/** Strona Wiedzy, do której prowadzi odnośnik do Ustawień; null, gdy ta strona zostaje w Ustawieniach. */
export function stronaWiedzy(s: StronaUst): StronaWiedzy | null {
  // Dawna „Personalizacja i pamięć” to dziś po prostu Pamięć.
  if (s === 'personalizacja') return 'pamiec';
  return WIEDZA_NAV.find((p) => p.id === s)?.id ?? null;
}

export function WiedzaNav({ strona, onStrona }: { strona: StronaWiedzy; onStrona: (s: StronaWiedzy) => void }) {
  return (
    <nav className="ka-side-scroll" aria-label={t.spis}>
      <ul>
        {WIEDZA_NAV.map((p) => (
          <li key={p.id}>
            <button type="button" className={`ka-chat is-two${strona === p.id ? ' is-on' : ''}`} aria-current={strona === p.id ? 'page' : undefined} onClick={() => onStrona(p.id)}>
              <span className="ka-chat-st">{p.ikona}</span>
              <span>
                <b>{p.nazwa}</b>
                <small>{p.krotko}</small>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}

export function WiedzaStrona({ strona, c, lista }: { strona: StronaWiedzy; c: UstCtx; lista?: number | null }) {
  const poz = WIEDZA_NAV.find((p) => p.id === strona) ?? WIEDZA_NAV[0];
  const toast = c.toast;
  // Podgląd bez prawdziwego Kamila: przykładowa pamięć, styl i instrukcje (jak dawniej w „Personalizacji”).
  if (poz.id === 'pamiec' && !naZywo()) return <Personalizacja c={c} />;
  // Otwarta lista ma własny tytuł i szerszą stronę.
  if (poz.id === 'listy') return <Listy lista={lista} toast={toast} zacznij={c.zacznij} tytul={poz.nazwa} opis={poz.opis} />;
  return (
    // Każda strona od nowa (z przewijaniem na górze), także między trzema widokami pamięci.
    <UstStrona key={poz.id} tytul={poz.nazwa} opis={poz.opis}>
      {poz.id === 'pamiec' && <PamiecKamila toast={toast} widok="pamiec" />}
      {poz.id === 'ustalenia' && <PamiecKamila toast={toast} widok="ustalenia" />}
      {poz.id === 'instrukcje' && <Umiejetnosci toast={toast} zacznij={c.zacznij} pokazKamilowi={c.pokazKamilowi} />}
      {poz.id === 'firma' && <FirmaKamila toast={toast} />}
      {poz.id === 'wiedza' && <WiedzaIDane toast={(tekst) => toast(tekst)} />}
    </UstStrona>
  );
}
