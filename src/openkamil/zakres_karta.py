"""Zgoda na całe stałe zadanie jednym kliknięciem na karcie.

Stałe zadanie bez zgody człowieka pokazuje kartę przy każdym uruchomieniu. Na takiej karcie człowiek widzi więc też, co
to za zadanie, jak często chodzi i co Kamil będzie w nim robił, i ma dwa przyciski: na całe zadanie albo tylko na ten
raz. Zapisuje się zwykła zgoda na całe zadanie (zakres.py), więc widać ją i cofa się ją tam, gdzie każdą inną.

- Zakres bierze się z karty, którą człowiek kliknął: te działania, ci odbiorcy, te miejsca (zakres_miejsca.py). Treść
  stałego zadania, którą ułożył Kamil, niczego nie poszerza.
- Każda pozycja karty niesie znacznik (`KLUCZ`), że wolno o nią zapytać na stałe. Gdy choć jedna go nie ma (płatność,
  usuwanie, zgoda z limitem ustalonym słowami), karta jest zwykła.
- „Tylko ten raz” jest ostatnim, najwęższym przyciskiem: to samo znaczy zgoda słowami, mailem i ze starszej aplikacji."""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from openkamil import (
    dane_osob,
    karta_zbiorcza,
    szkice,
    zakres_ciag,
    zakres_miejsca,
    zakres_raport,
    zakres_strona,
    zgody,
)
from openkamil.db import sesja
from openkamil.db.modele import Meta, ZgodaStala
from openkamil.jezyk_okna import dwa, polacz, pora, tytul_po_angielsku, z_przekladem
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.zakres import Zakres

log = logging.getLogger(__name__)

KLUCZ = "_cale_zadanie"  # w argumentach pozycji; do narzędzia nie trafia
META_MIEJSCA = "zakres_miejsca:"
CALE, RAZ = "cale_zadanie", "ten_raz"
ZRODLO = "przycisk"
MAX_OPIS, MAX_POLA = 300, 160
TEN_TEKST_DALEJ = (
    "Po „Zatwierdź” ten sam tekst wyślę też kolejnym nowym osobom z tego zadania bez pytania, a inną treść znów pokażę "
    "Ci na karcie."
)
INNE_MIEJSCE = "inne miejsce albo rodzaj działania niż na karcie, którą osoba zatwierdziła na stałe"


# --- które działania mogą dostać zgodę na stałe -----------------------------------------------------------------------
def _skrzynka(n: Narzedzie, a: dict) -> str:
    if "skrzynka" not in n.parametry:
        return ""
    from openkamil.poczta import konta

    try:
        return konta.konto(a.get("skrzynka")).adres.casefold()
    except BladPamieci:
        return str(a.get("skrzynka") or "").casefold()


def _ze_strony(n: Narzedzie, a: dict, rodzaj: str, komu: bool) -> frozenset[str]:
    """Przycisk na stronie: adres bywa co dzień inny, więc liczy się strona (to odbiorca) i napis przycisku. Mail
    wysłany ze strony poczty ma ten sam odcisk co wysłany narzędziem z tej samej skrzynki."""
    from openkamil import zakres

    if n.cel_zadania is None:
        return frozenset()
    cel = n.cel_zadania(a)
    return zakres_miejsca.wzory(zakres.nazwa(n, a), rodzaj, {"akcja": cel.czyn}, komu, cel.konto)


def _z_aplikacji(n: Narzedzie) -> bool:
    """Działanie w podłączonej aplikacji: jego pola nazwał ktoś inny, więc miejsca może nie być widać."""
    return n.schemat_wejscia is not None or "argumenty" in n.parametry


