"""Zanim Kamil zacznie klikać na stronie: czy tę usługę ma już podłączoną jako konto albo aplikację.

Zdanie trafia na początek wyniku `przegladarka_otworz`. Strona i tak się otwiera, bo czasem robi coś, czego narzędzie nie
umie. Wyjątek: strona drugiej firmy AI, gdy na wysłanie jej pracy człowiek się nie zgodził albo dopiero ma się zgodzić.
Wklejenie treści na stronie to ta sama wysyłka co przez konto, więc karta zgody nie może mieć takiego obejścia.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from openkamil import zgoda_dostawcy

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

# Pod tymi domenami każdy klient hostingu ma swoją stronę: wspólna domena nie znaczy, że to ta sama usługa.
_HOSTING = frozenset(
    "netlify.app vercel.app workers.dev pages.dev github.io gitlab.io herokuapp.com azurewebsites.net supabase.co "
    "amazonaws.com run.app web.app firebaseapp.com webflow.io wixsite.com notion.site fly.dev onrender.com".split()
)


def nota(p: Praca, adres: str) -> tuple[str, bool]:
    """Zdanie dla Kamila i czy strona ma się otworzyć. Błąd tutaj nigdy nie zatrzymuje otwierania."""
    from openkamil.przegladarka import wybor

    try:
        czesci = urlsplit(adres if "://" in adres else f"https://{adres}")
        host = (czesci.hostname or "").casefold()
        if not host:
            return "", True
        if (d := zgoda_dostawcy.czyja_strona(host, czesci.path)) is not None:
            return _firma_ai(p, d)
        if _ta_sama(p, host):
            return "", True  # już to wie z poprzedniej strony tej usługi
        return (_poczta(p) if wybor.strona_poczty(host) else _aplikacja(p, host)), True
    except Exception:  # noqa: BLE001  (podpowiedź nie może zepsuć otwierania strony)
        log.exception("podpowiedź o podłączonym koncie")
        return "", True


def _marka(host: str) -> str:
    """„notion” dla mcp.notion.com i www.notion.so; pusto dla adresu IP, zwykłej nazwy i stron na wspólnym hostingu."""
    from openkamil.przegladarka import wybor

    domena = wybor._domena(host)
    if "." not in domena or domena.rpartition(".")[2].isdigit() or domena in _HOSTING:
        return ""
    return domena.partition(".")[0]


def _ta_sama(p: Praca, host: str) -> bool:
    from openkamil.przegladarka import wybor

    przed = (urlsplit(p.odczyt_strony.adres).hostname or "").casefold() if p.odczyt_strony is not None else ""
    return bool(przed) and wybor._domena(przed) == wybor._domena(host)


def _firma_ai(p: Praca, dostawca: str) -> tuple[str, bool]:
    n = zgoda_dostawcy.nazwa(dostawca)
    if stan := zgoda_dostawcy.wstrzymana(p, dostawca):
        return (
            f"Nie otworzyłem strony {n}: {stan} Strona w przeglądarce to ta sama wysyłka do tej samej firmy, więc nie "
            "zastępuje zgody. Dokończ zlecenie bez tego i nie szukaj innej drogi do tej firmy.",
            False,
        )
    if p.pomocnicy is None:
        return "", True
    tylko = frozenset({dostawca})
    umie = [
        co
        for kto, co in (
            (lambda: p.pomocnicy.recenzent(tylko, frozenset(), frozenset(), frozenset()), "sprawdzenie: druga_opinia"),
            (lambda: p.pomocnicy.rysownik(tylko, frozenset(), frozenset()), "obraz: grafika_utworz"),
        )
        if (konto := kto().konto) is not None and konto.dostawca == dostawca
    ]
    if not umie:
        return "", True
    return (
        f"Konto {n} jest tu podłączone, więc zrób to nim, a nie na stronie ({'; '.join(umie)}): działa od razu, bez "
        "logowania. O zgodę na wysłanie treści i plików, gdy jest potrzebna, narzędzie samo zapyta kartą. Na stronę nie "
        "wklejaj treści zlecenia ani plików; zostaje do tego, o co człowiek prosi wprost, np. do jego rozmów na niej.",
        True,
    )


def _poczta(p: Praca) -> str:
    from openkamil.poczta import konta, narzedzia_poczty

    adresy = [k.adres for k in konta.lista()] if narzedzia_poczty.dostep(p) else []
    if not adresy:
        return ""
    return (
        f"Podłączona skrzynka: {', '.join(adresy)}. Gdy zadanie dotyczy tej poczty, zrób je narzędziami poczty "
        "(narzedzia_szukaj „poczta”), a nie na stronie. Strona jest do innych skrzynek i do tego, czego narzędzia nie umieją."
    )


def _aplikacja(p: Praca, host: str) -> str:
    from openkamil.aplikacje import narzedzia_aplikacji, rdzen
    from openkamil.wiedza import uslugi

    marka = _marka(host)
    if not marka:
        return ""
    for r in rdzen.rekordy().values():
        nazwa = str(r.get("nazwa") or "")
        marki = {_marka((urlsplit(str(r.get("adres") or "")).hostname or "").casefold()), nazwa.casefold()}
        # Serwer bez logowania to publiczna dokumentacja, a nie konto człowieka.
        if marka in marki and r.get("logowanie") != rdzen.BRAK and narzedzia_aplikacji.moze_czytac(r, p):
            zakres = "" if narzedzia_aplikacji.moze_zmieniac(r, p) else " (tylko odczyt)"
            return _uzyj(f"{nazwa}{zakres}", f"narzedzia_szukaj „{nazwa}”")
    for u in uslugi.USLUGI.values():
        if marka in {_marka(h) for h in u.hosty} and uslugi._moze_czytac(p, u.id):
            return _uzyj(u.nazwa, f"wiedza_narzedzia, usluga={u.id}")
    return ""


def _uzyj(nazwa: str, jak: str) -> str:
    return (
        f"Ta usługa jest tu podłączona: {nazwa}. Gdy zadanie dotyczy danych z tego konta, zrób je jego narzędziami "
        f"({jak}), a nie na stronie: działają od razu, bez logowania. Strona zostaje do tego, czego narzędzia nie umieją, "
        "i do innych kont."
    )
