# Konto OpenKamila

Logowanie kodem z maila, lista urządzeń, zmiana maila i usunięcie konta. Osobny Worker i osobna baza D1, bez Stripe i bez treści rozmów. **Nic z tego nie jest wdrożone**, a `KONTO` w `wrangler.json` stoi na `wylaczone`.

Konto to książka adresowa. Wpis na liście niczego nie otwiera: o dostępie do Kamila decyduje komputer, na którym pracuje.

## API

Adresy pod `https://openkamil.com/konto/`. Każde żądanie ma nagłówek `x-openkamil: 1`, a po zalogowaniu `authorization: Bearer <sesja>`. Język: `?jezyk=pl|en` albo `accept-language`. Błąd to `{ kod, detail }`, gdzie `detail` jest gotowym zdaniem dla człowieka.

| Żądanie | Dane | Odpowiedź |
|---|---|---|
| `POST kod` | `email`, `jezyk`, `warunki: true` (człowiek widział zdanie o warunkach konta) | `proba`, `wazny_s` (ile jeszcze działa kod), `nowy_za_s` (po ilu sekundach pokazać „Wyślij jeszcze raz”) |
| `POST wejscie` | `proba`, `kod`, `urzadzenie: { znak, nazwa, rodzaj, kamil, klucz? }` | `sesja`, `urzadzenie` (numer), `mail` |
| `GET moje` | | `mail`, `potwierdza` (`id, nazwa, ten` albo null), `zmiana` (`co, kiedy, komputer, odezwal` albo null), `komputery[]` (`id, nazwa, rodzaj, serwer, ostatnio, zalogowane, ten, odlaczony, adres`), `urzadzenia[]` (`id, nazwa, rodzaj, wejscie, ostatnio, zalogowane, ten`) |
| `GET stan` | | `zalogowane`, `mail` i `zmiana` (tylko zalogowanemu), `odlaczone[]` (`id, kiedy, podpis` albo `podpis: null`). Pyta komputer z Kamilem, także wylogowany i odłączony. `odlaczony: true` (także przy 401) dostaje odłączony komputer, który założył konto |
| `POST usuniete` | `id` | `ok`. Komputer z Kamilem potwierdza, że usunął klucz; dopiero wtedy znika nazwa i znak |
| `POST to-urzadzenie` | `nazwa?`, `kamil?`, `adres?` | `ok` |
| `POST prosba` | `komputer` (numer z `moje`), `nr` (32 znaki hex) | `ok`. Nowe urządzenie zapowiada prośbę o dostęp, zanim wyśle ją przekaźnikiem |
| `POST prosba/sprawdz` | `nr` | `id, nazwa, odlaczone, podpis` urządzenia, które prosi. Tylko dla komputera z tej prośby, inaczej 404 |
| `POST prosba/to-nie-ja` | `nr` | `ok`. „To nie ja”: tamto urządzenie wypada z konta |
| `POST wpust` | | `wpust`. Tylko komputer z Kamilem: jednorazowe wejście dla urządzenia połączonego kodem QR |
| `POST wejscie-qr` | `wpust`, `urzadzenie` | jak `wejscie` |
| `POST urzadzenia/<id>/odlacz` | `podpis?` | `ok` |
| `POST wyloguj` | `podpis?` | `ok`, to urządzenie znika z listy |
| `POST wyloguj-wszedzie` | | `ok` |
| `POST zgoda` | `co`: `usun` albo `mail` | `numer`, `urzadzenie`. Tylko komputer, który założył konto. Numer działa tylko do tego, na co go wydano. Odłączony dostaje go wyłącznie na `usun` |
| `POST usun-konto` | `numer`, `podpis`, `jezyk` | `usuniete: true`, a bez potwierdzenia komputera `czeka` (najwcześniejsza data; null, gdy prośba czeka już na niego) |
| `POST mail` | `nowy`, `numer`, `podpis`, `jezyk` | `wazny_s`. Kod idzie na nowy adres |
| `POST mail/kod` | `kod` | `mail`, a bez komputera na koncie `czeka` (data) |
| `POST zmiana/odwolaj` | | `ok`. Odwołuje zaczętą albo czekającą zmianę |
| `POST zyje/numer` | `klucz` | `numer`. Bez sesji, dla komputera, który mógł założyć konto |
| `POST zyje` | `klucz`, `numer`, `podpis`, a przy decyzji `decyzja: usun` albo `zostaw`, `konto`, `od`, `jezyk` | `zna` (ten klucz założył jakieś konto), `prosby[]` (`konto, mail, od`): prośby o usunięcie, które czekają, `urzadzenia[]`: numery tego komputera na kontach, które założył |
| `GET odwolaj?z=…`, `POST odwolaj?z=…` | | strona z maila, bez naszego nagłówka. Odwołuje dopiero przycisk, bo linki otwierają też skanery poczty |

