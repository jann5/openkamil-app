#!/usr/bin/env python3
"""Próba drogi przez Docker Compose: prawdziwy compose.yml, lokalny przekaźnik i lokalny rejestr. Sprząta po sobie.

OBRAZ_PROBY=… python deploy/wlasny/proba/proba_compose.py   (to samo co proba.py; ZOSTAW=1 zostawia wszystko po błędzie)"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from proba import CZYTAJ, HASLO, OBRAZ, PORT, REPO, ZAPISZ, Proba, Telefon, dobrze, docker, pisz

DOPISEK = f"""services:
  klucz: {{ image: "{OBRAZ}:latest" }}
  kamil:
    image: "{OBRAZ}:latest"
    environment: {{ OPENKAMIL_PRZEKAZNIK_URL: "ws://192.168.5.2:{PORT}/przekaznik" }}
"""


class ProbaCompose(Proba):
    def compose(self, *a: str, kod: int | None = 0, pokaz: bool = True) -> str:
        c = ["docker", "compose", "-f", str(self.b / "compose.yml"), "-f", str(self.b / "proba.yml"), *a]
        r = subprocess.run(c, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        t = r.stdout + r.stderr
        if pokaz:
            for w in re.sub(r"#para=\S+", "#para=…", t).splitlines():
                if w.strip() and not re.search(r"[█▀▄]|Pulling|Extracting|Downloading|Waiting|Pull complete", w):
                    print(f"          | {w}", flush=True)
        if kod is not None and r.returncode != kod:
            dobrze(f"docker compose {a[0]}: kod {kod}, a jest {r.returncode}", False)
        return t

    def w_srodku(self, kod: str) -> str:
        return self.compose("exec", "-T", "kamil", "python", "-c", kod, pokaz=False).strip()

    def wersja(self, wersja: str) -> None:
        skrot = self.skroty[wersja].replace(":", "_")
        shutil.copy(self.rejestr / skrot, self.rejestr / "znacznik-openkamil_serwer-latest")

    def wolumeny(self) -> set[str]:
        return {w for w in docker("volume", "ls", "-q").split() if w.startswith("openkamil_")}

    def polacz(self) -> Telefon:
        do = time.monotonic() + 120
        while True:  # `up -d` wraca, zanim Kamil skończy pierwszy start
            t = self.compose("exec", "-T", "kamil", "openkamil", "polacz", kod=None, pokaz=False)
            link = re.search(r"https://openkamil\.com/start/#para=\S+", t)
            if link:
                dobrze("openkamil polacz pokazuje kod QR i link", re.search(r"[█▀▄]", t))
                return Telefon(link[0])
            if time.monotonic() > do:
                dobrze(f"openkamil polacz: {t[-800:]}", False)
            time.sleep(3)

    def scenariusz(self) -> None:
        self.sprawdz_ze_pusto()
        dobrze("nie ma wolumenów openkamil_*", not self.wolumeny())
        self.uslugi()
        self.baza()
        self.obraz("proba1", 5)
        self.obraz("proba2", 5)
        self.wersja("proba1")
        shutil.copy(REPO / "deploy/wlasny/compose.yml", self.b)
        shutil.copy(REPO / "deploy/wlasny/obraz/seccomp.json", self.b)
        (self.b / "proba.yml").write_text(DOPISEK)

        self.compose("up", "-d")
        telefon = self.polacz()
        pisz(f"telefon rozmawia z Kamilem, umie: {', '.join(sorted(telefon.ping()['umie']))}")
        self.w_srodku(ZAPISZ)
        prawa = self.w_srodku("print([w for w in open('/proc/self/status') if w.startswith(('CapEff','NoNewPrivs'))])")
        dobrze(
            "Kamil nie ma żadnych uprawnień administratora", "CapEff:\\t0000000000000000" in prawa and ":\\t1" in prawa
        )
        dobrze(
            "żadnych otwartych portów",
            not self.compose("port", "kamil", "8000", kod=None, pokaz=False).startswith("0."),
        )
        klucz = "import os; s=os.stat('/run/openkamil/klucz-danych'); print(oct(s.st_mode & 0o777), os.access('/run/openkamil', os.W_OK))"
        dobrze(f"klucz osobno, Kamil go nie zmieni ({self.w_srodku(klucz)})", self.w_srodku(klucz).endswith("False"))

        self.compose("restart", "kamil")
        telefon.ping()
        dobrze("po restarcie ten sam telefon i hasło", self.w_srodku(CZYTAJ) == HASLO)

        self.wersja("proba2")
        self.compose("pull")
        self.compose("up", "-d")
        telefon.ping()
        nowa = self.w_srodku("import os; print(os.path.exists('/opt/proba2'))") == "True"
        dobrze("aktualizacja: nowy obraz, te same dane", nowa and self.w_srodku(CZYTAJ) == HASLO)

        self.compose("down")
        dobrze("down zostawia dane i klucz", self.wolumeny() == {"openkamil_dane", "openkamil_klucz"})
        docker("volume", "rm", "openkamil_klucz")
        self.compose("up", "-d", kod=None)
        t = self.compose("logs", "klucz", pokaz=False)
        dobrze("bez klucza nie rusza danych i mówi dlaczego", "nie ma do nich klucza" in t)
        dobrze("Kamil bez klucza nie wystartował", "Up" not in self.compose("ps", "kamil", pokaz=False))

    def sprzataj(self) -> None:
        if (self.b / "proba.yml").exists():
            self.compose("down", "--volumes", "--timeout", "10", kod=None, pokaz=False)
        super().sprzataj()


def main() -> int:
    b = Path(tempfile.mkdtemp(prefix="ok-wlasny-compose-"))
    p, dobra = ProbaCompose(b), False
    try:
        p.scenariusz()
        dobra = True
    finally:
        if dobra or not os.environ.get("ZOSTAW"):
            p.sprzataj()
            shutil.rmtree(b, ignore_errors=True)
        pisz("wszystko działa" if dobra else f"próba nie przeszła ({b})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
