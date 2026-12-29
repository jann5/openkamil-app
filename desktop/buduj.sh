#!/usr/bin/env bash
# Buduje OpenKamil.app i OpenKamil-mac.dmg (Apple Silicon), na Macu i w CI.
#
# Ekran konfiguracji (jedno z dwóch):
#   OPENKAMIL_UI_DIST=<katalog>  zbudowany ekran konfiguracji (index.html + assets)
#   OPENKAMIL_UI_URL=<adres>     jeden plik index.html, np. https://openkamil.com/start/
#
# Podpis:
#   - certyfikat „Developer ID Application”: MAC_CERT_P12_BASE64 + MAC_CERT_PASSWORD (CI) albo już w pęku kluczy (Mac);
#   - notaryzacja kluczem API App Store Connect: APPLE_API_KEY_P8 (treść pliku .p8) albo APPLE_API_KEY (ścieżka),
#     do tego APPLE_API_KEY_ID i APPLE_API_ISSUER;
#   - stały własny certyfikat: OPENKAMIL_PODPIS_ODCISK (SHA-1) i OPENKAMIL_PODPIS_PEK (odblokowany pęk kluczy).
# Bez certyfikatu: podpis ad hoc, wersja próbna jak dotąd (macOS przy pierwszym otwarciu ostrzega).
#
# Użycie: ./buduj.sh [--do-publikacji]
#   --do-publikacji  wersja dla ludzi: bez stałego certyfikatu budowa staje od razu, zamiast zrobić podpis ad hoc.
set -euo pipefail
cd "$(dirname "$0")"
REPO="$(cd .. && pwd)"
TMP="$(mktemp -d)"
PEK=""
sprzatanie() {
  if [ -n "$PEK" ]; then security delete-keychain "$PEK" 2>/dev/null || true; fi
  rm -rf "$TMP"
}
trap sprzatanie EXIT

if [ -z "${OPENKAMIL_UI_DIST:-}" ] && [ -z "${OPENKAMIL_UI_URL:-}" ]; then
  echo "Podaj OPENKAMIL_UI_DIST (katalog) albo OPENKAMIL_UI_URL (adres jednego pliku index.html)." >&2
  exit 1
fi
case "${1:-}" in
  "" | --do-publikacji) ;;
  *) echo "Nieznana opcja: $1. Użycie: ./buduj.sh [--do-publikacji]" >&2; exit 2 ;;
esac
# Podpis rozstrzyga się na samym początku: brak certyfikatu ma zatrzymać budowę, zanim skasuje poprzednią.
RODZAJ_PODPISU="$(node podpis-mac.js wybierz "$@")"

# Za stary silnik przeglądarki: strony (np. Slack) piszą wtedy, że przeglądarka jest nieobsługiwana. Nowszy Electron wchodzi
# osobno, w następnym wydaniu; do tego czasu budowanie tylko ostrzega.
OPENKAMIL_STARY_SILNIK=1 node silnik.js

rm -rf build dist
mkdir -p build
# Bazy danych firmy (bazy/silniki.py) ładują sterowniki Postgresa i MySQL dopiero przy pierwszym połączeniu:
# stąd --collect psycopg, psycopg_binary i pymysql poniżej.
# Biblioteki dla komputera Kamila (kod_uruchom): kod Kamila importuje je dopiero w chwili uruchomienia,
# więc PyInstaller sam ich nie znajdzie.
KOMPUTER="matplotlib matplotlib.pyplot matplotlib.backends.backend_agg pandas numpy PIL openpyxl docx pptx reportlab pypdf
  statistics calendar csv json decimal fractions zoneinfo zipfile tarfile gzip sqlite3 difflib textwrap unicodedata
  locale pprint uuid html xml.etree.ElementTree urllib.parse heapq bisect glob shutil base64 hashlib dataclasses
  urllib.request http.client http.cookiejar ssl email.parser email.message optparse netrc shlex sysconfig compileall
  logging.config xmlrpc.client ensurepip"
