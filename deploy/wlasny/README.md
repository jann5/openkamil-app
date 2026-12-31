# Kamil na własnym serwerze

Człowiek stawia Kamila na swoim komputerze, który chodzi całą dobę. Bez konta u nas, bez opłat i bez centrali.

| Droga | Co człowiek robi |
|---|---|
| Linux x86_64 i arm64 | wkleja jedno polecenie z okna aplikacji (`serwer.sh`) |
| Docker Compose (Unraid, Synology, Proxmox) | `compose.yml` i `seccomp.json` obok siebie, `docker compose up -d`, potem `docker compose exec kamil openkamil polacz` |
| Mac | zwykła aplikacja, nic z tego folderu |

## Z czego to się składa

- `serwer.sh`: krótki skrypt. Sprawdza podpis wydania i skrót narzędzi, dopiero potem cokolwiek uruchamia.
- `narzedzia-NUMER.pyz`: instalator i polecenie `openkamil` w jednym pliku (`src/openkamil/serwer_wlasny` i
  `src/openkamil/serwer_wspolny`), dla Pythona 3.9+ z systemu, bez żadnych bibliotek.
- `wydanie.json` i `wydanie.json.sig`: numer wydania, skrót narzędzi i obraz po skrócie (`…@sha256:…`), podpisane.
- obraz w rejestrze, jeden adres na oba procesory. Buduje go `bake.hcl` z głównego `Dockerfile` i `obraz/Dockerfile`.
- skrzynka na kod jednorazowy: `deploy/przekaznik/skrzynka.js`.

Na serwerze człowieka powstają: `/var/lib/openkamil`, `/usr/local/bin/openkamil`, kontener `openkamil`, wolumen
`openkamil-dane`, sieć `openkamil` i, tam gdzie jest AppArmor, profil `openkamil-kontener`. Klucz do haseł leży
w `/var/lib/openkamil`, osobno od danych. Portów nie otwieramy, SSH, zapory i cudzych kontenerów nie ruszamy.

## Wydanie, krok po kroku

Kolejność ma znaczenie: `wydanie.json` idzie prawie na końcu, bo od tej chwili serwery widzą nową wersję.

1. **openkamil.com**: przekaźnik ze skrzynką (`deploy/przekaznik`) i adresy plików (`pliki.js`). Tylko za pierwszym razem.
   Dopóki nie ma plików, `/serwer.sh` odpowiada 404.
2. **Obraz** z publicznego repozytorium, nigdy z innego folderu: najpierw próba na Ubuntu (niżej), potem ręczna publikacja
   dokładnie tego obrazu, który przeszedł próbę. Zapisz skrót całej listy i rozmiar warstw większego z dwóch procesorów,
   oba są w podsumowaniu publikacji. Pakiet w rejestrze musi być publiczny.
3. **Pliki**: `wydanie.py spakuj WERSJA ghcr.io/jann5/openkamil-serwer@sha256:… ROZMIAR klucz-publiczny KATALOG`.
4. **Podpis** na osobnym komputerze, na którym nic się nie buduje: `wydanie.py podpisz KATALOG KLUCZ_PRYWATNY`.
5. **Znacznik `latest`** w rejestrze na ten sam skrót. Korzysta z niego tylko Compose i bez niego nie pobierze obrazu,
   dlatego ma być przed wgraniem `compose.yml`. Robi to ręcznie uruchamiany `serwer-latest.yml` w publicznym repozytorium.
6. **Wgranie** do magazynu pod `serwer/`: najpierw `narzedzia-NUMER.pyz`, `seccomp.json`, `compose.yml`, potem
   `wydanie.json.sig` i zaraz po nim `wydanie.json`.
7. Za pierwszym razem: `serwer.sh` do magazynu, potem wydanie aplikacji z oknem i poradnik na stronie.
   Przy zmianie `serwer.sh` (nowy klucz albo poprawka) wgraj go po kroku 6.

Podpis jest ważny tylko dla opisu wydania (przestrzeń `openkamil-wydanie`), więc niczego innego podpisanego tym kluczem
nie da się podać za wydanie. Klucz publiczny siedzi w `serwer.sh` i w narzędziach: zmiana klucza oznacza, że stare serwery trzeba przeprowadzić wydaniem podpisanym jeszcze starym kluczem.

## Co jest w publicznym obrazie

Każdy może go pobrać i rozpakować, więc nie ma w nim niczego, czego nie ma w tym repozytorium albo w paczkach innych autorów:

