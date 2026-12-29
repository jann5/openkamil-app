#!/usr/bin/env bash
# OpenKamil na własnym serwerze: Linux na x86_64 albo arm64.
#
#   curl -fsSL https://openkamil.com/serwer.sh | bash
#
# Zakłada folder /var/lib/openkamil, polecenie /usr/local/bin/openkamil i kontener Dockera. Dockera doinstaluje, gdy go nie
# ma, i najpierw o tym powie. Nie zmienia SSH, zapory ani innych programów, nie otwiera portów, niczego nie restartuje.
# Drugie uruchomienie to aktualizacja, dane zostają. Kod jednorazowy (z okna aplikacji) przychodzi tym samym wejściem co
# skrypt, więc nie widać go na liście procesów ani w historii środowiska.

openkamil_powiedz() { if [ "$openkamil_jezyk" = pl ]; then printf '%s\n' "$1" >&2; else printf '%s\n' "$2" >&2; fi; }

openkamil_dobry_python() { python3 -I -c 'import sys; sys.exit(sys.version_info < (3, 9))' </dev/null >/dev/null 2>&1; }

openkamil_instaluj() {
  set -euo pipefail
  umask 077
  local kod="${OPENKAMIL_KOD:-}" adres='@ADRES@' klucz='@KLUCZ_WYDAN@'
  unset OPENKAMIL_KOD
  openkamil_jezyk="${OPENKAMIL_JEZYK:-}"
  case "$openkamil_jezyk" in pl | en) ;; *) case "${LC_ALL:-${LANG:-}}" in pl*) openkamil_jezyk=pl ;; *) openkamil_jezyk=en ;; esac ;; esac

  if [ "$(uname -s)" != Linux ]; then
    openkamil_powiedz 'To polecenie jest dla Linuksa. Na Macu wystarczy zwykła aplikacja OpenKamil.' \
      'This command is for Linux. On a Mac use the regular OpenKamil app.'
    return 1
  fi
  local jako_root=()
  if [ "$(id -u)" != 0 ]; then
    if ! command -v sudo >/dev/null; then
      openkamil_powiedz 'Zaloguj się jako root i wklej to polecenie jeszcze raz. Nie ma tu sudo.' \
        'Log in as root and paste this command again. There is no sudo here.'
      return 1
    fi
    jako_root=(sudo --)
  fi

  local brak=()
  openkamil_dobry_python || brak+=(python3)
  command -v ssh-keygen >/dev/null || brak+=(openssh)
  if [ ${#brak[@]} -gt 0 ]; then
    openkamil_powiedz "Brakuje tu: ${brak[*]}. Za 10 sekund doinstaluję to z paczek Twojego systemu. Nie chcesz: Ctrl+C." \
      "Missing here: ${brak[*]}. In 10 seconds I will install it from your system’s packages. To stop: Ctrl+C."
    sleep 10
    if command -v apt-get >/dev/null; then
      "${jako_root[@]+"${jako_root[@]}"}" env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l \
        sh -c 'apt-get update && apt-get install -y python3 openssh-client' </dev/null >&2 || true
    elif command -v dnf >/dev/null; then
      "${jako_root[@]+"${jako_root[@]}"}" dnf install -y python3 openssh-clients </dev/null >&2 || true
    fi
    if ! openkamil_dobry_python || ! command -v ssh-keygen >/dev/null; then
      openkamil_powiedz 'Nie udało się. Zainstaluj Pythona 3.9 lub nowszego i OpenSSH, potem wklej polecenie jeszcze raz.' \
        'That did not work. Install Python 3.9 or newer and OpenSSH, then paste the command again.'
      return 1
    fi
  fi

  openkamil_katalog="$(mktemp -d)"
  trap 'rm -rf "$openkamil_katalog"' EXIT
  cd "$openkamil_katalog"
  local pobierz=(curl -fsS --retry 3 --connect-timeout 20 --max-filesize 20000000)
  local baza="$adres/pobierz/serwer" numer skrot
  printf '%s\n' "$klucz" >podpisujacy
  if ! "${pobierz[@]}" -o wydanie.json "$baza/wydanie.json" </dev/null || ! "${pobierz[@]}" -o wydanie.json.sig "$baza/wydanie.json.sig" </dev/null; then
    openkamil_powiedz 'Nie udało się pobrać Kamila. Sprawdź internet i spróbuj jeszcze raz.' \
      'Downloading Kamil failed. Check the internet connection and try again.'
    return 1
  fi
  if ! ssh-keygen -Y verify -f podpisujacy -I wydania@openkamil -n openkamil-wydanie -s wydanie.json.sig <wydanie.json >/dev/null 2>&1; then
    openkamil_powiedz 'Pobrany plik nie ma podpisu OpenKamil. Przerywam, niczego nie zmieniłem.' \
      'The downloaded file is not signed by OpenKamil. Stopping, nothing was changed.'
    return 1
  fi
  read -r numer skrot < <(python3 -I -c 'import json; d = json.load(open("wydanie.json")); print(int(d["numer"]), d["narzedzia"])' </dev/null)
  if ! "${pobierz[@]}" -o openkamil.pyz "$baza/narzedzia-$numer.pyz" </dev/null; then
    openkamil_powiedz 'Nie udało się pobrać Kamila. Sprawdź internet i spróbuj jeszcze raz.' \
      'Downloading Kamil failed. Check the internet connection and try again.'
    return 1
  fi
  if ! python3 -I -c 'import hashlib, sys; sys.exit(hashlib.sha256(open("openkamil.pyz", "rb").read()).hexdigest() != sys.argv[1])' "$skrot" </dev/null; then
    openkamil_powiedz 'Pobrany plik jest uszkodzony albo podmieniony. Przerywam, niczego nie zmieniłem.' \
      'The downloaded file is damaged or was replaced. Stopping, nothing was changed.'
    return 1
  fi

  openkamil_powiedz 'Instaluję Kamila: folder /var/lib/openkamil, polecenie openkamil i kontener Dockera. Nie zmieniam SSH, zapory ani innych programów i nie otwieram portów.' \
    'Installing Kamil: folder /var/lib/openkamil, command openkamil and a Docker container. SSH, firewall and other programs stay as they are and no ports are opened.'
  # `printf` jest wbudowany w bash, więc kod nie trafia na listę procesów.
  printf '%s\n' "$kod" | "${jako_root[@]+"${jako_root[@]}"}" python3 -I "$openkamil_katalog/openkamil.pyz" instaluj "$openkamil_jezyk"
}

openkamil_instaluj
