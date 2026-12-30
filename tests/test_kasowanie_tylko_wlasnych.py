"""Bez karty znika tylko to, co na pewno powstało w tym zadaniu. Prawdziwe pliki, prawdziwe daty, żadnego kasowania."""

import os
import re
import sys
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from openkamil.ekran import karta_polecenia, skutek_polecenia, wlasne_pliki
from openkamil.zgody import R_USUWANIE

pytestmark = [
    # Tę ocenę ma tylko polecenie na Macu. Polecenie na Windowsie ma własną: inny folder domowy, inne daty i dyski.
    pytest.mark.skipif(sys.platform == "win32", reason="Windows: tests/windows/test_kasowanie_wlasnych_windows.py"),
    pytest.mark.skipif(not hasattr(os.stat("/"), "st_birthtime"), reason="ten system nie podaje daty powstania"),
]


def plik(p, dawno=False):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x")
    if dawno:
        os.utime(p, (1e9, 1e9))
    return p


@pytest.fixture
def swiat(tmp_path, monkeypatch):
    """Dom i folder tymczasowy z rzeczami sprzed zadania; potem zaczyna się zadanie."""
    dom, tmp = tmp_path / "dom", tmp_path / "tmp"
    monkeypatch.setenv("HOME", str(dom))
    monkeypatch.setenv("TMPDIR", str(tmp))
    monkeypatch.setattr(wlasne_pliki, "ZAPAS_S", 0.0)
    for x in ("umowy", "faktury", "zdjecia", "Praca/build"):
        plik(dom / "Documents" / x / "stary.txt")
    plik(tmp / "dawne/smiec.txt")
    (dom / "projekt").mkdir()
    plik(dom / "stare")
    time.sleep(0.02)
    od = datetime.now(UTC)
    time.sleep(0.02)

    def pyta(polecenie):
        return R_USUWANIE in skutek_polecenia.skutek(polecenie, od).ryzyko

    return SimpleNamespace(dom=dom, tmp=tmp, od=od, pyta=pyta)


# --- bez pytania: własne rzeczy zadania -------------------------------------------------------------------------------
def test_wlasne_rzeczy_znikaja_bez_pytania(swiat):
    d, t = swiat.dom, swiat.tmp
    plik(d / "raport/dane/a.csv")
    (d / "raport/skrot").symlink_to(d / "Documents")  # w środku własnego folderu znika samo łącze, nie Dokumenty
    plik(d / "raport/node_modules/x/index.js", dawno=True)  # npm wpisuje dawne daty
    plik(d / "projekt/node_modules/x/index.js", dawno=True)
    plik(d / "projekt/build/a.o")
    plik(t / "robocze/a.png")
    for x in (
        "rm -rf ~/raport",
        "rm -rf $HOME/raport",
        "rm -rf ~/raport 2>/dev/null",
        "rm -f ~/raport/dane/*.csv >/dev/null 2>&1",
        "find ~/raport -name '*.csv' -delete",
        "find ~/raport -type f -exec rm -f {} +",
        "cd ~/projekt && rm -rf node_modules build",
        "cd ~/projekt && rm -rf dist && npm run build && mv dist/app.zip ~/Desktop/",
        "rm -rf $TMPDIR/robocze",
        'rm -rf "${TMPDIR}/robocze"',
        "for f in a b; do rm -f $TMPDIR/robocze/$f.png; done",
        "rm -rf $TMPDIR/dawne",
        "rm -rf $TMPDIR/{dawne,robocze}",
        "cd $TMPDIR && rm -rf dawne robocze",
        "mv $TMPDIR/robocze/a.png ~/Desktop/ && rm -rf $TMPDIR/robocze",
        "mkdir -p ~/nowy && cp ~/stare ~/nowy/ && rm -rf ~/nowy",
        "mv ~/raport/dane/a.csv ~/Desktop/ && rm -rf $TMPDIR/robocze/*.png",  # gwiazdka w innym miejscu
        "mkdir ~/nowy; cd ~/nowy; rm -rf a",
        "git clone https://x.example/a.git a && cd a && rm -rf .git",
        'git commit -m "move menu" && rm -rf ~/raport',
        "rm -f ~/nie-ma-tego",
    ):
        assert not swiat.pyta(x), x


