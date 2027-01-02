/** Obraz strony dla telefonu: zmniejszany, aż zmieści się w jednej wiadomości (szyfrowany kanał ma stały limit). */
const PROBY = [
  [1, 60],
  [1, 42],
  [0.75, 45],
  [0.6, 40],
  [0.45, 35],
  [0.3, 30],
];

/**
 * `dane`: JPEG w base64 prosto z karty (na ekranie Retina dwa razy większy niż strona). `szerokosc`: szerokość strony
 * w punktach, `najwyzej`: limit bajtów. Bez limitu obraz zostaje, jaki był.
 */
function zmniejsz(nativeImage, dane, szerokosc, najwyzej) {
  if (!(najwyzej > 0)) return dane;
  const obraz = nativeImage.createFromBuffer(Buffer.from(dane, 'base64'));
  const jest = obraz.getSize().width;
  if (!jest) return dane;
  let wynik = null;
  for (const [skala, jakosc] of PROBY) {
    const cel = Math.min(jest, Math.round(szerokosc * skala));
    wynik = (cel < jest ? obraz.resize({ width: cel, quality: 'good' }) : obraz).toJPEG(jakosc);
    if (wynik.length <= najwyzej) break;
  }
  return wynik.toString('base64');
}

module.exports = { zmniejsz };
