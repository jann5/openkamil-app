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
        "for x in a b; do rm -rf $TMPDIR/$x; done",
        "find $TMPDIR/faktury -delete",
    ):
        assert swiat.pyta(x), x
    assert not swiat.pyta("rm -rf $TMPDIR/dawne")  # tego zadanie nie ruszało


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
