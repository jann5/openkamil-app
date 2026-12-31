<p align="center">
  <img src="docs/obrazy/kamil-w-slacku-pl.gif" width="850" alt="Janek wysyła Kamilowi na Slacku trzy pliki i prosi o raport za listopad dla zarządu. Kamil je czyta, odpisuje, ile firma zarobiła, i dołącza gotowy PDF. Prawdziwe nagranie na przykładowych danych.">
</p>

<h1 align="center">OpenKamil</h1>

<p align="center"><strong>Darmowy pracownik AI dla Twojego zespołu. Przyjmuje pracę na Slacku i działa na Twoim koncie Claude albo ChatGPT.</strong></p>

<p align="center">
  <a href="https://openkamil.com/pobierz/OpenKamil-mac.dmg"><img src="docs/obrazy/pobierz-mac-pl.png" width="240" height="52" alt="Pobierz na Maca"></a>&nbsp;&nbsp;
  <a href="https://openkamil.com/pobierz/OpenKamil-windows.exe"><img src="docs/obrazy/pobierz-windows-pl.png" width="240" height="52" alt="Pobierz na Windows"></a>
</p>

<p align="center">Mac z procesorem Apple, macOS 13 lub nowszy · Windows 10 lub nowszy, 64-bitowy</p>

<p align="center"><strong>Przy pierwszym otwarciu komputer pokaże ostrzeżenie.</strong> Aplikacja nie ma jeszcze podpisu Apple ani Microsoftu. Co wtedy zrobić:</p>

<table>
  <tr>
    <th width="60%">Mac: 4 kroki</th>
    <th width="40%">Windows: niebieskie ostrzeżenie</th>
  </tr>
  <tr>
    <td valign="top">
      <ol>
        <li>Otwórz pobrany plik i przeciągnij OpenKamil do folderu <strong>Programy</strong>.</li>
        <li>Otwórz OpenKamil z folderu Programy. Mac pokaże ostrzeżenie, że nie może sprawdzić aplikacji. Zamknij je, nie przenoś aplikacji do Kosza.</li>
        <li>Otwórz <strong>Ustawienia systemowe → Prywatność i ochrona</strong>, przewiń w dół i kliknij <strong>Otwórz mimo to</strong> przy OpenKamil.</li>
        <li>Wpisz hasło administratora tego komputera.</li>
      </ol>
    </td>
    <td valign="top">
      <p>Otwórz pobrany plik. Gdy pojawi się niebieskie okno „System Windows ochronił ten komputer”, kliknij <strong>Więcej informacji</strong>, a potem <strong>Uruchom mimo to</strong>.</p>
    </td>
  </tr>
</table>

<p align="center">
  <a href="#pierwsze-kroki">Pierwsze kroki</a> · <a href="docs/konfiguracja.md">Konfiguracja</a> · <a href="CHANGELOG.md">Historia zmian</a> · <a href="README.md">English</a>
</p>

<p align="center"><sub>Prawdziwe nagranie i zrzuty, zrobione na przykładowych danych.</sub></p>

Oznacz Kamila na kanale w Slacku tak, jak oznaczasz kogoś z zespołu. Przeczyta rozmowę, otworzy potrzebne pliki i narzędzia, a gotowy arkusz, dokument albo szkic wrzuci pod Twoją wiadomością. Gdy uzna, że trzeba zrobić coś, o co nie było wprost prośby, na przykład wysłać mail albo zmienić dane w innej aplikacji, najpierw Ci to pokaże.

