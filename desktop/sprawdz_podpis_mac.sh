#!/usr/bin/env bash
# Sprawdza podpis i notaryzację zbudowanej aplikacji (dist/mac-arm64/OpenKamil.app) i obrazu dysku (dist/OpenKamil-mac.dmg).
#
# Użycie: ./sprawdz_podpis_mac.sh [--wymagaj]
#   bez flagi: tylko raport (wersja testowa bez certyfikatu: spctl i stapler mają prawo odmówić);
#   --wymagaj: kończy się błędem, gdy cokolwiek nie jest podpisane Developer ID, notaryzowane i przypięte.
set -uo pipefail
cd "$(dirname "$0")"
APLIKACJA=dist/mac-arm64/OpenKamil.app
DMG=dist/OpenKamil-mac.dmg
WYMAGAJ=0
if [ "${1:-}" = "--wymagaj" ]; then WYMAGAJ=1; fi
BLEDY=0
krok() {
  local opis="$1"
  shift
  echo "== $opis"
  if "$@"; then
    echo "   OK"
  else
    echo "   NIE"
    BLEDY=$((BLEDY + 1))
  fi
}

test -d "$APLIKACJA" || { echo "Brak $APLIKACJA" >&2; exit 1; }
test -f "$DMG" || { echo "Brak $DMG" >&2; exit 1; }

echo "== Podpis aplikacji (kto podpisał, hardened runtime, znacznik czasu)"
codesign -dv --verbose=2 "$APLIKACJA" 2>&1 | grep -E "^(Identifier|Format|Authority|TeamIdentifier|Timestamp|CodeDirectory)" || true

krok "codesign --verify --deep --strict (cała aplikacja)" codesign --verify --deep --strict "$APLIKACJA"

# Każdy plik wykonywalny w środku (Electron, Python Kamila, biblioteki) musi mieć ważny podpis.
WSZYSTKIE=0
NIEPODPISANE=0
BEZ_RUNTIME=0
while IFS= read -r -d '' plik; do
  file -b "$plik" | grep -q "Mach-O" || continue
  WSZYSTKIE=$((WSZYSTKIE + 1))
  if ! codesign --verify --strict "$plik" 2> /dev/null; then
    NIEPODPISANE=$((NIEPODPISANE + 1))
    echo "   bez ważnego podpisu: ${plik#"$APLIKACJA"/}"
  elif [ "$WYMAGAJ" = 1 ] && ! codesign -dv "$plik" 2>&1 | grep -q "flags=.*runtime"; then
    BEZ_RUNTIME=$((BEZ_RUNTIME + 1))
    echo "   bez hardened runtime: ${plik#"$APLIKACJA"/}"
  fi
done < <(find "$APLIKACJA" -type f -print0)
echo "== Pliki wykonywalne w aplikacji: $WSZYSTKIE, bez ważnego podpisu: $NIEPODPISANE, bez hardened runtime: $BEZ_RUNTIME"
if [ "$NIEPODPISANE" -gt 0 ] || [ "$BEZ_RUNTIME" -gt 0 ]; then BLEDY=$((BLEDY + 1)); fi

krok "spctl -a -vv (Gatekeeper: aplikacja)" spctl -a -vv -t exec "$APLIKACJA"
krok "spctl -a -vv (Gatekeeper: obraz dysku)" spctl -a -vv -t open --context context:primary-signature "$DMG"
krok "stapler validate (aplikacja)" xcrun stapler validate "$APLIKACJA"
krok "stapler validate (obraz dysku)" xcrun stapler validate "$DMG"

if [ "$BLEDY" -eq 0 ]; then
  echo "WYNIK: podpisane Developer ID, notaryzowane i przypięte. macOS otworzy aplikację bez ostrzeżenia."
  exit 0
fi
if [ "$WYMAGAJ" = 1 ]; then
  echo "WYNIK: $BLEDY sprawdzeń nie przeszło. Wydanie nie nadaje się do publikacji." >&2
  exit 1
fi
echo "WYNIK: wersja testowa bez certyfikatu Developer ID ($BLEDY sprawdzeń zgłasza brak podpisu Apple, tak ma być)."
if [ "$NIEPODPISANE" -gt 0 ]; then
  echo "Uwaga: nawet podpis ad hoc nie obejmuje wszystkich plików wykonywalnych." >&2
  exit 1
fi
exit 0
