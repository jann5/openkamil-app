"""Budowa na Windows ma w środku to samo co na Macu, a jej workflow nadaje się do publicznego repozytorium."""

import json
import re
from pathlib import Path

import yaml

REPO = Path(__file__).parent.parent
DESKTOP = REPO / "desktop"
MAC = (DESKTOP / "buduj.sh").read_text("utf-8")
WINDOWS = (DESKTOP / "buduj_windows.sh").read_text("utf-8")
# Po treści, nie po nazwie: w publicznej kopii repozytorium ten sam przebieg może nazywać się inaczej.
WORKFLOW = next(
    t
    for p in sorted((REPO / ".github" / "workflows").glob("*.yml"))
    if "desktop/buduj_windows.sh" in (t := p.read_text("utf-8"))
)


def _opcje(skrypt: str) -> set[tuple[str, str]]:
    return set(re.findall(r"--(collect-\w+|hidden-import) ([\w.]*\w)", skrypt))


def _lista(skrypt: str, nazwa: str) -> list[str]:
    return re.search(rf'^{nazwa}="([^"]+)"', skrypt, re.M)[1].split()


def test_instalator_ma_te_same_biblioteki_i_dane_co_mac():
    assert len(_opcje(MAC)) > 20
    assert _opcje(MAC) <= _opcje(WINDOWS)
    for nazwa in ("KOMPUTER", "ZBEDNE"):
        assert _lista(MAC, nazwa) == _lista(WINDOWS, nazwa)
    dane = re.findall(r'--add-data "\$\w+/([^":]+):([^"]+)"', MAC)
    assert len(dane) == 4
    assert dane == re.findall(r'--add-data "\$\w+/([^";]+);([^"]+)"', WINDOWS)


def test_spakowany_python_przechodzi_te_same_sprawdzenia():
    for co in ("certyfikaty.py", "mowa.py", "media_paczki.py", "zawartosc.py", "pliki_paczki.py"):
        assert re.search(rf"kamil skrypt .*{re.escape(co)}", MAC), co
        assert re.search(rf'"\$KAMIL" skrypt .*{re.escape(co)}', WINDOWS), co


def test_biblioteki_na_licencji_gpl_zatrzymuja_budowe():
    for skrypt, gotowa in ((MAC, "dist/mac-arm64/OpenKamil.app"), (WINDOWS, "dist/win-unpacked")):
        assert re.search(r"^node bez-gpl\.js build/kamil$", skrypt, re.M)
        assert re.search(rf"^node bez-gpl\.js {re.escape(gotowa)}$", skrypt, re.M)


def test_dodatki_instalatora():
    plik = DESKTOP / "zasoby" / "instalator.nsh"
    # Bez znaku BOM kompilator instalatora odrzuca polskie litery z dołączonego pliku.
    assert plik.read_bytes().startswith(b"\xef\xbb\xbf")
    tekst = plik.read_text("utf-8-sig")
    opis = json.loads((DESKTOP / "package.json").read_text("utf-8"))
    assert opis["build"]["nsis"]["include"] == "zasoby/instalator.nsh"
    assert opis["build"]["nsis"]["perMachine"] is False
    assert f"\\{opis['name']}-updater" in tekst
    # „RMDir /r” wchodzi przez skróty do innych folderów i kasuje człowiekowi to, na co wskazują.
    polecenia = [w.partition(";")[0].strip() for w in tekst.splitlines()]
    assert not [w for w in polecenia if re.match(r"RMDir\s+/", w, re.I)]
    assert polecenia.count(r'!insertmacro usunFolder "$APPDATA\OpenKamil"') == 1
    # Bez administratora: tylko klucze obecnego człowieka.
    assert not re.search(r"\b(HKLM|HKCR|SHCTX)\b", tekst)
    # Co instalator zapisuje, to odinstalowanie usuwa.
    zapis, usuwanie = tekst.split("!macro customUnInstall")
    for klucz in set(re.findall(r'WriteRegStr HKCU "(.+?\\OpenKamil)', zapis)):
        assert f'DeleteRegKey HKCU "{klucz}"' in usuwanie


def test_workflow_nadaje_sie_do_publicznego_repozytorium():
    w = yaml.safe_load(WORKFLOW)
    wyzwalacze = w[True]  # YAML czyta „on” jako prawdę
    assert set(wyzwalacze) == {"workflow_dispatch", "push"}
    assert "secrets" not in WORKFLOW and "pull_request_target" not in WORKFLOW and "id-token" not in WORKFLOW
    assert w["permissions"] == {"contents": "read"}
    for nazwa, praca in w["jobs"].items():
        # Linux tylko buduje biblioteki filmów i zdjęć. Wszystko o Windowsie sprawdza prawdziwy Windows.
        assert praca["runs-on"] == ("ubuntu-latest" if nazwa == "biblioteki" else "windows-latest"), nazwa
        assert "permissions" not in praca, nazwa
        for krok in praca["steps"]:
            if akcja := krok.get("uses"):
                assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", akcja), akcja
                if akcja.startswith("actions/checkout@"):
                    assert krok["with"]["persist-credentials"] is False


def test_wydanie_dla_wszystkich_nie_dostaje_kanalu_testowego():
    w = yaml.safe_load(WORKFLOW)
    galezie = w[True]["push"]["branches"]
    assert len(galezie) == 2 and "windows-wydanie" in galezie
    # Nazwa gałęzi testowej z pliku, nie na sztywno: publiczna kopia nazywa ją inaczej.
    testowa = next(g for g in galezie if g != "windows-wydanie")
    kanaly = [
        k["env"]["OPENKAMIL_KANAL"]
        for p in w["jobs"].values()
        for k in p["steps"]
        if "OPENKAMIL_KANAL" in k.get("env", {})
    ]
    # Kanał „test” ma tylko gałąź testowa. Każda inna, także windows-wydanie, buduje wersję publiczną.
    assert kanaly == [f"${{{{ inputs.kanal || (github.ref_name == '{testowa}' && 'test') || '' }}}}"]
    assert w[True]["workflow_dispatch"]["inputs"]["kanal"]["default"] == ""
