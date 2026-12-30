#!/usr/bin/env bash
# Biblioteki filmów i zdjęć HEIC bez x264 i x265 (licencja GPL) dla serwera i dla aplikacji na Windows.
#
# To samo co biblioteki_bez_gpl.sh robi dla Maca: te same wersje i te same opcje, tylko budowane na Linuksie (Debian albo
# Ubuntu, z prawami roota: skrypt sam doinstalowuje kompilator). Windows powstaje tu skrośnie, przez mingw-w64.
# Zgodności wersji z Makiem pilnuje tests/test_media_bez_gpl.py. Gotowe pliki wkłada w pakiety Pythona media_podmien.py.
#
# Użycie: ./media_bez_gpl.sh linux|windows <katalog wyniku>
set -euo pipefail
SYSTEM="${1:?linux albo windows}"
mkdir -p "${2:?katalog wyniku}"
CEL="$(cd "$2" && pwd)"

FFMPEG=7.1.6
FFMPEG_SHA=d1406dea139dba8b99409d78222272fe25fe30cc5dad7e11c70874f45e4ed17f
LIBHEIF=1.23.7
LIBHEIF_SHA=f7483e818503ea6224c8863e4a56ac02c7089021a98472c811c12aa19faf2475
LIBDE265=1.1.3
LIBDE265_SHA=554228bd17788c99a7e63b37ab5634722190e6e2bf60c1dcb01cef328e133905
ADRES_FFMPEG="https://ffmpeg.org/releases/ffmpeg-$FFMPEG.tar.xz"
ADRES_LIBHEIF="https://github.com/strukturag/libheif/releases/download/v$LIBHEIF/libheif-$LIBHEIF.tar.gz"
ADRES_LIBDE265="https://github.com/strukturag/libde265/releases/download/v$LIBDE265/libde265-$LIBDE265.tar.gz"
# --disable-autodetect: tylko to, co wymienione, a nie to, co akurat leży na komputerze budującym.
OPCJE_FFMPEG="--disable-autodetect --disable-static --enable-shared --disable-programs --disable-doc --disable-debug --enable-zlib"

PROGRAMY="build-essential ca-certificates cmake curl nasm pkg-config xz-utils"
case "$SYSTEM" in
  linux)
    PROGRAMY="$PROGRAMY zlib1g-dev libbz2-dev"
    OPCJE_FFMPEG="$OPCJE_FFMPEG --enable-bzlib"
    ;;
  windows)
    PROGRAMY="$PROGRAMY g++-mingw-w64-x86-64-posix libz-mingw-w64-dev"
    # Mediafoundation: film w H.264 da się dalej zapisać koderem Windowsa (h264_mf), tak jak na Macu koderem Maca.
    OPCJE_FFMPEG="$OPCJE_FFMPEG --enable-w32threads --enable-mediafoundation --arch=x86_64 --target-os=mingw32
      --cross-prefix=x86_64-w64-mingw32- --extra-ldflags=-static-libgcc"
    ;;
  *) echo "Nieznany system: $SYSTEM" >&2; exit 2 ;;
esac

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
RDZENIE="$(nproc)"
po_cichu() { "$@" > "$TMP/dziennik" 2>&1 || { tail -40 "$TMP/dziennik" >&2; exit 1; }; }
pobierz() { # adres suma katalog
  curl -fsSL --retry 3 "$1" -o "$TMP/archiwum"
  if ! echo "$2  $TMP/archiwum" | sha256sum -c - > /dev/null; then
    echo "Pobrany plik ma inną sumę niż zapisana: $1" >&2
    exit 1
  fi
  mkdir -p "$3"
  tar -xf "$TMP/archiwum" -C "$3" --strip-components 1
}

export DEBIAN_FRONTEND=noninteractive
po_cichu apt-get update
# shellcheck disable=SC2086
po_cichu apt-get install -y --no-install-recommends $PROGRAMY
echo "Buduję FFmpeg $FFMPEG i libheif $LIBHEIF bez x264 i x265 ($SYSTEM, kilka minut)…"
pobierz "$ADRES_FFMPEG" "$FFMPEG_SHA" "$TMP/ffmpeg"
pobierz "$ADRES_LIBDE265" "$LIBDE265_SHA" "$TMP/libde265"
pobierz "$ADRES_LIBHEIF" "$LIBHEIF_SHA" "$TMP/libheif"

