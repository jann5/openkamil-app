#!/usr/bin/env bash
# Podmienia w spakowanym Kamilu biblioteki filmów i zdjęć HEIC na te same wersje, ale bez x264 i x265 (licencja GPL).
#
# Gotowe pakiety av (FFmpeg) i pillow-heif (libheif) z PyPI mają w środku kodery x264 i x265. Kamil niczego nimi nie
# zapisuje: z filmów i nagrań bierze dźwięk (nagrania.py, mowa.py), a zdjęcia HEIC tylko otwiera (obrazy.py). Dekodery
# H.264, HEVC, AAC, Opus, AMR i inne ma sam FFmpeg, a zdjęcia HEIC czyta libde265 (LGPL). Film da się dalej zapisać
# koderem Maca (h264_videotoolbox, hevc_videotoolbox).
#
# Budujemy tylko same biblioteki, z tej samej serii co w pakietach (ten sam numer główny, wersja ta sama albo nowsza),
# więc pakiety Pythona zostają bez zmian. Gdy av albo pillow-heif przyjdzie z inną serią, skrypt staje i mówi, co poprawić.
# Wynik (ok. 4 minuty pracy) zostaje w pamięci podręcznej; każda zmiana tego pliku buduje go od nowa.
#
# Użycie: ./biblioteki_bez_gpl.sh build/kamil/_internal
set -euo pipefail
PACZKA="$(cd "$1" && pwd)"
cd "$(dirname "$0")"
MACOSX_DEPLOYMENT_TARGET="$(node wymagany-system.js)"
export MACOSX_DEPLOYMENT_TARGET

FFMPEG=7.1.6
FFMPEG_SHA=d1406dea139dba8b99409d78222272fe25fe30cc5dad7e11c70874f45e4ed17f
LIBHEIF=1.23.7
LIBHEIF_SHA=f7483e818503ea6224c8863e4a56ac02c7089021a98472c811c12aa19faf2475
LIBDE265=1.1.3
LIBDE265_SHA=554228bd17788c99a7e63b37ab5634722190e6e2bf60c1dcb01cef328e133905
CMAKE=4.1.2
ADRES_FFMPEG="https://ffmpeg.org/releases/ffmpeg-$FFMPEG.tar.xz"
ADRES_LIBHEIF="https://github.com/strukturag/libheif/releases/download/v$LIBHEIF/libheif-$LIBHEIF.tar.gz"
ADRES_LIBDE265="https://github.com/strukturag/libde265/releases/download/v$LIBDE265/libde265-$LIBDE265.tar.gz"
# --disable-autodetect: tylko to, co wymienione, a nie to, co akurat leży na komputerze budującym.
OPCJE_FFMPEG="--disable-autodetect --disable-static --enable-shared --disable-programs --disable-doc --disable-debug
  --enable-zlib --enable-bzlib --enable-videotoolbox --enable-audiotoolbox"

PODRECZNA="${OPENKAMIL_BUDOWA_CACHE:-$HOME/Library/Caches/openkamil-budowa}"
GOTOWE="$PODRECZNA/bez-gpl-$(cat biblioteki_bez_gpl.sh wymagany-system.js package.json | shasum -a 256 | cut -c1-16)"

pobierz() { # adres suma katalog
  curl -fsSL --retry 3 "$1" -o "$TMP/archiwum"
  if ! echo "$2  $TMP/archiwum" | shasum -a 256 -c - > /dev/null; then
    echo "Pobrany plik ma inną sumę niż zapisana: $1" >&2
    exit 1
  fi
  mkdir -p "$3"
  tar -xf "$TMP/archiwum" -C "$3" --strip-components 1
}

po_cichu() { "$@" > "$TMP/dziennik" 2>&1 || { tail -40 "$TMP/dziennik" >&2; exit 1; }; }

