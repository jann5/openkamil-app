"""Node pobrany przy pierwszej potrzebie: suma, miejsce, internet, polecenia czekające w piaskownicy i ich sprzątanie."""

import hashlib
import io
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
from dataclasses import replace

import pytest

from openkamil import config, komputer, node_pobrany

piaskownica = pytest.mark.skipif(
    sys.platform == "win32" or not komputer.dostepny(), reason="na tym komputerze nie ma piaskownicy"
)
UDAWANY = b'#!/bin/sh\necho "udawany node: $*"\n'


def archiwum(dodatkowe=(), node=UDAWANY) -> bytes:
    b = io.BytesIO()
    pliki = {"bin/node": node, "LICENSE": b"MIT", "include/node/v8.h": b"x", "README.md": b"x"}
    pliki |= {f"lib/node_modules/npm/bin/{n}-cli.js": b"//" for n in ("npm", "npx")}
    with tarfile.open(fileobj=b, mode="w:xz") as t:
        for nazwa, tresc in [*pliki.items(), *dodatkowe]:
            c = tarfile.TarInfo(f"node-v1/{nazwa}")
            c.size, c.mode = len(tresc), 0o755 if nazwa == "bin/node" else 0o644
            t.addfile(c, io.BytesIO(tresc))
        d = tarfile.TarInfo("node-v1/bin/npm")
        d.type, d.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(d)
    return b.getvalue()


@pytest.fixture
def siec(monkeypatch):
    """Podstawiony nodejs.org: `siec.tresc` to plik do pobrania, `siec.pytania` lista adresów."""

    class Siec:
        tresc = archiwum()
        pytania: list[str] = []
        czeka_s = 0.0

        def ustaw(self, tresc):
            self.tresc = tresc
            suma = {"darwin-arm64": hashlib.sha256(tresc).hexdigest()}
            monkeypatch.setattr(
                node_pobrany, "WYDANIA", tuple(replace(w, sumy=suma) for w in node_pobrany.WYDANIA if w.sumy)
            )

    s = Siec()
    s.pytania = []
    s.ustaw(s.tresc)
    monkeypatch.setattr(node_pobrany, "system", lambda: "darwin-arm64")

    def otworz(zapytanie, timeout):  # noqa: ARG001
        s.pytania.append(zapytanie.full_url)
        time.sleep(s.czeka_s)
        if isinstance(s.tresc, Exception):
            raise s.tresc
        return io.BytesIO(s.tresc)

    monkeypatch.setattr(node_pobrany.urllib.request, "urlopen", otworz)
    return s


def test_pobiera_raz_i_zostawia_tylko_program_i_npm(siec):
    stara = node_pobrany.baza() / "v1.0.0"
    stara.mkdir()
    watki = [threading.Thread(target=node_pobrany.pobierz) for _ in range(4)]
    [w.start() for w in watki]
    [w.join() for w in watki]
    w = node_pobrany.wydanie().wersja
    assert siec.pytania == [f"https://nodejs.org/dist/v{w}/node-v{w}-darwin-arm64.tar.xz"]
    k = node_pobrany.katalog()
    assert {p.relative_to(k).as_posix() for p in k.rglob("*") if p.is_file()} == {
        "bin/node",
        "LICENSE",
        "lib/node_modules/npm/bin/npm-cli.js",
        "lib/node_modules/npm/bin/npx-cli.js",
    }
    assert [p.name for p in node_pobrany.baza().iterdir()] == [k.name]  # bez starej wersji i plików tymczasowych


def test_inna_suma_nie_zostaje_na_dysku(siec):
    siec.tresc = archiwum(node=b"podmieniony")
    with pytest.raises(node_pobrany.BladNode, match="inną sumę kontrolną"):
        node_pobrany.pobierz()
    assert not list(node_pobrany.baza().iterdir())


@pytest.mark.parametrize("zla", ["lib/node_modules/npm/../../../../../uciekl"])
def test_archiwum_nie_wyjdzie_poza_katalog(siec, zla):
    siec.ustaw(archiwum([(zla, b"x")]))
    with pytest.raises(node_pobrany.BladNode, match="nieoczekiwana zawartość"):
        node_pobrany.pobierz()
    assert not node_pobrany.jest()


