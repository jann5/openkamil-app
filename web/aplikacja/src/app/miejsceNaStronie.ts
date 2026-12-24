/* Geometria tekstu na obrazie strony PDF-a (TekstNaStronie.tsx). Bez Reacta: testy w testy/miejsceNaStronie.test.ts. */

export type Prostokat = { left: number; top: number; right: number; bottom: number };
type Kawalek = { ramka: [number, number, number, number]; obrot: 0 | 90 | 180 | 270 };

const proc = (x: number) => `${+(x * 100).toFixed(3)}%`;

/**
 * Położenie kawałka tekstu na stronie. Litery w oknie są innej szerokości niż w pliku, więc cały kawałek rozciągamy do
 * jego ramki. `szerokosc`: ile zajmuje ten tekst przy wysokości litery 1. `ksztalt`: szerokość do wysokości strony.
 */
export function polozenie({ ramka: [x, y, s, w], obrot }: Kawalek, szerokosc: number, ksztalt: number) {
  const pion = obrot === 90 || obrot === 270;
  // Wszystko w wysokościach strony, żeby dało się porównać długość z wysokością litery.
  const dlugosc = pion ? w : s * ksztalt;
  const litera = pion ? s * ksztalt : w;
  const rozciagniecie = litera > 0 && szerokosc > 0 ? dlugosc / (litera * szerokosc) : 1;
  return {
    left: proc(obrot === 90 || obrot === 180 ? x + s : x),
    top: proc(obrot === 180 || obrot === 270 ? y + w : y),
    fontSize: `${+(litera * 100).toFixed(3)}cqh`,
    transform: `${obrot ? `rotate(${obrot}deg) ` : ''}scaleX(${+rozciagniecie.toFixed(4)})`,
  };
}

/**
 * Do którego kawałka należy punkt, także obok tekstu: za krótkim wierszem zaznacza się ten wiersz, a w odstępie
 * najbliższy w pionie. Kawałek po prawej liczy się słabiej, bo to bywa już sąsiednia kolumna. -1: nie ma tekstu.
 */
export function najblizszy(x: number, y: number, ramki: Prostokat[]): number {
  let ktory = -1;
  let ile = Infinity;
  ramki.forEach((r, i) => {
    const pion = Math.max(r.top - y, y - r.bottom, 0);
    const koszt = pion * 4 + (x < r.left ? r.left - x : Math.max(x - r.right, 0) * 0.02);
    if (koszt < ile) [ktory, ile] = [i, koszt];
  });
  return ktory;
}

/** Przed którą literą stoi kursor: `dlugosc(n)` to długość pierwszych n liter. */
export function litera(gdzie: number, ile: number, dlugosc: (n: number) => number): number {
  let [od, do_] = [0, ile];
  while (od < do_) {
    const n = Math.ceil((od + do_) / 2);
    if (dlugosc(n) <= gdzie) od = n;
    else do_ = n - 1;
  }
  return od < ile && gdzie - dlugosc(od) > dlugosc(od + 1) - gdzie ? od + 1 : od;
}
