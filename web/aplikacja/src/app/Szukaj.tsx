/*
 * Wyszukiwarka na cały ekran jak w ChatGPT: duże okno na środku, pole na górze, wyniki pod spodem.
 * Szuka w zleceniach (tytuł i treść), sekcjach okna, stałych zadaniach, plikach i ustawieniach. Strzałki i Enter działają z klawiatury.
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { ArrowsClockwise, FileText, GearSix, HardDrives, MagnifyingGlass, NotePencil, X } from '../ui/ikony';
import type { PlikBiblioteki } from './kontekst';
import { spisUst, type StronaUst } from './Ustawienia';
import { nazwaWejscia, slowaWejscia, useWejscieSerwera } from './SerwerPodReka';
import { WIEDZA_NAV } from './Wiedza';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { miejsce, pasujeDo } from '../ui/szukanie';
import { T } from '../i18n';

const S = T.szukaj;

export type StronaSzukana = keyof typeof S.slowaStron;
export type Trafienie = { id: string; grupa: string; tytul: string; opis?: string; ikona: ReactNode; idz: () => void };

export function Szukaj({
  zlecenia,
  strony,
  rutyny,
  pliki,
  onStrona,
  onZlecenie,
  onNowe,
  onRutyna,
  onPlik,
  onUstawienia,
  onSerwer,
  onClose,
}: {
  zlecenia: { id: string; tytul: string; tresc: string; kiedy: string; ikona: ReactNode }[];
  /** Sekcje z kolumny ikon: znajdzie je też słowo, którego nie ma w nazwie („rutyny” prowadzi do Zaplanowanych). */
  strony: { id: StronaSzukana; nazwa: string; ikona: ReactNode }[];
  rutyny: { id: string; nazwa: string; kiedy: string }[];
  pliki: PlikBiblioteki[];
  onStrona: (id: StronaSzukana) => void;
  /** `fraza`: szukany tekst, żeby rozmowa otworzyła się na nim. */
  onZlecenie: (id: string, fraza: string) => void;
  onNowe: () => void;
  onRutyna: (id: string) => void;
  onPlik: (p: PlikBiblioteki) => void;
  onUstawienia: (s: StronaUst) => void;
  /** „Kamil całą dobę” albo „Twój serwer”. */
  onSerwer: () => void;
  onClose: () => void;
}) {
  const [q, setQ] = useState('');
  const [kursor, setKursor] = useState(0);
  const lista = useRef<HTMLDivElement>(null);
  const okno = useOkno(onClose);
  const szukam = q.trim();
  const serwer = useWejscieSerwera();

  const trafienia = useMemo<Trafienie[]>(() => {
    const zaw = (t: string) => pasujeDo(t, szukam);
    const out: Trafienie[] = [{ id: 'nowe', grupa: '', tytul: S.noweZlecenie, ikona: <NotePencil size={18} />, idz: onNowe }];
    const z = zlecenia.filter((x) => zaw(`${x.tytul} ${x.tresc}`));
    z.slice(0, szukam ? 20 : 8).forEach((x) =>
      out.push({ id: `z-${x.id}`, grupa: szukam ? S.grupy.zlecenia : S.grupy.najnowsze, tytul: x.tytul, opis: szukam && !zaw(x.tytul) ? fragment(x.tresc, szukam) : x.kiedy, ikona: x.ikona, idz: () => onZlecenie(x.id, szukam) }),
    );
    if (szukam) {
      strony.filter((x) => zaw(`${x.nazwa} ${S.slowaStron[x.id]}`)).forEach((x) => out.push({ id: `s-${x.id}`, grupa: S.grupy.strony, tytul: x.nazwa, ikona: x.ikona, idz: () => onStrona(x.id) }));
      rutyny.filter((r) => zaw(r.nazwa)).forEach((r) => out.push({ id: `r-${r.id}`, grupa: S.grupy.rutyny, tytul: r.nazwa, opis: r.kiedy, ikona: <ArrowsClockwise size={18} />, idz: () => onRutyna(r.id) }));
      pliki.filter((p) => zaw(p.nazwa)).forEach((p, i) => out.push({ id: `p-${i}-${p.nazwa}`, grupa: S.grupy.pliki, tytul: p.nazwa, opis: p.skad, ikona: <FileText size={18} />, idz: () => onPlik(p) }));
      spisUst()
        .flatMap((g) => g.pozycje)
        .filter((p) => zaw(`${p.nazwa} ${p.slowa}`))
        .forEach((p) => out.push({ id: `u-${p.id}`, grupa: S.grupy.ustawienia, tytul: p.nazwa, ikona: <GearSix size={18} />, idz: () => onUstawienia(p.id) }));
      if (serwer && zaw(slowaWejscia())) out.push({ id: 'serwer', grupa: S.grupy.ustawienia, tytul: nazwaWejscia(), ikona: <HardDrives size={18} />, idz: onSerwer });
      // Strony Wiedzy: onUstawienia sam prowadzi do sekcji Wiedza (Aplikacja.tsx, stronaWiedzy).
      WIEDZA_NAV.filter((p) => zaw(`${p.nazwa} ${p.krotko} ${p.slowa}`)).forEach((p) =>
        out.push({ id: `w-${p.id}`, grupa: S.grupy.wiedza, tytul: p.nazwa, opis: p.krotko, ikona: p.ikona, idz: () => onUstawienia(p.id) }),
      );
    }
    return out;
  }, [szukam, zlecenia, strony, rutyny, pliki, onStrona, onNowe, onZlecenie, onRutyna, onPlik, onUstawienia, onSerwer, serwer]);

  // Przy wpisanym tekście kursor stoi na pierwszym trafieniu, nie na „Nowe zlecenie”, więc Enter otwiera to, czego szukasz.
  const start = szukam && trafienia.length > 1 ? 1 : 0;
  useEffect(() => setKursor(start), [szukam, start]);
  useEffect(() => {
    lista.current?.querySelector<HTMLElement>(`[data-i="${kursor}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [kursor]);

  const wybierz = (t?: Trafienie) => {
    if (!t) return;
    onClose();
    t.idz();
  };

  return (
    <div className="ka-modal kz-modal" {...tloZamyka(onClose)}>
      <div className="kz" role="dialog" aria-modal="true" aria-label={S.szukaj} ref={okno} tabIndex={-1}>
        <div className="kz-head">
          <MagnifyingGlass size={20} />
          <input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder={S.pole}
            aria-label={S.szukaj}
            role="combobox"
            aria-expanded="true"
            aria-autocomplete="list"
            aria-controls="kz-wyniki"
            aria-activedescendant={`kz-${kursor}`}
            onKeyDown={(e) => {
              if (e.key === 'ArrowDown') {
                e.preventDefault();
                setKursor((k) => Math.min(k + 1, trafienia.length - 1));
              } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setKursor((k) => Math.max(k - 1, 0));
              } else if (e.key === 'Enter') {
                e.preventDefault();
                wybierz(trafienia[kursor]);
              }
            }}
          />
          <button type="button" className="ka-ib" onClick={onClose} aria-label={T.wspolne.zamknij}>
            <X size={18} />
          </button>
        </div>
        <div className="kz-list" id="kz-wyniki" role="listbox" aria-label={S.wyniki} ref={lista}>
          {grupy(trafienia).map((g) => (
            <div key={g.nazwa || 'start'} role="group" aria-labelledby={g.nazwa ? `kz-g-${g.od}` : undefined} aria-label={g.nazwa ? undefined : S.szybkieAkcje}>
              {g.nazwa && (
                <p className="kz-h" id={`kz-g-${g.od}`} role="presentation">
                  {g.nazwa}
                </p>
              )}
              {g.pozycje.map(({ t, i }) => (
                <button
                  key={t.id}
                  type="button"
                  tabIndex={-1}
                  id={`kz-${i}`}
                  data-i={i}
                  role="option"
                  aria-selected={i === kursor}
                  className={`kz-i${i === kursor ? ' is-on' : ''}`}
                  onMouseMove={() => setKursor(i)}
                  onClick={() => wybierz(t)}
                >
                  <span className="kz-ic">{t.ikona}</span>
                  <span className="kz-txt">
                    <b>{t.tytul}</b>
                    {t.opis && <small>{t.opis}</small>}
                  </span>
                </button>
              ))}
            </div>
          ))}
        </div>
        <p className="kz-none" role="status" hidden={!(szukam && trafienia.length === 1)}>
          {szukam && trafienia.length === 1 ? S.nicNieZnalazlem(q.trim()) : ''}
        </p>
      </div>
    </div>
  );
}

/** Kolejne trafienia z tą samą grupą w jednym bloku (nagłówek grupy czytany przez czytnik ekranu). */
function grupy(t: Trafienie[]) {
  const out: { nazwa: string; od: number; pozycje: { t: Trafienie; i: number }[] }[] = [];
  t.forEach((x, i) => {
    const ost = out[out.length - 1];
    if (ost && ost.nazwa === x.grupa) ost.pozycje.push({ t: x, i });
    else out.push({ nazwa: x.grupa, od: i, pozycje: [{ t: x, i }] });
  });
  return out;
}

/** Kawałek treści wokół trafienia. */
function fragment(t: string, q: string): string {
  const i = miejsce(t, q);
  if (i < 0) return '';
  const od = Math.max(0, i - 30);
  return `${od > 0 ? '…' : ''}${t.slice(od, i + q.length + 50).trim()}…`;
}