# Dyktowanie (mowa.py) ładuje faster_whisper dopiero przy pierwszym nagraniu: biblioteka, jej model wykrywania mowy
# (VAD, plik .onnx), CTranslate2, onnxruntime i PyAV muszą wejść do paczki w całości. Sam model Whisper pobiera się
# przy pierwszym nagraniu do katalogu danych Kamila.
# reportlab ładuje część siebie po nazwie z tekstu (np. kody kreskowe na etykietach), stąd --collect-submodules reportlab.
# 1. Serwer Kamila jako jeden katalog z własnym Pythonem (człowiek nie instaluje niczego).
# Python od uv (--managed-python) ma OpenSSL wbudowany w siebie. Python systemowy (np. /usr/local/bin w CI) ładuje
# libssl.3.dylib z pliku, a psycopg_binary wnosi własną bibliotekę o tej samej nazwie, bez certyfikatów systemu:
# wtedy każde pobieranie przez HTTPS kończy się błędem certyfikatu.
# Biblioteki w odmianie dla najstarszego macOS, który obiecuje aplikacja (package.json), a nie dla tego Maca:
# numpy ma dwie i uv sam bierze tę dla nowszego systemu.
MACOSX_DEPLOYMENT_TARGET="$(node wymagany-system.js)"
export MACOSX_DEPLOYMENT_TARGET
# uv daje PyInstallerowi osobne, tymczasowe środowisko, a biblioteki Kamila leżą w .venv. Bez wskazania tego folderu
# PyInstaller bierze ich pliki .dylib za obce i kładzie każdy drugi raz na wierzchu (34 MB więcej do pobrania);
# ze wskazaniem robi tam dowiązania. PYTHONUSERBASE niczego tu nie doinstalowuje ani nie włącza.
export PYTHONUSERBASE="$REPO/.venv"
# Tego Kamil nie używa, a przychodzi z bibliotekami wyżej: narzędzia do przerabiania modeli onnx (one ciągną sympy
# i mpmath) i szybsze pobieranie hf_xet, które mowa.py wyłącza (HF_HUB_DISABLE_XET).
ZBEDNE="onnxruntime.tools onnxruntime.transformers onnxruntime.quantization onnxruntime.datasets sympy mpmath hf_xet"
# docx i pptx szukają swoich szablonów przez „folder kodu/../templates”. Kod jest w paczce w archiwum, więc bez jednego
# prawdziwego pliku tych folderów nie ma i nie da się zapisać Worda ze stopką ani slajdu z notatkami.
BIBLIOTEKI="$(cd "$REPO" && uv run --managed-python --python-platform aarch64-apple-darwin python -c 'import docx, pathlib; print(pathlib.Path(docx.__file__).parents[1])')"
(cd "$REPO" && uv run --managed-python --python-platform aarch64-apple-darwin --with pyinstaller pyinstaller --noconfirm --onedir --name kamil --log-level ERROR \
  --collect-submodules openkamil --collect-data openkamil --collect-submodules uvicorn \
  --collect-data docx --collect-data pptx --collect-data reportlab --collect-submodules reportlab --collect-data ensurepip \
  --collect-submodules psycopg --collect-all psycopg_binary --collect-submodules pymysql --collect-all pillow_heif --collect-all pypdfium2 --collect-all pypdfium2_raw \
  --hidden-import slack_bolt.adapter.socket_mode --hidden-import slack_sdk.socket_mode.builtin \
  --collect-all faster_whisper --collect-all ctranslate2 --collect-binaries onnxruntime --collect-data onnxruntime --hidden-import onnxruntime --collect-all av --hidden-import faster_whisper \
  $(for m in $ZBEDNE; do printf -- '--exclude-module %s ' "$m"; done) \
  $(for m in $KOMPUTER; do printf -- '--hidden-import %s ' "$m"; done) \
  --add-data "$REPO/migrations:migrations" \
  --add-data "$REPO/src/openkamil/umiejetnosci_gotowe:openkamil/umiejetnosci_gotowe" \
  --add-data "$BIBLIOTEKI/docx/parts/__init__.py:docx/parts" --add-data "$BIBLIOTEKI/pptx/oxml/__init__.py:pptx/oxml" \
  --distpath "$REPO/desktop/build" --workpath "$TMP/work" --specpath "$TMP" desktop/kamil_wejscie.py)