def _znacznik(p: Praca, n: Narzedzie, a: dict) -> dict:
    from openkamil import zakres
    from openkamil.narzedzia import _dzialanie
    from openkamil.rutyny import zrodla_wysylki

    d = _dzialanie(p, n, a)
    if not zakres.podlega(n, a, d) or (d is not None and d.rodzaj in zgody.ZAWSZE_PYTAJ):
        return {}
    if zakres_miejsca.zawsze_pyta(n.nazwa, a) or zakres._nie_widac_do_kogo(n, a, d):
        return {}
    if n.cel_zadania is not None and not zakres_strona.da_sie(n.cel_zadania(a)):
        return {}
    komu = zakres.obcy(p, a, d)
    if any(o.startswith((zakres._GRUPA, zakres._ZRODLO)) for o in komu):
        return {}
    pasuja = zakres._pasujace(p, n, a)
    dopisze = next((z for z in pasuja if zakres.tylko_dane(p, n, z, a, d, komu)), None)
    # Ustalone słowami „najwyżej 50 dziennie” albo „każdemu raz” zostaje w mocy: przycisk by to obszedł. Nowy rodzaj
    # danych dopisuje się do tamtej zgody, więc jej limity dalej działają.
    if dopisze is None and any(z.zgoda.zrodlo != ZRODLO and not zakres.bez_limitow(z) for z in pasuja):
        return {}
    dane = dane_osob.w_tresci(d.opisane, f"{d.tytul}\n{d.tresc}") if d is not None else frozenset()
    inne = bool(pasuja) and dopisze is None and all(set(komu) - z.odbiorcy and not z.zrodlo for z in pasuja)
    return {
        KLUCZ: {
            "rutyna": zrodla_wysylki.zadanie(p),
            "kto": zakres.osoba(p),
            "nazwa": zakres.nazwa(n, a),
            "robi": n.w_zakresie,
            "rodzaj": (rodzaj := d.rodzaj if zakres.wlasny_opis(d) is not None else ""),
            "komu": sorted(komu),
            **({"skrzynka": s} if (s := _skrzynka(n, a)) else {}),
            **({"wzory": sorted(w)} if (w := _ze_strony(n, a, rodzaj, bool(komu))) else {}),
            **({"z_aplikacji": True} if _z_aplikacji(n) else {}),
            **({"dane": sorted(dane)} if dane else {}),
            **({"zgoda": dopisze.id} if dopisze is not None else {}),
            **({"inny_cel": True} if inne else {}),
        }
    }


def oznacz(p: Praca, n: Narzedzie, a: dict) -> dict:
    """Znacznik do argumentów szkicu, a przy serii do każdej jej pozycji. Pusty: karta zostaje zwykła."""
    from openkamil.rutyny import zrodla_wysylki

    nr = zrodla_wysylki.zadanie(p)  # także dalszy ciąg uruchomienia po odpowiedzi osoby na karcie
    if nr is None or p.gdzie.zewnetrzna or not n.w_zakresie or zakres_ciag.jednorazowa(str(nr)):
        return {}
    if not isinstance(poz := a.get(karta_zbiorcza.KLUCZ), list):
        return _znacznik(p, n, a)
    if a.get(karta_zbiorcza.TYLKO_KARTA):
        return {}
    n = replace(n, tylko_karta=False)  # seria na jednej karcie: zgodę dostaje każda jej pozycja osobno
    for x in poz:
        x["argumenty"] = {**x["argumenty"], **_znacznik(p, n, x["argumenty"])}
    return {}


def _wzory(argumenty: dict) -> frozenset[str]:
    m = argumenty[KLUCZ]
    if m.get("wzory"):
        return frozenset(m["wzory"])
    return zakres_miejsca.wzory(m["nazwa"], m["rodzaj"], argumenty, bool(m["komu"]), m.get("skrzynka") or "")


def poza(n: Narzedzie, z: Zakres, a: dict, d: zgody.Dzialanie | None, komu: tuple[str, ...]) -> str:
    """Czemu to działanie nie jest tym, na co człowiek kliknął „całe zadanie”. Pusty tekst: jest."""
    from openkamil import zakres

    if zakres_miejsca.zawsze_pyta(n.nazwa, a):
        return "usuwanie i płatności zawsze pytają"
    rodzaj = d.rodzaj if zakres.wlasny_opis(d) is not None else ""
    wzory = _ze_strony(n, a, rodzaj, bool(komu)) or zakres_miejsca.wzory(
        zakres.nazwa(n, a), rodzaj, a, bool(komu), _skrzynka(n, a)
    )
    return "" if wzory <= z.miejsca else INNE_MIEJSCE