# Biblioteka pod krótką nazwą z numerem głównym (libavcodec.61.dylib), a sąsiadki znajduje obok siebie.
krotka() { basename "$(otool -D "$1" | tail -1)"; }
przenies() { # katalog_z_lib cel
  local f z
  mkdir -p "$2"
  for f in "$1"/*.dylib; do [ -L "$f" ] || cp "$f" "$2/$(krotka "$f")"; done
  for f in "$2"/*.dylib; do
    install_name_tool -id "@loader_path/$(basename "$f")" "$f" 2> /dev/null
    otool -L "$f" | awk 'NR > 2 { print $1 }' | while IFS= read -r z; do
      [ -e "$2/$(basename "$z")" ] || continue
      install_name_tool -change "$z" "@loader_path/$(basename "$z")" "$f" 2> /dev/null
    done
    strip -x "$f" 2> /dev/null
    codesign --force --sign - "$f" 2> /dev/null
  done
}

buduj() {
  TMP="$(mktemp -d)"
  trap 'rm -rf "$TMP"' EXIT
  local rdzenie cel="$TMP/cel"
  rdzenie="$(sysctl -n hw.ncpu)"
  echo "Buduję FFmpeg $FFMPEG i libheif $LIBHEIF bez x264 i x265 (ok. 4 minuty, tylko za pierwszym razem)…"
  pobierz "$ADRES_FFMPEG" "$FFMPEG_SHA" "$TMP/ffmpeg"
  pobierz "$ADRES_LIBDE265" "$LIBDE265_SHA" "$TMP/libde265"
  pobierz "$ADRES_LIBHEIF" "$LIBHEIF_SHA" "$TMP/libheif"

  # Pakiet av szuka części funkcji FFmpeg w sąsiednich bibliotekach (np. tych z libavutil w libavcodec), dlatego każda
  # wystawia też funkcje bibliotek, od których zależy (LD_LIB z -reexport). Bez tego av się nie wczytuje.
  # shellcheck disable=SC2086
  (cd "$TMP/ffmpeg" && po_cichu ./configure --prefix=/openkamil --install-name-dir=/openkamil/lib $OPCJE_FFMPEG &&
    po_cichu make -j"$rdzenie" LD_LIB='-Wl,-reexport-l%' && po_cichu make install LD_LIB='-Wl,-reexport-l%' DESTDIR="$TMP/f")
  przenies "$TMP/f/openkamil/lib" "$cel/av"

  # cmake z PyPI przez uv: na komputerze budującym nie trzeba niczego doinstalowywać.
  cm() { po_cichu uvx --from "cmake==$CMAKE" cmake "$@"; }
  local wspolne=(-DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$TMP/h" -DCMAKE_INSTALL_NAME_DIR="$TMP/h/lib"
    -DCMAKE_OSX_ARCHITECTURES=arm64 -DBUILD_SHARED_LIBS=ON)
  cm -S "$TMP/libde265" -B "$TMP/libde265/b" "${wspolne[@]}" -DENABLE_SDL=OFF -DENABLE_DECODER=OFF -DENABLE_ENCODER=OFF
  cm --build "$TMP/libde265/b" -j "$rdzenie"
  cm --install "$TMP/libde265/b"
  # Te same opcje co w pakiecie pillow-heif 1.9 (tylko libde265), różnica to WITH_X265=OFF.
  local wylacz=() o
  for o in X265 X265_PLUGIN LIBDE265_PLUGIN OPENJPH_DECODER OPENJPH_ENCODER OpenH264_DECODER OpenH264_ENCODER \
    HEADER_COMPRESSION AOM_DECODER AOM_ENCODER RAV1E DAV1D SvtEnc KVAZAAR JPEG_DECODER JPEG_ENCODER OpenJPEG_DECODER \
    OpenJPEG_ENCODER LIBSHARPYUV EXAMPLES EXAMPLE_HEIF_VIEW GDK_PIXBUF; do wylacz+=("-DWITH_$o=OFF"); done
  cm -S "$TMP/libheif" -B "$TMP/libheif/b" "${wspolne[@]}" -DCMAKE_PREFIX_PATH="$TMP/h" -DWITH_LIBDE265=ON "${wylacz[@]}" \
    -DENABLE_PLUGIN_LOADING=OFF -DBUILD_TESTING=OFF -DCMAKE_DISABLE_FIND_PACKAGE_JPEG=ON -DCMAKE_DISABLE_FIND_PACKAGE_PNG=ON
  cm --build "$TMP/libheif/b" -j "$rdzenie"
  cm --install "$TMP/libheif/b"
  przenies "$TMP/h/lib" "$cel/pillow_heif"

  mkdir "$cel/licencje"
  cp "$TMP/ffmpeg/COPYING.LGPLv2.1" "$cel/licencje/FFmpeg-LGPL-2.1.txt"
  cp "$TMP/libheif/COPYING" "$cel/licencje/libheif-LGPL-3.0.txt"
  cp "$TMP/libde265/COPYING" "$cel/licencje/libde265-LGPL-3.0.txt"
  cat > "$cel/licencje/README.txt" << KONIEC
OpenKamil uses these libraries, unchanged, as separate files that you can replace:

FFmpeg $FFMPEG, LGPL-2.1-or-later (folder av/.dylibs)
  Source: $ADRES_FFMPEG
  SHA-256: $FFMPEG_SHA
  Configured with: $(echo $OPCJE_FFMPEG)
libheif $LIBHEIF, LGPL-3.0-or-later (folder pillow_heif/.dylibs)
  Source: $ADRES_LIBHEIF
  SHA-256: $LIBHEIF_SHA
libde265 $LIBDE265, LGPL-3.0-or-later (folder pillow_heif/.dylibs)
  Source: $ADRES_LIBDE265
  SHA-256: $LIBDE265_SHA

Built for macOS on Apple silicon, without x264 and x265.
KONIEC
  node bez-gpl.js "$cel"
  mkdir -p "$PODRECZNA"
  rm -rf "$GOTOWE"
  mv "$cel" "$GOTOWE"
}
[ -f "$GOTOWE/licencje/README.txt" ] || (buduj)
TMP_PACZKI="$(mktemp -d)"
trap 'rm -rf "$TMP_PACZKI"' EXIT

wersja() { otool -L "$1" | sed -n 's/.*current version \([0-9.]*\)).*/\1/p' | head -1; }

# Nowe biblioteki dostają nazwy starych, bo po nich szukają ich pakiety Pythona.
for pakiet in av pillow_heif; do
  stare="$PACZKA/$pakiet/.dylibs"
  nowe="$TMP_PACZKI/$pakiet"
  mkdir -p "$nowe"
  zamiany=()
  for f in "$GOTOWE/$pakiet"/*.dylib; do
    k="$(basename "$f" .dylib)"
    s="$(cd "$stare" && ls "$k".*dylib 2> /dev/null | head -1 || true)"
    if [ -z "$s" ] || [ "$(printf '%s\n' "$(wersja "$stare/$s")" "$(wersja "$f")" | sort -V | tail -1)" != "$(wersja "$f")" ]; then
      echo "Pakiet $pakiet ma inną serię albo nowszą wersję biblioteki niż nasza $k ($(wersja "$f")): $(ls "$stare" | tr '\n' ' ')" >&2
      echo "Popraw wersje i sumy na początku desktop/biblioteki_bez_gpl.sh." >&2
      exit 1
    fi
    cp "$f" "$nowe/$s"
    zamiany+=(-change "@loader_path/$k.dylib" "@loader_path/$s")
  done
  for f in "$nowe"/*.dylib; do
    install_name_tool -id "@loader_path/$(basename "$f")" "${zamiany[@]}" "$f" 2> /dev/null
    codesign --force --sign - "$f" 2> /dev/null
  done
  rm -rf "$stare"
  cp -R "$nowe" "$stare"
done
rm -rf "$PACZKA/licencje"
cp -R "$GOTOWE/licencje" "$PACZKA/licencje"
# Dowiązania PyInstallera na wierzchu paczki do bibliotek, których już nie ma.
find "$PACZKA" -maxdepth 1 -type l ! -exec test -e {} \; -delete
echo "Filmy i zdjęcia HEIC: biblioteki bez x264 i x265."
