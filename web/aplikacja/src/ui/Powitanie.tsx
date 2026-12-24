/*
 * Powitanie: przy pierwszym uruchomieniu aplikacji ręka Kamila (dłoń ze znaku na długim, miękkim ramieniu) wsuwa się
 * do okna z lewego dolnego rogu, macha i chowa się. Razem 1,4 s. Klik, Esc albo „Pomiń” kończy od razu.
 * Tylko w aplikacji (window.openkamil), tylko raz, nigdy przy ograniczonym ruchu. ?powitanie wymusza pokaz.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { K_PATH } from './Logo';
import { T } from '../i18n';

const KLUCZ = 'openkamil-powitanie-1';
const WEJSCIE = 640;
const MACHANIE = 420;
const POWROT = 340;
const RAZEM = WEJSCIE + MACHANIE + POWROT;

// Nadgarstek w układzie znaku (środek, szerokość, kierunek do palców) i obszar samej dłoni z kciukiem.
const NADGARSTEK = { x: 603, y: 439, szer: 100, kier: Math.atan2(-0.6, 0.8) };
const DLON = 'M 562 386 L 594 300 L 612 196 L 884 196 L 884 524 L 652 524 L 644 494 Z';

type Punkt = [number, number];
type Krzywa = [Punkt, Punkt, Punkt, Punkt];

function bezier([a, b, c, d]: Krzywa, t: number) {
  const m = 1 - t;
  const x = m * m * m * a[0] + 3 * m * m * t * b[0] + 3 * m * t * t * c[0] + t * t * t * d[0];
  const y = m * m * m * a[1] + 3 * m * m * t * b[1] + 3 * m * t * t * c[1] + t * t * t * d[1];
  const dx = 3 * m * m * (b[0] - a[0]) + 6 * m * t * (c[0] - b[0]) + 3 * t * t * (d[0] - c[0]);
  const dy = 3 * m * m * (b[1] - a[1]) + 6 * m * t * (c[1] - b[1]) + 3 * t * t * (d[1] - c[1]);
  return { x, y, kat: Math.atan2(dy, dx) };
}

/** Obrys ramienia od u=0 do u=koniec; szerokość zależy od u (grubsze u nasady, węższe przy nadgarstku). */
function ramie(p: Krzywa, szer: (u: number) => number, koniec: number, n = 72) {
  const lewa: Punkt[] = [];
  const prawa: Punkt[] = [];
  for (let i = 0; i <= n; i++) {
    const u = (i / n) * koniec;
    const q = bezier(p, u);
    const w = szer(u) / 2;
    const nx = -Math.sin(q.kat);
    const ny = Math.cos(q.kat);
    lewa.push([q.x + nx * w, q.y + ny * w]);
    prawa.push([q.x - nx * w, q.y - ny * w]);
  }
  const f = (pt: Punkt) => `${pt[0].toFixed(1)} ${pt[1].toFixed(1)}`;
  return `M ${f(lewa[0])} ${lewa.slice(1).map((pt) => `L ${f(pt)}`).join(' ')} ${prawa
    .reverse()
    .map((pt) => `L ${f(pt)}`)
    .join(' ')} Z`;
}

const wyjscie3 = (x: number) => 1 - Math.pow(1 - x, 3);
const wejscie3 = (x: number) => x * x * x;
const zakres = (x: number) => Math.min(1, Math.max(0, x));

function czyPokazac(): boolean {
  const parametry = new URLSearchParams(location.search);
  if (parametry.has('powitanie')) return true;
  if (!(window as { openkamil?: unknown }).openkamil) return false;
  try {
    if (localStorage.getItem(KLUCZ)) return false;
    localStorage.setItem(KLUCZ, '1');
  } catch {
    return false;
  }
  const ograniczony =
    matchMedia('(prefers-reduced-motion: reduce)').matches && !document.documentElement.classList.contains('force-motion');
  return !ograniczony;
}

