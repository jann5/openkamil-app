"""Publiczny obraz serwera ma dokładnie te pliki, które mają się w nim znaleźć. Lista jest tu, żeby jej zmiana była
świadomą decyzją: nowy plik w obrazie to nowy plik dla całego świata."""

# ruff: noqa: S603, S607 (stałe polecenia testu)

import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
from pathlib import Path

import pytest

from deploy.wlasny.proba import zawartosc

REPO = Path(__file__).resolve().parents[1]
GLOWNY, SERWER = REPO / "Dockerfile", REPO / "deploy/wlasny/obraz/Dockerfile"
# Części, które prowadzimy sami. Nazwy złożone, żeby ten test mógł być w publicznym repozytorium.
NASZE = ("opie" + "kun", "pacz" + "ka", "eks" + "port", "ko" + "pia", "sprze" + "daz")


def _kopiowane(plik: Path) -> list[str]:
    """Źródła z każdego COPY i ADD, także zapisanego w kilku wierszach."""
    tekst = plik.read_text().replace("\\\n", " ")
    w = []
    for polecenie, reszta in re.findall(r"^\s*(COPY|ADD)\s+(.+)$", tekst, re.M | re.I):
        skad = [x for x in reszta.split() if x.startswith("--from=")]
        w += [" ".join([*skad, z]) for z in [x for x in reszta.split() if not x.startswith("--")][:-1]]
        assert polecenie == "COPY" and "[" not in reszta and "<<" not in reszta, reszta
    return sorted(w)


def test_dockerfile_bierze_z_repozytorium_tylko_te_pliki():
    ostatni = "FROM podstawa\n" + GLOWNY.read_text().rpartition("\nFROM podstawa\n")[2]
    assert _kopiowane(GLOWNY) == sorted(
        [
            *("desktop/media_bez_gpl.sh", "desktop/media_podmien.py", "desktop/bez-gpl.js"),  # etapy budowania
            *("pyproject.toml", "uv.lock", ".python-version") * 2,
            *("src", "migrations", "alembic.ini", "README.md"),
            "--from=zaleznosci /app/.venv",
            "--from=kontrola /app/.venv",
            "--from=media /media/linux/licencje",
        ]
    )
    assert "desktop/" not in ostatni
    assert _kopiowane(SERWER) == ["--from=node /usr/local/bin/node", "--from=node /usr/local/lib/node_modules/npm"]


def test_programy_w_obrazie_maja_folder_domowy_na_wolumenie():
    """System plików obrazu jest tylko do odczytu, a Chromium bez zapisu w HOME nie rusza i pobrany plik nie ma gdzie trafić."""
    assert re.findall(r"^ENV HOME=(\S+)$", SERWER.read_text(), re.M) == ["/dane/dom"]
    assert '"HOME' not in (REPO / "src/openkamil/serwer_wspolny/kontener.py").read_text()  # i nikt tego nie nadpisuje


def test_obraz_powstaje_tylko_z_tych_folderow():
    bake = (REPO / "deploy/wlasny/bake.hcl").read_text()
    assert re.findall(r"^\s*context\s*=\s*(.+)$", bake, re.M) == ['"."', '"deploy/wlasny/obraz"']
    assert re.findall(r"^\s*contexts\s*=\s*(.+)$", bake, re.M) == ['{ "openkamil:baza" = "target:baza" }']
    assert re.search(r'args\s*=\s*\{ PUBLICZNY = "1" \}', bake)
    assert "secret" not in bake and "ssh" not in bake
    pomijane = (REPO / ".dockerignore").read_text().split()
    assert {".git", ".github", ".env", ".env.*", "dane/", "tests"} <= set(pomijane)
    assert not [w for w in pomijane if w.startswith("!")]


def test_wspolne_czesci_serwera_to_osiem_plikow_i_nic_wiecej():
    pliki = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "src/openkamil/serwer_wspolny", "deploy/wlasny/obraz"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    wspolne = ("__init__", "aktualizacja", "centrala", "klucz_danych", "kontener", "obraz", "powody", "wewnatrz")
    assert sorted(pliki) == sorted(
        [f"src/openkamil/serwer_wspolny/{n}.py" for n in wspolne]
        + [f"deploy/wlasny/obraz/{n}" for n in ("Dockerfile", "apparmor", "seccomp.json")]
    )


