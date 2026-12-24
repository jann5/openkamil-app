/* Rozwijana lista ze strony w przeglądarce Kamila (listy_strony.py). Na telefonie wysuwa się od dołu. */
import { useId, useRef, useState } from 'react';
import { Check, X } from '../ui/ikony';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { grupyListy, type ListaStrony as Lista } from './przejecieZdalnie';
import { T } from '../i18n';

const SZUKANIE_OD = 12;

type Props = { lista: Lista; onWybor: (nr: number) => void; onOd: (nr: number) => void; onClose: () => void };

export function ListaStrony({ lista, onWybor, onOd, onClose }: Props) {
  const obecna = useRef<HTMLButtonElement>(null);
  const okno = useOkno(onClose, obecna);
  const tid = useId();
  const [szukane, setSzukane] = useState('');
  const t = T.przejmij.zdalnie.lista;
  const opcje = lista.opcje ?? [];
  const grupy = grupyListy(opcje, szukane);

  const strzalki = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const ruch = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (!ruch) return;
    const p = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('.ka-lista-poz:not(:disabled)')];
    const i = p.indexOf(document.activeElement as HTMLButtonElement);
    p[i < 0 ? 0 : Math.min(p.length - 1, Math.max(0, i + ruch))]?.focus();
    e.preventDefault();
  };

  return (
    <div className="ka-modal ka-lista-tlo" {...tloZamyka(onClose)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg ka-lista" role="dialog" aria-modal="true" aria-labelledby={tid} onKeyDown={strzalki}>
        <header className="ka-dlg-head">
          <h2 id={tid}>{lista.tekst || t.wybierz}</h2>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={t.zamknij}>
            <X size={18} />
          </button>
        </header>
        {opcje.length > SZUKANIE_OD && (
          <input className="ka-lista-szukaj" type="search" value={szukane} onChange={(e) => setSzukane(e.target.value)} placeholder={t.szukaj} aria-label={t.szukaj} autoComplete="off" />
        )}
        <div className="ka-lista-pozycje">
          {lista.od > 0 && (
            <button type="button" className="ka-tool-btn" onClick={() => onOd(0)}>
              {t.odPoczatku}
            </button>
          )}
          {grupy.map((g) => (
            <div key={g.opcje[0].nr} role="group" aria-label={g.nazwa}>
              {g.nazwa && <p className="ka-lista-grupa">{g.nazwa}</p>}
              {g.opcje.map((o) => (
                <button key={o.nr} ref={o.jest ? obecna : undefined} type="button" className="ka-lista-poz" disabled={o.nie} aria-pressed={!!o.jest} onClick={() => onWybor(o.nr)}>
                  <span>{o.tekst || t.pusta}</span>
                  {o.jest && <Check size={16} />}
                </button>
              ))}
            </div>
          ))}
          {!grupy.length && <p className="ka-lista-grupa">{opcje.length ? t.brak : t.wczytuje}</p>}
          {lista.dalej != null && (
            <button type="button" className="ka-tool-btn" onClick={() => onOd(lista.dalej!)}>
              {t.dalej}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