# --- co człowiek widzi na karcie --------------------------------------------------------------------------------------
def _pozycje(sz: szkice.WidokSzkicu) -> list[dict]:
    """Pozycje karty, gdy zgoda na stałe może objąć je wszystkie; inaczej pusta lista."""
    poz = karta_zbiorcza.pozycje(sz)
    znaczniki = [x["argumenty"].get(KLUCZ) for x in poz]
    if not all(isinstance(m, dict) for m in znaczniki) or len({(m["rutyna"], m["kto"]) for m in znaczniki}) != 1:
        return []
    wszystkie = frozenset().union(*(_wzory(x["argumenty"]) for x in poz))
    return poz if len(wszystkie) <= zakres_miejsca.MAX_WZOROW else []


def _bez_miejsca(poz: list[dict]) -> list[dict]:
    """Pozycje z podłączonych aplikacji, przy których nie widać, w którym miejscu to się dzieje."""
    return [
        x
        for x in poz
        if (m := x["argumenty"][KLUCZ]).get("z_aplikacji") and not zakres_miejsca.widac(x["argumenty"], bool(m["komu"]))
    ]


def _gdzie_kazde(poz: list[dict]) -> str:
    """Aplikacje, w których zgoda obejmie każde miejsce. Działanie z odbiorcą (mail) wyznacza odbiorca."""
    nazwy = [str(x.get("dokad") or "") for x in _bez_miejsca(poz) if not x["argumenty"][KLUCZ]["komu"]]
    return ", ".join(dict.fromkeys(n for n in nazwy if n))


def _krotko(t: str | None) -> str:
    t = " ".join((t or "").split())
    return t if len(t) <= MAX_POLA else f"{t[: MAX_POLA - 1].rstrip()}…"


def _opis(sz: szkice.WidokSzkicu, poz: list[dict], *, na_liste: bool = False) -> str:
    """„pisać na Slacku; odbiorcy: #marketing; gdzie: …”: to, co stoi na karcie, nie to, co mówi treść zadania."""
    from openkamil import zakres, zgoda
    from openkamil.kanaly import slack_wpis

    co = ""
    for f in dict.fromkeys(x["argumenty"][KLUCZ]["robi"] for x in poz):
        f = z_przekladem(f, tytul_po_angielsku(f))
        co = polacz(co, " ", dwa("i"), " ", f) if co else f
    o = zgoda.opis(sz)
    odbiorcy = dict.fromkeys(zgody._krotko(k) for x in poz for k in x["argumenty"][KLUCZ]["komu"])
    komu, gdzie = _krotko(o.komu or ", ".join(odbiorcy)), _krotko(o.gdzie)
    if gdzie and gdzie in str(co):  # „zmieniać dane w Notion; gdzie: Notion” nic nie dodaje
        gdzie = ""
    t = polacz(
        co,
        dwa("; odbiorcy: {}", komu) if komu else "",
        dwa("; gdzie: {}", z_przekladem(gdzie, tytul_po_angielsku(gdzie))) if gdzie else "",
    )
    t = polacz(t, "; ", zakres.o_danych(dane)) if (dane := _dane(poz)) else t
    kazde = _krotko(_gdzie_kazde(poz)) if na_liste else ""  # na karcie mówi to osobne zdanie
    koniec = dwa("; miejsce w {}: każde, bo nie widzę, w którym to się dzieje", kazde) if kazde else dwa("")
    t = slack_wpis.bez_kodow(sz.kto, t)
    return z_przekladem(t[: MAX_OPIS - len(koniec)] + str(koniec), t.en[: MAX_OPIS - len(koniec.en)] + koniec.en)


def _dane(poz: list[dict]) -> frozenset[str]:
    return frozenset(r for x in poz for r in x["argumenty"][KLUCZ].get("dane") or ())


def _do_dopisania(poz: list[dict]) -> Zakres | None:
    """Zgoda, której brakuje tylko rodzaju danych z tej karty: kliknięcie dopisuje go do niej, zamiast zakładać nową."""
    from openkamil import zakres

    numery = {x["argumenty"][KLUCZ].get("zgoda") for x in poz}
    if len(numery) != 1 or not (nr := numery.pop()):
        return None
    return zakres.aktualna(int(nr), poz[0]["argumenty"][KLUCZ]["kto"])


