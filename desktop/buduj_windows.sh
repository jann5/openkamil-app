#!/usr/bin/env bash
# Buduje instalator OpenKamil-windows.exe (x64). Działa w Git Bash na Windowsie i w .github/workflows/aplikacja-windows.yml.
# To samo co buduj.sh na Macu: te same biblioteki i dane w środku, te same sprawdzenia spakowanego Pythona.
# Że nic się nie rozjechało, pilnuje tests/test_budowa_windows.py.
#
# Ekran konfiguracji: OPENKAMIL_UI_DIST=<katalog> (index.html + assets). Bez tego budujemy go z web/aplikacja.
# Biblioteki filmów i zdjęć bez x264 i x265: OPENKAMIL_MEDIA=<katalog>. Powstają na Linuksie: media_bez_gpl.sh windows.
# OPENKAMIL_KANAL=test: wydanie testowe. Dopisane argumenty idą do electron-buildera (np. podpis).
set -euo pipefail
: "${OPENKAMIL_MEDIA:?podaj katalog z media_bez_gpl.sh windows}"
OPENKAMIL_MEDIA="$(cygpath -m "$(cd "$OPENKAMIL_MEDIA" && pwd)")"
cd "$(dirname "$0")"
REPO="$(cygpath -m "$PWD/..")"
TMP="$(cygpath -m "$(mktemp -d)")"
trap 'rm -rf "$TMP"' EXIT
export PYTHONUTF8=1 # skrypty z polskimi literami idą przez potok, a tam Python bierze stronę kodową Windowsa

# Za stary silnik przeglądarki zatrzymuje budowanie, jak w buduj.sh: strony piszą wtedy, że przeglądarka jest nieobsługiwana.
node silnik.js

rm -rf build dist
mkdir -p build
# Biblioteki dla komputera Kamila (kod_uruchom), jak w buduj.sh.
KOMPUTER="matplotlib matplotlib.pyplot matplotlib.backends.backend_agg pandas numpy PIL openpyxl docx pptx reportlab pypdf
  statistics calendar csv json decimal fractions zoneinfo zipfile tarfile gzip sqlite3 difflib textwrap unicodedata
  locale pprint uuid html xml.etree.ElementTree urllib.parse heapq bisect glob shutil base64 hashlib dataclasses
  urllib.request http.client http.cookiejar ssl email.parser email.message optparse netrc shlex sysconfig compileall
  logging.config xmlrpc.client ensurepip"
ZBEDNE="onnxruntime.tools onnxruntime.transformers onnxruntime.quantization onnxruntime.datasets sympy mpmath hf_xet"

# 1. Serwer Kamila jako jeden katalog z własnym Pythonem. PyInstaller w tym samym środowisku co biblioteki Kamila:
# z osobnego kładłby ich pliki .dll drugi raz na wierzchu.
(cd "$REPO" && uv sync --locked --managed-python && uv pip install --quiet pyinstaller==6.22.3)
PY="$REPO/.venv/Scripts/python.exe"
BIBLIOTEKI="$REPO/.venv/Lib/site-packages"
# Filmy i zdjęcia HEIC bez bibliotek na licencji GPL (x264, x265), które przychodzą w pakietach av i pillow-heif.
"$PY" media_podmien.py "$BIBLIOTEKI" "$OPENKAMIL_MEDIA"
# Próbki od razu, zanim ruszy długie pakowanie; niżej jeszcze raz w spakowanym programie.
"$PY" media_paczki.py
# Tylko na Windowsie: terminal do logowania (winpty), strefy czasowe (Windows ich nie ma) i obsługa okien (comtypes).
WINDOWS="--collect-all winpty --collect-data tzdata"
if [ -d "$BIBLIOTEKI/comtypes" ]; then WINDOWS="$WINDOWS --collect-submodules comtypes"; fi
# X utf8: pliki i potoki w UTF-8 bez względu na język Windowsa, tak jak na Macu.
# shellcheck disable=SC2046,SC2086
(cd "$REPO" && "$PY" -m PyInstaller --noconfirm --onedir --noupx --name kamil --log-level ERROR --python-option "X utf8" \
  --icon "$REPO/desktop/zasoby/ikona.png" \
  --collect-submodules openkamil --collect-data openkamil --collect-submodules uvicorn \
  --collect-data docx --collect-data pptx --collect-data reportlab --collect-submodules reportlab --collect-data ensurepip \
  --collect-submodules psycopg --collect-all psycopg_binary --collect-submodules pymysql --collect-all pillow_heif --collect-all pypdfium2 --collect-all pypdfium2_raw \
  --hidden-import slack_bolt.adapter.socket_mode --hidden-import slack_sdk.socket_mode.builtin \
  --collect-all faster_whisper --collect-all ctranslate2 --collect-binaries onnxruntime --collect-data onnxruntime --hidden-import onnxruntime --collect-all av --hidden-import faster_whisper \
  $WINDOWS \
  $(for m in $ZBEDNE; do printf -- '--exclude-module %s ' "$m"; done) \
  $(for m in $KOMPUTER; do printf -- '--hidden-import %s ' "$m"; done) \
  --add-data "$REPO/migrations;migrations" \
  --add-data "$REPO/src/openkamil/umiejetnosci_gotowe;openkamil/umiejetnosci_gotowe" \
  --add-data "$BIBLIOTEKI/docx/parts/__init__.py;docx/parts" --add-data "$BIBLIOTEKI/pptx/oxml/__init__.py;pptx/oxml" \
  --distpath "$REPO/desktop/build" --workpath "$TMP/work" --specpath "$TMP" desktop/kamil_wejscie.py)
