<p align="center">
  <img src="docs/obrazy/logo.png" width="72" height="72" alt="OpenKamil logo">
</p>

<h1 align="center">OpenKamil</h1>

<p align="center"><strong>Pracownik AI dla Twojego zespołu w Slacku (Microsoft Teams wkrótce).</strong></p>

<p align="center">
  <a href="https://openkamil.com/start/"><strong>Zacznij</strong></a> · <a href="#uruchomienie-na-własnym-serwerze">Własny serwer</a> · <a href="CHANGELOG.md">Historia zmian</a> · <a href="README.md">English</a>
</p>

OpenKamil to darmowy pracownik AI dla zespołu, który działa na Twoim komputerze. Poproś Kamila o raport lub szkic wiadomości w tej samej rozmowie na Slacku, w której pracuje zespół (Microsoft Teams wkrótce). Podłącz subskrypcję Claude lub ChatGPT przez oficjalne logowanie dostawcy. Praca Kamila wlicza się w limity tej subskrypcji.

> **Status projektu** · OpenKamil jest przed MVP. Kod jest jawny, na licencji [PolyForm Shield 1.0.0](LICENSE.md). To „kod jawny”, a nie „open source”: zobacz [Licencja](#licencja).

## Co potrafi Kamil

- **Przygotowuje raporty i arkusze.** Korzysta z plików i danych z podłączonych narzędzi, a wynik oddaje zespołowi w rozmowie.
- **Przygotowuje szkice wiadomości.** Zanim Kamil wyśle wiadomość lub wprowadzi zmianę w zewnętrznym narzędziu, możesz sprawdzić, co zrobi, zgodnie z ustawieniami zgód.
- **Pamięta ustalenia zespołu.** Korzysta z zapisanych instrukcji i wcześniejszych decyzji przy kolejnych zadaniach.
- **Robi stałe zadania.** Poproś o coś o ustalonej porze, na przykład o raport w każdy poniedziałek. Jeśli komputer był wtedy wyłączony, zadanie ruszy po jego włączeniu.
- **Pracuje tam, gdzie rozmawiacie.** Oznacz Kamila na Slacku (Teams wkrótce) i śledź zadanie w rozmowie. Zadania, wyniki i pamięć znajdziesz też w aplikacji na komputer.

## Pierwsze uruchomienie na komputerze

1. Otwórz [stronę konfiguracji](https://openkamil.com/start/) i wybierz **Na tym komputerze**. Aplikacja działa na Macu z procesorem Apple (M1 lub nowszym, macOS 13 lub nowszy). Wersja na Windows jest w przygotowaniu.
   Aplikacja nie ma jeszcze podpisu Apple, więc macOS blokuje pierwsze uruchomienie. Otwórz **Ustawienia systemowe → Prywatność i ochrona** i wybierz **Otwórz mimo to**.
2. Otwórz OpenKamil i podłącz konto AI. Przy pierwszym logowaniu aplikacja pobierze oficjalny program dostawcy i sprawdzi jego sumę kontrolną.
3. Wybierz **Dodaj do Slacka** i przejdź konfigurację. **Dodaj do Teams** będzie wkrótce: wymaga bota Teams w centrali OpenKamil, który jeszcze nie działa.
4. Napisz do Kamila albo oznacz go na kanale. Na początek spróbuj „Podsumuj ten arkusz i załącz raport na jedną stronę”.

Kamil pracuje w tle, gdy komputer jest włączony, również po zamknięciu okna aplikacji. Jeśli chcesz sterować nim z telefonu, wybierz **Połącz telefon** i zeskanuj kod QR. Parowanie możesz cofnąć w aplikacji na komputerze. Serwer w UE dla zespołów, które chcą, by Kamil działał przez całą dobę, jest w planach; możesz [zapisać się na listę oczekujących](https://openkamil.com/start/).

## Uruchomienie na własnym serwerze

Potrzebujesz Pythona 3.12, [uv](https://docs.astral.sh/uv/) i Dockera. W głównym folderze repozytorium uruchom kreator Slacka. Otworzy Slacka z [gotowym manifestem aplikacji](src/openkamil/kanaly/slack_manifest.yml), sprawdzi tokeny i zapisze je w lokalnym pliku `.env`.

```bash
uv run openkamil podlacz slack
```

Ustaw `OPENKAMIL_BAZA_HASLO` w `.env` dla PostgreSQL uruchamianego przez Compose. Ustawienia znajdziesz w [przykładowej konfiguracji](.env.example). Zachowaj `.env` poza Gitem.

```bash
docker compose up -d
```

Napisz teraz do Kamila w Slacku „cześć”, żeby poznał Twoje imię, a potem podłącz konto AI i wskaż właściciela:

```bash
docker compose exec kamil openkamil podlacz ai
```

Polecenie podaje adres logowania Claude albo ChatGPT, który otwierasz w przeglądarce na swoim komputerze. Na koniec sprawdza konto krótkim zadaniem. Każdy błąd mówi, co wpisać dalej. Konto zostaje połączone po ponownym uruchomieniu serwera. Gdy logowanie wygaśnie, Kamil napisze o tym właścicielowi w Slacku razem z tym samym poleceniem, a zlecenia poczekają (do 7 dni) i ruszą po połączeniu.

**Kto może zlecać:** zlecenia przyjmuje od jednej osoby, właściciela, bo pracuje na jego koncie AI. Prośby pozostałych osób z zespołu czekają na zgodę właściciela.

> **Wersja próbna.** Tej drogi nie sprawdziliśmy jeszcze od początku do końca w Dockerze. Do codziennej pracy użyj dziś aplikacji na komputer.

Slack działa w trybie Socket Mode, więc serwer może działać bez publicznego adresu. Aby dodać Kamila do kanału, użyj `/invite @Kamil`. Teams jeszcze nie działa; żeby wypróbować własnego bota Teams, pakiet aplikacji wygenerujesz poleceniem `uv run python -m openkamil.kanaly.teams_manifest --app-id <bot-id>`.

## Rozwój projektu

```bash
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run openkamil serwer
```

API deweloperskie działa pod adresem `http://127.0.0.1:8000`, ze sprawdzeniem stanu pod `/zdrowie`. Bez `OPENKAMIL_BAZA_URL` serwer używa SQLite. Aby uruchomić testy z PostgreSQL, ustaw `OPENKAMIL_TEST_BAZA_URL`.

| Katalog | Zawartość |
| --- | --- |
| [`src/openkamil/`](src/openkamil/) | FastAPI, obsługa rozmów, komunikatory i dostawcy AI |
| [`desktop/`](desktop/) | Aplikacja na macOS (wersja na Windows jest w przygotowaniu) |
| [`web/`](web/) | Konfiguracja i ekrany aplikacji |
| [`migrations/`](migrations/) · [`tests/`](tests/) | Migracje Alembic i testy pytest |

Zasady zgłaszania zmian znajdziesz w [instrukcji dla współtwórców](CONTRIBUTING.md). [Szczegółowe instrukcje konfiguracji](docs/konfiguracja.md) opisują budowanie aplikacji oraz lokalne i zdalne logowanie do konta AI.

## Licencja

Kod OpenKamil jest jawny, na licencji [PolyForm Shield 1.0.0](LICENSE.md). Możesz go za darmo czytać, używać i zmieniać, także w pracy. Nie możesz zbudować z niego produktu, który konkuruje z OpenKamil. To skrót, rozstrzyga tekst licencji. Cudze składniki mają własne licencje, spisane w [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

[Strona projektu](https://openkamil.com/) · [Historia zmian](CHANGELOG.md) · [Zgłoszenia](https://github.com/jann5/openkamil-app/issues)