# --- pytanie: stare rzeczy pod nową nazwą --------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "polecenie",
    """rm -rf ~/Documents/umowy
rm -rf ~/Documents/umowy 2>/dev/null
rm -f ~/Documents/umowy/*
cd ~/Documents && rm -rf umowy
mv ~/Documents/umowy ~/nowy; rm -rf ~/nowy
mkdir ~/nowy && mv ~/Documents/umowy ~/nowy/ && rm -rf ~/nowy
mkdir ~/pusty; mv ~/Documents/umowy ~/pusty/umowy; rm -rf ~/pusty/*
mv ~/Documents/umowy ~/projekt/ && rm -rf ~/projekt/umo*
mv ~/Documents/umowy ~/projekt/umowy; rm -rf ~/projekt/*
mv ~/Documents/umowy ~/projekt/umowy; rm -rf ~/pro*/umowy
mv ~/Documents/umowy ~/projekt/umowy; find ~/projekt/* -delete
mv ~/Documents/umowy $TMPDIR/umowy && rm -rf $TMPDIR/*
mv ~/Documents/umowy $TMPDIR/umowy && rm -rf $TMPDIR/um*
mv ~/Documents/umowy $TMPDIR/x && rm -rf $TMPDIR/x
mv ~/Documents/umowy ~/projekt/build; rm -rf ~/projekt/build
for i in 1 2; do rm -rf ~/nowy; mv ~/Documents/umowy ~/nowy; done
sh -c 'mv ~/Documents/umowy ~/nowy'; rm -rf ~/nowy
gmv -t ~/nowy ~/Documents/umowy; rm -rf ~/nowy
ln -s ~/Documents ~/t; rm -rf ~/t/umowy
ln -s ~/Documents build; rm -rf build/umowy
mount_smbfs //srv/firma ~/m; rm -rf ~/m/faktury
sshfs srv:/dane ~/m && rm -rf ~/m/faktury
rm -rf /Volumes/NieMaTakiego/faktury
rm -rf /Volumes/NieMaTakiego/*
rsync -a --remove-source-files ~/Documents/umowy/ ~/b/; rm -rf ~/b
python3 -c "import shutil; shutil.move('a', 'b')"; rm -rf b
HOME=/x rm -rf ~/y
export HOME=/Volumes/Firma; rm -rf ~/y
TMPDIR=/Volumes/Firma; rm -rf $TMPDIR/faktury
TMPDIR=/Volumes/Firma rm -rf /tmp/faktury
cd ~/nie-ma; rm -rf stare
(cd ~/projekt && ls); rm -rf stare
cd ~/projekt; cd -; rm -rf stare
[ -f nie-ma ] && cd ~/projekt; rm -rf stare
if [ -f nie-ma ]; then cd ~/projekt; fi; rm -rf stare
sh -c 'rm -rf stare'; cd ~/projekt
find ~/projekt ~/Documents/umowy -name '*.txt' -delete
find -L ~/projekt -delete
find ~/projekt -exec rm -rf ~/Documents/umowy ';'
rm -rf ~/projekt/*(D)
rm -rf ~/projekt/$COS
rm -rf $COS""".splitlines(),
)
def test_stara_rzecz_ma_karte(swiat, polecenie):
    assert swiat.pyta(polecenie)


