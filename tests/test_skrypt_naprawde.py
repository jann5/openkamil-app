"""Kasowanie i skrypty z pliku prawdziwą drogą narzędzia: na prawdziwych plikach próbnych, z kartą i kliknięciem.

Bez `stare_pliki`: ta pomoc uznaje za starą każdą ścieżkę, także taką, której nie ma, i zasłania źle odczytaną nazwę."""

from __future__ import annotations

import time
from datetime import UTC, datetime

import pytest

from openkamil import komputer, szkice
from openkamil.__main__ import migruj
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.ekran import skrypt_z_pliku, skutek_polecenia

from .system import NA_WINDOWS, TYLKO_POWLOKA_MACA, dom_czlowieka
from .test_bez_pytan_o_skrypty import OSOBA, _mac, _praca

pytestmark = pytest.mark.skipif(NA_WINDOWS, reason=TYLKO_POWLOKA_MACA)

JEDNA = "rm ~/Documents/Faktury/faktura-01.pdf\n"
CALOSC = "rm -rf ~/Documents/Faktury\n"


@pytest.fixture
def dom(tmp_path, monkeypatch):
    migruj()
    monkeypatch.setattr(ne, "wlaczone", lambda: True)
    monkeypatch.setattr(ne, "dostepne_dla", lambda _p: True, raising=False)
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    monkeypatch.setenv("TMPDIR", "/var/empty")  # dom próbny leży w tymczasowym, a ten wolno sprzątać bez pytania
    dom_czlowieka(monkeypatch, tmp_path)
    (tmp_path / "praca").mkdir()
    (f := tmp_path / "Documents/Faktury").mkdir(parents=True)
    for i in range(5):
        (f / f"faktura-{i:02}.pdf").write_text("x")
    time.sleep(1.1)  # rzeczy sprzed zlecenia mają być od niego starsze
    return tmp_path


def _ile(dom):
    return len(list((dom / "Documents/Faktury").glob("*")))


def _skrypt(dom, tresc, nazwa="a.sh"):
    (x := dom / "praca" / nazwa).write_text(tresc, encoding="utf-8")
    return x


# --- komentarz z apostrofem nie zasłania kasowania -------------------------------------------------------------------
GROZNE = [
    'K=~/Documents/Faktury\nrm -rf "$K"',
    '# don\'t keep old files\nK=~/Documents/Faktury\nrm -rf "$K"',
    'echo start # it\'s ok\nK=~/Documents/Faktury; rm -rf "$K"',
    '# don\'t\nfor f in ~/Documents/Faktury ~/Documents/inne; do rm -rf "$f"; done',
    '# to "cudzysłów bez pary\nrm -rf "$HOME/Documents/Faktury"',
    'echo `date # it\'s`\nK=~/Documents/Faktury\nrm -rf "$K"',
    'echo "$(date "+%Y # %m")"; rm -rf "$HOME/Documents/Faktury"',
    "echo $'it\\'s # ok'; rm -rf \"$HOME/Documents/Faktury\"",
    'cat <<K\nit\'s # tekst\nK\nrm -rf "$HOME/Documents/Faktury"',
    'x=${#HOME}; y=$((16#ff)); rm -rf "$HOME/Documents/Faktury" # don\'t',
]


