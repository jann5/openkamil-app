# OpenKamil: aplikacja

Interfejs aplikacji OpenKamil: konfiguracja (`src/onboarding/`) i aplikacja po konfiguracji (`src/app/`). Ta sama paczka idzie do aplikacji na komputer (`desktop/`) i na stronę pod `/start/`.

## Uruchomienie

```
npm install
npm run dev        # http://127.0.0.1:4330
npm test
npm run build      # dist/
```

- `?sciezka=komputer|serwer&krok=<id>` otwiera dowolny ekran z danymi przykładowymi (id: gdzie, chat, ai, zadanie, dostep, gotowe).
- `?ruch` włącza animacje także przy ograniczonym ruchu w systemie.

## Technika

Vite + React 19 + TypeScript, zwykły CSS z tokenami strony (`src/styles.css`). Logo i znaki narzędzi: `src/ui/`. Kroje: Instrument Sans i IBM Plex Mono, tylko łacina i łacina rozszerzona (`src/fonts.css`).

Zdjęcia tła: Unsplash, licencja Unsplash (darmowe użycie i przeróbki, także komercyjne, bez obowiązku podpisu). Źródła: https://unsplash.com/photos/view-of-mountain-PdGBci-4jR8 oraz https://unsplash.com/photos/brown-desert-under-blue-sky-during-daytime-GkIGSLW04Nc. Przerobione na jeden kolor.
