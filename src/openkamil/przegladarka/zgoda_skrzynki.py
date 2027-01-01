"""Poczta właściciela we wspólnej przeglądarce, gdy prosi o nią ktoś inny: karta do właściciela zamiast odmowy.

Kamil nie otwiera takiej skrzynki po cichu i nie odmawia w ciemno. Właściciel dostaje kartę z trzema przyciskami:
„Tak, to skrzynka wspólna” (od teraz cały zespół), „Tylko ten raz” (to jedno zadanie) i „Nie”. Po zgodzie zadanie rusza
dalej w wątku tej osoby. Osoba nie dowiaduje się ani adresu, ani tego, czyja to skrzynka.

Kto chce swojej własnej skrzynki, nie czeka na nikogo: Kamil otwiera ją w osobnej, prywatnej przeglądarce tej osoby.
"""

from __future__ import annotations

import logging
import secrets
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, urlsplit

from openkamil import szkice, zakres_strona, zespol_prosby, zgody
from openkamil.jezyk_okna import dwa, polacz, wersja, z_przekladem
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.przegladarka import wybor
from openkamil.rozmowa.model import Miejsce
from openkamil.szkice import WYBOR, Podglad
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

NARZEDZIE = "skrzynka_zgoda"
SWOJA, WSPOLNA = "swoja", "wspolna"  # pole `skrzynka` w przegladarka_otworz
ZAWSZE, RAZ = "zawsze", "raz"
NA_OSOBE = 3  # tyle kart od jednej osoby czeka naraz na właściciela
MAX_TRESC = 3000
_WYBORY = (
    (ZAWSZE, z_przekladem("Tak, to skrzynka wspólna", "Yes, it’s a shared inbox")),
    (RAZ, z_przekladem("Tylko ten raz", "Only this once")),
)
_ODMOWA = z_przekladem("Nie", "No")


class CudzaSkrzynka(BladPamieci):
    """W tej przeglądarce jest zalogowana poczta, z której ta osoba nie może korzystać bez zgody właściciela."""

    def __init__(self, id_: str, host: str, login: str = ""):
        super().__init__(
            "w tej przeglądarce jest zalogowana poczta, z której ta osoba może korzystać dopiero za zgodą jej "
            "właściciela, więc nic z niej nie odczytano. Z prośby wynika, o którą skrzynkę chodzi, więc nie pytaj: "
            f"jej własna (np. „moja poczta”): przegladarka_otworz z tym adresem i skrzynka={SWOJA}, otworzy się w "
            f"prywatnej przeglądarce tej osoby; wspólna albo firmowa: skrzynka={WSPOLNA}, właściciel dostanie kartę ze "
            "zgodą, a zadanie ruszy samo, gdy się zgodzi. Osobie nie podawaj, czyja to skrzynka"
        )
        self.id_, self.host, self.login = id_, host, login


def cel_poczty(adres: str) -> str:
    """Adres poczty, do której prowadzi ta strona: ona sama albo strona logowania, która po nim do niej wraca."""
    u = urlsplit(adres or "")
    if wybor.strona_poczty(u.hostname or ""):
        return adres
    for _, x in parse_qsl(u.query):
        if x.startswith(("https://", "http://")) and wybor.strona_poczty(urlsplit(x).hostname or ""):
            return x
    return ""


def pilnuj(p: Praca, id_: str, adres: str, login: str = "", *, logowanie: bool = False) -> None:
    """Błąd, gdy na stronie jest cudza poczta. `logowanie`: strona dopiero prosi o zalogowanie, więc nic nie pokazuje."""
    if p.gdzie.osoba == WLASCICIEL or logowanie:
        return
    host = (urlsplit(adres or "").hostname or "").casefold()
    if not wybor.strona_poczty(host):
        return
    # „poczta.firma.pl” bez śladu logowania to zwykła strona; Gmail czy Outlook bez logowania pod tym adresem nie stoi.
    jest = bool(login) or wybor.zna_poczte(id_, host) or zakres_strona.poczta(host)
    if jest and not wybor.wolno_do_skrzynki(p, id_, host, login):
        raise CudzaSkrzynka(id_, host, login)


