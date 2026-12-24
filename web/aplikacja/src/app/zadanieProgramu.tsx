/*
 * Wspólne klocki stałych zadań, które prowadzi program, a nie model: „Pytanie do osób” (PytanieDoOsob.tsx) i przypominanie
 * z listy (PrzypomnieniaZListy.tsx) i wysyłka o porze (WysylkaOPorze.tsx). Takie zadanie można wstrzymać i usunąć, a zmienia się je nową kartą zgody.
 */
import type { ReactNode } from 'react';
import { ArrowsClockwise, Pauza, Trash } from '../ui/ikony';
import { T } from '../i18n';
import { useEkranZTekstu } from './OtworzEkran';
import { nazwaZadania, type Rutyna } from './Zaplanowane';
import './pytanieDoOsob.css';

const Z = T.zaplanowane;

/** Wysłana wiadomość znika tylko z listy, a czekająca nie wyjdzie: słowa o stałym zadaniu i zgodzie tu nie pasują. */
export function pytanieUsuniecia(r?: Rutyna): string {
  const nazwa = r ? nazwaZadania(r) : '';
  if (r?.naZywo?.program !== 'wysylka') return T.aplikacja.rutyny.usunac(nazwa);
  return r.naZywo.zrobione ? T.wysylkaOPorze.usunac(nazwa) : T.wysylkaOPorze.odwolac(nazwa);
}

export function poUsunieciu(r?: Rutyna, wycofaneKarty = 0): string {
  if (r?.naZywo?.program !== 'wysylka') return T.aplikacja.rutyny.usunieto(wycofaneKarty);
  return r.naZywo.zrobione ? T.wysylkaOPorze.usunieto : T.wysylkaOPorze.odwolano;
}

export function AkcjeZadania({
  r,
  zrobione,
  usun = Z.usun,
  children,
  onZmien,
  onUsun,
}: {
  r: Rutyna;
  zrobione?: boolean;
  /** Napis na czerwonym przycisku, gdy „Usuń” mówi za mało. */
  usun?: string;
  /** Główny przycisk, przed „Wstrzymaj”. */
  children?: ReactNode;
  onZmien: (id: string, p: Partial<Rutyna>) => void;
  onUsun: (id: string) => void;
}) {
  const stoi = r.on && !zrobione && r.naZywo?.wylaczone ? Z.wylaczone : null;
  const ekran = useEkranZTekstu(stoi);
  return (
    <>
      {stoi && <p className="kpo-info">{stoi}</p>}
      <div className="ks-app-actions">
        {children}
        {ekran && (
          <button type="button" className="ka-pill is-sm" onClick={ekran.idz}>
            {T.zgody.otworz(ekran.nazwa)}
          </button>
        )}
        {!zrobione && (
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => onZmien(r.id, { on: !r.on })}>
            {r.on ? <Pauza size={14} /> : <ArrowsClockwise size={14} />} {r.on ? Z.wstrzymaj : Z.wznow}
          </button>
        )}
        <button type="button" className="ka-pill is-danger is-sm" onClick={() => onUsun(r.id)}>
          <Trash size={14} /> {usun}
        </button>
      </div>
    </>
  );
}

/** Osoba, jej stan po prawej i powód, gdy wiadomość nie doszła. */
export function WierszOsoby({ imie, ikona, cicho, podpis, powod, children }: { imie: string; ikona: ReactNode; cicho: boolean; podpis: string; powod: string | null; children?: ReactNode }) {
  return (
    <div className={`ks-row kpo-osoba${cicho ? ' is-cicho' : ''}`}>
      <span className="ks-row-ic">{ikona}</span>
      <span className="ks-row-txt">
        <b>{imie}</b>
        {children}
        {powod && <small>{powod}</small>}
      </span>
      <span className="kpo-podpis">{podpis}</span>
    </div>
  );
}
