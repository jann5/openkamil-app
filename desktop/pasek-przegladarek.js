// Przełącznik przeglądarek w pasku okna: zawartość menu i kolorowe kropki. Bez okien i bez Electrona, żeby dało się
// to sprawdzić zwykłym testem; menu pokazuje przegladarka.js.
'use strict';

const { BARWY, GLOWNA } = require('./przegladarki');
const { t } = require('./teksty-aplikacji');

const KROPKA = 16; // punkty; rysujemy w dwóch pikselach na punkt, żeby na ekranie Retina krawędź była gładka

/** Piksele kropki w kolorze przeglądarki (BGRA z przemnożoną przezroczystością, jak chce nativeImage). */
function pikseleKropki(kolor, bok = KROPKA * 2) {
  const [r, g, b] = [1, 3, 5].map((i) => Number.parseInt((BARWY[kolor] || BARWY.szary).slice(i, i + 2), 16));
  const dane = Buffer.alloc(bok * bok * 4);
  const s = (bok - 1) / 2;
  const promien = bok * 0.3;
  for (let y = 0; y < bok; y += 1) {
    for (let x = 0; x < bok; x += 1) {
      const a = Math.min(1, Math.max(0, promien + 0.5 - Math.hypot(x - s, y - s)));
      dane.set([b * a, g * a, r * a, 255 * a].map(Math.round), (y * bok + x) * 4);
    }
  }
  return dane;
}

/** Pozycje menu. `akcje`: wybierz(id), dodaj(), zmien(id), usun(id); `ikona(kolor)` daje kropkę. */
function pozycjeMenu({ lista, biezaca, akcje, ikona }) {
  const ta = lista.find((w) => w.id === biezaca) || lista[0];
  // W menu na Macu „&” oznacza literę skrótu, więc w nazwie firmy trzeba go podwoić.
  const nazwa = (w) => w.nazwa.replace(/&/g, '&&');
  const T = t().przegladarka.przegladarka;
  return [
    ...lista.map((w) => ({
      label: w.prywatna ? T.tylkoTy(nazwa(w)) : nazwa(w),
      type: 'radio',
      checked: w.id === ta.id,
      icon: ikona(w.kolor),
      click: () => akcje.wybierz(w.id),
    })),
    { type: 'separator' },
    { label: T.menuDodaj, click: () => akcje.dodaj() },
    { label: T.menuZmien(nazwa(ta)), click: () => akcje.zmien(ta.id) },
    ...(ta.id === GLOWNA ? [] : [{ label: T.menuUsun(nazwa(ta)), click: () => akcje.usun(ta.id) }]),
  ];
}

/** Którą kartę pokazać po zamknięciu poprzedniej albo po wyborze przeglądarki: najpierw ostatnio oglądaną w tej samej
 * przeglądarce, potem jej najnowszą. Zamknięcie ostatniej karty wraca do innej przeglądarki, wybór (`tylkoTa`) nigdy. */
function kartaDoPokazania(karty, przegladarka, ostatnia, { tylkoTa = false } = {}) {
  const jej = karty.filter((k) => k.przegladarka === przegladarka).map((k) => k.id);
  if (jej.includes(ostatnia)) return ostatnia;
  if (jej.length) return jej.at(-1);
  return tylkoTa ? null : (karty.at(-1)?.id ?? null);
}

module.exports = { pozycjeMenu, pikseleKropki, kartaDoPokazania, KROPKA };