def test_kod_z_obrazu_nie_siega_do_czesci_ktorych_w_nim_nie_ma():
    for paczka in ("serwer_wspolny", "serwer_wlasny"):
        for p in (REPO / "src/openkamil" / paczka).glob("*.py"):
            assert p.stem not in NASZE, p
            uzywa = re.findall(r"^\s*(?:from|import)\s+(\S+)(?:\s+import\s+(.+))?", p.read_text(), re.M)
            nazwy = {x for skad, co in uzywa for x in re.split(r"[\s.,()]+", f"{skad} {co}")}
            assert not nazwy & set(NASZE), p
            assert not {x for x in nazwy if x.startswith("serwer_")} - zawartosc.SERWER, p


@pytest.mark.skipif(
    os.name == "nt", reason="warunek z Dockerfile dla powłoki Linuksa; obraz budujemy tylko na Linuksie"
)
def test_budowanie_publicznego_obrazu_staje_na_obcej_czesci_serwera(tmp_path):
    """Ten sam warunek co w Dockerfile, na prawdziwych folderach."""
    m = re.search(r"^RUN (if \[ -n \"\$PUBLICZNY\" \].+?; fi)$", SERWER.read_text().replace("\\\n", " "), re.M)
    assert m, "w Dockerfile nie ma strażnika"
    for nazwa in ("serwer_wspolny", "serwer_wlasny", "poczta"):
        (tmp_path / nazwa).mkdir()
    skrypt = m[1].replace("/app/src/openkamil", str(tmp_path))

    def kod(publiczny: str) -> int:
        return subprocess.run(["sh", "-c", skrypt], env={"PATH": "/usr/bin:/bin", "PUBLICZNY": publiczny}).returncode

    assert kod("1") == 0
    (tmp_path / "serwer_inny").mkdir()
    assert kod("1") != 0
    assert kod("") == 0  # nasz własny, prywatny obraz


# --- zawartosc.py: ta sama lista na gotowym obrazie ---------------------------------------------------------------------
TRESC = {"src/openkamil/a.py": b"a = 1\n", "src/openkamil/serwer_wspolny/obraz.py": b"b = 2\n", "README.md": b"c\n"}
W_REPO = {n: hashlib.sha256(t).hexdigest() for n, t in TRESC.items()}
DOBRE = {
    **{f"app/{n}": t for n, t in TRESC.items()},
    "app/src/openkamil/__pycache__/a.cpython-312.pyc": b"x",
    "app/.venv/lib/python3.12/site-packages/x/inny.py": b"x",
    "app/licencje/ffmpeg.txt": b"x",
    "usr/bin/bwrap": b"x",
}


def _tar(pliki: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w") as t:
        for nazwa, tresc in pliki.items():
            i = tarfile.TarInfo(nazwa)
            i.size = len(tresc)
            t.addfile(i, io.BytesIO(tresc))
    return b.getvalue()


def _obraz(gdzie: Path, *warstwy: dict[str, bytes], env: tuple[str, ...] = ("PATH=/bin",), spis: bool = False) -> Path:
    blobs: dict[str, bytes] = {}

    def dodaj(tresc: bytes, typ: str) -> dict:
        skrot = hashlib.sha256(tresc).hexdigest()
        blobs[f"blobs/sha256/{skrot}"] = tresc
        return {"mediaType": f"application/vnd.oci.image.{typ}", "digest": f"sha256:{skrot}", "size": len(tresc)}

    def lista(m: dict) -> bytes:
        return json.dumps({"schemaVersion": 2, "manifests": [m]}).encode()

    manifest = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": dodaj(json.dumps({"config": {"Env": list(env)}}).encode(), "config.v1+json"),
        "layers": [dodaj(gzip.compress(_tar(w)), "layer.v1.tar+gzip") for w in warstwy],
    }
    m = dodaj(json.dumps(manifest).encode(), "manifest.v1+json")
    if spis:
        m = dodaj(lista(m), "index.v1+json")
    plik = gdzie / "obraz.tar"
    plik.write_bytes(_tar({"index.json": lista(m), **blobs}))
    return plik


