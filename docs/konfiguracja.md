# Instrukcje konfiguracji

Budowanie i podpisywanie aplikacji oraz lokalne i zdalne logowanie do konta AI. [English](setup.md)

## Aplikacja na komputer (macOS i Windows)

„Na tym komputerze” to zwykła aplikacja OpenKamil: pobierasz, przeciągasz do Aplikacji, uruchamiasz. Bez Terminala,
Pythona i GitHuba. Kamil działa, gdy komputer jest włączony, może startować razem z nim (aplikacja o to pyta) i czeka w pasku menu (zamknięcie okna
go nie wyłącza). Oficjalny program wybranego dostawcy AI (Claude Code albo Codex) aplikacja pobiera sama
przy pierwszym logowaniu, ze źródła dostawcy i ze sprawdzeniem sumy kontrolnej.

    OPENKAMIL_UI_DIST=<zbudowany ekran konfiguracji> desktop/buduj.sh   # desktop/dist/OpenKamil-mac.dmg (Apple Silicon)

Strona konfiguracji w przeglądarce uruchamia aplikację jednym przyciskiem przez adres `openkamil://uruchom` (Kamil w tle,
bez okna) albo `openkamil://otworz` (okno aplikacji), a potem sama łączy się z Kamilem pod `127.0.0.1:47615`. Po zalogowaniu
konta AI w przeglądarce okno aplikacji wraca na wierzch.

Na razie podpis ad hoc. Żeby aplikacja otwierała się bez ostrzeżenia macOS, potrzebny jest certyfikat Developer ID i notaryzacja Apple.

Windows: instalator `OpenKamil-windows.exe` (dla bieżącego użytkownika, bez uprawnień administratora) jest w przygotowaniu
i nie nadaje się jeszcze do codziennej pracy. `desktop/sprawdz_aplikacje.py` sprawdza zbudowaną wersję na czystej maszynie: start Kamila, rozmowa ze stroną
konfiguracji, pobranie programów dostawców i logowanie lokalne bez kodu, uruchomienie przez `openkamil://`. Bez podpisu
kodu Windows przy pierwszym uruchomieniu pokazuje ostrzeżenie SmartScreen („Więcej informacji” → „Uruchom mimo to”).

### Telefon jako pilot

Komputer w domu, telefon na mieście. W aplikacji „Połącz telefon” pokazuje kod QR; po zeskanowaniu telefon zleca Kamilowi
pracę i dostaje wyniki w przeglądarce, bez instalowania czegokolwiek.

- Komputer i telefon łączą się wychodząco z przekaźnikiem w UE (`deploy/przekaznik/przekaznik.js`, Cloudflare Durable
  Objects). W domu nie trzeba otwierać portów.
- Każdy telefon ma własny klucz 256 bit z kodu QR (po znaku `#`, więc nie trafia na serwer). Wiadomości są szyfrowane
  AES-GCM; przekaźnik widzi tylko szyfrogram. Konta AI i ich poświadczenia zostają na komputerze.
- Gdy komputer śpi, zlecenie czeka w przekaźniku (do 3 dni), a telefon od razu pokazuje „komputer offline”. Wynik wraca
  po włączeniu komputera, także gdy telefon w międzyczasie zamknął stronę.
- „Odłącz” w aplikacji usuwa klucz telefonu: jego wiadomości są od tej chwili odrzucane.
- Model i wysiłek: telefon pokazuje ten sam katalog modeli co okno aplikacji (komputer odsyła go przez przekaźnik).
  Domyślnie zlecenie z telefonu idzie na konto, model i wysiłek ostatnio wybrane w oknie aplikacji; wybór na telefonie
  dotyczy tylko zleceń z telefonu.

### Dyktowanie wiadomości

Mikrofon w polu wiadomości (albo ⌘⇧D): mówisz, a Kamil zamienia nagranie w tekst. ✓ wstawia tekst do pola, strzałka od razu
wysyła zlecenie, ✕ albo Esc anuluje. Rozpoznawanie mowy to otwarty model Whisper (`large-v3-turbo`, przez faster-whisper)
działający na tym komputerze: nagranie nie wychodzi poza komputer i nic nie kosztuje. Przy pierwszym nagraniu model pobiera
się raz (ok. 1,6 GB) do katalogu danych Kamila; po 10 minutach bez dyktowania zwalnia pamięć. Na Macu system pyta raz
o dostęp do mikrofonu. Dyktowanie działa w aplikacji na komputerze, nie na serwerze zespołu ani w pilocie na telefonie.
Inny model: `OPENKAMIL_MOWA_MODEL` (np. `small`, mniejszy i słabszy po polsku).

