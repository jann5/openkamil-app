import { useRef } from 'react';
import spokoj from '../assets/kamil/spokoj.webp';
import { wolnoSieRuszac } from './ruch';

/** Kamil nad pytaniem na pustym ekranie. Na starcie to jeden nieruchomy obrazek, ruch dociąga się dopiero po najechaniu albo dotknięciu. */
export function KamilNaStarcie() {
  const ramka = useRef<HTMLDivElement>(null);
  const pomachaj = () => {
    const { deviceMemory, hardwareConcurrency } = navigator as Navigator & { deviceMemory?: number };
    const bezRuchu = matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (!wolnoSieRuszac({ bezRuchu, ukryte: document.hidden, pamiecGb: deviceMemory, rdzenie: hardwareConcurrency })) return;
    // Gdy ruch się nie wczyta (np. bez internetu), Kamil po prostu dalej stoi.
    import('./macha').then((m) => (ramka.current ? m.pomachaj(ramka.current) : undefined)).catch(() => undefined);
  };
  return (
    <div className="ka-kamil" ref={ramka} onPointerEnter={pomachaj} aria-hidden="true">
      <img src={spokoj} alt="" width={108} height={106} decoding="async" draggable={false} />
    </div>
  );
}
