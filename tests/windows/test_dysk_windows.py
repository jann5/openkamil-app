"""Prawdziwy Windows: foldery człowieka, Kosz z cofnięciem, plik otwarty w innym programie, złącze i długa ścieżka.

Każdy błąd wypisuje ścieżki, kody Windowsa i wersję systemu, żeby dało się go naprawić bez dostępu do komputera.
"""

import json
import os
import platform
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="tylko Windows")

from openkamil import config, dysk, dysk_windows, narzedzia, szkice  # noqa: E402
from openkamil.pamiec import BladPamieci  # noqa: E402
from tests.test_dysk import call, mac  # noqa: E402, F401 (fixture: udostępniony folder i zlecenie)

TRESC = "zażółć;1\n"


def opis(p: Path, **wiecej) -> str:
    korzen = os.path.splitdrive(str(p))[0] + "\\"
    dane = {
        "windows": platform.version(),
        "sciezka": str(p),
        "jest": os.path.lexists(p),
        "rodzaj_dysku": dysk_windows.rodzaj_dysku(korzen),
        "kosz": dysk_windows._ustawienia_kosza(korzen),
        "konta_w_koszu": os.listdir(korzen + "$Recycle.Bin") if os.path.isdir(korzen + "$Recycle.Bin") else None,
        **wiecej,
    }
    return json.dumps(dane, ensure_ascii=False, default=str)


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "Zażółć gęślą jaźń"
    f.mkdir()
    return f


def test_foldery_i_dyski_czlowieka():
    znalezione = {n: dysk_windows.znany_folder(n) for n in ("Desktop", "Documents", "Downloads")}
    assert all(znalezione.values()), (platform.version(), znalezione, dict(os.environ).get("USERPROFILE"))
    systemowy = os.environ.get("SystemDrive", "C:") + "\\"
    assert systemowy in [litera for litera, _ in dysk_windows.dyski()], (systemowy, dysk_windows.dyski())
    assert dysk_windows.za_szeroki(Path(systemowy)) and dysk_windows.za_szeroki(Path(os.environ["SystemRoot"]))
    assert not dysk_windows.za_szeroki(Path.home())


def test_kosz_i_przywrocenie(folder):
    f = folder / "Łąka i źdźbło (1).csv"
    f.write_text(TRESC, encoding="utf-8")
    assert dysk_windows.ma_kosz(f), opis(f)
    tresc = dysk_windows.do_kosza(f)
    assert not f.exists() and tresc is not None, opis(f, tresc=tresc)
    assert tresc.read_text(encoding="utf-8") == TRESC, opis(tresc)
    os.rename(tresc, f)
    dysk_windows.zapomnij_w_koszu(tresc)
    assert f.read_text(encoding="utf-8") == TRESC
    assert not tresc.with_name("$I" + tresc.name[2:]).exists(), opis(tresc)


def test_folder_do_kosza(folder):
    pod = folder / "Do wyrzucenia"
    pod.mkdir()
    (pod / "a.txt").write_text("a")
    assert dysk_windows.ma_kosz(pod), opis(pod)
    tresc = dysk_windows.do_kosza(pod)
    assert not pod.exists() and tresc is not None and (tresc / "a.txt").read_text() == "a", opis(pod, tresc=tresc)
    os.rename(tresc, pod)
    dysk_windows.zapomnij_w_koszu(tresc)


def test_plik_otwarty_w_innym_programie(folder):
    f = folder / "otwarty.xlsx"
    f.write_bytes(b"dane")
    assert not dysk_windows.zajety(f), opis(f, kod=dysk_windows.blad_otwarcia(f, 0x10000, 0x7))
    with open(f, "rb"):  # Python nie zgadza się na usunięcie otwartego pliku, tak jak Excel
        assert dysk_windows.zajety(f), opis(f, kod=dysk_windows.blad_otwarcia(f, 0x10000, 0x7))
    assert not dysk_windows.zajety(f)


def test_zlacze_nie_wyprowadza_poza_folder(mac, tmp_path):  # noqa: F811
    root, p, _ = mac
    obcy = tmp_path / "obce"
    obcy.mkdir()
    (obcy / "sekret.txt").write_text("sekret")
    zlacze = root / "skrot"
    w = subprocess.run(["cmd", "/c", "mklink", "/J", str(zlacze), str(obcy)], capture_output=True)  # noqa: S603, S607
    assert w.returncode == 0, (w.returncode, w.stdout, w.stderr)
    assert dysk_windows.dowiazanie(zlacze), opis(zlacze)
    for cel in (zlacze / "sekret.txt", zlacze):
        with pytest.raises(BladPamieci):
            dysk.sciezka(str(cel))
    wynik = call(p, "lista", folder=str(root), szukaj="sekret")[0]
    assert "sekret.txt" not in wynik, wynik
    # ta sama rzecz inną wielkością liter i skróconą nazwą dalej jest w folderze albo poza nim, tak samo jak pełna
    assert dysk.sciezka(str(root / "ROK" / "faktura.CSV")).read_text().startswith("koszt")


def test_dluga_sciezka_i_nazwy_zastrzezone(mac):  # noqa: F811
    root, p, _ = mac
    gleboko = root.joinpath(*["bardzo długa nazwa folderu z ogonkami ąę"] * 7)
    dysk_windows.dluga(gleboko).mkdir(parents=True)
    f = gleboko / "raport końcowy.txt"
    dysk_windows.dluga(f).write_text(TRESC, encoding="utf-8")
    assert len(str(f)) > 260
    znaleziony = dysk.sciezka(str(f))
    assert znaleziony.read_text(encoding="utf-8") == TRESC, opis(znaleziony)
    wynik = call(p, "lista", folder=str(root), szukaj="końcowy")[0]
    assert "raport" in wynik, wynik
    assert not dysk_windows.ma_kosz(f), opis(f)
    with pytest.raises(BladPamieci, match="NUL_"):
        dysk.sciezka(str(root / "NUL.txt"), cel=True)


@pytest.mark.usefixtures("najpierw_karta")
def test_usuniecie_karta_i_cofniecie(mac):  # noqa: F811
    root, p, _ = mac
    f = root / "Rok" / "Faktura.csv"
    wynik, blad = call(p, "zmien", akcja="usun", plik=str(f))
    assert not blad, wynik
    odp = szkice.zatwierdz(p.szkice[0], p.kto)
    assert odp.ok and not f.exists(), (odp.tekst, opis(f))
    wynik, blad = narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "dysk_cofnij", "argumenty": {}})
    assert not blad and f.exists(), (wynik, opis(f))
    assert f.read_text().startswith("koszt")


def test_zlecone_usuniecie_bez_karty_da_sie_cofnac(mac):  # noqa: F811
    """Bez karty rzecz też idzie do kosza, a nie na zawsze."""
    root, p, _ = mac
    f = root / "Rok" / "Faktura.csv"
    p.slowa = ("usuń plik Faktura.csv z folderu Rok",)
    wynik, blad = call(p, "zmien", akcja="usun", plik=str(f))
    assert not blad and not p.szkice and not f.exists(), (wynik, opis(f))
    wynik, blad = narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "dysk_cofnij", "argumenty": {}})
    assert not blad and f.read_text().startswith("koszt"), (wynik, opis(f))


def test_domyslne_foldery_bez_wyboru(mac):  # noqa: F811
    _, _, cfg = mac
    cfg.unlink()
    config.ustawienia.cache_clear()
    assert Path.home() in dysk.foldery(), (dysk.foldery(), dysk_windows.domyslne())