- **Za darmo.** Nie ma abonamentu OpenKamil. Kamil korzysta z planu Claude albo ChatGPT, który już masz, a jego praca wlicza się w limity tego planu. Bez klucza API.
- **Na Twoim komputerze.** Kamil to aplikacja na Maca i Windows. Pracuje także po zamknięciu okna, dopóki komputer jest włączony.
- **Kod jest tutaj.** Możesz go czytać, zmieniać i używać w pracy za darmo. Jedyne ograniczenie opisuje [licencja](#licencja).

## Co robi Kamil

<table>
  <tr>
    <td width="50%"><img src="docs/obrazy/raport-w-slacku-pl.png" alt="Slack: prośba Janka z trzema plikami, a w wątku odpowiedź Kamila z gotowym raportem w PDF"></td>
    <td width="50%"><img src="docs/obrazy/faktury-pl.png" alt="Kamil znalazł trzy zaległe faktury, dołączył arkusz i pyta, komu przypomnieć"></td>
  </tr>
  <tr>
    <td>Wysyłasz na Slacku trzy pliki, w tym samym wątku wraca gotowy raport.</td>
    <td>Gdy trzeba coś wybrać, Kamil pyta i zapamiętuje odpowiedź.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/obrazy/maile-pl.png" alt="Kamil pokazuje szkic odpowiedzi na mail klienta z przyciskami zgody i poprawek"></td>
    <td width="50%"><img src="docs/obrazy/stale-pl.png" alt="Wybór stałego zadania: poranny przegląd skrzynki, wiadomości z branży, faktury do zapłaty, podsumowanie tygodnia"></td>
  </tr>
  <tr>
    <td>Pisze odpowiedź dla klienta, a ta czeka na Twoją zgodę.</td>
    <td>Wybierz powtarzane zadanie albo opisz własne.</td>
  </tr>
</table>

- **Raporty i pliki.** Excel, Word, PDF i CSV: podsumuje, połączy, porówna albo zrobi od zera.
- **Poczta.** Przegląda skrzynkę i przygotowuje odpowiedzi do Twojej zgody.
- **Stałe zadania.** „W każdy poniedziałek o 9 wypisz faktury do zapłaty”. Jeśli komputer był wtedy wyłączony, zadanie ruszy po jego włączeniu.
- **Strony internetowe.** Ma własne okno przeglądarki i pracuje w serwisach, które nie mają integracji. Możesz raz pokazać mu zadanie, a on zapisze je jako instrukcję.
- **Pamięć.** Pamięta ustalenia i upodobania. Widzisz, co zapamiętał, i możesz to usunąć.
- **Twoje narzędzia.** Ponad 20 aplikacji podłączasz zwykłym logowaniem przez ich oficjalne serwery MCP, w tym Notion, Linear, Jirę, Stripe, Airtable, ClickUp i Canvę. Każdy inny serwer MCP dodasz jego adresem.
- **Telefon.** Zeskanuj kod QR i zlecaj zadania z telefonu. Wiadomości między telefonem a komputerem są szyfrowane na całej drodze.

## Porównanie

| | OpenKamil | Viktor | Agenci w chmurze (Lindy, Dust) |
| --- | --- | --- | --- |
| **Cena** | **0 zł**, także dla firm | Od 50 USD miesięcznie za cały zespół, po darmowych kredytach na start | Lindy od 49,99 USD, Dust od 24 EUR, za osobę miesięcznie |
| **Co zużywa zadanie** | Limity Twojego planu Claude lub ChatGPT. Bez kupowania kredytów | Kredyty: 500–2000 za większe zadanie; 20 000 miesięcznie kosztuje 50 USD, 40 000 kosztuje 100 USD | Kredyty: 5000 (Lindy) lub 8000 (Dust) miesięcznie na osobę w planach powyżej |
| **Raport w każdy poniedziałek** | Bez opłaty za uruchomienie, wlicza się w limity Twojego planu | Każde uruchomienie zużywa kredyty | Każde uruchomienie zużywa kredyty |
| **Gdzie są Twoje dane** | Zadania, pamięć i połączenia zostają w aplikacji na Twoim komputerze | Na serwerach Viktora, domyślnie w USA | Na serwerach dostawcy. W Dust wybierasz UE albo USA |

Kamil pracuje, gdy komputer jest włączony; usługi w chmurze działają całą dobę. Wiadomości ze Slacka docierają do niego przez przekaźnik OpenKamil, a treść zadania trafia do Twojego dostawcy AI.

<sub>Sprawdzone 31 grudnia 2026, ceny bez podatku: [cennik](https://viktor.com/pricing) i [bezpieczeństwo](https://viktor.com/security) Viktora, [cennik Lindy](https://www.lindy.ai/pricing), [cennik](https://dust.tt/home/pricing) (24 EUR przy płatności za rok) i [bezpieczeństwo](https://dust.tt/home/security) Dust. OpenKamil nie jest powiązany z tymi firmami, a nazwy należą do ich właścicieli. [Pełne porównanie z Viktorem](https://openkamil.com/pl/porownanie/viktor/)</sub>

## Pierwsze kroki

Potrzebujesz Maca z procesorem Apple (M1 lub nowszy, macOS 13 lub nowszy) albo komputera z Windows 10 lub nowszym (64-bit) oraz konta Claude albo ChatGPT. Codex, czyli program ChatGPT, z którego korzysta Kamil, jest w każdym planie ChatGPT, także darmowym. Od limitów planu zależy, ile Kamil zrobi w ciągu dnia.

1. Pobierz aplikację na [Maca](https://openkamil.com/pobierz/OpenKamil-mac.dmg) albo [Windows](https://openkamil.com/pobierz/OpenKamil-windows.exe) i otwórz ją. Kroki przy pierwszym otwarciu są [tuż pod przyciskami pobierania](#openkamil).
2. Zaloguj się do swojego konta AI. Aplikacja pobierze oficjalny program dostawcy, Claude Code albo Codex, a logujesz się na stronie dostawcy.
3. Daj Kamilowi pierwsze zadanie w aplikacji: „Podsumuj ten arkusz na jednej stronie”.
4. Wybierz **Dodaj do Slacka**, jeśli ma z niego korzystać cały zespół. Na kanale wpisz `/invite @Kamil`.

> Wersja na Windows jest nowa. Jeśli coś nie działa, [napisz nam](https://github.com/jann5/openkamil-app/issues).

Do Kamila napiszesz też z Telegrama i mailem. Discord jest na próbę: jeszcze go sprawdzamy, więc coś może nie zadziałać. Jak to wszystko ustawić, opisuje [konfiguracja](docs/konfiguracja.md). W **Ustawienia → Konta AI** podłączysz również GitHub Copilot, Gemini i Grok. Tych trzech nie sprawdziliśmy jeszcze na prawdziwych kontach.

## Warto wiedzieć

**Kto może zlecać Kamilowi pracę?** Właściciel, bo Kamil pracuje na jego koncie AI. Prośby reszty zespołu czekają na zgodę właściciela. Kto nie chce czekać, instaluje OpenKamil i podłącza swoje konto AI. Wtedy prośby tej osoby ze Slacka trafiają do jej własnego Kamila.

**Gdzie trafiają moje dane?** Kamil i jego pamięć są na Twoim komputerze. To, czego wymaga zadanie, trafia do dostawcy AI, którego konto podłączysz, i do narzędzi użytych w zadaniu. Wiadomości ze Slacka docierają do komputera przez przekaźnik OpenKamil, który przechowuje je w UE, gdy komputer jest wyłączony. Szczegóły opisuje [polityka prywatności](https://openkamil.com/pl/prywatnosc/).

**Czy wyśle coś bez pytania?** Jeśli powiesz mu dokładnie, co i komu wysłać, wyśle. Jeśli sam wpadnie na taki krok, pokaże go i poczeka. Płatność zawsze czeka na Twoją zgodę. Na stałe zadanie zgadzasz się raz, przy jego tworzeniu.

**Czy może pracować całą dobę?** Tylko gdy komputer jest włączony. Jeśli znasz Dockera, możesz postawić go na własnym serwerze.

<details>
<summary><strong>Kamil na własnym serwerze (wersja próbna)</strong></summary>

<br>

> Tej drogi nie sprawdziliśmy jeszcze od początku do końca. Do codziennej pracy użyj aplikacji na komputer.

Potrzebujesz Pythona 3.12, [uv](https://docs.astral.sh/uv/) i Dockera. W głównym folderze repozytorium wpisz:

```bash
uv run openkamil podlacz slack
```

Polecenie otworzy Slacka z [gotowym manifestem aplikacji](src/openkamil/kanaly/slack_manifest.yml), sprawdzi tokeny i zapisze je w lokalnym pliku `.env`. Ustaw tam też `OPENKAMIL_BAZA_HASLO`, czyli hasło bazy danych. Pozostałe ustawienia są w [przykładowej konfiguracji](.env.example). Potem uruchom serwer:

```bash
docker compose up -d
```

Napisz do Kamila na Slacku „cześć”, żeby poznał Twoje imię, a potem podłącz konto AI i wskaż właściciela:

```bash
docker compose exec kamil openkamil podlacz ai
```

Polecenie poda adres logowania Claude albo ChatGPT do otwarcia w przeglądarce, a na koniec sprawdzi konto krótkim zadaniem. Slack działa w trybie Socket Mode, więc serwer nie potrzebuje publicznego adresu.

</details>

## Pomóż przy projekcie

Zgłoszenia błędów, pomysły i zmiany w kodzie są mile widziane. Zacznij od [instrukcji dla współtwórców](CONTRIBUTING.md) i zgłoszeń z etykietą [good first issue](https://github.com/jann5/openkamil-app/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22). Nazwy i komentarze w kodzie są po polsku.

```bash
uv sync --locked
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
uv run openkamil serwer
```

Ostatnie polecenie uruchamia lokalny serwer pod adresem `http://127.0.0.1:8000`, ze sprawdzeniem stanu pod `/zdrowie`.

| Katalog | Zawartość |
| --- | --- |
| [`src/openkamil/`](src/openkamil/) | Python 3.12 i FastAPI: rozmowy, komunikatory, dostawcy AI, klient MCP |
| [`web/aplikacja/`](web/aplikacja/) | Interfejs aplikacji: React i TypeScript |
| [`desktop/`](desktop/) | Aplikacja na Maca i Windows: Electron |
| [`migrations/`](migrations/) · [`tests/`](tests/) | Migracje bazy danych i testy |

Masz problem z bezpieczeństwem? Nie zakładaj publicznego zgłoszenia. Zrób to według [SECURITY.md](SECURITY.md).

## Licencja

Kod OpenKamil jest jawny, na licencji [PolyForm Shield 1.0.0](LICENSE.md). Możesz go za darmo czytać, używać i zmieniać, także w pracy. Nie możesz zbudować z niego produktu, który konkuruje z OpenKamil. To skrót, rozstrzyga tekst licencji. Cudze składniki mają własne licencje, spisane w [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

[Strona projektu](https://openkamil.com/pl/) · [Historia zmian](CHANGELOG.md) · [Zgłoszenia](https://github.com/jann5/openkamil-app/issues)