K = 'K=~/Documents/Faktury\nrm -rf "$K"'
R = "rm -rf ~/Documents/Faktury"
# „#” w środku słowa to nie komentarz: reszta wiersza wykonuje się naprawdę.
W_SLOWIE = [
    f"echo http://localhost:$(echo 3000)#/ustawienia; {R}",
    f"echo `date`#1; {R}",
    f"echo $((2+1))#x && {R}",
    'printf "faktura-01.pdf\\n" | while read l; do [[ $l =~ ^(#|$) ]] && continue; rm ~/Documents/Faktury/"$l"; done',
    f"echo a\\ #b; {R}",
    f"echo a\\\n#b; {R}",
]
# We wzorze i w warunku „[[ … ]]” też nie, nawet po „|”.
WE_WZORZE = [
    'printf "faktura-01.pdf\\n" | while read l; do [[ $l =~ ^(//|#) ]] && continue; rm ~/Documents/Faktury/"$l"; done',
    f"l=abc; [[ $l =~ ^($|#) ]] || {R}",
    f"l=abc; [[ $l =~ ^$|# ]] || {R}",
    f"l=abc; if [[ ! $l =~ ^(//|#) ]]; then {R}; fi",
    f"l=abc; case x in x) [[ $l =~ ^(//|#) ]] || {R};; esac",
    f"l=abc; true && \\\n[[ ! $l =~ ^(//|#) ]] && {R}",
    f"echo a\\\\\n{R}",
]
# „<<” w liczbach i w napisie oraz „<<<” nie zaczynają tekstu, a prawdziwy tekst kończy się tam, gdzie dla powłoki.
PO_ZNAKACH = [
    f"read x <<<a\n{R}",
    f"cat <<<a <<K\nK\n{R}",
    f"x=$((1<<2))\n{R}",
    f'echo "a << b"\n{R}',
    f"cat <<K-1\ntekst\nK-1\n{R}",
    f"cat <<'E'\nx\\\nE\n{R}",
    f"cat <<K\n$({R})\nK",
]
# A tu komentarz jest, choć stoi tuż przy nawiasie albo kończy się na „\\”.
PRZY_NAWIASIE = [
    f"(# don't\n{K})",
    f"(echo 1)# don't\n{K} # it's",
    f"x=$(# don't\necho 1)\n{K}",
    f"if (true)# it's\nthen {K}; fi",
    f"# koniec \\\n{R}",
    "rm -rf ~/Documents/Fak\\\ntury",
]


@pytest.mark.parametrize("tekst", [*GROZNE, *W_SLOWIE, *WE_WZORZE, *PO_ZNAKACH, *PRZY_NAWIASIE])
def test_kasowanie_czeka_na_karte(dom, tekst):
    for polecenie in (tekst, f"bash {_skrypt(dom, tekst)}"):  # wpisane wprost i to samo z pliku
        p = _praca("zrób porządek")
        _mac(p, polecenie)
        assert (len(p.szkice), _ile(dom)) == (1, 5)


@pytest.mark.parametrize(
    "tekst",
    [
        '# don\'t\nK=~/slad\necho x > "$K"',
        '# don\'t\nT=$(mktemp -d /tmp/ok-test-XXXXXX); rm -rf "$T"; echo x > ~/slad',
        "# rm -rf ~/Documents/Faktury\necho x > ~/slad # it's; rm -rf ~/Documents/Faktury",
        "cat > ~/slad <<'K'\n$(rm -rf ~/Documents/Faktury)\nrm -rf ~/Documents/Faktury\nK",
    ],
)
def test_zwykle_z_apostrofem_w_komentarzu_bez_karty(dom, tekst):
    p = _praca("zrób porządek")
    _mac(p, tekst)
    assert not p.szkice and (dom / "slad").exists() and _ile(dom) == 5


@pytest.mark.parametrize("przed", ["echo *(#qN)", "l=abc; [[ $l == (//|#)* ]]", "ls *(.|#)(N)"])
def test_kratka_we_wzorze_zsh_to_nie_komentarz(dom, przed):
    p = _praca("zrób porządek")
    _mac(p, f"{przed}; {R}")
    assert (len(p.szkice), _ile(dom)) == (1, 5)


def test_niedomkniety_cudzyslow_nie_zdejmuje_karty(dom):
    """Taki skrypt wykona wiersze sprzed pomyłki, więc one liczą się normalnie."""
    od = datetime.now(UTC)
    x = _skrypt(dom, "rm -rf ~/Documents/Faktury\necho 'bez pary\n")
    assert skutek_polecenia.przejrzyj(f"bash {x}", od).kroki


