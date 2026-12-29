// Ratunek przy aktualizacji na Macu: poprzednia wersja zostaje na dysku, dopóki nowa nie potwierdzi, że wstała.
// Gdy nowa nie wstanie, mały skrypt (działa poza aplikacją, więc przeżyje jej awarię) zamyka ją, przywraca poprzednią
// razem z bazą sprzed aktualizacji i uruchamia ją, a ona mówi człowiekowi, co się stało.
//
// Baza też wraca, bo nowa wersja mogła zmienić jej układ, a poprzednia takiej bazy by nie otworzyła.
// Pliki w katalogu danych: aktualizacja/stan, aktualizacja/baza/ (kopia), aktualizacja-cofnieta (numer).
//
// Stan mówi skryptowi, czy nowa wersja ma kłopot, czy tylko czeka na człowieka. Czas liczy się tylko wtedy, gdy ona pracuje:
//   start     skrypt ją uruchomił, kod się jeszcze nie wczytał
//   pytanie   macOS pyta człowieka (pęk kluczy); odpowiedź może przyjść za godzinę
//   laduje    kod się wczytał, Kamil wstaje
//   w-tle     Kamil odpowiada, ale nikt nie otworzył okna, więc ekranu nie ma jak sprawdzić
//   nie-wstala Kamil kilka razy nie przeniósł danych i przestał próbować, a baza jest w starym układzie: wraca poprzednia
//             wersja od razu, bez ruszania bazy (nowa nie zaczęła pracy, więc nic nie mogło wyjść drugi raz)
//   zamknieta człowiek sam zamknął aplikację; pilnowanie wraca przy następnym otwarciu
//   dziala    ekran Kamila jest w oknie: koniec pilnowania
'use strict';

const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { argumenty } = require('./bez-peku');

// Ile sekund nowa wersja ma na wczytanie swojego kodu, a ile na pokazanie ekranu Kamila (w tym zmiany w bazie).
const LIMIT_LADUJE_S = 90;
const LIMIT_DZIALA_S = 300;
// Ile razy człowiek może zamknąć nową wersję przed pokazaniem ekranu. Potem uznajemy, że ona u niego nie działa.
const LIMIT_ZAMKNIEC = 3;

const SKRYPT = String.raw`
pid="$1"; stara="$2"; pakiet="$3"; dane="$4"; wydanie="$5"; limit_laduje="$6"; limit_dziala="$7"; limit_zamkniec="$8"; od_razu="$9"
shift 9 # dalej są argumenty aplikacji: próba zostaje próbą, a zwykła aplikacja nie ma żadnych
otworz() { if [ $# -gt 0 ]; then open "$pakiet" --args "$@"; else open "$pakiet"; fi; }
kat="$dane/aktualizacja"; baza="$dane/dane"
# Procesy uruchomione z tej aplikacji (okno i serwer Kamila), po początku ścieżki programu.
procesy() { ps -axww -o pid=,command= | P="$pakiet/Contents/" awk '{ p = $1; sub(/^ *[0-9]+ +/, ""); if (index($0, ENVIRON["P"]) == 1) print p }'; }
zamknij() {
  i=0; while [ -n "$(procesy)" ] && [ $i -lt 40 ]; do [ $i -eq "$1" ] && kill $(procesy) 2>/dev/null; sleep 0.5; i=$((i + 1)); done
  [ -n "$(procesy)" ] && kill -9 $(procesy) 2>/dev/null && sleep 1
}
while kill -0 "$pid" 2>/dev/null; do sleep 0.5; done
zamknij 20
rm -rf "$kat"; mkdir -p "$kat/baza"
doszla=nie
if [ "$od_razu" != tak ]; then
echo $$ > "$kat/pid"
kopia=tak; kiedy=$(date -u +%Y-%m-%dT%H:%M:%S+00:00)
for p in "$baza"/openkamil.db*; do
  [ -e "$p" ] || continue
  cp -cp "$p" "$kat/baza/" 2>/dev/null || cp -p "$p" "$kat/baza/" || kopia=nie
done
echo start > "$kat/stan"
otworz "$@"
ostatnio=$(date +%s); minelo=0; ladowanie=0; byl=nie; brak=0; zamkniecia=0; od_otwarcia=nie
while :; do
  sleep 1
  stan=$(cat "$kat/stan" 2>/dev/null)
  if [ "$stan" = dziala ]; then rm -rf "$stara" "$kat"; exit 0; fi
  if [ "$stan" = nie-wstala ]; then doszla=nie; break; fi
  # Uśpiony Mac: kilka godzin snu to nie kilka godzin pracy nowej wersji.
  teraz=$(date +%s); krok=$((teraz - ostatnio)); ostatnio=$teraz
  { [ $krok -lt 0 ] || [ $krok -gt 10 ]; } && krok=1
  case "$stan" in laduje|w-tle) doszla=tak; od_otwarcia=tak ;; pytanie) od_otwarcia=tak ;; esac
  if [ -n "$(procesy)" ]; then byl=tak; brak=0; else brak=$((brak + 1)); fi
  if [ $byl = tak ] && [ $brak -ge 3 ]; then
    # Zamknięta przez człowieka, a nie awaria: czekamy, aż otworzy ją znowu.
    [ "$stan" = zamknieta ] && [ $od_otwarcia = tak ] || break
    zamkniecia=$((zamkniecia + 1)); [ $zamkniecia -ge "$limit_zamkniec" ] && break
    while [ -z "$(procesy)" ]; do [ -d "$stara" ] || exit 1; sleep 1; done
    ostatnio=$(date +%s); ladowanie=0; brak=0; od_otwarcia=nie
    continue
  fi
  case "$stan" in
    pytanie|w-tle) continue ;;
    laduje) ;;
    *) ladowanie=$((ladowanie + krok)) ;;
  esac
  minelo=$((minelo + krok))
  [ "$stan" != laduje ] && [ $ladowanie -ge "$limit_laduje" ] && break
  [ $minelo -ge "$limit_dziala" ] && break
done
fi
[ -d "$stara" ] || exit 1
zamknij 0
zla="$(dirname "$pakiet")/.OpenKamil-niedzialajaca.app"
rm -rf "$zla"
mv "$pakiet" "$zla" || exit 1
mv "$stara" "$pakiet" || { mv "$zla" "$pakiet"; exit 1; }
# Baza wraca tylko z pełnej kopii i tylko gdy nowa wersja doszła do uruchamiania Kamila.
if [ $doszla = tak ] && [ $kopia = tak ] && [ -e "$kat/baza/openkamil.db" ]; then
  mkdir -p "$kat/po-nieudanej"
  # Nowa wersja mogła już coś wysłać, a baza z kopii o tym nie wie. Znacznik każe Kamilowi zamknąć stare zlecenia i karty
  # (kopia_danych.py). Powstaje przed zamianą: gdy prąd zgaśnie w połowie, Kamil dokończy powrót ze swojej kopii.
  mkdir -p -m 700 "$baza/kopie-danych"
  echo "{\"kopia\": \"$kiedy\", \"powod\": \"aktualizacja\"}" > "$baza/kopie-danych/przywrocono.json"
  for p in "$baza"/openkamil.db*; do [ -e "$p" ] && mv "$p" "$kat/po-nieudanej/"; done
  mv "$kat/baza"/openkamil.db* "$baza/"  # ten sam dysk: pełny dysk nie przerwie powrotu w połowie
fi
echo "$wydanie" > "$dane/aktualizacja-cofnieta"
rm -rf "$zla" "$kat/baza" "$kat/stan" "$kat/pid"
otworz "$@"
`;

