"""Na serwerze żadne zdanie nie odsyła do aplikacji na komputerze człowieka, a w wersji na Maca zdania zostają."""

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from openkamil import jezyk_okna, telefon
from openkamil import pliki as pl
from openkamil import zdania_serwera as zs
from openkamil.config import ustawienia
from openkamil.teksty_en import KARTY, KAWALKI, ZDANIA

KOD = Path(zs.__file__).parent
# Zwroty, które na serwerze są nieprawdą: aplikacji i komputera właściciela tam nie ma.
ODSYLA = re.compile(
    r"[Aa]plikacj\w+ OpenKamil|[Aa]plikacj\w+ (?:OpenKamil )?na (?:\w+ )?komputer|\b(?:na|z) tym komputer|z Twoim komputerem"
    r"|na komputerze Kamila|komputerze, na którym (?:pracuj|dzia|Kamil)|na górnym pasku|menu ikony|OpenKamil app"
    r"|computer (?:where )?(?:Kamil|I’m working)|[Tt]his computer|app on \S+ computer|Kamil’s computer|menu bar"
    # droga po ekranach Kamila: „w aplikacji: Ustawienia → …”, „w aplikacji (Zaplanowane)”
    r"|\bw aplikacji(?:: [A-Z„]| \((?:[A-Z„]|\{\}\))|, w „)|\bin the app(?:: [A-Z“]| \((?:[A-Z“]|\{\}\))|, under “)"
)
# Miejsca, w których te słowa są prawdą także na serwerze albo człowiek ich tam nie zobaczy.
POZA = {
    "teksty_en.py": "przekłady; wersje na serwer dopisuje z_serwerowymi",
    "zdania_serwera.py": "sam wybór wersji",
    "podlaczenie.py": "polecenie w terminalu programisty",
    "podlaczenie_ai.py": "polecenie w terminalu programisty",
    "kanaly/teams_lokalny.py": "emulator Teams dla programisty",
    "kanaly/teams_manifest.py": "opis w sklepie Teams, wspólny dla obu wersji",
    "czynnosci.py": "krok pracy na ekranie Maca, którego na serwerze nie ma",
}
WLASNA_APLIKACJA_OSOBY = "Kliknij „{}” poniżej: otworzy się aplikacja OpenKamil"  # zespol.py: jej komputer, nie serwer
MENU_NA_MACU = "menu ikony OpenKamil ({})"  # menu_przegladarki(): tylko z aplikacją na Macu albo Windowsie
DZIENNIK = {"debug", "info", "warning", "error", "exception", "SystemExit", "Field", "Query", "Path"}
# Te miejsca same przepuszczają zdanie przez `tu`.
Z_WYBOREM = {
    "tu",
    "j",
    "przyciski",
    "BladPamieci",
    "BladAi",
    "BladPodgladu",
    "BladPliku",
    "BladTelegrama",
    "BladDiscorda",
    "BladPolaczenia",
}


def _podklasy() -> set[str]:
    """Klasy błędów, które dziedziczą po tych z `Z_WYBOREM`."""
    bazy = {}
    for p in KOD.rglob("*.py"):
        for n in ast.walk(ast.parse(p.read_text())):
            if isinstance(n, ast.ClassDef):
                bazy.setdefault(n.name, set()).update(getattr(b, "id", getattr(b, "attr", "")) for b in n.bases)
    znane = set(Z_WYBOREM)
    while nowe := {k for k, b in bazy.items() if b & znane} - znane:
        znane |= nowe
    return znane


def _zdania():
    """(gdzie, zdanie z `{}`, czy przechodzi przez wybór wersji) dla każdego zdania w kodzie, które odsyła do aplikacji."""
    wybor = _podklasy()
    for p in sorted(KOD.rglob("*.py")):
        nazwa = p.relative_to(KOD).as_posix()
        if nazwa in POZA or nazwa.startswith(("ekran/", "serwer_wlasny/")):  # serwer_wlasny: mówi na samej maszynie
            continue
        drzewo, rodzic = ast.parse(p.read_text()), {}
        for n in ast.walk(drzewo):
            for c in ast.iter_child_nodes(n):
                rodzic[c] = n
        for n in ast.walk(drzewo):
            if isinstance(rodzic.get(n), ast.JoinedStr | ast.Expr):
                continue
            if isinstance(n, ast.JoinedStr):
                z = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in n.values)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str):
                z = n.value
            else:
                continue
            if not ODSYLA.search(z) or z.startswith((WLASNA_APLIKACJA_OSOBY, MENU_NA_MACU)):
                continue
            q, wywolania = n, set()
            while (q := rodzic.get(q)) is not None and not isinstance(q, ast.FunctionDef | ast.Lambda):
                if isinstance(q, ast.Call):
                    wywolania.add(getattr(q.func, "id", getattr(q.func, "attr", "")))
            if not wywolania & DZIENNIK:
                yield f"{nazwa}:{n.lineno}", z, bool(wywolania & wybor)


@pytest.fixture
def serwer(monkeypatch):
    monkeypatch.setattr(ustawienia(), "tryb_dostawcow", "kamil_hosted")
    monkeypatch.setattr(ustawienia(), "kontener_dedykowany", True)
    assert ustawienia().serwer_osoby