export default function Powitanie() {
  const [aktywne, setAktywne] = useState(czyPokazac);
  const [t, setT] = useState(0);
  const [okno, setOkno] = useState({ w: window.innerWidth, h: window.innerHeight });
  const reczny = useRef(false);

  const koniec = useCallback(() => setAktywne(false), []);

  useEffect(() => {
    if (!aktywne) return;
    const zmiana = () => setOkno({ w: window.innerWidth, h: window.innerHeight });
    const klawisz = (e: KeyboardEvent) => {
      if (e.key === 'Escape' || e.key === 'Enter' || e.key === ' ') koniec();
    };
    // Nagrywanie filmu klatka po klatce: czas ustawiany z zewnątrz, bez zegara.
    (window as { ustawCzas?: (ms: number) => void }).ustawCzas = (ms: number) => {
      reczny.current = true;
      setT(ms);
    };
    window.addEventListener('resize', zmiana);
    window.addEventListener('keydown', klawisz);
    let klatka = 0;
    const start = performance.now();
    const krok = (teraz: number) => {
      if (reczny.current) return;
      const uplynelo = teraz - start;
      if (uplynelo >= RAZEM) {
        koniec();
        return;
      }
      setT(uplynelo);
      klatka = requestAnimationFrame(krok);
    };
    klatka = requestAnimationFrame(krok);
    return () => {
      cancelAnimationFrame(klatka);
      window.removeEventListener('resize', zmiana);
      window.removeEventListener('keydown', klawisz);
    };
  }, [aktywne, koniec]);

  if (!aktywne) return null;

  const { w, h } = okno;
  const m = Math.min(w, h);
  // Łuk: zza lewego dolnego rogu, w górę wzdłuż lewego brzegu; dłoń macha obok treści, nie zasłania jej.
  const krzywa: Krzywa = [
    [-0.06 * m, h + 0.04 * m],
    [0.03 * w, h * 0.5],
    [0.07 * w, h * 0.3],
    [0.19 * w, h * 0.27],
  ];
  const W = Math.max(22, Math.min(44, m * 0.042));
  const szer = (u: number) => W * (1.45 - 0.45 * u - 0.12 * Math.sin(Math.PI * u));

  let dlugosc: number;
  let machanie = 0;
  if (t < WEJSCIE) {
    dlugosc = wyjscie3(zakres(t / WEJSCIE));
  } else if (t < WEJSCIE + MACHANIE) {
    dlugosc = 1;
    const p = (t - WEJSCIE) / MACHANIE;
    // Dwa machnięcia, coraz słabsze.
    machanie = Math.sin(p * Math.PI * 4) * 15 * (1 - p * 0.5);
  } else {
    dlugosc = 1 - wejscie3(zakres((t - WEJSCIE - MACHANIE) / POWROT));
  }
  const przezroczystosc = t > RAZEM - 120 ? zakres((RAZEM - t) / 120) : 1;
  const u = Math.max(0.001, dlugosc);
  // Ramię sięga odrobinę pod dłoń, żeby na nadgarstku nie było szwu.
  const d = ramie(krzywa, szer, u + 0.012);
  const k = bezier(krzywa, u);
  const skala = (szer(u) * 0.98) / NADGARSTEK.szer;
  const obrot = ((k.kat - NADGARSTEK.kier) * 180) / Math.PI + machanie;

  return (
    <div className="powitanie" style={{ opacity: przezroczystosc }} onClick={koniec} role="presentation">
      <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true" focusable="false">
        <defs>
          <filter id="powitanie-cien" x="-20%" y="-20%" width="140%" height="140%">
            <feDropShadow dx="0" dy={W * 0.16} stdDeviation={W * 0.22} floodColor="#0A1A7A" floodOpacity="0.22" />
          </filter>
          <clipPath id="powitanie-dlon">
            <path d={DLON} />
          </clipPath>
        </defs>
        <g filter="url(#powitanie-cien)" fill="#2340e8">
          <path d={d} />
          <g
            transform={`translate(${k.x} ${k.y}) rotate(${obrot}) scale(${skala}) translate(${-NADGARSTEK.x} ${-NADGARSTEK.y})`}
          >
            <path d={K_PATH} clipPath="url(#powitanie-dlon)" />
          </g>
        </g>
      </svg>
      <button
        type="button"
        className="powitanie-pomin"
        onClick={(e) => {
          e.stopPropagation();
          koniec();
        }}
      >
        {T.ui.pomin}
      </button>
    </div>
  );
}
