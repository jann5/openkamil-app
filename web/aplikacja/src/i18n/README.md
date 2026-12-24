# Języki aplikacji (polski i angielski)

Każdy napis, który człowiek widzi w aplikacji, w konfiguracji i na `/start/`, jest w słownikach w tym katalogu.
W komponentach i modułach nie ma tekstów wpisanych na sztywno (pilnuje tego `testy/jezyk.test.ts`).

## Gdzie są teksty

- `pl/<obszar>.ts` i `en/<obszar>.ts`: jeden obszar to ekran albo grupa ekranów, w których człowiek tego tekstu
  szuka (`kreator`, `ustawienia`, `poczta`, `bledy`…). Słowa bez własnego kontekstu (Anuluj, Zapisz, Zamknij) są w
  `wspolne`. Jeśli tłumaczenie może zależeć od ekranu, klucz idzie do obszaru ekranu, nawet gdy po polsku brzmi tak samo.
- `pl/index.ts` składa obszary i wyznacza kształt (`Slownik`). `en/index.ts` ma ten sam kształt: brak klucza albo
  inny typ to błąd `tsc`.
- Teksty z liczbą, nazwą albo datą są funkcjami: `krok: (n: number, z: number) => \`${n} z ${z}\``. Polska odmiana
  liczebników (1 plik, 2 pliki, 5 plików) jest w `liczba()` z `pl/odmiana.ts`; po angielsku wystarczy one/other.

## Jak używać

```ts
import { T } from '../i18n';
<button>{T.wspolne.zapisz}</button>
setBlad(T.poczta.nieWyslano(adres));
```

- `T` jest stałą: język wybiera się raz, przy starcie okna (`?lang=pl|en` z linku strony, potem wybór z Ustawień,
  potem język systemu; polski tylko dla polskiego systemu, inaczej angielski). Zmiana w Ustawieniach zapisuje wybór
  i przeładowuje okno, dlatego `T` działa też poza Reactem (błędy, przykładowe dane, stałe modułów).
- Mapę wartości na tekst trzymaj w słowniku (`T.zgody.stan[stan]`), nie w komponencie.
- Moduł sprawdzany testami w Node (`testy/*.test.ts`) importuje `../i18n/index.ts` z rozszerzeniem; w Node język
  to zawsze polski.
- Daty i liczby: `toLocaleString(LOKALIZACJA, …)` zamiast `'pl-PL'`.
- Serwer Kamila dostaje język w nagłówku `Accept-Language` (`naglowekJezyka()`), menu i okna systemowe aplikacji na
  Macu dostają go przez `window.openkamil.jezyk.ustaw`.

## Jak pisać po angielsku

Prosto i naturalnie, tym samym tonem co strona: krótkie zdania, „you”, bez żargonu.
Nie tłumacz słowo w słowo: „Gotowe” w przycisku to „Done”, „Coś poszło nie tak. Spróbuj jeszcze raz.” to
„Something went wrong. Try again.” Napis na przycisku, w zakładce, w menu albo na plakietce ma być krótki: jeśli jest
o połowę dłuższy od polskiego, poszukaj krótszego słowa. Nazwy własne zostają (Kamil, Slack, Gmail), a „Dysk Google”
to „Google Drive”. Przykładowe osoby i firmy w danych pokazowych po angielsku mogą mieć angielskie nazwy.

## Teksty z serwera

Komunikaty, które przychodzi z serwera Kamila (`detail` w błędzie, opisy stanu), są dziś po polsku. W angielskiej
wersji aplikacja pokazuje je tylko wtedy, gdy nie wyglądają na polskie; inaczej pokazuje własny komunikat
(`onboarding/bledyApi.ts`). Gdy serwer zacznie odpowiadać po angielsku na `Accept-Language: en`, zadziała to samo.
