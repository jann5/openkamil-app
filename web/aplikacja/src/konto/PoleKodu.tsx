import { useEffect, useRef } from 'react';
import './konto.css';

/** Jedno prawdziwe pole pod kratkami: działa wklejanie, podpowiedź kodu z maila i czytnik ekranu. */
export default function PoleKodu({ kod, ile, etykieta, czysc, onKod, blad, nieczynne, cyfry }: { kod: string; ile: number; etykieta: string; czysc: (t: string) => string; onKod: (k: string) => void; blad?: boolean; nieczynne?: boolean; /** Same cyfry przepisywane z innego ekranu, nie z maila. */ cyfry?: boolean }) {
  const pole = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!nieczynne) pole.current?.focus();
  }, [nieczynne]);
  /** Po pomyłce kratki są pełne, więc następny znak albo wklejony kod zaczyna od nowa, zamiast przepaść na końcu. */
  const zmiana = (t: string) => onKod(czysc(blad && kod.length === ile && t.startsWith(kod) ? t.slice(ile) : t));
  return (
    <div className={`kn-kod${cyfry ? ' is-cyfry' : ''}${blad ? ' is-zly' : ''}${nieczynne ? ' is-off' : ''}`}>
      <input
        ref={pole}
        value={kod}
        disabled={nieczynne}
        aria-label={etykieta}
        aria-invalid={blad || undefined}
        inputMode={cyfry ? 'numeric' : undefined}
        autoComplete={cyfry ? 'off' : 'one-time-code'}
        autoCapitalize="characters"
        autoCorrect="off"
        spellCheck={false}
        onChange={(e) => zmiana(e.target.value)}
        onSelect={(e) => e.currentTarget.setSelectionRange(kod.length, kod.length)}
      />
      {Array.from({ length: ile }, (_, i) => (
        <span key={i} aria-hidden="true" className={i === Math.min(kod.length, ile - 1) ? 'is-teraz' : undefined}>
          {kod[i]}
        </span>
      ))}
    </div>
  );
}