- `rodzaj`: `komputer`, `serwer`, `telefon`, `przegladarka`. `kamil: true` znaczy, że na tym komputerze pracuje Kamil.
- `znak`: 64 losowe znaki hex, które urządzenie tworzy raz i trzyma razem z sesją. Po nim wraca na swoje miejsce na liście. Nigdzie go nie pokazujemy.
- `wejscie`, błędy: `zly` (ma `zostalo`), `proby`, `wygasl`, `urzadzenie`.
- `kod`, błędy: `email`, `za_duzo_prob` (429, ma `za_minut`), `poczta`, `proba`, `wylaczone`.
- Klucz sesji, 401: `wylogowano` znaczy, że ktoś zakończył sesję (albo wypchnęło ją 51. urządzenie), `zaloguj` znaczy, że klucz wygasł. Po żadnym z nich telefon nie kasuje swojego klucza do komputera ani niewysłanych wiadomości.
- `podpis`: do 4000 znaków `A-Z a-z 0-9 _ . ~ -`. Konto go nie ocenia, tylko przekazuje. Nieczytelny traktuje jak brak, bo odłączenie ma zadziałać zawsze.
- `odlaczony: true`: komputer z Kamilem, który ktoś odłączył. Ekran pokazuje go osobno, żeby złodziej skrzynki nie schował serwera przed właścicielem.
- Czy komputer jest teraz włączony, wie przekaźnik, nie konto. `ostatnio` ma dokładność około 5 minut.

- `klucz`: klucz publiczny komputera do potwierdzeń (P-256, 65 bajtów w base64url).
- `podpis` w `usun-konto` i `mail`: ECDSA z SHA-256, `r||s` w base64url, pod tekstem `openkamil-konto|1|<usun albo mail>|<numer urządzenia>|<numer>|<mail>`. Przy usunięciu `mail` to obecny adres, przy zmianie nowy.
- `podpis` w `zyje`: ten sam klucz i zapis, pod tekstem `openkamil-zyje|1|<numer>|<decyzja>|<konto>|<od>`. Bez decyzji trzy ostatnie pola są puste.
- Zmiany, błędy: `na_komputerze` (ma `komputer`), `zgoda`, `ten_sam`, `zajety`, `czeka`.

## Zmiana maila i usunięcie konta