# --- pytanie: nie wiadomo na pewno, w którym folderze stoi polecenie -----------------------------------------------------
@pytest.mark.parametrize(
    "polecenie",
    """chdir ~/Documents; rm -rf umowy
pushd ~/Documents >/dev/null; rm -rf umowy
command cd ~/Documents; rm -rf umowy
noglob cd ~/Documents; rm -rf umowy
eval 'cd ~/Documents'; rm -rf umowy
x=cd; $x ~/Documents; rm -rf umowy
{ cd ~/Documents; }; rm -rf umowy
f() { cd ~/Documents; }; f; rm -rf umowy
. ./cd.sh; rm -rf umowy
env -C ~/Documents rm -rf umowy
env -iC Documents /bin/rm -rf umowy
env --chdir=Documents rm -rf umowy
env -C ~/Documents sh -c 'rm -rf umowy'
env -S 'rm -rf stare'
env -S 'rm -rf' stare
env -C ~/Documents -S 'rm -rf umowy'
sudo -D ~/Documents rm -rf umowy
cd ~/projekt & rm -rf stare
cd ~/projekt | cat; rm -rf stare
ls | cd ~/projekt | rm -rf stare
true || cd ~/projekt && rm -rf stare
false && cd ~/projekt; rm -rf stare
/usr/bin/cd ~/projekt; rm -rf stare
env cd ~/projekt; rm -rf stare
if false; then true; cd ~/projekt; fi; rm -rf stare
for i in 1 2; do rm -rf umowy; cd ~/Documents; done
cd ~/projekt && cd -; rm -rf stare
ls ~/Documents | xargs rm -rf
cd ~/Documents && ls | xargs -I% rm -rf %
ls ~/Documents | xargs -I % sh -c 'rm -rf %'
x=../dom/Documents/umowy; rm -rf $TMPDIR/$x
for x in ../dom/stare; do rm -rf $TMPDIR/$x; done
echo ../dom/stare | read x; rm -rf $TMPDIR/$x
x=$(cat lista); rm -rf $TMPDIR/$x
x=`cat lista`; rm -rf $TMPDIR/$x
x=$(<lista); rm -rf $TMPDIR/$x
read x < lista; rm -rf $TMPDIR/$x
while read -r x; do rm -rf "$TMPDIR/$x"; done < lista
for x in $(cat lista); do rm -rf $TMPDIR/$x; done
x=$(date)$(cat lista); rm -rf $TMPDIR/$x
x=a"$(cat lista)"; rm -rf $TMPDIR/$x
x=$(basename a)/../../dom; rm -rf $TMPDIR/$x
x=$((1))/../../dom; rm -rf $TMPDIR/$x
x={1..3}/../../dom; rm -rf $TMPDIR/$x
x=../dom; y=$x; rm -rf $TMPDIR/$y
x=.; rm -rf $TMPDIR/$x$x/dom
x=$(printf '\\056\\056'); rm -rf $TMPDIR/$x/dom
x=$(printf '.%.0s' 1 2); rm -rf $TMPDIR/$x/dom
x=$(echo xx | sed 's/x/./g'); rm -rf $TMPDIR/$x/dom
x=$(echo .a. | tr -d a); rm -rf $TMPDIR/$x/dom
x=.a.; rm -rf $TMPDIR/${x//a/}/dom
x=$(echo .a.b | grep -o '[.]'); rm -rf $TMPDIR/$x/dom
x=$(date +..); rm -rf $TMPDIR/$x/dom
x=$(ls -a ~ | tail -1); rm -rf $TMPDIR/$x/dom
x=${1:-../dom}; rm -rf $TMPDIR/$x
x=$(echo .3 | tr -d 3); rm -rf $TMPDIR/$x$x/dom
x=.a; y=${x%a}; rm -rf $TMPDIR/$y$y/dom
x=$(date +.3 | grep -o '[.]*'); rm -rf $TMPDIR/$x$x/dom
x=$(dirname a); rm -rf $TMPDIR/.${x##*/}/dom
x=$(echo a | sed 's/\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.\\\\.');rm -rf $TMPDIR/$x
bash -c 'x=$(cat lista); rm -rf $TMPDIR/$x'""".splitlines(),
)
def test_niepewny_folder_to_karta(swiat, polecenie):
    (swiat.dom / "cd.sh").write_text("cd ~/Documents\n")
    assert swiat.pyta(polecenie)


def test_zwykla_praca_w_folderze_bez_karty(swiat):
    """Folder jest pewny, więc własne rzeczy zadania dalej znikają bez pytania."""
    d, t = swiat.dom, swiat.tmp
    plik(d / "raport/dane/a.csv")
    plik(d / "projekt/build/a.o")
    plik(t / "robocze/a.png")
    for x in (
        "cd ~/projekt; rm -rf build",
        "chdir ~/projekt && rm -rf build",
        "cd ~/projekt\nrm -rf build\nls",
        "(cd ~/projekt && rm -rf build) && ls",
        "pushd ~/projekt >/dev/null && rm -rf build; popd",
        "cd ~/projekt && ls | head -3; rm -rf build",
        "cd ~/projekt && (ls &) && rm -rf build",
        "cd ~/projekt && if [ -d build ]; then rm -rf build; fi",
        "cd ~/projekt && for i in 1 2; do rm -rf build; done",
        "env -C ~/projekt rm -rf build",
        "cd ~/projekt && NODE_ENV=production npm run build && rm -rf build",
        "n=robocze; rm -rf $TMPDIR/$n",
        "cd ~/Documents && ls",
        "cd ~/Documents && grep -r 'rm -rf' .",
        "ls ~/Documents | xargs -n 1 echo",
    ):
        assert not swiat.pyta(x), x