def pilnuj_hasel(p: Praca, adres: str, login: str = "") -> None:
    """Hasła Kamila są właściciela: inna osoba zaloguje się nimi do poczty tylko, gdy to skrzynka, na którą ma zgodę."""
    cel = cel_poczty(adres)
    if p.gdzie.osoba == WLASCICIEL or not cel:
        return
    host, osoby = urlsplit(cel).hostname or "", wybor.czyje()
    wspolne = [w["id"] for w in wybor.widoczne(p) if w["id"] not in osoby]
    if not any(wybor.wolno_do_skrzynki(p, id_, host, login) for id_ in wspolne):
        raise BladPamieci(
            "do poczty ta osoba loguje się sama: przegladarka_pokaz_czlowiekowi z powod=logowanie i mimo_to=true"
        )


def imie(p: Praca) -> str:
    from openkamil.zespol import zespol

    kanal, zespol_, osoba = ((p.kto or "").split(":", 2) + ["", "", ""])[:3]
    return (zespol().nazwa(kanal, zespol_, osoba) if osoba else None) or ""


def _wlasciciel_w(kanal: str, zespol_: str) -> str | None:
    from openkamil.kanaly.tozsamosc import wlasciciel_w
    from openkamil.zespol import zespol

    if w := zespol().wlasciciel(kanal, zespol_):
        return w
    t = wlasciciel_w(kanal)
    return t[1] if t is not None and t[0] == zespol_ else None


# --- prośba -------------------------------------------------------------------------------------------------------------
_CZEKA = (
    "Tej poczty jeszcze nie otwarto: potrzebna jest zgoda jej właściciela. {} Napisz tej osobie jednym zdaniem, że "
    "czekasz na zgodę i że dokończysz to sam w tym wątku, gdy ona przyjdzie. Nie podawaj adresu skrzynki ani tego, "
    "czyja jest, i nie szukaj innej drogi do tej poczty. Resztę zadania, która jej nie potrzebuje, zrób teraz."
)


def popros(p: Praca, e: CudzaSkrzynka) -> str:
    """Karta do właściciela. Bez blokady okna: wysłanie jej idzie przez sieć."""
    m, od = p.miejsce, (p.kto or "").split(":", 2)[-1]
    wlasciciel = _wlasciciel_w(m.kanal, m.zespol) if m is not None and not p.przeglad else None
    if m is None or not od or not wlasciciel or wlasciciel == od:
        raise BladPamieci(
            "tej poczty nie otwarto, a stąd nie da się poprosić jej właściciela o zgodę. Napisz osobie, że właściciel "
            "Kamila może raz napisać mu „to skrzynka wspólna dla zespołu”; potem zrobisz to bez pytania"
        ) from e
    w = next((x for x in wybor.widoczne(p) if x["id"] == e.id_), None)
    if w is None:
        raise e
    kto_wl = zespol_prosby._kto(m.kanal, m.zespol, wlasciciel)  # noqa: SLF001
    czekaja = [s for s in szkice.czekajace(kto_wl) if s.narzedzie == NARZEDZIE and s.argumenty.get("_od") == od]
    for s in czekaja:
        a = s.argumenty
        if (a.get("_watek"), a.get("_przegladarka"), a.get("_host")) == (m.watek, e.id_, e.host):
            return _CZEKA.format("Właściciel ma już kartę z tą prośbą.")
    if len(czekaja) >= NA_OSOBE:
        raise BladPamieci(
            f"na zgodę właściciela czekają już {len(czekaja)} prośby tej osoby o pocztę, więc kolejnej nie wysłano. "
            "Napisz jej, że najpierw potrzebna jest odpowiedź na tamte"
        ) from e
    slowa = (p.slowa[0] if p.slowa else p.zadanie).strip()[:MAX_TRESC]
    login = e.login or next(
        (str(k["login"]) for k in wybor.konta(e.id_) if k.get("login") and wybor.ta_sama_poczta(k["strona"], e.host)),
        "",
    )
    kto, skrzynka = imie(p) or od, login or e.host
    tekst = polacz(
        dwa("{} pisze:\n„{}”", kto, slowa),
        dwa("Do tego trzeba otworzyć pocztę {}, zalogowaną w przeglądarce Kamila „{}”.", skrzynka, w["nazwa"]),
        dwa(
            "„Tak, to skrzynka wspólna”: cały zespół może zlecać Kamilowi pracę w tej skrzynce, bez pytania Ciebie. "
            "„Tylko ten raz”: zgoda na to jedno zadanie. Wynik wróci do wątku tej osoby. Wysłanie maila i usuwanie dalej "
            "pytają osobno. Zgodę cofniesz, pisząc do Kamila „to już nie jest skrzynka wspólna”."
        ),
        sep="\n\n",
    )
    sz = szkice.zapisz(
        Gdzie(WLASCICIEL, f"{m.kanal}:{m.zespol}", autor=kto_wl),
        kto_wl,
        NARZEDZIE,
        {
            "_kanal": m.kanal,
            "_zespol": m.zespol,
            "_rozmowa": m.rozmowa,
            "_watek": m.watek,
            "_od": od,
            "_nazwa": imie(p),
            "_tresc": slowa,
            "_zadanie": (p.zadanie or slowa)[:MAX_TRESC],
            "_osoba": p.gdzie.osoba,
            "_prywatna": bool(p.gdzie.prywatna),
            "_przegladarka": e.id_,
            "_host": e.host,
            "_login": login,
            "_ciag": p.zlecenie or f"j{secrets.token_hex(8)}",
        },
        Podglad(dwa("{} prosi o dostęp do poczty {}", kto, skrzynka), tekst, wybory=_WYBORY, odmowa=_ODMOWA),
        en=p.en,
    )
    dostarczono, dostarcz = False, zespol_prosby.DOSTARCZ.get(m.kanal)
    if dostarcz is not None:
        try:
            dostarczono = dostarcz(m, wlasciciel, sz.id)
        except Exception:  # noqa: BLE001  (karta i tak czeka w aplikacji)
            log.warning("prośba o pocztę %s: nie udało się pokazać karty właścicielowi", sz.id, exc_info=True)
    return _CZEKA.format(
        "Właściciel dostał kartę z tą prośbą."
        if dostarczono
        else tu("Karta z prośbą czeka u właściciela w aplikacji OpenKamil, bo nie udało się jej wysłać wprost.")
    )


