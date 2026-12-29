"""Prośba osoby, która nie jest właścicielem konta AI: karta zgody do właściciela zamiast „tylko od właściciela”.

Kamil pracuje na koncie AI i danych właściciela, więc zlecenia innych osób nie idą tam same. Zamiast zamykać
rozmowę, bramka (zespol.py) zapisuje szkic do zgody właściciela: „Ania prosi o: … Zrobić na Twoim koncie?”.
Właściciel dostaje kartę w prywatnej wiadomości (Slack, Teams), mailem albo na liście „Czeka na Twoją zgodę” w aplikacji.

- Zatwierdzenie: zadanie rusza w wątku osoby jako zlecenie właściciela, a wynik wraca do tego wątku. Słowa
  osoby nie są zgodą właściciela na wysyłkę, usunięcie ani płatność (`Zlecenie.od_innej`): te dalej idą kartą.
- Odrzucenie: wątek dostaje uczciwą odpowiedź i drogę dalej (połącz swoje konto AI).
- Karta jest ważna 7 dni (jak każdy szkic). Od jednej osoby czekają najwyżej dwie prośby naraz, a od wszystkich
  osób razem tyle, żeby zostało miejsce na własne szkice właściciela.

Narzędzie `zespol_zlecenie` jest tylko celem karty: model go nie widzi i nie może sam sobie wystawić zgody.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from openkamil import szkice, zgody
from openkamil.jezyk_okna import dwa, polacz, wersja
from openkamil.kanaly.slowa_kart import po_angielsku_tu
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce, Przycisk, Zlecenie
from openkamil.szkice import Podglad

log = logging.getLogger(__name__)

NARZEDZIE = "zespol_zlecenie"
NA_OSOBE = 2  # tyle prośb jednej osoby czeka naraz na zgodę właściciela
NA_WSZYSTKICH = 10  # prośby wszystkich osób razem; reszta limitu szkiców zostaje dla własnych szkiców właściciela
MAX_TRESC = 3000


@dataclass(frozen=True)
class Wynik:
    """Co się stało z prośbą: `szkic` (None, gdy nie powstał), `powiadomiony` (karta trafiła do właściciela wprost),
    `powod` (gdy szkic nie powstał: "osoba" albo "wszyscy" = limit), `powtorka` (ta sama prośba już czeka)."""

    szkic: int | None
    powiadomiony: bool = False
    powod: str | None = None
    powtorka: bool = False


def _kto(kanal: str, zespol: str, osoba: str) -> str:
    return f"{kanal}:{zespol}:{osoba}"


def _oczekujace(kto_wlasciciela: str) -> list[szkice.WidokSzkicu]:
    return [s for s in szkice.czekajace(kto_wlasciciela) if s.narzedzie == NARZEDZIE]


def od_innych(kto_wlasciciela: str) -> list[szkice.WidokSzkicu]:
    """Karty u właściciela, na które czekają inne osoby: praca na jego koncie i dostęp do jego poczty."""
    from openkamil.przegladarka.zgoda_skrzynki import NARZEDZIE as SKRZYNKA

    return [s for s in szkice.czekajace(kto_wlasciciela) if s.narzedzie in (NARZEDZIE, SKRZYNKA)]


def _pliki(zl: Zlecenie) -> int:
    d = zl.zalaczniki
    try:
        return sum(1 for f in Path(d).rglob("*") if f.is_file()) if d is not None else 0
    except OSError:
        return 0


def _wzmianka(kanal: str, osoba: str, nazwa: str | None = None) -> str:
    """Slack rozumie <@U123>; gdzie indziej imię albo to, co mamy (adres, identyfikator)."""
    return f"<@{osoba}>" if kanal == "slack" else (nazwa or osoba)


# --- dostarczenie karty --------------------------------------------------------------------------------
Dostarcz = Callable[[Miejsce, str, int], bool]


def _dostarcz_slack(m: Miejsce, wlasciciel: str, id_: int) -> bool:
    """Karta w prywatnej wiadomości właściciela (klient bota tego workspace'u: z „Dodaj do Slacka” albo lokalny)."""
    from openkamil.kanaly.slack import SlackKanal, rozmowa_prywatna
    from openkamil.kanaly.slack_centrala import centrala
    from openkamil.kanaly.slack_lokalny import menedzer

    for zrodlo in (centrala(), menedzer()):
        klient = zrodlo.klient()
        if klient is None or zrodlo.zespol() != m.zespol:
            continue
        rozmowa = rozmowa_prywatna(klient, wlasciciel)
        return bool(SlackKanal(klient).karta(Miejsce("slack", m.zespol, rozmowa, None), id_))
    return False


def _dostarcz_teams(m: Miejsce, wlasciciel: str, id_: int) -> bool:
    """Karta w prywatnej rozmowie właściciela z Kamilem. Bot w Teams nie zacznie jej sam, więc bez niej: aplikacja."""
    from openkamil.kanaly.teams import aktywny_kanal

    kanal = aktywny_kanal()
    rozmowa = kanal.rozmowa_prywatna(wlasciciel) if kanal is not None else None
    return bool(rozmowa and kanal.karta(Miejsce("teams", m.zespol, rozmowa, None), id_))


def _dostarcz_email(m: Miejsce, wlasciciel: str, id_: int) -> bool:
    """Osobny mail do właściciela (nowy wątek, nie wątek tej osoby). Odpowiedź ZATWIERDZAM albo ODRZUCAM rozstrzyga."""
    from openkamil.kanaly.email_kanal import email_kanal

    return bool(email_kanal().karta(Miejsce("email", m.zespol, wlasciciel, f"zgoda-{id_}"), id_))


# Komunikatory, które umieją wysłać kartę właścicielowi wprost. Gdy się nie da, karta czeka na liście „Czeka na Twoją
# zgodę” w aplikacji OpenKamil właściciela, a osoba dostaje o tym uczciwą informację.
DOSTARCZ: dict[str, Dostarcz] = {"slack": _dostarcz_slack, "teams": _dostarcz_teams, "email": _dostarcz_email}


# --- prośba --------------------------------------------------------------------------------------------
def przekaz(zl: Zlecenie, wlasciciel: str, nazwa: str | None = None, konta: tuple[str, str] | None = None) -> Wynik:
    """Zapisuje szkic do zgody właściciela i pokazuje mu kartę. Woła je bramka, gdy zlecenie jest od kogoś innego.
    `konta`: (wybrane, inne), gdy z wybranego konta AI korzysta tylko właściciel i praca pójdzie na innym."""
    m = zl.miejsce
    kto_wl = _kto(m.kanal, m.zespol, wlasciciel)
    tresc = (zl.tekst or "").strip()[:MAX_TRESC]
    czekaja = _oczekujace(kto_wl)
    for s in czekaja:
        if (
            s.argumenty.get("_od") == zl.zlecajacy
            and s.argumenty.get("_watek") == m.watek
            and (s.argumenty.get("_tresc") == tresc)
        ):
            return Wynik(s.id, powiadomiony=True, powtorka=True)
    if sum(1 for s in czekaja if s.argumenty.get("_od") == zl.zlecajacy) >= NA_OSOBE:
        return Wynik(None, powod="osoba")
    if len(czekaja) >= NA_WSZYSTKICH:
        return Wynik(None, powod="wszyscy")
    from openkamil import kolejka

    kto_pisze = nazwa or zl.zlecajacy
    plikow = _pliki(zl)
    czesci: list[str] = [dwa("{} pisze:\n„{}”", kto_pisze, tresc)]
    if plikow:
        zdanie = "(Do wiadomości dołączono pliki: {}. Zadanie ich nie dostanie, jeśli ich nie ma w wątku.)"
        czesci.append(dwa(zdanie, plikow))
    zasady = dwa(
        "Jeśli się zgodzisz, zrobię to na Twoim koncie AI i Twoich danych, jako Twoje zlecenie. Wynik wróci do "
        "wątku, w którym padła prośba, więc zobaczą go wszyscy, którzy ten wątek widzą. Wysyłka do ludzi, "
        "usuwanie i płatności dalej pytają osobno. Jeśli odrzucisz, dam znać w tym wątku, że nie zrobię."
    )
    if konta:
        zdanie = "Z konta {} możesz korzystać tylko Ty, więc dla tej osoby użyję Twojego konta {}."
        czesci.append(dwa(zdanie, *konta))
    tekst = polacz(*czesci, zasady, sep="\n\n")
    sz = szkice.zapisz(
        Gdzie(WLASCICIEL, f"{m.kanal}:{m.zespol}", autor=kto_wl),
        kto_wl,
        NARZEDZIE,
        {
            "_kanal": m.kanal,
            "_zespol": m.zespol,
            "_rozmowa": m.rozmowa,
            "_watek": m.watek,
            "_od": zl.zlecajacy,
            "_nazwa": nazwa or "",
            "_tresc": tresc,
        },
        Podglad(f"{kto_pisze} prosi o zrobienie czegoś na Twoim koncie", tekst),
        en=kolejka.zleca_po_angielsku(zl),
    )
    powiadomiony = False
    dostarcz = DOSTARCZ.get(m.kanal)
    if dostarcz is not None:
        try:
            powiadomiony = dostarcz(m, wlasciciel, sz.id)
        except Exception:  # noqa: BLE001  (karta i tak czeka w aplikacji; osoba dostaje o tym uczciwą informację)
            log.warning("prośba %s: nie udało się pokazać karty właścicielowi", sz.id, exc_info=True)
    return Wynik(sz.id, powiadomiony=powiadomiony)


def _podglad(p, a: dict) -> Podglad:  # noqa: ANN001
    raise ValueError("Karty „Zrobić na Twoim koncie?” tworzy tylko OpenKamil, gdy ktoś inny pisze do Kamila.")


def _rozmowa_kanalu(kanal: str):  # noqa: ANN202
    from openkamil import kolejka

    k = kolejka.aktywna()
    return k.rozmowa_kanalu(kanal) if k is not None else None


def _wykonaj(p, a: dict) -> str:  # noqa: ANN001
    """Zgoda właściciela: zadanie rusza w wątku osoby jako zlecenie właściciela (jego konto, jego dane)."""
    from openkamil.pamiec import BladPamieci

    kanal = str(a.get("_kanal") or "")
    m = Miejsce(kanal, str(a.get("_zespol") or ""), str(a.get("_rozmowa") or ""), a.get("_watek") or None)
    wlasciciel = (p.kto or "").split(":", 2)[-1]
    rozmowa = _rozmowa_kanalu(kanal)
    if rozmowa is None or not wlasciciel:
        raise BladPamieci(
            f"{kanal or 'komunikator'} nie jest teraz podłączony, więc nie mam jak wrócić do wątku tej osoby. "
            "Poproś ją, żeby napisała do Kamila jeszcze raz, gdy komunikator znów działa."
        )
    od = str(a.get("_od") or "")
    pisze = _wzmianka(kanal, od, a.get("_nazwa") or None)
    ja = _wzmianka(kanal, wlasciciel)
    rozmowa.wznow(
        m,
        wlasciciel,
        dwa("Mam zgodę: {} udostępnia do tego swoje konto. Biorę się za prośbę osoby {}.", ja, pisze),
        str(a.get("_tresc") or ""),
        False,  # wątek widzą inni: bez prywatnej pamięci właściciela
        od_innej=od,
    )
    return f"Zgoda zapisana. Pracuję nad prośbą osoby {pisze} w jej wątku; wynik wróci tam."


def oddaj_osobie(zespol_slacka: str, osoba: str) -> list[dict]:
    """Ta osoba ma już własnego Kamila: jej prośby, które tu czekały, zrobi on. Zwraca miejsca w Slacku, bez treści.

    Karta zgody u właściciela znika, więc tej samej prośby nie zrobi dwóch Kamili. Prośba, na którą właściciel zdążył
    się zgodzić, zostaje tutaj."""
    from openkamil.zespol import zespol

    wynik: dict[str, dict] = {}
    for p in zespol().wez_prosby("slack", zespol_slacka, osoba):
        sz = szkice.szkic(p["szkic"]) if p.get("szkic") else None
        if sz is not None and sz.stan == szkice.CZEKA:
            szkice.wycofaj(sz.id, sz.kto, "ta osoba ma już swojego Kamila")
            sz = szkice.szkic(sz.id)
        if sz is not None and sz.stan in (szkice.ZATWIERDZONY, szkice.WYKONANY):
            wynik.pop(p["skrot"], None)
            continue
        wynik.pop(p["skrot"], None)  # ta sama prośba napisana drugi raz: zostaje ostatnia
        wynik[p["skrot"]] = {k: p[k] for k in ("rozmowa", "watek", "ts")}
    return list(wynik.values())


def po_odrzuceniu(sz) -> None:  # noqa: ANN001
    """Właściciel kliknął „Odrzuć”: wątek osoby dostaje uczciwą odpowiedź i drogę dalej."""
    from openkamil.zespol import DALEJ, PRZYCISK, zespol

    a = sz.argumenty
    kanal = str(a.get("_kanal") or "")
    rozmowa = _rozmowa_kanalu(kanal)
    if rozmowa is None:
        return
    wlasciciel = (sz.kto or "").split(":", 2)[-1]
    z = zespol()
    m = Miejsce(kanal, str(a.get("_zespol") or ""), str(a.get("_rozmowa") or ""), a.get("_watek") or None)
    od = str(a.get("_od") or "")
    tekst = polacz(
        dwa("{} nie udostępnia do tego swojego konta, więc tego nie zrobiłem.", _wzmianka(kanal, wlasciciel)),
        dwa("Mogę pracować dla Ciebie na Twoim koncie AI."),
        dwa(DALEJ),
        sep=" ",
    )
    en = po_angielsku_tu(m, od, str(a.get("_tresc") or ""))
    tekst = str(wersja(tekst, en))
    rozmowa.kanal.odpisz(
        m,
        tekst,
        od if kanal == "slack" else None,
        Przycisk(str(wersja(dwa(PRZYCISK), en)), z.adres_zaproszenia(m.zespol if kanal == "slack" else None)),
    )


def narzedzia() -> list:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NARZEDZIE,
            "Zlecenie osoby spoza konta AI, zatwierdzone przez właściciela. Tworzy je tylko OpenKamil.",
            {},
            _wykonaj,
            w_katalogu=True,
            podglad=_podglad,
            wraca=False,
            tylko_karta=True,
            skutek=zgody.Skutek(wybor="to prośba innej osoby, więc zgadzasz się na nią na karcie"),
            dla=lambda p: False,  # cel karty, nie narzędzie modelu
        )
    ]