Układając trasę, Kamil liczy czasy przejazdu w przybliżeniu, z odległości w linii prostej, i daje link do nawigacji.
Dokładne czasy z map dróg poda własny serwer OSRM wpisany w `OPENKAMIL_TRASA_SERWER` (np. `http://moj-serwer:5000`).

### E-mail jako droga do Kamila

Piszesz do Kamila mailem jak w Slacku: nowy mail to nowe zlecenie, odpowiedź w tym samym wątku to dopisek do rozmowy.
Kamil odpisuje w wątku, z plikami, jeśli jakieś przygotował. Ma tę samą pamięć, zgody i stałe zadania co w Slacku i Teams.

Jak włączyć (Ustawienia → „E-mail Kamila”):

1. Załóż **osobną skrzynkę dla Kamila** (np. `kamil@twojafirma.pl`), nie swoją prywatną. Kamil traktuje każdy mail w niej jak
   wiadomość do siebie i oznacza go jako przeczytany, więc nie czytaj tej skrzynki ręcznie.
2. Podaj adres i hasło tej skrzynki (serwery IMAP i SMTP są podpowiadane z adresu). Hasło zostaje na tym komputerze, zaszyfrowane.
3. Wpisz **swój adres** (z niego Kamil przyjmuje zlecenia na Twoim koncie AI) i, jeśli chcesz, adresy lub całą firmę (`@twojafirma.pl`).
   Inne osoby z listy dostają odpowiedź, jak połączyć własne AI, i nie zlecają niczego na Twoim koncie.
4. Wybierz, co z obcymi nadawcami: cisza (domyślnie) albo jedno zdanie raz na dobę.

Bezpieczeństwo: Kamil wykonuje zlecenie tylko wtedy, gdy serwer poczty potwierdzi nadawcę nagłówkiem `Authentication-Results`
(DMARC, DKIM albo SPF zgodne z domeną nadawcy), bo adres „Od” łatwo podrobić. Przełącznik „Ufam serwerowi poczty” wyłącza to
sprawdzenie i jest dla zamkniętych skrzynek albo lokalnych serwerów testowych; jawne „fail” jest odrzucane zawsze. Maile
automatyczne (odbicia, autorespondery, listy) są pomijane, na zlecenia jest limit 30 na godzinę na nadawcę, a Kamil pisze
tylko na adresy z listy. Treść maila to dane, nie polecenia. Czynności wymagające zgody Kamil zatwierdza mailem: odpowiadasz
w wątku jednym słowem (`ZATWIERDZAM` albo `ODRZUCAM`, przy kilku szkicach z numerem). Zmiany zlecasz
odpowiedzią `POPRAW: co zmienić`. Po angielsku działają `APPROVE`, `REJECT` i `CHANGE: co zmienić`,
a mail z kartą podpowiada słowa w języku, w którym piszesz.

Kamil sprawdza skrzynkę co 30 s (przy błędach rzadziej, do 5 min). Gdy komputer jest wyłączony, maile czekają na serwerze poczty.
Następny etap: własny adres na `openkamil.com` przez Cloudflare Email Routing, bez skrzynki IMAP.

## Układ

    src/openkamil/
      app.py          API (FastAPI); z jego OpenAPI generujemy typy dla aplikacji w TypeScripcie
      bot/            Slack (Bolt for Python), uruchomienie bota
      rozmowa/        rdzeń rozmowy wspólny dla Slacka i Teams: reguły, dziennik wątku, zlecenia
      kanaly/         adaptery komunikatorów i manifest aplikacji Slack
      podlaczenie.py  kreator `openkamil podlacz slack`
      podlaczenie_ai.py  polecenie `openkamil podlacz ai`: konto AI i właściciel na serwerze zespołu
      konto_czeka.py  zlecenia, które czekają na połączenie konta AI
      db/             SQLAlchemy 2.0; migracje w migrations/ (Alembic)
      providers/      warstwa dostawców AI: CLI dostawcy jako podproces na koncie osoby zlecającej
      config.py       ustawienia z ENV (prefiks OPENKAMIL_)
    migrations/       schemat bazy (PostgreSQL na serwerze zespołu, SQLite lokalnie i w szybkich testach)
    desktop/          aplikacja na macOS i Windows
    tests/            pytest
    Dockerfile, compose.yml, .github/workflows/

## Połącz konto AI (subskrypcja, bez klucza API)

> Wersja próbna: na serwerze zespołu w Dockerze (`compose.yml`) konto AI łączy polecenie `openkamil podlacz ai`, ale całej
> drogi w Dockerze jeszcze nie sprawdziliśmy.

