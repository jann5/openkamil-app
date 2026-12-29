#!/usr/bin/env bash
# Czy zbudowana aplikacja naprawdę wstaje: obowiązkowo przed każdą publikacją, po buduj.sh.
# Bierze aplikację z DMG, uruchamia ją na osobnym profilu (bez autostartu) i czeka, aż wczyta się okno z ekranem Kamila.
# Aplikacja działa w próbnym katalogu domowym z własnym, pustym pękiem kluczy: prawdziwy pęk logowania jest poza jej
# zasięgiem, a każdy wpis, który się tam pojawi, oznacza, że --sejf-plik nie działa, i kontrola pada.
# Wcześniej sprawdza, czy każda biblioteka działa na najstarszym macOS, który aplikacja obiecuje, i czy nie ma w niej
# bibliotek na licencji GPL (x264, x265).
# Prawdziwych danych OpenKamil nie rusza. Wynik zapisuje obok paczki (suma SHA-256 i zrzut okna):
# bez niego wydanie.js nie podpisze opisu.
#
# Użycie: ./sprawdz_paczke_mac.sh [dist/OpenKamil-mac.dmg]
set -euo pipefail
cd "$(dirname "$0")"
DMG="${1:-dist/OpenKamil-mac.dmg}"
DEBUG=9333
if lsof -nP -iTCP:47615 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "BŁĄD  port 47615 zajęty (działa inny OpenKamil), nie da się sprawdzić tej paczki"; exit 1
fi
TMP="$(mktemp -d)"
PID=""
DOM="$TMP/dom"
PEK="$DOM/Library/Keychains/proba.keychain-db"
w_probie() { HOME="$DOM" /usr/bin/security "$@"; }
wpisy() { w_probie dump-keychain "$PEK" | sed -nE 's/^ *"svce"<blob>=(.*)/\1/p; s/^class: "(.*)"/wpis \1/p'; } # nazwy, bez treści
posprzataj() {
  [ -n "$PID" ] && kill "$PID" 2>/dev/null || true
  for _ in $(seq 20); do [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null && sleep 0.5 || break; done
  [ -n "$PID" ] && kill -9 "$PID" 2>/dev/null || true
  hdiutil detach "$TMP/dysk" -force -quiet 2>/dev/null || true
  rm -rf "$TMP"
}
trap posprzataj EXIT
mkdir "$TMP/dysk"
mkdir -p "$DOM/Library/Keychains" "$DOM/Library/Preferences"
HASLO_PEKU="$(uuidgen)"
w_probie create-keychain -p "$HASLO_PEKU" "$PEK"
w_probie set-keychain-settings "$PEK"
w_probie list-keychains -d user -s "$PEK"
w_probie default-keychain -d user -s "$PEK"
w_probie unlock-keychain -p "$HASLO_PEKU" "$PEK"
# Bez tej pewności nie startujemy: aplikacja trafiłaby do prawdziwego pęku logowania.
if ! w_probie default-keychain -d user | grep -qF "$PEK" || [ -n "$(wpisy)" ]; then
  echo "BŁĄD  nie udało się przygotować próbnego pęku kluczy, aplikacji nie uruchamiam"; exit 1
fi
hdiutil attach -readonly -nobrowse -quiet -mountpoint "$TMP/dysk" "$DMG"
ditto "$TMP/dysk/OpenKamil.app" "$TMP/OpenKamil.app"
node wymagany-system.js "$TMP/OpenKamil.app"
node bez-gpl.js "$TMP/OpenKamil.app"
HOME="$DOM" "$TMP/OpenKamil.app/Contents/MacOS/OpenKamil" --user-data-dir="$TMP/profil" --sejf-plik --bez-autostartu \
  --remote-debugging-port=$DEBUG >"$TMP/aplikacja.log" 2>&1 &
PID=$!
for _ in $(seq 60); do
  if curl -fs -m 2 http://127.0.0.1:47615/zdrowie >/dev/null 2>&1 &&
    node sprawdz_okno.js "$DEBUG" "${DMG%.dmg}.okno.png" 2>/dev/null; then
    SIEGNELA="$(wpisy)"
    if [ -n "$SIEGNELA" ]; then
      echo "BŁĄD  aplikacja z $DMG sięgnęła do pęku kluczy mimo --sejf-plik. Nie publikuj. Wpisy w próbnym pęku:"
      echo "$SIEGNELA"; exit 1
    fi
    node wydanie.js sprawdzone "$DMG" "$(node podpis-mac.js wymaganie "$TMP/OpenKamil.app")"
    echo "OK  aplikacja z $DMG wstała: Kamil odpowiada, okno pokazuje ekran, pęku kluczy nie dotknęła"
    exit 0
  fi
  kill -0 "$PID" 2>/dev/null || break
  sleep 1
done
echo "BŁĄD  aplikacja z $DMG nie wstała. Nie publikuj."
tail -20 "$TMP/aplikacja.log" "$TMP/profil/kamil.log" 2>/dev/null || true
exit 1