NAZWA_FFMPEG=()
WSPOLNE=(-DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$TMP/h" -DCMAKE_INSTALL_LIBDIR=lib -DBUILD_SHARED_LIBS=ON)
if [ "$SYSTEM" = windows ]; then
  # Biblioteki w pakietach dla Windowsa mają w nazwie sumę z 32 znaków i wołają się po tych nazwach. Zostawiamy w naszych
  # tyle samo zer: media_podmien.py wpisuje w to miejsce sumy z pakietu, bez przesuwania czegokolwiek w pliku.
  MIEJSCE="-$(printf '0%.0s' {1..32})"
  # shellcheck disable=SC2016
  NAZWA_FFMPEG=('SLIBNAME_WITH_MAJOR=$(SLIBPREF)$(FULLNAME)-$(LIBMAJOR)'"$MIEJSCE"'$(SLIBSUF)')
  # Zlib i wątki na stałe w środku: bez tych bibliotek importu konsolidator nie ma wyboru.
  # Kompilator dokłada wątki sam jako -lpthread, a to ta sama biblioteka pod drugą nazwą.
  rm -f /usr/x86_64-w64-mingw32/lib/lib{z,pthread,winpthread}.dll.a
  WSPOLNE+=(-DCMAKE_SYSTEM_NAME=Windows -DCMAKE_SYSTEM_PROCESSOR=AMD64 -DCMAKE_C_COMPILER=x86_64-w64-mingw32-gcc-posix
    -DCMAKE_CXX_COMPILER=x86_64-w64-mingw32-g++-posix -DCMAKE_RC_COMPILER=x86_64-w64-mingw32-windres
    -DCMAKE_RELEASE_POSTFIX="$MIEJSCE" -DCMAKE_SHARED_LINKER_FLAGS=-static)
fi

# shellcheck disable=SC2086
(cd "$TMP/ffmpeg" && po_cichu ./configure --prefix=/openkamil $OPCJE_FFMPEG &&
  po_cichu make -j"$RDZENIE" "${NAZWA_FFMPEG[@]}" && po_cichu make install "${NAZWA_FFMPEG[@]}" DESTDIR="$TMP/f")

cmake_buduj() { # katalog opcje...
  po_cichu cmake -S "$1" -B "$1/b" "${WSPOLNE[@]}" "${@:2}"
  po_cichu cmake --build "$1/b" -j "$RDZENIE"
  po_cichu cmake --install "$1/b"
}
cmake_buduj "$TMP/libde265" -DENABLE_SDL=OFF -DENABLE_DECODER=OFF -DENABLE_ENCODER=OFF
WYLACZ=()
# Pod nazwą z zerami libheif sam nie znajdzie dekodera i po cichu zbuduje się bez niego.
[ "$SYSTEM" = linux ] || WYLACZ+=("-DLIBDE265_LIBRARY=$(ls "$TMP"/h/lib/libde265*.dll.a)" "-DLIBDE265_INCLUDE_DIR=$TMP/h/include")
for o in X265 X265_PLUGIN LIBDE265_PLUGIN OPENJPH_DECODER OPENJPH_ENCODER OpenH264_DECODER OpenH264_ENCODER \
  HEADER_COMPRESSION AOM_DECODER AOM_ENCODER RAV1E DAV1D SvtEnc KVAZAAR JPEG_DECODER JPEG_ENCODER OpenJPEG_DECODER \
  OpenJPEG_ENCODER LIBSHARPYUV EXAMPLES EXAMPLE_HEIF_VIEW GDK_PIXBUF; do WYLACZ+=("-DWITH_$o=OFF"); done
cmake_buduj "$TMP/libheif" -DCMAKE_PREFIX_PATH="$TMP/h" -DCMAKE_FIND_ROOT_PATH="$TMP/h" -DWITH_LIBDE265=ON "${WYLACZ[@]}" \
  -DENABLE_PLUGIN_LOADING=OFF -DBUILD_TESTING=OFF -DCMAKE_DISABLE_FIND_PACKAGE_JPEG=ON -DCMAKE_DISABLE_FIND_PACKAGE_PNG=ON

mkdir -p "$CEL/av" "$CEL/pillow_heif" "$CEL/licencje"
if [ "$SYSTEM" = windows ]; then
  cp "$TMP"/f/openkamil/bin/*.dll "$CEL/av/"
  cp "$TMP"/h/bin/*.dll "$CEL/pillow_heif/"
  x86_64-w64-mingw32-strip --strip-unneeded "$CEL"/av/*.dll "$CEL"/pillow_heif/*.dll
  # Tych bibliotek kompilatora nie ma ani w paczce, ani w Windowsie: aplikacja nie otworzyłaby filmu ani zdjęcia.
  if x86_64-w64-mingw32-objdump -p "$CEL"/av/*.dll "$CEL"/pillow_heif/*.dll |
    grep -iE 'DLL Name: (libwinpthread|libgcc|libstdc|libz|zlib)' | sort -u >&2; then
    echo "Biblioteki dla Windowsa wołają pliki, których nie będzie w paczce." >&2
    exit 1
  fi
  cp /usr/share/doc/mingw-w64-x86-64-dev/copyright "$CEL/licencje/mingw-w64.txt"
else
  # Każda biblioteka raz, pod nazwą z samym numerem głównym (tak woła ją reszta).
  krotka() { readelf -d "$1" | sed -n 's/.*(SONAME).*\[\(.*\)\]/\1/p'; }
  for para in "f/openkamil av" "h pillow_heif"; do
    for f in "$TMP/${para% *}"/lib/*.so.*; do [ -L "$f" ] || cp "$f" "$CEL/${para#* }/$(krotka "$f")"; done
  done
  strip --strip-unneeded "$CEL"/av/*.so.* "$CEL"/pillow_heif/*.so.*
fi
# Bez dekodera HEVC (libde265) zdjęcia HEIC się nie otworzą: libheif ma go wołać, a plik o tej nazwie ma leżeć obok.
if [ "$SYSTEM" = windows ]; then zaleznosci() { x86_64-w64-mingw32-objdump -p "$1" | sed -n 's/.*DLL Name: //p'; }
else zaleznosci() { readelf -d "$1" | sed -n 's/.*(NEEDED).*\[\(.*\)\]/\1/p'; }; fi
DEKODER="$(zaleznosci "$(ls "$CEL"/pillow_heif/libheif*)" | grep '^libde265' || true)"
if [ -z "$DEKODER" ] || [ ! -f "$CEL/pillow_heif/$DEKODER" ]; then
  echo "libheif zbudował się bez dekodera zdjęć HEIC (libde265)." >&2
  exit 1
fi
cp "$TMP/ffmpeg/COPYING.LGPLv2.1" "$CEL/licencje/FFmpeg-LGPL-2.1.txt"
cp "$TMP/libheif/COPYING" "$CEL/licencje/libheif-LGPL-3.0.txt"
cp "$TMP/libde265/COPYING" "$CEL/licencje/libde265-LGPL-3.0.txt"
cat > "$CEL/licencje/README.txt" << KONIEC
OpenKamil uses these libraries, unchanged, as separate files that you can replace:

FFmpeg $FFMPEG, LGPL-2.1-or-later (used by the Python package av)
  Source: $ADRES_FFMPEG
  SHA-256: $FFMPEG_SHA
  Configured with: $(echo $OPCJE_FFMPEG)
libheif $LIBHEIF, LGPL-3.0-or-later (used by the Python package pillow-heif)
  Source: $ADRES_LIBHEIF
  SHA-256: $LIBHEIF_SHA
libde265 $LIBDE265, LGPL-3.0-or-later (used by the Python package pillow-heif)
  Source: $ADRES_LIBDE265
  SHA-256: $LIBDE265_SHA

Built for $SYSTEM ($(uname -m) host) without x264 and x265.
KONIEC
ls -la "$CEL/av" "$CEL/pillow_heif"