def _co_nowego(poz: list[dict], do: Zakres | None) -> str:
    """Zadanie miało już zgodę: karta mówi, co się zmieniło, zamiast pytać drugi raz o to samo."""
    if do is not None and (nowe := _dane(poz) - do.dane):
        return dwa("Nowe: są tu dane osób, na które w tym zadaniu nie ma jeszcze zgody: {}.", dane_osob.nazwy(nowe))
    if any(x["argumenty"][KLUCZ].get("inny_cel") for x in poz):
        return dwa("Nowe: to idzie gdzie indziej, niż jest w zgodzie na to zadanie.")
    return dwa("")


def _czego_nie_obejmie(poz: list[dict]) -> str:
    """O co Kamil i tak zapyta. Obiecuje tylko to, czego zgoda naprawdę pilnuje."""
    if not _bez_miejsca(poz):
        return dwa("O innego odbiorcę, miejsce albo rodzaj działania zapytam osobno.")
    reszta = dwa("O innego odbiorcę albo rodzaj działania zapytam osobno.")
    if not (kazde := _krotko(_gdzie_kazde(poz))):
        return reszta
    t = dwa("Nie widzę, w którym miejscu w {} to się dzieje, więc zgoda obejmie każde.", kazde)
    return polacz(t, " ", reszta)


def _kiedy(t: str) -> str:
    return z_przekladem(t, pora(t) or t)


def _o_tekscie(sz: szkice.WidokSzkicu) -> szkice.WidokSzkicu:
    """Stałe zadanie ma już zgodę, a na karcie stoi inna treść niż podana: kliknięcie obejmie ją także na dalej."""
    znaki = [x["argumenty"].get(zakres_raport.KLUCZ) for x in karta_zbiorcza.pozycje(sz)]
    if sz.wybory or not any(isinstance(x, dict) and x.get("tekst") for x in znaki):
        return sz
    szkice.na_karcie(sz.id, {"dopisek": dwa(TEN_TEKST_DALEJ)})
    return szkice.szkic(sz.id) or sz


def odswiez(sz: szkice.WidokSzkicu) -> szkice.WidokSzkicu:
    """Karta gotowa dla człowieka: dopisuje pytanie o całe zadanie i drugi przycisk, zdanie o tym, co kliknięcie da na
    dalej (`_o_tekscie`), albo zostawia ją bez zmian."""
    if sz.stan != szkice.CZEKA:
        return sz
    if not (poz := _pozycje(sz)):
        return _o_tekscie(sz)
    from openkamil import rutyny, zakres
    from openkamil.rutyny import zrodla_wysylki

    if (r := rutyny.jedna(int(poz[0]["argumenty"][KLUCZ]["rutyna"]))) is None:
        return sz
    do = _do_dopisania(poz)
    nowe = _co_nowego(poz, do)
    dopisek = polacz(
        *((nowe, "\n") if nowe else ()),
        dwa("Stałe zadanie „{}” ({}).", " ".join(r["nazwa"].split()), _kiedy(r["kiedy"])),
        "\n",
        dwa(
            "„Zatwierdź całe zadanie”: od teraz będę to robić sam, bez pytania za każdym razem: {}.",
            _opis(sz, poz) if do is None else zakres.opis_z_danymi(do, do.dane | _dane(poz)),
        ),
        *((" ", tez) if (tez := zrodla_wysylki.na_stale(poz)) else ()),
        " ",
        _czego_nie_obejmie(poz),
        "\n",
        dwa("„Tylko ten raz”: zrobię teraz tylko to, a następnym razem znów zapytam."),
    )
    wybory = ((CALE, dwa("Zatwierdź całe zadanie")), (RAZ, dwa("Tylko ten raz")))
    szkice.na_karcie(sz.id, {"wybory": wybory, "dopisek": dopisek})
    return szkice.szkic(sz.id) or sz