def test_kazde_zdanie_o_aplikacji_ma_wersje_na_serwer():
    zdania = list(_zdania())
    assert len(zdania) > 100
    bez = [f"{gdzie}: {z}" for gdzie, z, wybor in zdania if not wybor]
    assert not bez, "Owiń zdanie w `tu(…)` z openkamil.zdania_serwera:\n" + "\n".join(bez)
    zle = [f"{gdzie}: {n}" for gdzie, z, _ in zdania if ODSYLA.search(n := zs.serwerowe(z))]
    assert not zle, "Dopisz wersję na serwer w src/openkamil/zdania_serwera.py:\n" + "\n".join(zle)


def test_zdania_na_serwer_nie_odsylaja_do_aplikacji_w_zadnym_jezyku():
    lista = ZDANIA | KARTY | KAWALKI
    na_serwer = {n: zs.serwerowe_en(p, e) for p, e in lista.items() if (n := zs.serwerowe(p)) != p or ODSYLA.search(p)}
    zle = [f"{p}\n    -> {e}" for p, e in na_serwer.items() if ODSYLA.search(p) or ODSYLA.search(e)]
    assert len(na_serwer) > 80 and not zle, "\n".join(zle)
    for pl_, en in zs.ZDANIA_SERWERA.values():
        assert not ODSYLA.search(pl_ + en)
        assert pl_.count("{}") == en.count("{}"), pl_


def test_na_macu_zdania_zostaja():
    for z in zs.ZDANIA_SERWERA:
        assert zs.tu(z) == z
    assert zs.tu("Plik {} jest w aplikacji OpenKamil.", "a.pdf") == "Plik a.pdf jest w aplikacji OpenKamil."


def test_wypelnione_zdanie_tez_dostaje_wersje_na_serwer(serwer):
    z = zs.tu("Plik raport 1.xlsx ma ponad 20 MB, a tyle przechodzi z telefonu. Dołącz go w aplikacji na komputerze.")
    assert z.startswith("Plik raport 1.xlsx ma ponad 100 MB.") and "link" in z
    assert not re.search(r"[ąęłśżźćń]", jezyk_okna.po_angielsku(z)), jezyk_okna.po_angielsku(z)


def test_zdanie_dwujezyczne_ma_obie_wersje(serwer):
    d = zs.tu(jezyk_okna.dwa("Uruchom aplikację OpenKamil na swoim komputerze."))
    assert not ODSYLA.search(d) and d.en and not ODSYLA.search(d.en) and "server" in d.en


def test_bledy_same_wybieraja_wersje(serwer):
    from openkamil.pamiec import BladPamieci

    assert "panelu Kamila" in str(BladPamieci("Zrób to w aplikacji OpenKamil."))


# -- droga, która na serwerze naprawdę działa
def test_wiekszy_plik_przechodzi_na_serwerze(serwer):
    p = telefon.PlikiKomputera()
    p.sprawdz("duży.zip", pl.MAX_Z_ROZMOWY)
    with pytest.raises(ValueError, match="100 MB.*link"):
        p.sprawdz("duży.zip", pl.MAX_Z_ROZMOWY + 1)


def test_na_macu_z_telefonu_dalej_20_mb():
    with pytest.raises(ValueError, match="20 MB.*w aplikacji na komputerze"):
        telefon.PlikiKomputera().sprawdz("duży.zip", pl.MAX_ROZMIAR_WEJSCIA + 1)


def test_przycisk_polacz_na_serwerze_otwiera_panel(serwer, monkeypatch):
    from openkamil import narzedzia, polacz_strona, polaczenia, uwaga

    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:8000")
    monkeypatch.setattr(polaczenia, "ma_przycisk", lambda u: True)
    p = type("P", (), {"stan": uwaga.CZEKA, "usluga": "notion", "id": "m0123456789ab"})()
    assert polacz_strona.adres(p) == ustawienia().strona_telefonu
    p.stan = "zrobione"
    assert polacz_strona.adres(p) is None


def test_caly_program_uruchomiony_na_serwerze():
    """Stałe modułów powstają przy starcie, więc sprawdza je osobny proces z ustawieniami serwera."""
    kod = (
        "import json,pkgutil,importlib,openkamil\n"
        "w={}\n"
        "for m in pkgutil.walk_packages(openkamil.__path__,'openkamil.'):\n"
        "    if m.name.endswith('__main__') or '.ekran' in m.name: continue\n"
        "    try: mod=importlib.import_module(m.name)\n"
        "    except ImportError: continue\n"
        "    for n,v in vars(mod).items():\n"
        "        if isinstance(v,str) and not n.startswith('__'): w[m.name+'.'+n]=[v,getattr(v,'en','')]\n"
        "print(json.dumps(w))"
    )
    env = os.environ | {"OPENKAMIL_TRYB_DOSTAWCOW": "kamil_hosted", "OPENKAMIL_KONTENER_DEDYKOWANY": "true"}
    r = subprocess.run([sys.executable, "-c", kod], capture_output=True, text=True, env=env, timeout=120)  # noqa: S603
    assert r.returncode == 0, r.stderr[-2000:]
    stale = json.loads(r.stdout.splitlines()[-1])
    pomin = {"openkamil." + p.removesuffix(".py").replace("/", ".") for p in POZA}
    zle = {n: v for n, v in stale.items() if n.rpartition(".")[0] not in pomin and ODSYLA.search(" ".join(v))}
    zle = {n: v for n, v in zle.items() if not v[0].startswith("Kliknij „")}
    assert len(stale) > 500 and not zle, zle