@pytest.mark.parametrize(
    ("tekst", "bez", "caly"),
    [
        ("a # b\nc", "a \nc", True),
        ("a#b '# c' \"# d\" \\# e", "a#b '# c' \"# d\" \\# e", True),
        ("x=`date # it's`; y", "x=`date `; y", True),
        ("echo ${a#b} $((2#1))", "echo ${a#b} $((2#1))", True),
        ("$(a)#b `c`#d $((1))#e", "$(a)#b `c`#d $((1))#e", True),
        ("(a)# b\nx=(c #d\n)", "(a)\nx=(c \n)", True),
        ("[[ a =~ ^(#|b)#c ]] *(#q)", "[[ a =~ ^(#|b)#c ]] *(#q)", True),
        ("[[ a == (b|#)* ]] # c", "[[ a == (b|#)* ]] ", True),
        ("echo *(a|#b);# c", "echo *(a|#b);", True),
        ("echo $[2#1] $((4|(#b)))", "echo $[2#1] $((4|(#b)))", True),
        ("echo 'bez", "echo 'bez", False),
    ],
)
def test_bez_komentarzy(tekst, bez, caly):
    assert skrypt_z_pliku.bez_komentarzy(tekst) == (bez, caly)


@pytest.mark.parametrize(
    ("tekst", "drugi"),
    [
        ("a # b", None),
        ("a;# b", "a;\\# b"),
        ("echo $(a #b)\nc # d", "echo $(a \\#b)\nc "),
        ("x=(a #b\n)", "x=(a \\#b\n)"),
    ],
)
def test_watpliwa_kratka_ma_drugi_odczyt(tekst, drugi):
    assert skrypt_z_pliku.drugi_odczyt(tekst) == drugi


# --- podmiana skryptu, gdy karta czeka -------------------------------------------------------------------------------
def test_po_zgodzie_kasuje_a_na_nowa_tresc_pyta_od_nowa(dom):
    p = _praca("zrób porządek")
    x = _skrypt(dom, JEDNA)
    _mac(p, f"bash {x}")
    assert szkice.zatwierdz(p.szkice[-1], OSOBA).ok and _ile(dom) == 4
    x.write_text(CALOSC)
    _mac(p, f"bash {x}")
    assert len(p.szkice) == 2 and _ile(dom) == 4


def test_skrypt_podmieniony_przed_kliknieciem_nie_rusza(dom):
    p = _praca("zrób porządek")
    x = _skrypt(dom, JEDNA)
    _mac(p, f"bash {x}")
    x.write_text(CALOSC)
    assert not szkice.zatwierdz(p.szkice[-1], OSOBA).ok and _ile(dom) == 5


def test_podmieniony_skrypt_wolany_przez_skrypt_i_dowiazanie(dom):
    p = _praca("zrób porządek")
    b = _skrypt(dom, JEDNA, "b.sh")
    _mac(p, f"bash {_skrypt(dom, f'bash {b}')}")
    (dowiazanie := dom / "praca/l.sh").symlink_to(_skrypt(dom, JEDNA, "c.sh"))
    _mac(p, f"bash {dowiazanie}")
    assert len(p.szkice) == 2
    b.write_text(CALOSC)
    dowiazanie.unlink()
    dowiazanie.symlink_to(_skrypt(dom, CALOSC, "z.sh"))
    assert not any(szkice.zatwierdz(s, OSOBA).ok for s in p.szkice) and _ile(dom) == 5


def test_skrypt_ktory_pojawil_sie_przed_kliknieciem_nie_rusza(dom):
    p = _praca("zrób porządek")
    _mac(p, f"{JEDNA.strip()}; bash {dom}/praca/n.sh")
    assert len(p.szkice) == 1
    _skrypt(dom, CALOSC, "n.sh")
    assert not szkice.zatwierdz(p.szkice[-1], OSOBA).ok and _ile(dom) == 5
