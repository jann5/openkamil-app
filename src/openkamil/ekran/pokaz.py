"""„Pokaż Kamilowi raz, a zrobi to za Ciebie zawsze” (prototyp, macOS).

Trzy kroki:
  nagraj      KATALOG                     człowiek pokazuje pracę; znacznik „Kamil patrzy” na ekranie
  procedura   KATALOG --nazwa N           nagranie -> procedura .md prostym językiem, zapis do pamięci procedur
  wykonaj     --zlecenie "..."            Kamil sam wykonuje procedurę na ekranie przez narzędzia bramki „kamil”,
                                          zapis dopiero po „Zatwierdź”, potem sprawdza wynik w pliku

Pętla agenta idzie przez CLI dostawcy na subskrypcji (tu Codex), tak jak reszta Kamila. Ustawienia z ENV:
OPENKAMIL_KATALOG_DANYCH, OPENKAMIL_EKRAN=1, OPENKAMIL_EKRAN_KATALOGI, OPENKAMIL_POKAZ_CODEX (ścieżka programu codex).
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from openkamil.ekran import system

PRZEDROSTEK = "OPENKAMIL_"


def log(tekst: str) -> None:
    """Linijka dla człowieka (okienko „Kamil pracuje”, OPENKAMIL_POKAZ_LOG) i na wyjście."""
    print(tekst, flush=True)
    if plik := os.environ.get("OPENKAMIL_POKAZ_LOG"):
        with open(plik, "a", encoding="utf-8") as f:
            f.write(tekst.replace("\n", " ")[:160] + "\n")


OPISY = {
    "ekran_drzewo": "czytam okno",
    "ekran_zrzut": "patrzę na ekran",
    "ekran_kliknij": "klikam",
    "ekran_wpisz": "wpisuję",
    "ekran_klawisz": "naciskam",
    "ekran_otworz": "otwieram plik",
    "arkusz_czytaj": "czytam plik z dysku",
    "procedura_czytaj": "czytam procedurę",
    "ekran_zatwierdz_i_zapisz": "proszę o zgodę na zapis",
    "ekran_zatwierdz_krok": "proszę o zgodę na ostatni krok",
    "ekran_otworz_program": "otwieram program",
    "ekran_popros_o_zgode": "proszę o zgodę macOS",
    "ekran_okna": "sprawdzam okna",
    "ekran_okno": "układam okno",
    "ekran_menu": "wybieram z menu",
    "ekran_przeciagnij": "przeciągam",
    "ekran_kroki": "robię kilka kroków",
    "ekran_nagraj": "nagrywam ekran",
}


def _env_domyslne() -> None:
    os.environ.setdefault("OPENKAMIL_EKRAN", "1")


def _przygotuj() -> None:
    _env_domyslne()
    from openkamil.__main__ import migruj

    migruj()


# --- serwer narzędzi i program dostawcy ------------------------------------------------------------------------------
def _serwer() -> None:
    import uvicorn
    from fastapi import FastAPI

    from openkamil import narzedzia

    app = FastAPI()
    app.include_router(narzedzia.router)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    narzedzia.ustaw_adres(f"http://127.0.0.1:{port}")


def _dostawca():  # noqa: ANN202
    from openkamil.config import ustawienia
    from openkamil.providers.accounts import AccountStore
    from openkamil.providers.codex import CodexAdapter

    program = os.environ.get("OPENKAMIL_POKAZ_CODEX") or "codex"
    st = AccountStore(ustawienia().katalog_danych / "konta-pokaz")
    acct = st.account("codex", "pokaz", "pokaz")
    st.mark_system(acct)  # logowanie Codexa z tego komputera (subskrypcja człowieka)
    return CodexAdapter(st, [program]), acct


def _przebieg(ad, acct, req) -> dict:  # noqa: ANN001
    wynik: dict = {"tekst": [], "narzedzia": [], "sesja": None, "zuzycie": {}, "bledy": [], "limit": None}
    t0 = time.time()
    for e in ad.run(acct, req):
        if e.kind == "text" and e.text.strip():
            wynik["tekst"].append(e.text)
        elif e.kind == "tool_call":
            wynik["narzedzia"].append(e.tool)
            krotko = e.tool.rsplit(".", 1)[-1].rsplit("__", 1)[-1]
            arg = e.data.get("arguments") or e.data.get("input") or {}
            szczegol = ""
            if isinstance(arg, dict):
                szczegol = str(arg.get("tekst") or arg.get("skrot") or arg.get("szukaj") or arg.get("nazwa") or "")
            log(f"→ {OPISY.get(krotko, krotko)}{': ' + szczegol[:60] if szczegol else ''}")
        elif e.kind == "session":
            wynik["sesja"] = e.session_id or e.data.get("session_id")
        elif e.kind == "usage":
            for k, v in e.data.items():
                if isinstance(v, int | float):
                    wynik["zuzycie"][k] = wynik["zuzycie"].get(k, 0) + v
        elif e.kind == "limit":
            wynik["limit"] = e.data
        elif e.kind == "error":
            wynik["bledy"].append(e.text[:300])
    wynik["sekundy"] = round(time.time() - t0, 1)
    wynik["tekst"] = "\n\n".join(wynik["tekst"]).strip()
    return wynik


# --- 1. nagranie -------------------------------------------------------------------------------------------------------
def nagraj(katalog: Path, maks: int) -> None:
    from openkamil.ekran.nagrywanie import nagrywaj

    nagrywaj(katalog, maks)


# --- 2. procedura ------------------------------------------------------------------------------------------------------
def _kroki_tekstem(nagranie: dict) -> str:
    linie = []
    for i, k in enumerate(nagranie["kroki"], start=1):
        if k["typ"] == "klik":
            el = k.get("element") or {}
            co = " ".join(x for x in (el.get("rola", ""), f"„{el.get('nazwa')}”" if el.get("nazwa") else "") if x)
            wart = f" (było w nim: „{el['wartosc']}”)" if el.get("wartosc") else ""
            linie.append(
                f"{i}. klik: {co or 'element bez nazwy'}{wart} w programie {el.get('aplikacja') or '?'}, "
                f"okno „{el.get('okno') or '?'}”"
            )
        elif k["typ"] == "wpisano":
            if k.get("haslo"):
                linie.append(f"{i}. wpisano coś w pole hasła (treść pominięta)")
            else:
                linie.append(f"{i}. wpisano: „{k['tekst']}”")
        elif k["typ"] == "klawisz":
            linie.append(f"{i}. klawisz: {k['klawisz']}")
        elif k["typ"] == "skrot":
            linie.append(f"{i}. skrót: {k['skrot']}")
    return "\n".join(linie)


POLECENIE_PROCEDURY = """Człowiek pokazał Ci, jak robi powtarzalną pracę na swoim komputerze. Poniżej są kroki z nagrania
pokazu (kliknięcia z nazwami elementów z drzewa dostępności, wpisany tekst, klawisze). Zamień je na procedurę, którą
człowiek przeczyta i poprawi, a Ty wykonasz później sam z innymi danymi.

