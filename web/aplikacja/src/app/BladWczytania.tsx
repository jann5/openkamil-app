/*
 * Nie udało się czegoś wczytać: zdanie, co się stało, i przycisk, który naprawdę próbuje jeszcze raz.
 * Jedno miejsce dla całej aplikacji, żeby żaden ekran nie kończył się samym komunikatem.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { CircleNotch } from '../ui/ikony';
import { T } from '../i18n';

type Props = {
  blad: ReactNode;
  /** Wczytuje od nowa; błąd z kolejnej próby pokazuje ten, kto wczytuje. */
  onPonow: () => unknown;
};

export function BladWczytania({ blad, onPonow }: Props) {
  const [trwa, setTrwa] = useState(false);
  const zyje = useRef(true);
  useEffect(() => {
    zyje.current = true;
    return () => {
      zyje.current = false;
    };
  }, []);

  const ponow = async () => {
    setTrwa(true);
    try {
      await onPonow();
    } finally {
      if (zyje.current) setTrwa(false);
    }
  };

  return (
    <div className="kw-ponow">
      <p role="alert" className="kw-blad">
        {blad}
      </p>
      <button type="button" className="ka-pill is-ghost is-sm" disabled={trwa} onClick={() => void ponow()}>
        {trwa && <CircleNotch size={14} className="ka-spin" />} {T.wspolne.sprobujPonownie}
      </button>
    </div>
  );
}