@pytest.mark.parametrize(
    "polecenie",
    """F="raport-$(date +%Y-%m-%d)"; rm -f "$TMPDIR/$F.html"
F=raport_$(date +%s); rm -rf "$TMPDIR/$F"
F="raport-$(date +%d.%m.%Y)"; G="$F-kopia"; rm -f $TMPDIR/$G.html
for i in {1..5}; do rm -f $TMPDIR/strona-$i.png; done
for i in $(seq 1 5); do rm -f $TMPDIR/$i.png; done
i=0; while [ $i -lt 3 ]; do rm -f $TMPDIR/s$i.png; i=$((i+1)); done
i=$(( (i+1)*2 )); rm $TMPDIR/$i.png
for f in ~/Movies/*.mp4; do n=$(basename "$f" .mp4); ffmpeg -i "$f" $TMPDIR/$n.wav; rm -f $TMPDIR/$n.wav; done
for f in ~/Movies/*.mp4; do n=${f##*/}; rm -f "$TMPDIR/${n%.*}.wav"; done
find ~/Movies -name '*.mp4' | while read f; do n=$(basename "$f"); rm -f $TMPDIR/$n.wav; done
N=$(echo "Raport kwartalny" | tr ' ' '_'); rm -f $TMPDIR/$N.html
F="Raport kwartalny"; N=$(echo "$F" | sed 's/ /_/g'); rm -f $TMPDIR/$N.html
N="Raport 2026"; rm -f "$TMPDIR/${N// /_}.html"
U=$(uuidgen); rm -rf $TMPDIR/$U
for f in ./*.mp4; do n=$(basename "$f" .mp4); rm -rf "$TMPDIR/$n/klatki"; done
for f in *.mp4; do n=${f%.*}; rm -rf "$TMPDIR/$n/klatki"; done
for f in *.mp4; do n=$(echo "$f" | sed 's/\\.mp4$//'); rm -rf "$TMPDIR/$n/klatki"; done
V=$(jq -r .version p.json); rm -rf $TMPDIR/build-$V""".splitlines(),
)
def test_data_licznik_i_nazwa_pliku_w_folderze_tymczasowym_bez_karty(swiat, polecenie):
    assert not swiat.pyta(polecenie)


def test_bardzo_dlugie_polecenie_nie_zawiesza_czytania(swiat):
    od = time.monotonic()
    for x in (
        "a=" * 5000,
        'x="' * 2000,
        "x=`" * 3000,
        "for a b c d " * 1500,
        "\n".join(f"x{i}=$x{i + 1}" for i in range(1500)),
    ):
        assert swiat.pyta(f"{x}\nrm -rf ~/Documents") or x.count('"')
    assert swiat.pyta("\n".join(f"x{i}=$x{i + 1}" for i in range(1500)) + "\nx1500=..; rm -rf $TMPDIR/$x0/dom")
    assert time.monotonic() - od < 20


def test_przeniesiona_rzecz_pod_nazwa_z_licznikiem_ma_karte(swiat):
    (swiat.dom / "Documents/umowy").rename(swiat.tmp / "umowy-1")
    assert swiat.pyta("for i in 1 2; do rm -rf $TMPDIR/umowy-$i; done")
    assert not swiat.pyta("for i in 1 2; do rm -rf $TMPDIR/robocze-$i; done")


def test_przeniesione_w_innym_poleceniu_ma_karte(swiat):
    """Przeniesienie było w poprzednim poleceniu tego zadania: zostają po nim tylko daty."""
    d, t = swiat.dom, swiat.tmp
    (d / "Nowy").mkdir()
    (t / "robocze").mkdir()
    os.rename(d / "Documents/umowy", d / "Nowy/umowy")
    os.rename(d / "Documents/faktury", t / "faktury")
    os.rename(d / "Documents/zdjecia/stary.txt", t / "robocze/stary.txt")
    for x in (
        "rm -rf ~/Nowy",
        "rm -rf ~/Nowy/*",
        "find ~/Nowy -delete",
        "rm -rf $TMPDIR/faktury",
        "rm -rf $TMPDIR/faktury/stary.txt",  # sam plik nie ma śladu przeniesienia, ma go folder nad nim
        "rm -rf $TMPDIR/robocze",
        "rm -f $TMPDIR/robocze/*.txt",
        "cd $TMPDIR && rm -rf robocze",
        "rm -rf $TMPDIR/*",
        "for x in a faktury; do rm -rf $TMPDIR/$x; done",
        "for x in $(ls $TMPDIR); do rm -rf $TMPDIR/$x; done",
        "find $TMPDIR/faktury -delete",
    ):
        assert swiat.pyta(x), x
    assert not swiat.pyta("rm -rf $TMPDIR/dawne")  # tego zadanie nie ruszało
    assert not swiat.pyta("for x in a dawne; do rm -rf $TMPDIR/$x; done")  # pętla po nazwach to te nazwy, nie „coś”