# Filmy i zdjęcia HEIC bez bibliotek na licencji GPL (x264, x265), które przychodzą w pakietach av i pillow-heif.
./biblioteki_bez_gpl.sh build/kamil/_internal
node bez-gpl.js build/kamil
node wymagany-system.js build/kamil
# Żadna biblioteka nie leży w paczce dwa razy (na wierzchu i w folderze swojego pakietu).
PODWOJNE="$(cd build/kamil/_internal && for f in *.dylib; do [ -L "$f" ] || find . -path "*/.dylibs/$f"; done)"
if [ -n "$PODWOJNE" ]; then
  echo "Te biblioteki są w paczce dwa razy:" $PODWOJNE >&2
  exit 1
fi
# Spakowany Kamil musi widzieć certyfikaty systemu (pobieranie programów dostawców, logowanie). Bez sieci.
printf '%s\n' 'import ssl, sys' \
  'n = ssl.create_default_context().cert_store_stats()["x509_ca"]' \
  'sys.exit(0 if n else "spakowany Python nie widzi certyfikatów systemu (OpenSSL z innej biblioteki?)")' > "$TMP/certyfikaty.py"
build/kamil/kamil skrypt "$TMP/certyfikaty.py"
# Dyktowanie: spakowany Python odczytuje nagranie (PyAV) i uruchamia wykrywanie mowy (onnxruntime). Bez sieci.
printf '%s\n' 'import io, struct' 'from faster_whisper import decode_audio' 'from faster_whisper.vad import get_vad_model' \
  'import ctranslate2' 'd = bytes(32000)' \
  'b = io.BytesIO(b"RIFF" + struct.pack("<I4s4sIHHIIHH4sI", 36 + len(d), b"WAVE", b"fmt ", 16, 1, 1, 16000, 32000, 2, 16, b"data", len(d)) + d)' \
  'assert len(decode_audio(b)) == 16000' 'get_vad_model()' > "$TMP/mowa.py"
build/kamil/kamil skrypt "$TMP/mowa.py"
# Zdjęcie HEIC, filmy i nagrania we wszystkich obiecanych formatach czytają się na podmienionych bibliotekach.
build/kamil/kamil skrypt "$REPO/desktop/media_paczki.py"
# Cały kod Kamila, jego biblioteki i pliki są w środku i się wczytują. Bez tego brak wychodzi dopiero u człowieka.
# shellcheck disable=SC2086
(cd "$REPO" && uv run --managed-python python desktop/zawartosc_paczki.py $KOMPUTER) > "$TMP/zawartosc.py"
build/kamil/kamil skrypt "$TMP/zawartosc.py"
for f in docx/parts pptx/oxml; do
  if [ ! -d "build/kamil/_internal/$f" ]; then echo "W paczce brakuje folderu $f: Word albo prezentacja się nie zapisze." >&2; exit 1; fi
done
# Pliki, które Kamil oddaje ludziom, naprawdę powstają i otwierają się w spakowanym Pythonie.
build/kamil/kamil skrypt "$REPO/desktop/pliki_paczki.py"
# 2. Ekran konfiguracji.
if [ -n "${OPENKAMIL_UI_DIST:-}" ]; then
  cp -R "$OPENKAMIL_UI_DIST" build/ui
else
  mkdir -p build/ui
  curl -fsSL "$OPENKAMIL_UI_URL" -o build/ui/index.html
  grep -q "OpenKamil" build/ui/index.html
fi
test -f build/ui/index.html
# Numer wydania (czas budowania): po nim aplikacja poznaje, że na stronie pobierania jest nowsza wersja.
node wydanie.js zapisz