Zasady:
- Pisz po polsku, prostym językiem, krótko. Bez kodu i bez współrzędnych ekranu.
- Wartości, które przy następnym razie będą inne (np. klient, ilość, data), zamień na zmienne w klamrach, np. {{klient}}.
  Wartości stałe (np. nazwa pliku, cena z pokazu, jeśli wygląda na stałą) zostaw jako stałe albo zmienne z domyślną
  wartością.
- Nie dodawaj kroków, których nie było w pokazie. Jeśli coś jest niejasne, dopisz „(do potwierdzenia)”.
- Zapis pliku ({zapis}), wysłanie albo druk to osobny, ostatni krok i zawsze czeka na „Zatwierdź” człowieka.
- Na końcu sekcja „Sprawdzenie”: jak po zapisie sprawdzić, że wynik jest dobry (np. wiersz jest w pliku, wartość = ilość ×
  cena).

Format (tylko ten Markdown, nic przed i po):
# {nazwa}
Kiedy używać: jedno zdanie.
Program i plik: ...
## Zmienne
| Zmienna | Co to | W pokazie |
## Kroki
1. ...
## Zapis (po zgodzie człowieka)
## Sprawdzenie

Nagranie ({sekund} s, {ile} kroków):
{kroki}
"""


def procedura(katalog: Path, nazwa: str, wyjscie: Path | None) -> Path:
    from openkamil import pamiec
    from openkamil.pamiec import Gdzie
    from openkamil.providers.base import RunRequest

    _przygotuj()
    nagranie = json.loads((katalog / "nagranie.json").read_text(encoding="utf-8"))
    prompt = POLECENIE_PROCEDURY.format(
        nazwa=nazwa,
        sekund=round(nagranie["sekund"]),
        ile=len(nagranie["kroki"]),
        kroki=_kroki_tekstem(nagranie),
        zapis="Ctrl+S" if system.windows() else "Cmd+S",
    )
    ad, acct = _dostawca()
    katalog = Path(katalog).resolve()
    cwd = katalog / "praca"
    cwd.mkdir(exist_ok=True)
    w = _przebieg(ad, acct, RunRequest(prompt=prompt, cwd=str(cwd), max_seconds=300))
    tresc = w["tekst"].strip()
    if tresc.startswith("```"):
        tresc = tresc.strip("`").removeprefix("markdown").strip()
    if not tresc.startswith("#"):
        raise SystemExit(f"model nie zwrócił procedury: {w['bledy'] or tresc[:300]}")
    opis = next(
        (x.removeprefix("Kiedy używać:").strip() for x in tresc.splitlines() if x.startswith("Kiedy używać")),
        f"Pokazana przez człowieka procedura: {nazwa}",
    )
    print(pamiec.zapisz_procedure(Gdzie(autor="pokaz"), nazwa, tresc, opis=opis, powod="z nagrania pokazu"))
    wyjscie = wyjscie or katalog / "procedura.md"
    wyjscie.write_text(tresc + "\n", encoding="utf-8")
    (katalog / "procedura_przebieg.json").write_text(
        json.dumps({k: v for k, v in w.items() if k != "tekst"}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"procedura: {wyjscie} ({w['sekundy']} s, zużycie: {w['zuzycie']})")
    return wyjscie


# --- 3. wykonanie ------------------------------------------------------------------------------------------------------
ZASADY_EKRANU = """Pracujesz na ekranie komputera tej osoby przez narzędzia ekran_* z serwera kamil.
- Najpierw przeczytaj pasującą procedurę (procedura_czytaj) i trzymaj się jej kroków; zmienne weź ze zlecenia,
  brakujące z pokazu (napisz, co przyjąłeś).