def test_lacze_ma_karte_i_nie_udaje_folderu_do_odtworzenia(swiat):
    d, t = swiat.dom, swiat.tmp
    (d / "lacze").symlink_to(d / "Documents")
    (d / "projekt/build").symlink_to(d / "Documents")
    (t / "lacze").symlink_to(d / "Documents")
    for x in (
        "rm -rf ~/lacze",
        "rm -rf ~/lacze/",
        "rm -rf ~/lacze/umowy",
        "rm -rf ~/projekt/build/",
        "rm -rf ~/projekt/build/*",
        "rm -rf ~/projekt/build/umowy",
        "rm -rf $TMPDIR/lacze/umowy",
        "rm -rf $TMPDIR/lacze/",
    ):
        assert swiat.pyta(x), x


def test_dawne_daty_w_srodku_to_jedno_pytanie(swiat):
    """Tak wygląda rozpakowane archiwum, ale tak samo pliki człowieka przeniesione z innego dysku."""
    plik(swiat.dom / "z-archiwum/umowa.txt", dawno=True)
    plik(swiat.tmp / "z-archiwum/umowa.txt", dawno=True)
    assert swiat.pyta("rm -rf ~/z-archiwum") and swiat.pyta("rm -rf $TMPDIR/z-archiwum")


def test_inny_dysk_za_duzo_rzeczy_i_brak_dostepu_to_watpliwosc(swiat, monkeypatch):
    p = swiat.dom / "raport"
    plik(p / "a")
    plik(p / "b")
    assert wlasne_pliki.z_tego_zadania(p, swiat.od)
    prawdziwy = os.lstat

    def inny_dysk(x, **k):
        s = prawdziwy(x, **k)
        return SimpleNamespace(**{n: getattr(s, n) for n in dir(s) if n.startswith("st_")} | {"st_dev": -1})

    with monkeypatch.context() as m:
        m.setattr(wlasne_pliki, "os", SimpleNamespace(**{**vars(os), "lstat": inny_dysk}))
        assert not wlasne_pliki.z_tego_zadania(p, swiat.od)
    with monkeypatch.context() as m:
        m.setattr(wlasne_pliki, "MAX_RZECZY", 1)
        assert not wlasne_pliki.z_tego_zadania(p, swiat.od)
    os.chmod(p, 0)
    try:
        assert not wlasne_pliki.z_tego_zadania(p, swiat.od)
    finally:
        os.chmod(p, 0o700)


def test_bez_daty_powstania_nic_nie_jest_pewne(swiat, monkeypatch):
    p = plik(swiat.dom / "raport/a")
    s = os.lstat(p)
    bez = SimpleNamespace(st_mode=s.st_mode, st_dev=s.st_dev, st_mtime=s.st_mtime, st_ctime=s.st_ctime)
    monkeypatch.setattr(wlasne_pliki, "os", SimpleNamespace(**{**vars(os), "lstat": lambda _x: bez}))
    assert not wlasne_pliki.z_tego_zadania(p, swiat.od)


def test_dom_w_folderze_tymczasowym_nie_jest_smieciem(swiat, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(swiat.dom.parent))
    assert swiat.pyta("rm -rf ~/Documents/umowy")


# --- karta ------------------------------------------------------------------------------------------------------------
def test_karta_nie_mowi_o_zerze_plikow(swiat):
    for x in ("rm -rf /Volumes/NieMaTakiego/faktury", "mv ~/Documents/umowy ~/faktury; rm -rf ~/faktury"):
        k = karta_polecenia.podglad(x, "sprzątam", swiat.od)
        assert k.tytul == "Usunąć pliki na stałe?" and "Chodzi o: faktury." in k.tekst
        assert not re.search(r"\b0 plik", k.tytul + k.tekst) and "/" not in k.tekst