- `/app/src`, `/app/migrations`, `pyproject.toml`, `uv.lock`, `alembic.ini`, `README.md`: kod Kamila. Z kodu serwera tylko
  `serwer_wlasny` i `serwer_wspolny`; gdy w folderze jest inna część, budowanie staje;
- `/app/.venv`: biblioteki Pythona z `uv.lock`, a w `/app/licencje` licencje bibliotek filmów i zdjęć;
- Debian 12 z Pythonem i uv, a do tego bubblewrap, Chromium, LibreOffice, Tesseract i czcionki, wszystko z paczek Debiana
  (licencje w `/usr/share/doc`, źródła w archiwum Debiana), oraz Node z npm.

Nie ma w nim kluczy, haseł, kont, danych ani historii gita. Programów Claude i ChatGPT też nie ma, Kamil pobiera je sam po
starcie. Pilnują tego `tests/test_obraz_publiczny.py` (lista plików, które mogą wejść) i `proba/zawartosc.py` (czyta gotowy
obraz warstwa po warstwie i porównuje kod z repozytorium co do bajtu).

## Jak wycofać wydanie albo obraz

- **Złe wydanie:** wydaj poprzedni obraz z NOWYM numerem. Niższego numeru serwery nie przyjmą.
- **Obraz ma zniknąć z rejestru:** ustawienia pakietu na GitHubie, usunięcie wersji albo całego pakietu. Przez 30 dni da się go
  przywrócić. Publicznej wersji pobranej ponad 5000 razy sami nie usuniemy, robi to wsparcie GitHuba.
- **Czego cofnąć się nie da:** publiczny pakiet nie wróci do prywatnego, a kopie, które ktoś już pobrał, zostają u niego.
- **Co wtedy z ludźmi:** działające serwery działają dalej, bo mają obraz u siebie. Nowa instalacja i aktualizacja staną na
  pobieraniu, więc najpierw wydaj nowy numer z dobrym obrazem, a dopiero potem usuwaj stary.

## Aktualizacje

Same się nie dzieją. `openkamil status` mówi, że jest nowsza wersja, a `sudo openkamil aktualizuj` ją wgrywa. Przed zmianą
powstaje migawka bazy. Gdy nowa wersja nie wstanie, wraca poprzednia razem z danymi sprzed zmiany.
Zaraz po starcie komputera oba polecenia same czekają na Kamila, najwyżej minutę.
W drodze przez Compose jest `docker compose pull && docker compose up -d` i nie ma samodzielnego powrotu.

## Konta AI i własny model

Na liście są Claude, ChatGPT i własny model. Pozostali dostawcy są wyłączeni.

Model na sprzęcie właściciela (Ollama albo LM Studio) podłącza się adresem, który właściciel sam wpisuje w panelu,
np. `192.168.1.20:11434`. Kamil przyjmuje tylko adresy z sieci lokalnej i sprawdza je od razu.

- Program z modelem musi słuchać w sieci: Ollama z `OLLAMA_HOST=0.0.0.0`, LM Studio z włączonym „Serve on Local Network”.
  Robi to właściciel, my nie otwieramy portów i nie zmieniamy ustawień.
- Ani Ollama, ani LM Studio nie pytają domyślnie o hasło, więc tylko w sieci, której się ufa.
- Model na tej samej maszynie co Kamil: adres tej maszyny w sieci, nie `127.0.0.1`, bo to dla Kamila jego kontener.

## Na co kontener ma pozwolenie

Kamil uruchamia w nim programy i otwiera strony, więc każdy program i każda strona ma jeszcze własną piaskownicę w środku.
Ustawienia składa `src/openkamil/serwer_wspolny/kontener.py`:

- zwykły użytkownik (10001), żadnych uprawnień administratora (`cap-drop ALL`, `no-new-privileges`), system plików obrazu tylko
  do odczytu, `/tmp` bez uruchamiania programów, limit pamięci i liczby procesów;
- folder domowy (`HOME`) to `/dane/dom` na wolumenie, ustawiony w obrazie. Tam trafiają pliki pobrane w przeglądarce i
  ustawienia Chromium. Do kopii idą z niego pliki, a ukryte foldery (pamięć podręczna, raporty awarii) nie;