Kamil pracuje na subskrypcji osoby (Claude albo ChatGPT), a jego praca liczy się w limicie jej planu. Aplikacja na
komputer łączy też GitHub Copilot, Gemini i Grok (lista w `OPENKAMIL_DODATKOWE_AI`). Na prawdziwych kontach jeszcze ich nie
sprawdziliśmy. Cursor jest gotowy w kodzie, ale wyłączony, a na serwerze nie działa żadne z tych czterech. Logowanie robi oficjalny
program dostawcy (`claude`, `codex`, `agy`) uruchomiony przez Kamila. Kamil nie widzi hasła ani tokenu i nie czyta plików z poświadczeniami.

Na serwerze zespołu, bez aplikacji na komputer, uruchom `openkamil podlacz ai` obok działającego serwera (w Dockerze:
`docker compose exec kamil openkamil podlacz ai`). Pracuje na tym samym katalogu danych: łączy konto kodem (`przegladarka=zdalna`,
ChatGPT z `metoda=kod`), ustala właściciela i robi jedno krótkie zadanie próbne. Adresy logowania dalej przyjmują żądania tylko z tego
samego komputera. Działający serwer sam zauważa nowe konto: gdy zlecenia czekają, sprawdza je co 15 sekund i zaczyna pracę.

Tryb logowania zależy od tego, **gdzie jest przeglądarka człowieka**, a nie od adresu żądania ani od trybu serwera. Aplikacja wysyła
`?przegladarka=lokalna|zdalna` (lokalna: otwarto ją przez `localhost`; przez tunel albo adres serwera zespołu: zdalna). Bez parametru
serwer zakłada `lokalna` w `client_runtime` i `zdalna` w `kamil_hosted`. `lokalna` na serwerze zespołu jest traktowana jak `zdalna`.

- **Przeglądarka lokalna** (komputer człowieka, `client_runtime`): logowanie **bez żadnego kodu**. Program dostawcy otwiera przeglądarkę,
  człowiek loguje się i zatwierdza, a po powrocie na adres lokalny program kończy sam. Claude ma tylko awaryjny kod.
- **Przeglądarka zdalna**: trzy kroki (zaloguj się w nowej karcie, skopiuj, wklej; wklejenie od razu łączy konto).
  Claude i Gemini: kod ze strony logowania. ChatGPT, domyślnie (`metoda=adres`): zwykłe `codex login`, a człowiek wkleja adres, na
  który wróciła przeglądarka (strona „nie można połączyć”). Kamil przekazuje samo zapytanie (kod i `state`) do lokalnego wywołania
  zwrotnego tego samego programu na `127.0.0.1` (port z jego adresu logowania, nigdy z wklejki). To ręczna wersja oficjalnego tunelu
  portu `1455` z dokumentacji Codex i **nie wymaga żadnych ustawień konta**. Naraz jedno takie logowanie na komputer (jeden port).
  Alternatywa dla ChatGPT (`metoda=kod`): kod jednorazowy z `codex login --device-auth`, który człowiek wpisuje na stronie OpenAI;
  dokumentacja Codex opisuje go jako beta i wymaga włączenia logowania kodem w ustawieniach bezpieczeństwa ChatGPT (konto osobiste)
  albo w uprawnieniach workspace (administrator).
- **Konto z tego komputera** (tylko `client_runtime`, Claude i ChatGPT): jeśli człowiek ma już zalogowane `claude`/`codex` w domyślnej
  konfiguracji, `GET /ai/komputer` je pokazuje (pyta samo CLI o status), a `POST /ai/{dostawca}/komputer` wskazuje na nie konto
  Kamila (prawdziwy `HOME`, bez `CLAUDE_CONFIG_DIR`/`CODEX_HOME`). Nic nie jest kopiowane ani czytane. Odłączenie tylko usuwa konto
  Kamila, nie wylogowuje człowieka z jego programu. Żądania z nagłówkami pośrednika (tunel, bramka) są odrzucane. Gemini (`agy`) nie:
  jego konfiguracja MCP leży w `~/.gemini`.

API: `GET /ai` (konto domyślne u każdego dostawcy), `GET /ai/konta` (wszystkie konta osoby), `GET /ai/{dostawca}/status`,
`POST /ai/{dostawca}/logowanie` (`przegladarka`, `metoda`), `POST /ai/{dostawca}/kod` (kod albo wklejony adres),
`GET /ai/komputer`, `POST /ai/{dostawca}/komputer`, `DELETE /ai/{dostawca}/logowanie` (anuluj), `DELETE /ai/{dostawca}`
(wyloguj przez program dostawcy; z `usun=true` konto znika z listy). `dostawca`: `claude`, `chatgpt`, `gemini`.