# --- przycisk pod odpowiedzią: „Udostępnij tę pocztę zespołowi” ----------------------------------------------------------
PRZYCISK = "Udostępnij tę pocztę zespołowi"


def _watek(m: Miejsce) -> str:
    return f"{m.kanal}:{m.zespol}:{m.rozmowa}:{m.watek or ''}"


def zaproponuj(p: Praca, id_: str) -> None:
    if p.miejsce is not None and p.kto:
        wybor.zaproponuj(_watek(p.miejsce), p.kto, id_)


def przycisk(m: Miejsce, osoba: str, en: bool) -> str:
    """Podpis przycisku pod tą odpowiedzią (nastepny_krok.py) albo pusto. Układa go program, nie model."""
    jest = wybor.oferta(_watek(m), f"{m.kanal}:{m.zespol}:{osoba}")
    return str(wersja(dwa(PRZYCISK), en)) if jest else ""


def kliknieto(m: Miejsce, osoba: str, podpis: str) -> str | None:
    """Właściciel kliknął ten przycisk, a to jego zgoda. None: to był inny przycisk."""
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    if podpis not in (PRZYCISK, dwa(PRZYCISK).en):
        return None
    en, id_ = podpis != PRZYCISK, wybor.oferta(_watek(m), f"{m.kanal}:{m.zespol}:{osoba}")
    if not id_:
        nie = "Tej poczty nie da się już udostępnić jednym kliknięciem. Napisz „udostępnij zespołowi”, a pokażę kartę."
        return str(wersja(dwa(nie), en))
    npz.zmien_przegladarke(id_, prywatna=False)
    wybor.udostepnij_poczte(id_)
    wybor.zdejmij_oferte(_watek(m))
    tak = (
        "Gotowe: z tej poczty może teraz korzystać zespół. Wysłanie maila i usuwanie dalej pytają osobno. Cofniesz to, "
        "pisząc „to już nie jest skrzynka wspólna”."
    )
    return str(wersja(dwa(tak), en))