- z komputera widzi tylko swój wolumen i swój klucz (do odczytu). Bez gniazda Dockera, bez urządzeń, bez otwartych portów;
- `obraz/seccomp.json` to domyślna lista Dockera i sześć wywołań: `chroot`, `clone`, `mount`, `pivot_root`, `umount2`, `unshare`.
  Bez nich nie da się założyć piaskownicy. Bez uprawnień administratora działają tylko we własnej przestrzeni użytkownika;
- `systempaths=unconfined`, bo jądro nie pozwala piaskownicy założyć własnego `/proc`, gdy Docker zasłania części starego;
- `obraz/apparmor` to domyślny profil Dockera, w którym wolno montować, a to, co Docker przestał zasłaniać w `/proc` i `/sys`,
  jest zamknięte regułami.

## Gdy system nie przyjmie profilu AppArmor

Kamil działa, ale nie uruchamia programów i nie otwiera stron, bo nie ma ich czym zamknąć. Mówią o tym `openkamil status`
i panel, razem z następnym krokiem: doinstalować pakiet `apparmor` i wpisać `sudo openkamil restart`. Restart próbuje
wgrać profil jeszcze raz i zakłada kontener na nowo, gdy się udało. Panel pokazuje to na podstawie próby, którą robi sam
Kamil, więc działa też w Compose i przy innych powodach (np. `user.max_user_namespaces=0`).

## Próba

Dwie pierwsze próby mają ten sam scenariusz: instalacja jednym poleceniem, połączenie telefonu, kopia i przywrócenie, aktualizacja,
powrót po zepsutej aktualizacji, obce i podmienione wydania, druga instalacja i odinstalowanie. Udają openkamil.com
(`proba/openkamil_com.mjs`) i rejestr obrazów (`proba/rejestr.mjs`), nic nie wychodzi na zewnątrz poza paczkami systemu.

**Na jednym Dockerze**, z kontenerem w roli serwera. Na końcu usuwa tylko to, co sama założyła; gdy na maszynie jest już coś
o nazwie `openkamil`, nie rusza.

    OBRAZ_PROBY=openkamil-serwer:… python deploy/wlasny/proba/proba.py

**Na prawdziwym Ubuntu 24.04**, na maszynie, którą po próbie się wyrzuca, bo próba zmienia system:

    docker buildx bake -f deploy/wlasny/bake.hcl --provenance=false --sbom=false \
      --set '*.platform=linux/amd64' --set serwer.output=type=oci,dest=obraz.tar
    python deploy/wlasny/proba/zawartosc.py obraz.tar
    sudo env PATH="$PATH" MASZYNA_NA_PROBE=1 python deploy/wlasny/proba/proba_ubuntu.py obraz.tar

Dochodzi w niej to, czego nie widać w kontenerze: instalacja Dockera przez nasze polecenie, profil AppArmor, prawa kontenera,
programy, dokumenty i strony w piaskownicach oraz start Kamila razem z systemem. Człowiek zleca też pracę z telefonu: z tabeli
i kursu na stronie Kamil robi plik i go odsyła. Udawany jest tylko model (`proba/udawane_ai.py`), narzędzia są prawdziwe. To samo
zadanie wraca po restarcie usług, po aktualizacji i po powrocie danych z kopii. W kopii nie ma połączonych urządzeń ani logowań
do AI, więc po jej powrocie próba robi to, co człowiek: łączy telefon nowym linkiem i podłącza AI jeszcze raz. Stary link ma już
nie działać.

Drugi argument, `stary.tar`, to obraz poprzedniego wydania. Wtedy próba instaluje je od zera, pracuje na nim i aktualizuje do
nowego. Narzędzie `openkamil` jest przy tym w obu wydaniach to samo, bieżące.

**Restart całego komputera**, w maszynie wirtualnej (qemu z KVM, tylko amd64):

    sudo env PATH="$PATH" MASZYNA_NA_PROBE=1 python deploy/wlasny/proba/proba_restart.py obraz.tar ubuntu.img

Obie próby na Ubuntu puszcza `.github/workflows/serwer-proba.yml`, bez sekretów i kont. Restart rusza także wtedy, gdy pierwsza
z nich padnie, ale do publikacji potrzebny jest cały zielony przebieg. Klucz podpisu powstaje w przebiegu
i ginie razem z nim.

Czego żadna z nich nie pokazuje: restartu fizycznego komputera i restartu na arm64, prawdziwego homelabu (Unraid, Synology,
Proxmox), pobierania obrazu z internetu na maszynie człowieka i rozmowy z prawdziwym modelem.