/** Po podmianie, tuż przed zamknięciem starej kopii: skrypt uruchomi nową i dopilnuje, że wstała. */
function pilnuj({ pid, stara, pakiet, dane, wydanie, limitLaduje = LIMIT_LADUJE_S, limitDziala = LIMIT_DZIALA_S, limitZamkniec = LIMIT_ZAMKNIEC, odRazu = false, aplikacji = argumenty(), env = process.env }) {
  const skryptu = [pid, stara, pakiet, dane, wydanie, limitLaduje, limitDziala, limitZamkniec, odRazu ? 'tak' : 'nie', ...aplikacji].map(String);
  const dziecko = spawn('/bin/sh', ['-c', SKRYPT, 'sh', ...skryptu], { detached: true, stdio: 'ignore', env });
  dziecko.unref();
  return dziecko;
}

/** Nowa wersja mówi, dokąd doszła (stany na górze pliku). Po 'dziala' nic już tego nie zmienia. */
function potwierdz(dane, stan) {
  const plik = path.join(dane, 'aktualizacja', 'stan');
  try {
    if (!fs.existsSync(plik) || fs.readFileSync(plik, 'utf8') === 'dziala') return;
    // Podmiana całego pliku: skrypt nigdy nie przeczyta pustego stanu.
    fs.writeFileSync(`${plik}.nowy`, stan);
    fs.renameSync(`${plik}.nowy`, plik);
  } catch (e) {
    console.error('nie zapisano stanu aktualizacji', e);
  }
}

/** Gdzie przy aktualizacji czeka poprzednia wersja (obok aplikacji, w ukrytym pakiecie). */
const miejscePoprzedniej = (pakiet) => path.join(path.dirname(pakiet), '.OpenKamil-poprzednia.app');

/** Pakiet poprzedniej wersji, gdy aktualizacja nie doszła do końca i da się do niej wrócić, albo null. */
function poprzednia(dane, pakiet) {
  const stara = miejscePoprzedniej(pakiet);
  return fs.existsSync(path.join(dane, 'aktualizacja', 'stan')) && fs.existsSync(stara) ? stara : null;
}

/**
 * Nowa wersja się poddała: skrypt zaraz ją zamknie i otworzy poprzednią. Ile ms na to czekać z okienkiem; 0, gdy skryptu
 * nie ma (ręczna podmiana albo restart komputera). Skrypt sprzed tej wersji nie zna stanu i wraca po LIMIT_LADUJE_S.
 */
function oddaj(dane) {
  potwierdz(dane, 'nie-wstala');
  const kat = path.join(dane, 'aktualizacja');
  if (!fs.existsSync(path.join(kat, 'stan'))) return 0;
  let pid;
  try {
    pid = Number(fs.readFileSync(path.join(kat, 'pid'), 'utf8'));
  } catch {
    return (LIMIT_LADUJE_S + 15) * 1000;
  }
  try {
    process.kill(pid, 0);
    return 15000;
  } catch {
    return 0;
  }
}

/** Numer wydania, które nie wstało (raz: plik znika), albo null. */
function odczytajCofniete(dane) {
  const plik = path.join(dane, 'aktualizacja-cofnieta');
  try {
    const n = Number(fs.readFileSync(plik, 'utf8').trim());
    fs.rmSync(plik, { force: true });
    return Number.isSafeInteger(n) && n > 0 ? n : null;
  } catch {
    return null;
  }
}

module.exports = { pilnuj, potwierdz, oddaj, miejscePoprzedniej, poprzednia, odczytajCofniete };
