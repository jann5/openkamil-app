// Ręka Kamila: dłoń wycięta ze znaku i wydłużone ramię jako miękki łuk o zmiennej grubości.
import { ZNAK } from './znak.js';

// Nadgarstek w układzie znaku: środek, szerokość i kierunek „do palców”.
export const NADGARSTEK = { x: 603, y: 439, szer: 100, kier: Math.atan2(-0.6, 0.8) };
// Obszar dłoni (z kciukiem), bez górnego płatka i reszty znaku.
const DLON = 'M 562 386 L 594 300 L 612 196 L 884 196 L 884 524 L 652 524 L 644 494 Z';

const SVGNS = 'http://www.w3.org/2000/svg';
let licznik = 0;

export function el(nazwa, atr = {}, rodzic) {
  const e = document.createElementNS(SVGNS, nazwa);
  for (const [k, v] of Object.entries(atr)) e.setAttribute(k, v);
  if (rodzic) rodzic.appendChild(e);
  return e;
}

/** Punkt i styczna krzywej Béziera 3. stopnia. */
export function bezier(p, t) {
  const [a, b, c, d] = p;
  const m = 1 - t;
  const x = m * m * m * a[0] + 3 * m * m * t * b[0] + 3 * m * t * t * c[0] + t * t * t * d[0];
  const y = m * m * m * a[1] + 3 * m * m * t * b[1] + 3 * m * t * t * c[1] + t * t * t * d[1];
  const dx = 3 * m * m * (b[0] - a[0]) + 6 * m * t * (c[0] - b[0]) + 3 * t * t * (d[0] - c[0]);
  const dy = 3 * m * m * (b[1] - a[1]) + 6 * m * t * (c[1] - b[1]) + 3 * t * t * (d[1] - c[1]);
  return { x, y, kat: Math.atan2(dy, dx) };
}

/** Obrys ramienia: krzywa do u=koniec, szerokość szer(u). Zwraca d ścieżki i punkt końca. */
export function ramie(p, szer, koniec = 1, n = 90) {
  const lewa = [];
  const prawa = [];
  for (let i = 0; i <= n; i++) {
    const u = (i / n) * koniec;
    const q = bezier(p, u);
    const w = szer(u) / 2;
    const nx = -Math.sin(q.kat);
    const ny = Math.cos(q.kat);
    lewa.push([q.x + nx * w, q.y + ny * w]);
    prawa.push([q.x - nx * w, q.y - ny * w]);
  }
  const k = bezier(p, koniec);
  const s = bezier(p, 0);
  const w0 = szer(0) / 2;
  const f = (pt) => `${pt[0].toFixed(2)} ${pt[1].toFixed(2)}`;
  // Zaokrąglony początek (półkole), boki jako łamana gęsta.
  let d = `M ${f(lewa[0])} ` + lewa.slice(1).map((pt) => `L ${f(pt)}`).join(' ');
  d += ' ' + prawa.reverse().map((pt) => `L ${f(pt)}`).join(' ');
  d += ` A ${w0} ${w0} 0 0 1 ${f(lewa[0])} Z`;
  return { d, koniec: k, start: s };
}

/** Grupa z dłonią ustawioną nadgarstkiem w punkcie (x, y), palcami w kierunku kat, szerokość nadgarstka szerN. */
export function dlon(rodzic, x, y, kat, szerN, kolor = '#fff') {
  const id = `dlon${++licznik}`;
  const s = szerN / NADGARSTEK.szer;
  const obrot = ((kat - NADGARSTEK.kier) * 180) / Math.PI;
  const g = el('g', { transform: `translate(${x} ${y}) rotate(${obrot}) scale(${s}) translate(${-NADGARSTEK.x} ${-NADGARSTEK.y})` }, rodzic);
  const cp = el('clipPath', { id }, g);
  el('path', { d: DLON }, cp);
  el('path', { d: ZNAK, fill: kolor, 'clip-path': `url(#${id})` }, g);
  return g;
}

/** Cały znak (gwiazdka) wyśrodkowany w (x, y), rozmiar r, obrót kat w stopniach. */
export function znak(rodzic, x, y, r, kat, atr = {}) {
  const s = r / 734;
  return el('path', { d: ZNAK, transform: `translate(${x} ${y}) rotate(${kat}) scale(${s}) translate(-491 -496.5)`, ...atr }, rodzic);
}

/** Prosty, powtarzalny generator liczb (ten sam układ przy każdym budowaniu). */
export function losowe(ziarno) {
  let s = ziarno >>> 0;
  return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
}