# 3. Tożsamość do podpisu.
if [ -n "${MAC_CERT_P12_BASE64:-}" ]; then
  # CI: certyfikat z sekretu do tymczasowego pęku kluczy (usuwany na końcu).
  PEK="$TMP/podpis.keychain-db"
  HASLO_PEKU="$(uuidgen)"
  security create-keychain -p "$HASLO_PEKU" "$PEK"
  security set-keychain-settings -lut 21600 "$PEK"
  security unlock-keychain -p "$HASLO_PEKU" "$PEK"
  printf '%s' "$MAC_CERT_P12_BASE64" | base64 --decode > "$TMP/certyfikat.p12"
  security import "$TMP/certyfikat.p12" -k "$PEK" -P "${MAC_CERT_PASSWORD:-}" -f pkcs12 \
    -T /usr/bin/codesign -T /usr/bin/security -T /usr/bin/productbuild > /dev/null
  rm -f "$TMP/certyfikat.p12"
  security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$HASLO_PEKU" "$PEK" > /dev/null
  # shellcheck disable=SC2046
  security list-keychains -d user -s "$PEK" $(security list-keychains -d user | tr -d '"')
  export CSC_KEYCHAIN="$PEK"
fi
TOZSAMOSC=""
if [ "$RODZAJ_PODPISU" != staly ]; then
  TOZSAMOSC="$(security find-identity -v -p codesigning ${PEK:+"$PEK"} | grep '"Developer ID Application:' | head -n1 | awk '{print $2}' || true)"
fi

if [ "$RODZAJ_PODPISU" = staly ]; then
  echo "Podpis: stały własny certyfikat $OPENKAMIL_PODPIS_ODCISK."
  PODPIS=(--force --timestamp=none --sign "$OPENKAMIL_PODPIS_ODCISK")
  if [ -n "${OPENKAMIL_PODPIS_PEK:-}" ]; then PODPIS+=(--keychain "$OPENKAMIL_PODPIS_PEK"); fi
elif [ -n "$TOZSAMOSC" ]; then
  if [ -n "${APPLE_API_KEY_P8:-}" ]; then
    printf '%s\n' "$APPLE_API_KEY_P8" > "$TMP/AuthKey.p8"
    export APPLE_API_KEY="$TMP/AuthKey.p8"
  fi
  if [ -z "${APPLE_API_KEY:-}" ] || [ -z "${APPLE_API_KEY_ID:-}" ] || [ -z "${APPLE_API_ISSUER:-}" ]; then
    echo "Jest certyfikat Developer ID, ale brak klucza API do notaryzacji (APPLE_API_KEY_P8 albo APPLE_API_KEY," >&2
    echo "APPLE_API_KEY_ID, APPLE_API_ISSUER). Bez notaryzacji macOS i tak ostrzega, więc przerywam." >&2
    exit 1
  fi
  echo "Podpis: Developer ID Application, hardened runtime, notaryzacja Apple."
  PODPIS=(--force --timestamp --options runtime --sign "$TOZSAMOSC")
  if [ -n "$PEK" ]; then PODPIS+=(--keychain "$PEK"); fi
elif [ "$RODZAJ_PODPISU" = developer-id ]; then
  echo "Podany certyfikat to nie jest ważny „Developer ID Application”. Przerywam zamiast podpisać ad hoc." >&2
  exit 1
else
  echo "Podpis: brak certyfikatu, podpis ad hoc (wersja próbna, nie do publikacji: po aktualizacji giną zgody macOS)."
  PODPIS=(--force --sign -)
fi

# 4. Programy Kamila w środku (Python, biblioteki .so/.dylib): każdy plik wykonywalny osobno, od środka na zewnątrz.
# electron-builder pomija katalogi kamil/ i ui/ (mac.signIgnore w package.json), bo podpisałby też dane (.pyc, .zip).
find build/kamil -type f -print0 | while IFS= read -r -d '' plik; do
  if file -b "$plik" | grep -q "Mach-O"; then printf '%s\n' "$plik"; fi
done > "$TMP/programy.txt"
grep -vx "build/kamil/kamil" "$TMP/programy.txt" | while IFS= read -r plik; do
  codesign "${PODPIS[@]}" "$plik"
done
# Python jako framework (np. Python.framework w CI): po plikach podpis całego pakietu, żeby pieczęć objęła Info.plist.
find build/kamil -type d -name "*.framework" | awk '{ print length, $0 }' | sort -rn | cut -d" " -f2- | while IFS= read -r pakiet; do
  codesign "${PODPIS[@]}" "$pakiet"
done
codesign "${PODPIS[@]}" --entitlements zasoby/uprawnienia.plist build/kamil/kamil
echo "Podpisane programy Kamila: $(wc -l < "$TMP/programy.txt" | tr -d ' ')"