# --- decyzja właściciela ------------------------------------------------------------------------------------------------
def _miejsce(a: dict) -> Miejsce:
    return Miejsce(
        str(a.get("_kanal") or ""), str(a.get("_zespol") or ""), str(a.get("_rozmowa") or ""), a.get("_watek") or None
    )


def _podglad(p: Praca, a: dict) -> Podglad:
    raise ValueError("Kartę ze zgodą na pocztę tworzy tylko OpenKamil, gdy prosi o nią ktoś inny niż jej właściciel.")


def _wykonaj(_p: Praca, a: dict) -> str:
    m, id_ = _miejsce(a), str(a.get("_przegladarka") or "")
    host, login, od = str(a.get("_host") or ""), str(a.get("_login") or ""), str(a.get("_od") or "")
    rozmowa = zespol_prosby._rozmowa_kanalu(m.kanal)  # noqa: SLF001
    if rozmowa is None:
        raise BladPamieci(
            f"{m.kanal or 'komunikator'} nie jest teraz podłączony, więc nie mam jak wrócić do wątku tej osoby. "
            "Poproś ją, żeby napisała do Kamila jeszcze raz, gdy komunikator znów działa."
        )
    if all(w["id"] != id_ for w in wybor.z_kontami()):
        raise BladPamieci("tej przeglądarki już nie ma albo jest teraz prywatna, więc poczta zostaje niedostępna.")
    zlecenie, na_stale = str(a.get("_ciag") or ""), a.get(WYBOR) == ZAWSZE
    if na_stale:
        wybor.udostepnij_skrzynke(id_, host, login)
    else:
        wybor.pozwol_raz(zlecenie, str(a.get("_osoba") or ""), id_, host, login)
    zakres = "na stałe, bo to skrzynka wspólna" if na_stale else "na to jedno zadanie"
    rozmowa.wznow(
        m,
        od,
        None,  # klik widać na karcie, a pracę po „Kamil pracuje…”
        str(a.get("_zadanie") or a.get("_tresc") or ""),
        bool(a.get("_prywatna")),
        slowa=str(a.get("_tresc") or ""),
        informacja=(
            f"Właściciel zgodził się na pracę w tej skrzynce ({zakres}). Otwórz {host} przez przegladarka_otworz ze "
            f"skrzynka={WSPOLNA} i dokończ zadanie. Zgoda nie obejmuje wysłania ani usunięcia: te potwierdza się osobno."
        ),
        ciag=zlecenie,
    )
    if na_stale:
        return dwa("Zapisane: to skrzynka wspólna, zespół może z niej korzystać. Kończę zadanie w wątku tej osoby.")
    return dwa("Zgoda na ten raz zapisana. Kończę zadanie w wątku tej osoby.")


def po_odrzuceniu(sz: szkice.WidokSzkicu) -> None:
    """Właściciel kliknął „Nie”: osoba dostaje uczciwą odpowiedź w swoim wątku i drogę do własnej skrzynki."""
    from openkamil.kanaly.slowa_kart import po_angielsku_tu

    a, m = sz.argumenty, _miejsce(sz.argumenty)
    rozmowa = zespol_prosby._rozmowa_kanalu(m.kanal)  # noqa: SLF001
    if rozmowa is None:
        return
    od = str(a.get("_od") or "")
    tekst = dwa(
        "Nie mam zgody na tę pocztę, więc tego w niej nie zrobię. Jeśli chodzi o Twoją własną skrzynkę, napisz „w mojej "
        "poczcie”, a otworzę ją osobno, tylko dla Ciebie."
    )
    en = po_angielsku_tu(m, od, str(a.get("_tresc") or ""))
    rozmowa.kanal.odpisz(m, str(wersja(tekst, en)), od if m.kanal == "slack" else None)


def narzedzia() -> list:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NARZEDZIE,
            "Zgoda właściciela na pracę w jego poczcie dla innej osoby. Tworzy ją tylko OpenKamil.",
            {},
            _wykonaj,
            w_katalogu=True,
            podglad=_podglad,
            wraca=False,
            tylko_karta=True,
            skutek=zgody.Skutek(wybor="to pytanie o samą zgodę, więc odpowiadasz na nie na karcie"),
            dla=lambda p: False,  # cel karty, nie narzędzie modelu
        )
    ]