KAMIL=build/kamil/kamil.exe
test -f "$KAMIL"
cp -R "$OPENKAMIL_MEDIA/licencje" build/kamil/_internal/licencje
node bez-gpl.js build/kamil

# 2. Spakowany Python: certyfikaty systemu, UTF-8, dyktowanie, cały kod z bibliotekami i pliki dla ludzi. Bez sieci.
printf '%s\n' 'import ssl, sys' \
  'n = ssl.create_default_context().cert_store_stats()["x509_ca"]' \
  'assert sys.flags.utf8_mode, "spakowany Python czyta pliki w stronie kodowej Windowsa"' \
  'import zoneinfo; zoneinfo.ZoneInfo("Europe/Warsaw")' \
  'sys.exit(0 if n else "spakowany Python nie widzi certyfikatów systemu")' > "$TMP/certyfikaty.py"
"$KAMIL" skrypt "$TMP/certyfikaty.py"
printf '%s\n' 'import io, struct' 'from faster_whisper import decode_audio' 'from faster_whisper.vad import get_vad_model' \
  'import ctranslate2' 'd = bytes(32000)' \
  'b = io.BytesIO(b"RIFF" + struct.pack("<I4s4sIHHIIHH4sI", 36 + len(d), b"WAVE", b"fmt ", 16, 1, 1, 16000, 32000, 2, 16, b"data", len(d)) + d)' \
  'assert len(decode_audio(b)) == 16000' 'get_vad_model()' > "$TMP/mowa.py"
"$KAMIL" skrypt "$TMP/mowa.py"
# Zdjęcie HEIC, filmy i nagrania we wszystkich obiecanych formatach czytają się na podmienionych bibliotekach.
"$KAMIL" skrypt "$REPO/desktop/media_paczki.py"
# shellcheck disable=SC2086
(cd "$REPO" && "$PY" desktop/zawartosc_paczki.py $KOMPUTER) > "$TMP/zawartosc.py"
"$KAMIL" skrypt "$TMP/zawartosc.py"
for f in docx/parts pptx/oxml; do
  if [ ! -d "build/kamil/_internal/$f" ]; then echo "W paczce brakuje folderu $f: Word albo prezentacja się nie zapisze." >&2; exit 1; fi
done
"$KAMIL" skrypt "$REPO/desktop/pliki_paczki.py"
echo "Serwer Kamila: $(du -sm build/kamil | cut -f1) MB"

# 3. Ekran konfiguracji.
if [ -z "${OPENKAMIL_UI_DIST:-}" ]; then
  (cd ../web/aplikacja && npm ci --no-audit --no-fund && npm run build)
  OPENKAMIL_UI_DIST=../web/aplikacja/dist
fi
cp -R "$OPENKAMIL_UI_DIST" build/ui
grep -q "OpenKamil" build/ui/index.html

# 4. Instalator i opis wydania (podpis opisu robi osoba, która wydaje).
npm ci --no-audit --no-fund
node wydanie.js zapisz
npx electron-builder --win --publish never "$@"
node bez-gpl.js dist/win-unpacked
node wydanie.js opisz windows dist/OpenKamil-windows.exe
ls -la dist/*.exe
