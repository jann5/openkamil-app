"""Karta zgody z drugiego komputera pokazana tam, gdzie człowiek rozmawia z Kamilem.

Prawdziwa karta leży w domu i tylko dom decyduje, czy działanie wolno wykonać. Tutaj jest jej odbicie: klik człowieka
idzie do domu, a gdy ktoś odpowie w domu albo w telefonie, odbicie znika. Pierwsza odpowiedź się liczy. Kamil tej karty
nie zakłada ani nie zatwierdza: robi ją program ze stanu zadania."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING

from openkamil import powtorki, szkice
from openkamil.jezyk_okna import dwa, polacz, z_przekladem
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie, NieWiadomo
from openkamil.zdania_serwera import tu

from . import uslugi, zgoda_systemu
from .laptop import Blad

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

NAZWA = "drugi_komputer_karta"
_blokada = threading.Lock()  # odświeżenie i nowe odbicie tego samego zadania nie wchodzą sobie w drogę


def _odbicia(numer: str) -> list[szkice.WidokSzkicu]:
    return [sz for sz in szkice.czekajace(WLASCICIEL) if sz.narzedzie == NAZWA and sz.argumenty.get("zadanie") == numer]


def podglad(k: dict, komputer: str) -> szkice.Podglad:
    dopiski = []
    if k.get("plik"):
        dopiski.append(dwa("Z plikiem: {}", str(k["plik"])))
    if k.get("skrocona"):
        dopiski.append(dwa("To skrót. Całość jest na karcie na tamtym komputerze."))
    tekst = polacz(*[x for x in (k.get("podglad") or "", *dopiski) if x], sep="\n\n")
    return szkice.Podglad(
        dwa("Na komputerze „{}”: {}", komputer, str(k.get("tytul") or "")),
        tekst,
        komu=k.get("komu") or None,
        dokad=k.get("gdzie") or None,
        jeden_jezyk=True,
    )


def z_zadania(_p: Praca, a: dict) -> szkice.Podglad:
    """Podgląd liczony od nowa z tego, co przysłał dom."""
    lap = uslugi.laptop()
    z = lap.zadanie(a["zadanie"]) if lap is not None else None
    k = next((k for k in (z or {}).get("karty") or [] if k["nr"] == a["karta"]), None)
    if z is None or k is None:
        raise BladPamieci(dwa("Tej karty nie ma już na drugim komputerze."))
    return podglad(k, z["komputer"])


def postaw(z: dict, p: Praca | None = None) -> list[int]:
    """Odbicia wszystkich kart, na które czeka zadanie `z`. `p`: praca, pod której odpowiedzią mają stanąć; bez niej
    (wynik dopisany do rozmowy w aplikacji) kładzie je sam program. Oddaje numery kart."""
    czekaja = [k for k in z.get("karty") or [] if k.get("stan") == "czeka"]
    with _blokada:
        stare = {sz.argumenty.get("karta"): sz for sz in _odbicia(z["numer"])}
        numery = []
        for k in czekaja:
            stara = stare.get(k["nr"])
            if stara is not None and (p is None or stara.id in p.szkice):
                numery.append(stara.id)
                continue
            if stara is not None:
                szkice.wycofaj(stara.id, stara.kto, tu("to samo pytanie stoi niżej"))
            numery.append(_nowa(z, k, p))
    return numery


def _nowa(z: dict, k: dict, p: Praca | None) -> int:
    from openkamil import narzedzia

    widok = podglad(k, z["komputer"])
    argumenty = {
        "zadanie": z["numer"],
        "karta": k["nr"],
        "_grozna": k.get("grozna") is not False,
        "_komputer": z["komputer"],
    }
    if p is None:
        skad = z.get("skad") or {}
        znak = powtorki.znacznik(skad.get("zlecenie"), f"{NAZWA}:{z['numer']}:{k['nr']}", skad.get("aplikacja"))
        gdzie = Gdzie(WLASCICIEL, prywatna=True)
        return szkice.zapisz(gdzie, WLASCICIEL, NAZWA, {**argumenty, **znak}, widok, en=bool(skad.get("en"))).id
    znak = powtorki.znacznik(p.zlecenie, f"{NAZWA}:{z['numer']}:{k['nr']}", p.aplikacja)
    sz = szkice.zapisz(p.gdzie, p.zlecajacy, NAZWA, {**argumenty, **znak}, widok, p.miejsce, en=p.en)
    plan = (
        f"Zadanie {z['numer']} toczyło się na komputerze „{z['komputer']}”. Gdy po tej karcie zostało tam coś do "
        f"zrobienia, zleć dalszy ciąg: drugi_komputer, akcja zlec, ciag {z['numer']}. Gdy nie, powiedz, co wyszło."
    )
    return narzedzia._na_karte(p, narzedzia._po_nazwie(NAZWA), sz, plan, widok)[0].id


def odswiez(numer: str) -> None:
    """Stan kart w domu się zmienił: odbicie karty, na którą odpowiedziano gdzie indziej, znika."""
    from openkamil import narzedzia

    lap = uslugi.laptop()
    z = lap.zadanie(numer) if lap is not None else None
    if z is None:
        return
    czekaja = {k["nr"] for k in z.get("karty") or [] if k.get("stan") == "czeka"}
    with _blokada:
        zbedne = [sz for sz in _odbicia(numer) if sz.argumenty.get("karta") not in czekaja]
        zbedne = [sz for sz in zbedne if szkice.wycofaj(sz.id, sz.kto, _powod(z, sz.argumenty.get("karta")))]
    for sz in zbedne:
        narzedzia.pokaz_wynik_na_karcie(sz.id, "")


def _powod(z: dict, nr: int | None) -> str:
    k = next((k for k in z.get("karty") or [] if k["nr"] == nr), {})
    return str(k.get("stan_opis") or tu("odpowiedź padła na drugim komputerze"))


def _nie_ruszylo(tekst: object) -> BladPamieci:
    return BladPamieci(tekst, nie_ruszylo=True)


def wykonaj(_p: Praca, a: dict) -> str:
    """Klik człowieka „Zatwierdź” na odbiciu. Groźną rzecz potwierdza jeszcze system tego komputera."""
    lap = uslugi.laptop()
    numer, nr, komputer = a["zadanie"], a["karta"], a.get("_komputer") or ""
    z = lap.zadanie(numer) if lap is not None else None
    if z is None:
        raise BladPamieci(dwa("Tego zadania nie ma już na liście, więc nic się nie wykonało."))
    k = next((k for k in z.get("karty") or [] if k["nr"] == nr), {})
    grozna = a.get("_grozna") is not False
    if grozna:
        en = bool((z.get("skad") or {}).get("en"))
        odp = zgoda_systemu.potwierdz(zgoda_systemu.powod(str(k.get("tytul") or numer), en))
        if odp == zgoda_systemu.NIE_UMIEM:
            raise _nie_ruszylo(
                dwa(
                    "Ten komputer nie umie potwierdzić, że to Ty (Touch ID albo hasło). Odpowiedz na karcie na "
                    "komputerze „{}” albo w telefonie.",
                    komputer,
                )
            )
        if odp != zgoda_systemu.TAK:
            raise _nie_ruszylo(dwa("To działanie wymaga Touch ID albo hasła komputera, a potwierdzenia nie było."))
    try:
        odp = lap.zdecyduj(numer, nr, True, potwierdzone_systemem=grozna)
    except Blad as e:
        if e.kod == "cisza":
            raise NieWiadomo(
                dwa(
                    "Zgoda poszła, ale komputer „{}” nie odpowiedział. Sprawdź tam, czy to się wykonało, zanim zlecisz "
                    "to drugi raz.",
                    komputer,
                )
            ) from None
        if e.kod in ("nie_slucha", "potwierdz_systemem"):
            raise _nie_ruszylo(e.tekst) from None
        raise BladPamieci(e.tekst) from None
    r = odp.get("rozstrzygniecie") or {}
    tekst = str(r.get("tekst") or "")
    if r.get("ok"):
        return dwa("Zrobione na komputerze „{}”. {}", komputer, tekst)
    if r.get("stan") == "czeka":
        raise _nie_ruszylo(z_przekladem(tekst, tekst))
    raise BladPamieci(dwa("Komputer „{}” tego nie zrobił. {}", komputer, tekst))


def po_odrzuceniu(sz: szkice.WidokSzkicu) -> None:
    """Klik „Odrzuć” na odbiciu. Bez łączności karta w domu i tak znika po 10 minutach."""
    lap = uslugi.laptop()
    if lap is None or lap.zadanie(sz.argumenty["zadanie"]) is None:
        return

    def powiedz() -> None:
        try:
            lap.zdecyduj(sz.argumenty["zadanie"], sz.argumenty["karta"], False)
        except Blad as e:
            log.info("drugi komputer nie dostał odmowy (%s), karta zniknie tam sama", e.kod)

    threading.Thread(target=powiedz, daemon=True, name="drugi-komputer-odmowa").start()