# --- po kliknięciu ----------------------------------------------------------------------------------------------------
def po_kliknieciu(sz: szkice.WidokSzkicu) -> str:
    """Zdanie do wyniku karty, w obu językach. Zgoda zapisuje się także wtedy, gdy samo działanie dziś się nie udało: człowiek zgodził
    się na zadanie, nie na jeden udany raz. Pusty tekst: ten przycisk niczego na stałe nie zmienia."""
    if sz.argumenty.get(szkice.WYBOR) != CALE:
        return ""
    try:
        zapisana = _zapisz(sz)
    except Exception:
        log.exception("zgoda na całe zadanie z karty %s", sz.id)
        zapisana = False
    if zapisana:
        t = dwa(
            tu(
                "Następnym razem zrobię to bez pytania. Cofniesz to w aplikacji, w „Na co Kamil ma zgodę”, albo napisz mi, "
                "żebym znów pytał."
            )
        )
    else:
        t = dwa("Nie udało mi się zapisać zgody na całe zadanie, więc następnym razem znów zapytam.")
    return t


def _zapisz(sz: szkice.WidokSzkicu) -> bool:
    from openkamil import rutyny, zakres, zgoda_zadania
    from openkamil.rutyny import zrodla_wysylki

    if not (poz := _pozycje(sz)):
        return False
    znaczniki = [x["argumenty"][KLUCZ] for x in poz]
    rutyna, kto = str(znaczniki[0]["rutyna"]), znaczniki[0]["kto"]
    if rutyny.jedna(int(rutyna)) is None:
        return False
    nazwy = sorted({m["nazwa"] for m in znaczniki})
    odbiorcy = sorted({o for m in znaczniki for o in m["komu"]})
    miejsca = frozenset().union(*(_wzory(x["argumenty"]) for x in poz))
    opis = _opis(sz, poz, na_liste=True)
    zrodla_wysylki.cale_zadanie(kto, poz)
    dane = _dane(poz)
    if (do := _do_dopisania(poz)) is not None:
        return zakres.dopisz_dane(do.id, kto, dane)
    with zakres._blokada, sesja() as s:
        for w in zgody._aktywne(s, kto, zakres.RODZAJ):
            z = zakres._wczytaj(s, w)
            if z is None or z.zgoda.rutyna != rutyna or z.zgoda.zrodlo != ZRODLO:
                continue
            to_samo = set(nazwy) <= z.narzedzia and set(odbiorcy) <= z.odbiorcy and miejsca <= z.miejsca
            if to_samo and dane <= z.dane:
                return True  # druga taka sama karta z tego samego dnia
        w = ZgodaStala(
            kto=kto,
            zespol=sz.zespol,
            rodzaj=zakres.RODZAJ,
            odbiorcy=json.dumps(odbiorcy, ensure_ascii=False),
            rutyna=rutyna,
            klasy=json.dumps(sorted(dane_osob.klasy_zgody(dane))),
            opis=str(opis),
            zrodlo=ZRODLO,
            cytat=None,
            udzielil=kto,
            utworzono=datetime.now(UTC),
            wazna_do=None,
        )
        s.add(w)
        s.flush()
        s.add(Meta(klucz=f"{zakres.META}{w.id}", wartosc=_ustawienia(nazwy, opis.en if sz.en else "")))
        s.add(Meta(klucz=f"{META_MIEJSCA}{w.id}", wartosc="".join(sorted(miejsca))))
        zgoda_zadania.zapamietaj_tresc(s, int(rutyna))
    return True


def _ustawienia(nazwy: list[str], en: str) -> str:
    from openkamil.zakres import BEZ_LIMITU, MAX_META

    def zapis(e: str) -> str:
        return json.dumps({"n": nazwy, "k": BEZ_LIMITU, **({"e": e} if e else {})}, ensure_ascii=False)

    while len(t := zapis(en)) > MAX_META and en:
        en = en[: max(0, len(en) - (len(t) - MAX_META) - 1)]
    if len(t) > MAX_META:
        raise BladPamieci("za dużo różnych działań na jednej karcie")
    return t


def miejsca(s: Any, id_: int) -> frozenset[str]:
    m, ile = s.get(Meta, f"{META_MIEJSCA}{id_}"), zakres_miejsca.DLUGOSC
    return frozenset(m.wartosc[i : i + ile] for i in range(0, len(m.wartosc), ile)) if m is not None else frozenset()