# 5. Aplikacja i obraz dysku.
# electron-builder domyślnie nie podpisuje w buildach z pull requestów. Sekrety GitHub nie trafiają do PR-ów z forków,
# a ad hoc nie potrzebuje sekretów, więc podpisujemy zawsze (inaczej PR testowałby inną aplikację niż wydanie).
export CSC_FOR_PULL_REQUEST=true
DMG=dist/OpenKamil-mac.dmg
# Mocniejsze pakowanie obrazu (LZMA, czyta je macOS 10.15 i nowszy): o jedną czwartą mniej do pobrania. electron-builder
# nie zna tego formatu, stąd osobny krok, przed podpisem obrazu i sumą kontrolną. Mapa bloków opisuje stary plik.
spakuj_mocniej() {
  hdiutil convert "$DMG" -quiet -format ULMO -o "$TMP/OpenKamil-mac.dmg"
  mv -f "$TMP/OpenKamil-mac.dmg" "$DMG"
  rm -f "$DMG.blockmap"
}
if [ -n "$TOZSAMOSC" ]; then
  # electron-builder: podpis aplikacji, hardened runtime, notaryzacja (notarytool) i przypięcie wyniku do .app.
  npx electron-builder --mac --publish never -c.mac.identity="$TOZSAMOSC" -c.mac.hardenedRuntime=true
  spakuj_mocniej
  if [ -n "$PEK" ]; then
    codesign --timestamp --sign "$TOZSAMOSC" --keychain "$PEK" "$DMG"
  else
    codesign --timestamp --sign "$TOZSAMOSC" "$DMG"
  fi
  echo "Notaryzacja obrazu dysku (zwykle kilka minut)…"
  xcrun notarytool submit "$DMG" --key "$APPLE_API_KEY" --key-id "$APPLE_API_KEY_ID" --issuer "$APPLE_API_ISSUER" \
    --wait --timeout 45m --output-format json > "$TMP/notaryzacja.json"
  STAN="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('status',''))" "$TMP/notaryzacja.json")"
  echo "Notaryzacja: $STAN"
  if [ "$STAN" != "Accepted" ]; then
    ID="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('id',''))" "$TMP/notaryzacja.json")"
    if [ -n "$ID" ]; then
      xcrun notarytool log "$ID" --key "$APPLE_API_KEY" --key-id "$APPLE_API_KEY_ID" --issuer "$APPLE_API_ISSUER" || true
    fi
    exit 1
  fi
  xcrun stapler staple "$DMG"
  ./sprawdz_podpis_mac.sh --wymagaj
else
  # Stały własny certyfikat: ta sama droga co ad hoc, tylko podpisuje podpis-mac.js. Obraz dysku powstaje z podpisanej
  # aplikacji. Hardened runtime ma sens dopiero z notaryzacją Apple.
  WLASNY=()
  if [ "$RODZAJ_PODPISU" = staly ]; then WLASNY=(-c.mac.sign=./podpis-mac.js); fi
  npx electron-builder --mac --publish never -c.mac.identity=- -c.mac.hardenedRuntime=false -c.mac.notarize=false \
    ${WLASNY[@]+"${WLASNY[@]}"}
  if [ "$RODZAJ_PODPISU" = staly ]; then
    node podpis-mac.js sprawdz dist/mac-arm64/OpenKamil.app "$OPENKAMIL_PODPIS_ODCISK"
  fi
  spakuj_mocniej
fi
node wymagany-system.js dist/mac-arm64/OpenKamil.app
node bez-gpl.js dist/mac-arm64/OpenKamil.app
ls -la dist/*.dmg
# Opis wydania do /pobierz/wersja.json (przycisk „Aktualizuj” w aplikacji). Dalej, poza budowaniem:
#   OPENKAMIL_KLUCZ_PODPISU=<klucz.pem> node wydanie.js podpisz dist/OpenKamil-mac.json
#   node wydanie.js scal wersja.json dist/OpenKamil-mac.json   (bez podpisu odmówi)
node wydanie.js opisz mac dist/OpenKamil-mac.dmg