@pytest.mark.parametrize("spis", [False, True])
def test_zawartosc_dobrego_obrazu(tmp_path, spis):
    zle, nasze = zawartosc.klopoty(_obraz(tmp_path, DOBRE, spis=spis), W_REPO)
    assert zle == [] and nasze == W_REPO


@pytest.mark.parametrize(
    ("dodatek", "powod"),
    [
        ({f"app/src/openkamil/serwer_obcy/{NASZE[0]}.py": b"x"}, "której nie wydajemy"),
        ({"app/src/openkamil/serwer_obcy/__pycache__/x.cpython-312.pyc": b"x"}, "której nie wydajemy"),
        ({"app/deploy/klucz.txt": b"x"}, "nie ma w repozytorium"),
        ({"app/src/openkamil/__pycache__/b.cpython-312.pyc": b"x"}, "nie ma w repozytorium"),
        ({"app/README.md": b"inna"}, "inna treść"),
        ({"app/.env": b"x"}, "nie powinno"),
        ({"opt/x/.git/config": b"x"}, "nie powinno"),
        ({"home/kamil/.ssh/id_ed25519": b"x"}, "nie powinno"),
        ({"dane/openkamil.db": b"x"}, "nie powinno"),
    ],
)
def test_zawartosc_zauwaza_dolozony_plik_takze_skasowany_warstwe_dalej(tmp_path, dodatek, powod):
    nazwa = next(iter(dodatek))
    skasowany = {str(Path(nazwa).parent / f".wh.{Path(nazwa).name}"): b""} if not nazwa.startswith("app/") else {}
    zle, _ = zawartosc.klopoty(_obraz(tmp_path, DOBRE, dodatek, skasowany), W_REPO)
    assert any(powod in w for w in zle), zle


def test_zawartosc_zauwaza_brak_pliku_i_sekret_w_ustawieniach(tmp_path):
    bez = {n: t for n, t in DOBRE.items() if n != "app/README.md"}
    zle, _ = zawartosc.klopoty(_obraz(tmp_path, bez, env=("PATH=/bin", "SLACK_TOKEN=abc")), W_REPO)
    assert zle == ["sekret w ustawieniach obrazu: SLACK_TOKEN", "brakuje w obrazie: README.md"]


def test_obraz_wysyla_tylko_czlowiek_po_udanej_probie():
    """Próba nie ma czym wysłać obrazu, a publikacja nie rusza sama ani z czegoś, co nie przeszło próby."""
    folder = REPO / ".github" / "workflows"
    if not (folder / "serwer-obraz.yml").exists():
        pytest.skip("ta kopia nie ma plików próby")
    if not (folder / "serwer-proba.yml").exists() and not (folder / "aplikacja-mac.yml").exists():
        pytest.skip("publiczna kopia nie dostaje pliku próby; to sprawdzenie robi repozytorium, w którym powstaje")
    proba, obraz = ((folder / f"serwer-{n}.yml").read_text() for n in ("proba", "obraz"))
    for t in (proba, obraz):
        assert "secrets." not in t
        assert "self" + "-hosted" not in t
        assert all(re.search(r"@[0-9a-f]{40} # v", w) for w in t.splitlines() if "uses:" in w)
    assert ": write" not in proba
    # Z rejestru tylko pobiera jedno wydane już wydanie, po skrócie, żeby sprawdzić aktualizację. Nie loguje się ani nie
    # wysyła, a jego klucz podpisu powstaje w samym przebiegu.
    adres = re.escape("  STARY_OBRAZ: ghcr.io/jann5/openkamil-serwer@sha256:") + "[0-9a-f]{64}"
    assert [w for w in proba.splitlines() if "ghcr" in w and not re.fullmatch(adres, w)] == []
    assert proba.count("STARY_OBRAZ") == 2 and '"docker://$STARY_OBRAZ" oci-archive:stary.tar' in proba
    assert proba.count("docker://") == 1 and not re.search(r"login|push\b(?!:)|--password|--creds|GH_TOKEN", proba)
    wyzwalacze = obraz[obraz.index("\non:\n") : obraz.index("\npermissions:")]
    assert re.findall(r"^  (\w+):", wyzwalacze, re.M) == ["workflow_dispatch"]
    assert re.findall(r"(\S+): write", obraz) == ["packages"]
    assert "inputs.potwierdzenie == 'PUBLIKUJ'" in obraz
    assert '.conclusion == "success"' in obraz
    assert 'and (.head_branch == "main" or .head_branch == "serwer-proba")' in obraz
    assert "build" not in obraz.replace("docker buildx imagetools", "")


