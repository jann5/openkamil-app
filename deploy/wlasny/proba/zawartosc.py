"""Co naprawdę jest w obrazie, który pójdzie do ludzi. Czyta wszystkie warstwy archiwum OCI, także skasowane pliki.

    python deploy/wlasny/proba/zawartosc.py OBRAZ.tar

Pasuje tylko wtedy, gdy pod /app leżą dokładnie pliki z repozytorium wymienione w DO_OBRAZU (ta sama treść), biblioteki
z uv.lock i licencje. Plik dołożony w jednej warstwie i skasowany w następnej też liczy się jako dołożony, bo z obrazu
da się go wyjąć. Obok wypisuje listę kodu, żeby człowiek widział, co publikuje."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DO_OBRAZU = ("src", "migrations", "alembic.ini", "README.md", "pyproject.toml", "uv.lock", ".python-version")
# Części serwera, które wolno wydać. Każda inna paczka `serwer_*` w obrazie to błąd.
SERWER = {"serwer_wspolny", "serwer_wlasny"}
BIBLIOTEKI = (".venv/", "licencje/")
# Poza /app też nie ma prawa być niczego naszego ani niczyich kluczy.
ZAKAZANE = re.compile(
    r"(^|/)(\.env(\.[^/]*)?|\.git/.+|\.ssh/.+|\.docker/config\.json|\.netrc|id_(rsa|ed25519)|authorized_keys|wrangler[^/]*)$"
    r"|^(dane|run/secrets)/.+|^root/\.[^/]*(history|token)[^/]*$"
)


def warstwy(obraz: Path):
    """Nazwa i skrót treści każdego pliku z każdej warstwy, po kolei."""
    with tarfile.open(obraz) as t:

        def czytaj(skrot: str) -> dict:
            return json.load(t.extractfile("blobs/" + skrot.replace(":", "/")))

        spis = json.load(t.extractfile("index.json"))
        while "manifests" in spis:
            if len(spis["manifests"]) != 1:
                raise SystemExit("w archiwum ma być jeden obraz na jeden procesor")
            spis = czytaj(spis["manifests"][0]["digest"])
        yield "konfiguracja", czytaj(spis["config"]["digest"])
        for w in spis["layers"]:
            with t.extractfile("blobs/" + w["digest"].replace(":", "/")) as surowa:
                czyta = gzip.open(surowa) if w["mediaType"].endswith("gzip") else surowa
                with tarfile.open(fileobj=czyta, mode="r|") as warstwa:
                    for i in warstwa:
                        nazwa = i.name.removeprefix("./").strip("/")
                        if i.isfile():
                            yield nazwa, hashlib.file_digest(warstwa.extractfile(i), "sha256").hexdigest()
                        elif not i.isdir():
                            yield nazwa, ""


def z_repo(repo: Path = REPO) -> dict[str, str]:
    lista = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "-z", *DO_OBRAZU], capture_output=True, text=True, check=True
    ).stdout.split("\0")
    return {n: hashlib.sha256((repo / n).read_bytes()).hexdigest() for n in lista if n}


def klopoty(obraz: Path, repo: dict[str, str]) -> tuple[list[str], dict[str, str]]:
    """Lista zastrzeżeń (pusta: zgadza się) i nasz kod z obrazu."""
    pliki = warstwy(obraz)
    _, konfiguracja = next(pliki)
    zle, nasze = [], {}
    for e in konfiguracja["config"].get("Env") or []:
        if re.fullmatch(r"GPG_KEY=[0-9A-F]{40}", e):  # obraz Pythona: odcisk publicznego klucza jego autorów
            continue
        if re.search(r"(TOKEN|SECRET|HASLO|KLUCZ|PASSWORD|_KEY)[^=]*=.", e):
            zle.append(f"sekret w ustawieniach obrazu: {e.partition('=')[0]}")
    for nazwa, skrot in pliki:
        if ZAKAZANE.search(nazwa):
            zle.append(f"nie powinno tego być: {nazwa}")
        wzgledna = nazwa.removeprefix("app/")
        if wzgledna == nazwa or wzgledna.startswith(BIBLIOTEKI):
            continue
        zrodlo = re.sub(r"__pycache__/([^/]+)\.cpython-\d+(\.opt-\d)?\.pyc$", r"\1.py", wzgledna)
        paczka = re.match(r"src/openkamil/(serwer_[^/]+)/", wzgledna)
        if paczka and paczka[1] not in SERWER:
            zle.append(f"część serwera, której nie wydajemy: {wzgledna}")
        elif zrodlo not in repo:
            zle.append(f"pliku nie ma w repozytorium: {wzgledna}")
        elif zrodlo == wzgledna:
            if repo[wzgledna] != skrot:
                zle.append(f"inna treść niż w repozytorium: {wzgledna}")
            nasze[wzgledna] = skrot
    zle += [f"brakuje w obrazie: {n}" for n in sorted(set(repo) - set(nasze))]
    return zle, nasze


def main() -> int:
    zle, nasze = klopoty(Path(sys.argv[1]), z_repo())
    for w in zle[:50]:
        print("ŹLE    ", w)
    foldery: dict[str, int] = {}
    for n in nasze:
        f = "/".join(n.split("/")[:3]) if n.startswith("src/") and n.count("/") > 2 else n.rpartition("/")[0] or n
        foldery[f] = foldery.get(f, 0) + 1
    for f, ile in sorted(foldery.items()):
        print(f"{ile:5} {f}")
    print(f"{len(nasze)} plików naszego kodu, zastrzeżeń: {len(zle)}")
    return 1 if zle else 0


if __name__ == "__main__":
    sys.exit(main())
