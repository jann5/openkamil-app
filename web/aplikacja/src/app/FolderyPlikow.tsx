/* Okno „Przenieś do folderu” i „Zmień nazwę folderu” na ekranie „Pliki”. Folder powstaje z pierwszym plikiem i znika z ostatnim. */
import { useId, useState, type FormEvent } from 'react';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { Folder, X } from '../ui/ikony';
import { T } from '../i18n';
import { MAX_NAZWA_FOLDERU, nazwaFolderu, type FolderPlikow } from './plikiZlecenia';
import './foldery.css';

const F = T.pliki.foldery;

export function OknoFolderu({ co, foldery, teraz, zmienNazwe, onWybierz, onClose }: {
  /** Nazwa pliku albo „3 pliki”. */
  co: string;
  foldery: FolderPlikow[];
  /** Folder, w którym wszystkie wybrane pliki już są; pusty, gdy w żadnym albo w różnych. */
  teraz: string;
  /** Okno zmienia nazwę folderu `teraz` zamiast przenosić. */
  zmienNazwe?: boolean;
  /** Pusta nazwa: wyjmij z folderu. */
  onWybierz: (folder: string) => void;
  onClose: () => void;
}) {
  const okno = useOkno(onClose);
  const id = useId();
  const [nazwa, setNazwa] = useState(zmienNazwe ? teraz : '');
  const nowa = nazwaFolderu(nazwa, zmienNazwe ? [] : foldery);
  const wybierz = (folder: string) => {
    onClose();
    if (folder !== teraz) onWybierz(folder);
  };
  const zapisz = (e: FormEvent) => {
    e.preventDefault();
    if (nowa) wybierz(nowa);
  };
  const inne = zmienNazwe ? [] : foldery.filter((f) => f.nazwa !== teraz);
  return (
    <div className="ka-modal" {...tloZamyka(onClose)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg kf-okno" role="dialog" aria-modal="true" aria-labelledby={id}>
        <header className="ka-dlg-head">
          <div>
            <h2 id={id}>{zmienNazwe ? F.zmienNazwe : F.doFolderu}</h2>
            <p>{co}</p>
          </div>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={T.wspolne.zamknij}>
            <X size={18} />
          </button>
        </header>
        {inne.length > 0 && (
          <ul className="kf-foldery">
            {inne.map((f) => (
              <li key={f.nazwa}>
                <button type="button" onClick={() => wybierz(f.nazwa)}>
                  <Folder size={18} />
                  <span>{f.nazwa}</span>
                  <small>{F.ile(f.ile)}</small>
                </button>
              </li>
            ))}
          </ul>
        )}
        <form className="kf-nowy" onSubmit={zapisz}>
          <label>
            <span>{zmienNazwe ? F.nazwa : F.nowy}</span>
            <input className="ks-input" value={nazwa} onChange={(e) => setNazwa(e.target.value)} maxLength={MAX_NAZWA_FOLDERU} placeholder={F.przyklad} autoFocus={zmienNazwe || !inne.length} />
          </label>
          <button type="submit" className="ka-pill" disabled={!nowa || nowa === teraz}>
            {zmienNazwe ? T.wspolne.zapisz : F.przenies}
          </button>
        </form>
        {teraz && !zmienNazwe && (
          <button type="button" className="ka-pill is-ghost kf-wyjmij" onClick={() => wybierz('')}>
            {F.wyjmij(teraz)}
          </button>
        )}
      </div>
    </div>
  );
}
