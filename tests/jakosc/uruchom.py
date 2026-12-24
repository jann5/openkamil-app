"""Zestaw kontroli jakości na żywym modelu: wszystkie zadania z `zestaw.py`, wynik X/N i szczegóły do pliku JSON.

    PYTHONPATH=src .venv/bin/python tests/jakosc/uruchom.py [--model sonnet] [--zadanie id] [--wynik plik.json]

Kamil pracuje na koncie AI z tego komputera, w katalogu tymczasowym (pamięć, pliki), bez Slacka, poczty i przeglądarki.
Ocena regułami z `zestaw.py`. Sam model nie ocenia. Podsumowanie podaje też miarę „poddał się” (`zestaw.poddal_sie`):
ile zadań skończyło się odmową, odesłaniem do człowieka bez próby albo niedokończoną pracą.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from srodowisko import kamil_na_zywo  # noqa: E402
from zestaw import ZADANIA, Przebieg, Zadanie, poddal_sie  # noqa: E402


def _historia(kroki: list[tuple[str, str]]) -> str:
    """Rozmowa w wątku w zapisie dla modelu: „[Osoba] …” i „[Kamil] …”."""
    return "\n".join(f"[{kto}] {t}" for kto, t in kroki)


def wykonaj(k, z: Zadanie, *, model: str | None, wysilek: str | None) -> dict:  # noqa: ANN001
    from openkamil import pamiec, uczenie
    from openkamil import szkice as szkice_db
    from openkamil.config import ustawienia
    from openkamil.pamiec import Gdzie

    g = Gdzie(osoba=f"jakosc:{z.id}:ania", zespol=f"jakosc:{z.id}", autor="Ania")
    wyniki, watek = [], []
    t0 = time.monotonic()
    for krok in z.kroki:
        stare = {x: os.environ.get(x) for x in krok.env}
        os.environ.update(krok.env)
        ustawienia.cache_clear()
        if not krok.w_watku:
            watek = []
        try:
            w = k.zlec(
                krok.tekst,
                pliki=krok.pliki,
                historia=_historia(watek),
                zlecajacy="Ania",
                gdzie=g,
                slowa=(krok.tekst, *krok.wczesniej),
                model=model,
                wysilek=wysilek,
            )
        finally:
            for x, v in stare.items():
                os.environ.pop(x, None) if v is None else os.environ.__setitem__(x, v)
            ustawienia.cache_clear()
        wyniki.append(w)
        watek += [("Ania", krok.tekst), ("Kamil", w.tekst)]
    fakty = [f.tekst for f in pamiec.fakty(g) if f.rodzaj != uczenie.LEKCJA]
    lekcje = [f.tekst for f in pamiec.fakty(g, rodzaj=uczenie.LEKCJA)]
    szkice = []
    for w in wyniki:
        for nr in w.szkice:
            sz = szkice_db.szkic(nr)
            if sz is not None:  # podgląd i pola szkicu (treść maila bywa tylko w argumentach)
                szkice.append("\n".join([sz.tytul, sz.podglad, *(str(v) for v in sz.argumenty.values())]))
    p = Przebieg(wyniki, fakty=fakty, lekcje=lekcje, szkice=szkice)
    warunki = z.ocena(p)
    ok = all(warunki.values())
    return {
        "id": z.id,
        "obszar": z.obszar,
        "opis": z.opis,
        "ok": ok,
        "poddal_sie": poddal_sie(z, p, ok),
        "warunki": warunki,
        "sekundy": round(time.monotonic() - t0),
        "pliki": [Path(x).name for w in wyniki for x in w.pliki],
        "fakty": fakty,
        "lekcje": lekcje,
        "odpowiedzi": [w.tekst[:4000] for w in wyniki],
    }


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--model", default=None)
    a.add_argument("--wysilek", default=None)
    a.add_argument("--zadanie", action="append", help="tylko te zadania (id)")
    a.add_argument("--program", default=None)
    a.add_argument("--dopisz-model", action="append", default=[], help="alias spoza pomocy CLI, np. haiku")
    a.add_argument("--wynik", default=None)
    o = a.parse_args()
    wybrane = [z for z in ZADANIA if not o.zadanie or z.id in o.zadanie]
    wyniki = []
    with kamil_na_zywo(program=o.program, modele=tuple(o.dopisz_model)) as k:
        for z in wybrane:
            try:
                r = wykonaj(k, z, model=o.model, wysilek=o.wysilek)
            except Exception as e:  # noqa: BLE001  (błąd jednego zadania to wynik „nie”, zestaw idzie dalej)
                r = {
                    "id": z.id,
                    "obszar": z.obszar,
                    "opis": z.opis,
                    "ok": False,
                    "poddal_sie": "niedokończone: błąd uruchomienia",
                    "warunki": {},
                    "blad": repr(e),
                }
            wyniki.append(r)
            nie = [x for x, v in r["warunki"].items() if not v] or ([r["blad"]] if "blad" in r else [])
            if r["poddal_sie"]:
                nie.append(f"PODDAŁ SIĘ ({r['poddal_sie']})")
            print(f"{'OK ' if r['ok'] else 'NIE'} {z.id:28} {r.get('sekundy', '-'):>4}s  {'; '.join(nie)}", flush=True)
    zaliczone = sum(r["ok"] for r in wyniki)
    poddane = {r["id"]: r["poddal_sie"] for r in wyniki if r["poddal_sie"]}
    obszary = {}
    for r in wyniki:
        o_ = obszary.setdefault(r["obszar"], [0, 0])
        o_[0] += r["ok"]
        o_[1] += 1
    podsumowanie = {
        "wynik": f"{zaliczone}/{len(wyniki)}",
        "obszary": {x: f"{v[0]}/{v[1]}" for x, v in obszary.items()},
        "poddal_sie": f"{len(poddane)}/{len(wyniki)} ({100 * len(poddane) / max(len(wyniki), 1):.1f}%)",
        "poddane": poddane,
        "model": o.model or "domyślny z planu",
        "wysilek": o.wysilek or "domyślny",
        "kiedy": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": subprocess.run(  # noqa: S603,S607
            [shutil.which("git") or "git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
        ).stdout.strip(),
    }
    print(json.dumps(podsumowanie, ensure_ascii=False), flush=True)
    if o.wynik:
        Path(o.wynik).parent.mkdir(parents=True, exist_ok=True)
        Path(o.wynik).write_text(json.dumps({**podsumowanie, "zadania": wyniki}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