- **Potwierdza jeden komputer:** ten, którego zalogowanie założyło konto. Skrót jego znaku i klucz zapisują się razem z kontem i nigdy się nie zmieniają. Złodziej skrzynki może dodać własny komputer, ale nie zrobi z niego potwierdzającego.
- **Wylogowany albo odłączony pierwszy komputer:** podpisem, bez logowania, zawsze usunie konto, więc właściciel ma wyjście, choćby ktoś ze skrzynką wylogowywał go i odłączał bez końca. Mail zmieni po „Wyloguj wszędzie”, a po odłączeniu (także własnym „Wyloguj”) dopiero, gdy znowu się zaloguje: inaczej skradziony i odłączony laptop przejąłby konto. Jego ostatnia sesja zostaje na zawsze jako ślad, o które konto chodzi.
- **Zgoda jest jednorazowa:** numer działa 5 minut i znika przy pierwszym użyciu, więc nie da się jej powtórzyć ani kliknąć dwa razy.
- **Zmiana maila:** stary adres działa, dopóki ktoś nie poda kodu z nowego. O tym, że nowy adres ma już konto, mówimy dopiero po dobrym kodzie. Stary adres dostaje wiadomość bez nowego adresu.
- **Konto bez takiego komputera** (założone na telefonie albo w przeglądarce): 7 dni i wiadomość na stary adres z linkiem do odwołania. Odwoła też każde urządzenie z konta. Bez wysłanej wiadomości zmiana się nie wykona. Wykonuje ją co godzinę cron.
- **Komputer, który założył konto, przepadł:** o usunięcie prosi każde zalogowane urządzenie. Konto znika, gdy od prośby minęło 7 dni, a tamten komputer milczy od 21 dni. Gdy odezwie się po prośbie, samo nic się nie dzieje: czeka na decyzję w jego oknie, także wylogowanym i odłączonym. Maila bez niego nie zmieni nikt.
- **„Odezwał się”** znaczy: podpisał kluczem z założenia konta świeży numer (`zyje`). Sesja, logowanie, odłączenie i „Wyloguj wszędzie” nie ruszają tej daty (`konta.slyszany`). Liczy się chwila wydania numeru, więc powtórzony podpis niczego nie przedłuży. O tym, czy konto ma taki komputer, rozstrzyga klucz na koncie, nie wpis na liście, a wpis nie znika po roku.
- **Warunki konta:** gdy aplikacja pokazała zdanie o warunkach, przy pierwszym udanym logowaniu zapisujemy na koncie wersję (`WARUNKI` w `teksty.js`) i chwilę. Kolejne logowania tego nie zmieniają, dopóki nie zmieni się wersja. Nikogo to nie wylogowuje.
- **Po usunięciu** w tabelach nie zostaje nic o koncie. Skróty limitów znikają w 2 godziny. Kopia do odtworzenia bazy (D1 Time Travel) trwa 30 dni na planie płatnym, 7 na darmowym. Usunięcie działa też przy wyłączonym `KONTO`.

## Zasady

- **Kod:** 8 znaków z 32, 10 minut, jednorazowy. W bazie tylko HMAC. Pięć pomyłek kończy próbę tego urządzenia, nie cudzą.
- **Limity maili:** z jednej sieci 5 na godzinę, na skrzynkę 8, potem i tak jeden co 10 minut. Razem `MAILE_NA_GODZINE`. Gdy nic nie wyszło, a w skrzynce nie leży działający kod, odpowiedź mówi to wprost.
- **Poczta:** wysyłka od razu, z jedną powtórką, bez kolejki, bo człowiek czeka przy ekranie. Awaria nie zużywa prób.
- **Sesja:** 180 dni od ostatniego użycia, w bazie tylko skrót.
- **Odłączenie nie usuwa klucza.** Konto podaje komputerowi podpis zaufanego urządzenia albo jego brak. Komputer sprawdza podpis na własnej liście: bez ważnego tylko wstrzymuje dostęp, a telefon dalej może zatrzymać odzyskanie. Każdą zmianę `kiedy` albo `podpis` załatwia raz.
- **Ślad po odłączeniu:** zostaje przez rok, także gdy urządzenie zaloguje się ponownie, żeby dowiedział się o nim komputer, który długo spał. Nazwa i znak znikają po `usuniete` od komputera, najpóźniej po roku.
- **„Wyloguj wszędzie”** zgłasza telefony i przeglądarki jako odłączone bez podpisu.
- **`adres` komputera** to pokój na prośby, numer i klucz publiczny komputera. Widzą go tylko urządzenia z tego konta i sam nikogo nie wpuszcza: zgodę daje człowiek przy komputerze albo zaufane urządzenie.
- **Prośba o dostęp** zostawia na koncie numer i to, kto prosi, na godzinę. Bez kluczy i cyfr.
- **Wpust** działa raz i 15 minut. Nie ma go w kodzie QR: urządzenie dostaje go zaszyfrowany od komputera, gdy już jest połączone.
- **51. urządzenie** kończy sesję najdawniej używanego. To nie jest odłączenie i komputer się o nim nie dowiaduje.
- **Adres IP:** tylko jako HMAC w limitach, sprzątany co godzinę.

## Przypomnienie „25 stycznia”