def test_bez_internetu_miejsca_i_wydania(siec, monkeypatch):
    siec.tresc = urllib.error.URLError("brak sieci")
    with pytest.raises(node_pobrany.BladNode, match="brak sieci.*Pythonie"):
        node_pobrany.pobierz()
    ile = len(siec.pytania)
    monkeypatch.setattr(node_pobrany, "MIEJSCE", 1 << 60)
    with pytest.raises(node_pobrany.BladNode, match="na dysku zostało"):
        node_pobrany.pobierz()
    monkeypatch.setenv("OPENKAMIL_KOMPUTER_INTERNET", "false")
    config.ustawienia.cache_clear()
    with pytest.raises(node_pobrany.BladNode, match="wyłączony internet"):
        node_pobrany.pobierz()
    monkeypatch.setattr(node_pobrany, "system", lambda: "freebsd-x64")
    with pytest.raises(node_pobrany.BladNode, match="nie ma wydania"):
        node_pobrany.pobierz()
    assert len(siec.pytania) == ile


@pytest.mark.parametrize(
    ("mac", "maszyna", "linia"),
    [
        ("13.0", "arm64", "22"),
        ("13.4.1", "x86_64", "22"),
        ("13.5", "arm64", "26"),
        ("14.0", "x86_64", "26"),
        ("27.0", "arm64", "26"),
        ("10.15.7", "x86_64", None),
    ],
)
def test_wydanie_dla_wersji_maca(monkeypatch, mac, maszyna, linia):
    monkeypatch.setattr(node_pobrany.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(node_pobrany.platform, "machine", lambda: maszyna)
    monkeypatch.setattr(node_pobrany.platform, "mac_ver", lambda: (mac, ("", "", ""), maszyna))
    w = node_pobrany.wydanie()
    assert (w and w.wersja.split(".")[0]) == linia
    if w is None:
        assert "macOS 10.15" in node_pobrany.brak_wydania() and "HTML" in node_pobrany.brak_wydania()


def test_linux_i_nieznana_maszyna(monkeypatch):
    monkeypatch.setattr(node_pobrany.platform, "system", lambda: "Linux")
    monkeypatch.setattr(node_pobrany.platform, "mac_ver", lambda: ("", ("", "", ""), ""))
    monkeypatch.setattr(node_pobrany.platform, "machine", lambda: "aarch64")
    assert node_pobrany.wydanie() is node_pobrany.WYDANIA[0]
    monkeypatch.setattr(node_pobrany.platform, "machine", lambda: "riscv64")
    assert node_pobrany.wydanie() is None


def test_nowszy_system_bierze_nowszy_node(siec, monkeypatch):
    monkeypatch.setattr(node_pobrany, "_mac", lambda: (13, 2))
    node_pobrany.pobierz()
    monkeypatch.setattr(node_pobrany, "_mac", lambda: (14, 0))
    assert not node_pobrany.jest()
    node_pobrany.pobierz()
    assert [p.name for p in node_pobrany.baza().iterdir()] == ["v26.15.1"] and len(siec.pytania) == 2


@piaskownica
def test_bez_wydania_mowi_od_razu(siec, monkeypatch):
    monkeypatch.setattr(komputer, "_node", lambda: None)
    monkeypatch.setattr(node_pobrany, "system", lambda: "freebsd-x64")
    w = komputer.powloka("npm install; echo kod $?", komputer.katalog("slack:T1"))
    assert "kod 127" in w.wyjscie and "zwykłą stroną z plików HTML" in w.wyjscie and not siec.pytania


@pytest.mark.skipif(sys.platform == "win32", reason="skrypty powłoki")
def test_stary_node_z_komputera_nie_wystarczy(tmp_path):
    def node(wersja):
        p = tmp_path / wersja
        p.write_text(f"#!/bin/sh\necho {wersja}\n")
        p.chmod(0o755)
        return p

    assert node_pobrany.dosc_nowy(node("v22.1.0")) and not node_pobrany.dosc_nowy(node("v18.20.1"))
    assert not node_pobrany.dosc_nowy(node("zepsuty")) and not node_pobrany.dosc_nowy(tmp_path / "brak")


@pytest.mark.skipif(sys.platform != "darwin" or komputer._narzedzia_apple() is None, reason="Mac z kompilatorem")
@pytest.mark.parametrize("obok", [True, False], ids=["biblioteka-u-siebie", "biblioteka-poza-jak-w-homebrew"])
def test_node_z_biblioteka_poza_swoim_katalogiem_nie_wystarczy(tmp_path, monkeypatch, obok):
    """Node z Homebrew bierze biblioteki spoza swojego katalogu. Piaskownica go wtedy nie uruchomi, więc Kamil ma
    wziąć własny, a nie oddać program, który pada od razu."""
    tmp_path = tmp_path.resolve()
    dom_node = tmp_path / "node"
    npm = dom_node / "lib" / "node_modules" / "npm" / "bin"
    biblioteki = dom_node / "lib" if obok else tmp_path / "cudze"
    for k in (dom_node / "bin", npm, biblioteki):
        k.mkdir(parents=True, exist_ok=True)
    (tmp_path / "b.c").write_text("int wersja(void) { return 24; }\n")
    (tmp_path / "n.c").write_text(
        '#include <stdio.h>\nint wersja(void);\nint main(void) { printf("v%d.0.0\\n", wersja()); return 0; }\n'
    )
    biblioteka = biblioteki / "libwersja.dylib"
    cc = ["/usr/bin/cc", "-o"]
    for argv in (
        [*cc, biblioteka, "-dynamiclib", "-install_name", biblioteka, tmp_path / "b.c"],
        [*cc, dom_node / "bin" / "node", tmp_path / "n.c", biblioteka],
    ):
        subprocess.run([str(a) for a in argv], cwd=tmp_path, check=True, timeout=60)  # noqa: S603
    for nazwa in ("npm", "npx"):
        (npm / f"{nazwa}-cli.js").write_text("//")
        (npm / f"{nazwa}-cli.js").chmod(0o755)
    (dom_node / "bin" / "npm").symlink_to(npm / "npm-cli.js")
    monkeypatch.setenv("PATH", str(dom_node / "bin"))
    assert (komputer._node() is not None) == obok


@piaskownica
def test_polecenie_w_piaskownicy_czeka_na_node(siec, monkeypatch):
    monkeypatch.setattr(komputer, "_node", lambda: None)
    siec.czeka_s = 9
    praca = komputer.katalog("slack:T1")
    zwykle = komputer.powloka("echo bez", praca)
    assert "bez" in zwykle.wyjscie and not siec.pytania  # kto nie używa Node, nic nie pobiera
    monkeypatch.setattr(komputer, "LIMIT_S", 8)  # krócej niż pobieranie, ale dość na start na zajętym CI
    # Z podprocesu Pythona i z limitem krótszym niż pobieranie: czekanie na Node się do niego nie liczy.
    w = komputer.powloka("python -c \"import subprocess; subprocess.run(['npm', 'run', 'x'])\" && node a.js", praca)
    assert w.kod_wyjscia == 0, w.wyjscie
    assert "npm-cli.js run x" in w.wyjscie and "udawany node: a.js" in w.wyjscie and "pobieram go raz" in w.wyjscie
    zapis = komputer.powloka(f"echo x > '{node_pobrany.program()}' || echo zabronione", praca)
    assert "zabronione" in zapis.wyjscie and node_pobrany.program().read_bytes() == UDAWANY
    assert len(siec.pytania) == 1


@piaskownica
def test_odmowa_mowi_co_dalej_i_nic_nie_zostaje(siec, monkeypatch):
    monkeypatch.setattr(komputer, "_node", lambda: None)
    siec.tresc = urllib.error.URLError("brak sieci")
    w = komputer.powloka("node a.js; echo kod $?", komputer.katalog("slack:T1"))
    assert "kod 127" in w.wyjscie and "zrób to w Pythonie" in w.wyjscie
    assert not list(node_pobrany.baza().iterdir())


@piaskownica
def test_kilka_procesow_pythona_w_piaskownicy():
    kod = (
        "from multiprocessing import Pool\n"
        "def f(x):\n    return x * x\n"
        "if __name__ == '__main__':\n    with Pool(2) as p:\n        print(p.map(f, [2, 3]))\n"
    )
    praca = komputer.katalog("slack:T1")
    (praca / "wiele.py").write_text(kod)
    w = komputer.powloka("python wiele.py", praca)
    assert "[4, 9]" in w.wyjscie, w.wyjscie