- Procedurę pokazaną na ekranie wykonujesz sam narzędziami ekran_* w programie, który jest otwarty na tym komputerze.
  Nie szukaj innej integracji z tym programem i nie oddawaj pracy człowiekowi do wklejenia.
- Po każdym ruchu sprawdzaj efekt przez ekran_drzewo (z parametrem szukaj, żeby nie czytać całego okna).
- Nie zapisuj sam. Ostatni krok to ekran_zatwierdz_i_zapisz z opisem zmian; potem nic więcej nie rób na ekranie.
- Nie wpisuj haseł. Jeśli coś wygląda inaczej niż w procedurze, zatrzymaj się i napisz, co widzisz."""


def _czekaj_na_zgode(sz) -> str:  # noqa: ANN001
    r = subprocess.run(  # noqa: S603  (nasz moduł, argumenty jako lista, bez powłoki)
        [sys.executable, "-m", "openkamil.ekran.zgoda_okno", sz.tytul, sz.podglad or ""],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=1800,
    )
    return (r.stdout.strip().splitlines() or ["odrzuc"])[-1]


def sprawdz_wiersz(plik: Path, klient: str, ilosc: float) -> dict:
    from openkamil.ekran.arkusz import wiersze

    for i, w in reversed(list(enumerate(wiersze(plik), start=1))):  # od dołu: nowy wiersz, nie stary tego klienta
        if len(w) >= 6 and isinstance(w[1], str) and klient.casefold() in w[1].casefold():
            il, cena, wart = w[3], w[4], w[5]
            ok = il == ilosc and isinstance(cena, float) and isinstance(wart, float) and abs(il * cena - wart) < 0.005
            return {"wiersz": i, "wartosci": w, "ok": bool(ok)}
    return {"wiersz": None, "ok": False}


def wykonaj(zlecenie: str, zatwierdz: str, wynik_plik: Path | None, sprawdz: tuple[str, str, float] | None) -> dict:
    from openkamil import narzedzia, szkice, zachowanie
    from openkamil.pamiec import Gdzie
    from openkamil.providers.base import RunRequest
    from openkamil.wykonawca import polecenie

    _przygotuj()
    _serwer()
    ad, acct = _dostawca()
    g = Gdzie(autor="pokaz")
    kto = "wlasciciel"
    token, praca = narzedzia.otworz(g, kto=kto)
    cwd = Path(tempfile.mkdtemp(prefix="openkamil-pokaz-"))
    system = f"{zachowanie.PROMPT}\n\n{ZASADY_EKRANU}"
    tekst = polecenie(zlecenie, gdzie=g, narzedzia_kamila=True, teraz=datetime.now())

    def req(prompt: str, sesja: str | None = None) -> RunRequest:
        r = RunRequest(
            prompt=prompt,
            cwd=str(cwd),
            system=system,
            max_seconds=900,
            native_session=sesja,
        )
        narzedzia.dolacz(ad, r, narzedzia.adres_mcp(), token)
        return r

    raport: dict = {"zlecenie": zlecenie, "start": datetime.now().isoformat(timespec="seconds")}
    t0 = time.time()
    try:
        log(f"Zlecenie: {zlecenie}")
        p1 = _przebieg(ad, acct, req(tekst))
        raport["praca"] = p1
        log("Kamil: " + p1["tekst"][-200:])
        raport["szkice"] = []
        for sid in praca.szkice:
            sz = szkice.szkic(sid)
            log(f"Czekam na „Zatwierdź”: {sz.tytul}")
            decyzja = _czekaj_na_zgode(sz) if zatwierdz == "okno" else zatwierdz
            log("Zatwierdzono, zapisuję." if decyzja == "zatwierdz" else "Odrzucono, nic nie zapisuję.")
            if decyzja == "zatwierdz":
                r = szkice.zatwierdz(sid, kto)
                drugi = szkice.zatwierdz(sid, kto)  # drugie kliknięcie: nie może wykonać drugi raz
                raport["szkice"].append(
                    {
                        "id": sid,
                        "tytul": sz.tytul,
                        "podglad": sz.podglad,
                        "decyzja": decyzja,
                        "ok": r.ok,
                        "stan": r.stan,
                        "tekst": r.tekst,
                        "drugie_klikniecie": drugi.ok,
                    }
                )
            else:
                r = szkice.odrzuc(sid, kto)
                raport["szkice"].append({"id": sid, "tytul": sz.tytul, "decyzja": "odrzuc", "stan": r.stan})
        if any(s.get("stan") == "wykonany" for s in raport["szkice"]) and p1["sesja"]:
            p2 = _przebieg(
                ad,
                acct,
                req(
                    "Człowiek kliknął „Zatwierdź”, zapis wykonany. Sprawdź wynik w pliku na dysku przez arkusz_czytaj "
                    "(wiersz jest, wartość = ilość × cena) i napisz jednym-dwoma zdaniami, czy wszystko się zgadza.",
                    p1["sesja"],
                ),
            )
            raport["sprawdzenie_kamila"] = p2
            log("Kamil: " + p2["tekst"][-300:])
    finally:
        narzedzia.zamknij(token)
    raport["sekundy_razem"] = round(time.time() - t0, 1)
    if sprawdz:
        raport["sprawdzenie_niezalezne"] = sprawdz_wiersz(Path(sprawdz[0]), sprawdz[1], sprawdz[2])
        log(
            "Sprawdzenie w pliku: "
            + (
                "wiersz jest, wartość = ilość × cena ✓"
                if raport["sprawdzenie_niezalezne"]["ok"]
                else "NIE zgadza się ✗"
            )
        )
    if wynik_plik:
        wynik_plik.parent.mkdir(parents=True, exist_ok=True)
        wynik_plik.write_text(json.dumps(raport, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return raport


def main() -> None:
    a = argparse.ArgumentParser(prog="python -m openkamil.ekran.pokaz")
    sub = a.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("nagraj")
    n.add_argument("katalog", type=Path)
    n.add_argument("--maks-sekund", type=int, default=600)
    p = sub.add_parser("procedura")
    p.add_argument("katalog", type=Path)
    p.add_argument("--nazwa", required=True)
    p.add_argument("--wyjscie", type=Path)
    w = sub.add_parser("wykonaj")
    w.add_argument("--zlecenie", required=True)
    w.add_argument("--zatwierdz", choices=("okno", "zatwierdz", "odrzuc"), default="okno")
    w.add_argument("--wynik", type=Path)
    w.add_argument("--sprawdz", nargs=3, metavar=("PLIK", "KLIENT", "ILOSC"))
    arg = a.parse_args()
    if arg.cmd == "nagraj":
        nagraj(arg.katalog, arg.maks_sekund)
    elif arg.cmd == "procedura":
        procedura(arg.katalog, arg.nazwa, arg.wyjscie)
    else:
        spr = (arg.sprawdz[0], arg.sprawdz[1], float(arg.sprawdz[2])) if arg.sprawdz else None
        r = wykonaj(arg.zlecenie, arg.zatwierdz, arg.wynik, spr)
        print(json.dumps({k: r.get(k) for k in ("sekundy_razem", "sprawdzenie_niezalezne")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
