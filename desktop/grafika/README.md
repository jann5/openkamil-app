# Grafika instalatorów

Tło okna `.dmg` i obrazki instalatora Windows rysujemy w kodzie ze znaku OpenKamil (ręka Kamila na długim, miękkim łuku).
Źródło jest tu, gotowe pliki leżą w `desktop/zasoby/`.

| Plik źródłowy | Wynik | Rozmiar |
|---|---|---|
| `dmg.html` | `zasoby/dmg-tlo.tiff` (1x + 2x) | 660×470 (dolne 70 px bez treści: mogą je zasłonić paski Findera) |
| `dmg-podglad.html` | podgląd z ikonami, jak w Finderze (nie trafia do aplikacji) | 660×470 (dolne 70 px bez treści: mogą je zasłonić paski Findera) |
| `win-bok.html` | `zasoby/instalator-bok.bmp` | 164×314 |
| `win-naglowek.html` | `zasoby/instalator-naglowek.bmp` | 150×57 |

Odświeżenie (z katalogu `desktop/grafika`, Mac):

```sh
E=../node_modules/.bin/electron
$E render.js dmg.html /tmp/dmg-tlo.png 660 470 1
$E render.js dmg.html /tmp/dmg-tlo@2x.png 660 470 2
tiffutil -cathidpicheck /tmp/dmg-tlo.png /tmp/dmg-tlo@2x.png -out ../zasoby/dmg-tlo.tiff
$E render.js win-bok.html /tmp/bok.png 164 314 1   # potem PNG → BMP 24-bit (sips -s format bmp)
```

Instalator Windows jest jednym kliknięciem (`nsis.oneClick: true`), więc boczny panel i nagłówek pokaże dopiero
instalator z kreatorem (`oneClick: false`). Grafiki są gotowe na tę zmianę.
Czcionka: Instrument Sans (SIL Open Font License).