def test_restart_maszyny_rusza_takze_po_awarii_a_publikacja_dalej_nie():
    """Obraz do restartu powstaje przed drogą człowieka i ma inną nazwę niż pliki, które bierze publikacja."""
    if not (plik := REPO / ".github/workflows/serwer-proba.yml").is_file():
        pytest.skip("przebiegu próby tu nie ma")
    proba, restart = plik.read_text().split("\n  restart:\n")
    przed, po = proba.split("- name: Droga człowieka\n")
    assert re.findall(r"^ +name: (\S.*)$", przed.split("jobs:")[1], re.M)[1:] == ["do-restartu"]
    assert re.findall(r"^ +name: (\S.*)$", po, re.M) == ["obraz-${{ matrix.procesor }}"]
    assert "    needs: proba\n" in restart and "if: ${{ !cancelled() && !github.event.repository.private }}" in restart
    assert "name: do-restartu\n" in restart and "name: obraz-" not in restart


def test_latest_ustawia_tylko_czlowiek_na_wydany_obraz():
    plik = REPO / ".github" / "workflows" / "serwer-latest.yml"
    if not plik.exists():
        pytest.skip("ta kopia nie ma plików próby")
    t = plik.read_text()
    wyzwalacze = t[t.index("\non:\n") : t.index("\npermissions:")]
    assert re.findall(r"^  (\w+):", wyzwalacze, re.M) == ["workflow_dispatch"]
    assert re.findall(r"(\S+): write", t) == ["packages"]
    assert "inputs.potwierdzenie == 'LATEST'" in t and "github.ref == 'refs/heads/main'" in t
    assert "secrets." not in t and "uses:" not in t and "self" + "-hosted" not in t
    # Dane od człowieka trafiają do skryptu tylko jako zmienne i po sprawdzeniu, a skrót jest porównany przed i po.
    assert "${{" not in t[t.index("run: |") :]
    assert t.count('== "$SKROT" ]]') == 2


def test_jeden_adres_obrazu():
    """Nazwa „openkamil” na GitHubie należy do kogoś obcego, więc stary adres prowadziłby ludzi po cudzy obraz."""
    lista = subprocess.run(["git", "-C", str(REPO), "grep", "-lF", "ghcr.io/" + "openkamil"], capture_output=True)
    assert (lista.returncode, lista.stdout.decode()) == (1, ""), "stary adres"
    adresy = {}
    for nazwa, wzor in {
        "deploy/wlasny/compose.yml": r"^ +image: (\S+?):\$",
        "deploy/wlasny/bake.hcl": r'^variable "OBRAZ" \{ default = "([^"]+)" \}',
        "deploy/wlasny/README.md": r"wydanie\.py spakuj WERSJA (\S+?)@sha256",
        ".github/workflows/serwer-obraz.yml": r"^ +obraz=(\S+)$",
        ".github/workflows/serwer-latest.yml": r"^ +obraz=(\S+)$",
    }.items():
        if (REPO / nazwa).exists():  # publiczna kopia może nie mieć plików próby
            adresy[nazwa] = re.findall(wzor, (REPO / nazwa).read_text(), re.M)
    assert len(adresy) >= 3
    assert all(a == ["ghcr.io/jann5/openkamil-serwer"] for a in adresy.values()), adresy