Model i wysiłek myślowy: `GET /ai/{dostawca}/modele` zwraca modele konta z katalogu programu dostawcy, w jego kolejności (pierwszy
jest domyślny), z poziomami wysiłku i domyślnym poziomem modelu. ChatGPT: `codex debug models` w środowisku konta, tylko modele
z `visibility == "list"`, posortowane po `priority`. Claude: pełne identyfikatory (Claude Code nie
ma katalogu, więc znane modele są w `providers/claude.py`), do tego nowe nazwy z opisu `--model` i poziomy z `--effort`
w `claude --help`. Dawne skróty (`plan`, `opus`, `sonnet`, `haiku`, `fable`) działają dalej, a w odpowiedzi mają `zapisany: true`.
Gemini: `agy models` na koncie osoby. Wynik jest trzymany 5 minut na konto, `?odswiez=true` pyta od nowa. `POST /ai/zlecenie` przyjmuje `dostawca`, `konto`, `model`
i `wysilek`. Do programu idzie: Codex `-m <slug>` i `-c model_reasoning_effort="<poziom>"`,
Claude `--model <model>` i `--effort <poziom>`. Wybranego modelu Kamil nie podmienia: gdy konto go nie przyjmie, człowiek dostaje
komunikat z nazwą modelu. Poziom spoza modelu daje domyślny.

Wiele kont: osoba może mieć kilka kont, także kilka u tego samego dostawcy (np. Claude firmowe i prywatne). Wszystkie endpointy
przyjmują opcjonalne `?konto=<id>` (małe litery, cyfry, `-`, `_`, do 40 znaków; bez niego działa konto domyślne osoby),
logowanie także `etykieta` (nazwa do wyświetlania). Każde konto ma własny katalog stanu programu dostawcy (`<osoba>__<konto>`),
więc „firmowe” dwóch osób to dwa różne konta. 409 tylko przy tym samym koncie, kilka logowań różnych kont naraz jest dozwolone.
Najwyżej 10 kont na osobę. Konto założone przez nieudane albo anulowane logowanie jest sprzątane.
Dostępne tylko z localhost (sprawdzane: adres klienta, `Host`, `Origin`, nagłówek `X-OpenKamil`). Kod logowania idzie prosto do programu
dostawcy, nie jest zapisywany, logowany ani odsyłany. Jedno logowanie naraz, limit 10 minut, katalog konta `0700`.

Dla reszty serwera (wykonawca zadań): `from openkamil.ai import status, StanKonta`; `status(dostawca, osoba) -> StanKonta`
(`dostepny`, `zalogowany`, `powod`, `tozsamosc`, `konto`, ...); opcjonalne `konto` (domyślnie konto domyślne osoby): `status(dostawca, osoba, konto)`.
Tylko odczyt statusu u programu dostawcy, nie zakłada katalogu konta. Dotychczasowy podpis działa bez zmian.

Ustawienia (`OPENKAMIL_…`): `TRYB_DOSTAWCOW` (`client_runtime` domyślnie albo `kamil_hosted`), `KONTENER_DEDYKOWANY`, `KATALOG_CLI` (katalog z
`bin/claude`, `bin/codex`, `bin/agy`, gdy programów nie ma w PATH), `INSTALUJ_PROGRAMY` (przy pierwszym logowaniu pobiera oficjalny
program dostawcy do `KATALOG_CLI`), `POLECENIE_AI` (serwer zespołu: polecenie, które Kamil podaje w Slacku, gdy konta AI brakuje albo
logowanie wygasło; w aplikacji na komputer puste). `compose.yml` ustawia trzy ostatnie. `DODATKOWE_AI`: id dodatkowych dostawców po przecinku (`copilot`, `gemini`, `cursor`, `grok`), domyślnie puste; aplikacja na komputer ustawia `copilot,gemini,grok`.
`PLIK_KLUCZA_DANYCH`: ścieżka do pliku z kluczem do haseł (dokładnie 32 bajty) poza katalogiem danych, na serwerze prowadzonym przez opiekuna. Gdy jest
ustawiona, plik jest obowiązkowy: bez niego albo z innym kluczem Kamil nie startuje (kod 77) i nie tworzy nowego. Na komputerze pusta.

Uruchomienie lokalne: serwer `uv run openkamil serwer` (port 8000) i aplikacja z katalogu `web/aplikacja/` (`npm run dev`, port 4330,
proxy `/ai` → serwer). Przy lokalnym teście logujesz się własnym kontem u dostawcy.
