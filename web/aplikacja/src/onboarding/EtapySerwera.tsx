/* Prawdziwe etapy przygotowania serwera, te same w przeglądarce i w aplikacji. */
import { CheckCircle, Circle } from '@phosphor-icons/react';
import { T } from '../i18n';
import { Spinner } from './PolaczKonto';

export default function EtapySerwera({ stan }: { stan: 'oplacone' | 'uruchamianie' }) {
  const E = T.serwer.zamowienie.szykujemy;
  const teraz = stan === 'oplacone' ? 1 : 2;
  return (
    <ol className="ok-sr-etapy" aria-live="polite">
      {[E.etapy.platnosc, E.etapy.serwer, E.etapy.kamil].map((nazwa, i) => (
        <li key={nazwa} className={i < teraz ? 'is-gotowy' : i === teraz ? 'is-teraz' : ''} aria-current={i === teraz ? 'step' : undefined}>
          {i < teraz ? <CheckCircle size={20} weight="fill" aria-hidden="true" /> : i === teraz ? <Spinner /> : <Circle size={20} aria-hidden="true" />}
          <span>{nazwa}</span>
          <span className="ok-sr">{i < teraz ? E.zrobione : i === teraz ? E.teraz : E.potem}</span>
        </li>
      ))}
    </ol>
  );
}