`POST przypomnij` z `{ mail, jezyk }` odpowiada `200 {"ok":true}` nowemu i zapisanemu adresowi tak samo, `400` złemu, `429` przy nadmiarze prób (20 na godzinę z jednej sieci, 600 razem) i `410`, gdy wysyłka już ruszyła. Zapis niczego nie wysyła, data też nie. Działa niezależnie od `KONTO`.

`PRZYPOMNIENIE` ma trzy stany:
- `wylaczone`: zbieramy adresy, nic nie wychodzi. Tak jest domyślnie i po każdym wdrożeniu bez `--var`.
- `proba`: mail dostają tylko zapisane adresy z sekretu `TEST_ADRESY`.
- `wlaczone`: co godzinę (17 minut po pełnej) wychodzi partia, a zapisy są zamknięte, także po późniejszym wyłączeniu.

**Kolejność wdrożenia:** najpierw `npx wrangler d1 migrations apply openkamil-konto --remote` (0003), dopiero potem Worker. Bez tej tabeli przestaje działać usuwanie konta.

Włączenie: `npx wrangler deploy --var KONTO:wlaczone --var MAILE_NA_GODZINE:60 --var PRZYPOMNIENIE:wlaczone`. Każde następne wdrożenie też musi mieć te zmienne. Ile osób czeka: `npx wrangler d1 execute openkamil-konto --remote --command "SELECT COUNT(*) AS razem, COUNT(wyslano) AS zalatwione FROM przypomnienia"`.

- **Najwyżej raz:** znak trafia do bazy przed wysłaniem i nie ma powtórki. Po przerwaniu ktoś może nie dostać maila, ale nikt nie dostanie dwóch. Do kolejki wraca tylko adres, którego Cloudflare na pewno nie przyjął (limit, zawieszona poczta).
- **Kody mają pierwszeństwo:** przypomnienia wychodzą, dopóki maili z ostatniej doby jest mniej niż `POCZTA_NA_DOBE` minus `DLA_KODOW` (200 − 100). Kody tego nie sprawdzają i mają swój `MAILE_NA_GODZINE`. Gdy Cloudflare podniesie dzienny limit, zmień `POCZTA_NA_DOBE` i `PRZYPOMNIENIA_NA_GODZINE`.
- **Usuwanie:** link z maila pokazuje przycisk, kasuje dopiero kliknięcie. Adres znika też razem z kontem, 7 dni po wysyłce, a bez niej 28.02.2027.

## Testy

`node --test testy/*.test.mjs`. Podgląd maila: `node testy/podglad-maila.mjs /tmp/mail.html`, pozostałych: `… /tmp/mail.html zmiany`, przypomnienia: `… /tmp/mail.html przypomnienie`.

## Przed włączeniem

1. Zgoda na politykę prywatności i maile o zmianach na koncie (`teksty.js`, od `mailZKodemZmiany` w dół). Mail z kodem do logowania jest zatwierdzony.
2. `contact@openkamil.com` odbiera pocztę, bo podają go te maile.
3. Baza w UE: `npx wrangler d1 create openkamil-konto --jurisdiction=eu`, numer do `wrangler.json`, potem migracje.
4. `npx wrangler secret put SEKRET` (co najmniej 32 znaki). Zmiana sekretu unieważnia kody w drodze. Nie zmieniaj go do 28.02.2027, dopóki w bazie są zapisy na przypomnienie: ta sama osoba mogłaby dostać drugiego maila, a usunięcie konta nie znalazłoby starego zapisu.
5. Adres `/konto/*` obsługuje Worker strony i przekazuje prośby tutaj przez service binding `KONTO` do `openkamil-konto`. Binding dopisz dopiero, gdy Worker konta już istnieje, bo inaczej wdrożenie strony się nie uda.
6. Próba: `KONTO` na `test` i `TEST_ADRESY`, na końcu `wlaczone`. Przed szerokim włączeniem sprawdzenie, że o kod prosi człowiek (Turnstile), bo limit wszystkich maili może wyczerpać ktoś z wieloma sieciami. Na `/start/` trzeba wtedy dopisać `https://challenges.cloudflare.com` do `frame-src` w `web/aplikacja/index.html`.
