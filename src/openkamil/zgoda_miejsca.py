"""Miejsce z decyzji osoby zamienione na coś, co istnieje: kanał, człowiek, adres, folder, kalendarz, strona, program.

Model podaje nazwę tak, jak napisała ją osoba, i identyfikator, który odczytał. Program sprawdza, że nazwa stoi w jej
słowach i że identyfikator naprawdę do tej nazwy należy. „Nie pytaj” bez pewnego miejsca nie powstaje. „Pytaj” i zakaz
wolno zapisać po samej nazwie, bo mogą tylko dołożyć pytanie.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from openkamil import (
    decyzje,
    pamiec_tekst,
    sciezki,
    szkice,
    wlasne_slowa,
    zakres_gdzie,
    zakres_strona,
    zgoda_zasieg,
    zgody,
)
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

KANAL, OSOBA, MAIL, STRONA, FOLDER = "kanal", "osoba", "mail", "strona", "folder"
KALENDARZ, NOTATKI, APLIKACJA, PROGRAM, TUTAJ = "kalendarz", "notatki", "aplikacja", "program", "tutaj"
RODZAJE = (KANAL, OSOBA, MAIL, STRONA, FOLDER, KALENDARZ, NOTATKI, APLIKACJA, PROGRAM, TUTAJ)
_KLASA = {
    MAIL: "mail:",
    STRONA: decyzje.STRONA,
    FOLDER: decyzje.PLIK,
    KALENDARZ: decyzje.KALENDARZ,
    NOTATKI: decyzje.NOTATKA,
    APLIKACJA: decyzje.APLIKACJA,
    PROGRAM: "program:",
}
_SLOWEM = {
    KANAL: zgoda_zasieg.KANAL,
    OSOBA: zgoda_zasieg.OSOBA,
    MAIL: zgoda_zasieg.OSOBA,
    FOLDER: zgoda_zasieg.FOLDER,
    KALENDARZ: zgoda_zasieg.KALENDARZ,
    PROGRAM: zgoda_zasieg.PROGRAM,
    APLIKACJA: zgoda_zasieg.PROGRAM,
}
_ADRES = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_DOMENA = re.compile(r"@?([\w-]+(?:\.[\w-]+)+)$")
_WZMIANKA = re.compile(r"<([#@])([A-Z0-9]+)(?:\|([^>]*))?>$")
_NUMER = re.compile(r"[UWCDG][A-Z0-9]{6,}$")


@dataclass(frozen=True)
class Miejsce:
    klucz: str
    nazwa: str = ""
    granice: dict[str, Any] = field(default_factory=dict)  # „slowa”: miejsce znane tylko z nazwy

    @property
    def klasa(self) -> bool:
        """Cały rodzaj miejsc („wszystkie kanały”), a nie jedno z nich."""
        return self.klucz.endswith((":", ":#", ":@")) or self.klucz == decyzje.WSZEDZIE


WSZEDZIE = Miejsce(decyzje.WSZEDZIE)


def _jest(slowa: str, nazwa: str) -> bool:
    nazwa = nazwa.strip("#@ ").casefold()
    if not nazwa:
        return False
    if re.search(rf"(?<![\w-]){re.escape(nazwa)}(?![\w-])", slowa.casefold()):
        return True
    return pamiec_tekst.zawiera_nazwe(pamiec_tekst.rdzenie(slowa), nazwa)


def ustal(p: Praca, m: Any, slowa: str, decyzja: str) -> Miejsce:
    """`slowa`: wiadomość osoby (przy odpowiedzi na pytanie Kamila razem z tym pytaniem)."""
    m = m if isinstance(m, dict) else {"nazwa": m}
    rodzaj = str(m.get("rodzaj") or "")
    nazwa, id_ = (" ".join(str(m.get(k) or "").split()) for k in ("nazwa", "id"))
    if rodzaj not in RODZAJE:
        raise BladPamieci(f"gdzie: rodzaj musi być jednym z: {', '.join(RODZAJE)}")
    if rodzaj == TUTAJ:
        return _tutaj(p)
    if not nazwa and not id_:
        return Miejsce(_klasa(p, rodzaj))
    nazwa = nazwa or id_
    w = _WZMIANKA.match(nazwa)
    if w is not None:  # wybrane z listy w komunikatorze: numer jest w samych słowach osoby
        id_, nazwa = w[2], w[1] + (w[3] or w[2])
        znane = w[2] in slowa
    else:
        znane = _jest(slowa, nazwa) or (rodzaj == STRONA and _strona(nazwa, slowa) != "")
    if not znane and decyzja == decyzje.PYTAJ and (z_karty := _z_karty(p, nazwa, id_)):
        slowa, znane = f"{slowa}\n{z_karty}", True
    if not znane:
        raise BladPamieci(
            f"gdzie: osoba nie napisała „{nazwa}”. W polu nazwa podaj samą nazwę miejsca z jej słów. Gdy żadnego nie "
            "nazwała, zostaw gdzie puste"
        )
    try:
        return _konkretne(p, rodzaj, nazwa, id_, slowa)
    except BladPamieci:
        if decyzja == decyzje.NIE_PYTAJ or rodzaj not in _SLOWEM:
            raise
    sama = nazwa.strip("#@ ").casefold()  # „pytaj” po samej nazwie: dokłada pytanie także tam, gdzie nie widać miejsca
    return Miejsce(_SLOWEM[rodzaj] + sama, nazwa, {"slowa": [_SLOWEM[rodzaj] + sama]})


def _z_karty(p: Praca, nazwa: str, id_: str) -> str:
    """„Nie, zawsze pytaj” pod kartą mówi o miejscu z tej karty. Tylko przy prośbie „pytaj”: zgoda musi je nazwać sama."""
    if p.miejsce is None or p.miejsce.watek is None:
        return ""
    sz = szkice.ostatni_w_watku(p.zlecajacy, p.miejsce, zgody._teraz() - timedelta(days=1))
    if sz is None:
        return ""
    na_karcie = "\n".join((sz.tytul, sz.podglad, sz.dokad or "", json.dumps(sz.argumenty, ensure_ascii=False)))
    return f"{nazwa} {id_}".strip() if _jest(na_karcie, nazwa) or (id_ and _jest(na_karcie, id_)) else ""


def _tutaj(p: Praca) -> Miejsce:
    m = p.miejsce
    if m is None:
        raise BladPamieci("gdzie: ta rozmowa nie jest na żadnym kanale, więc nie ma tu miejsca „tutaj”")
    klucz = f"{m.kanal}:{m.zespol}:{m.rozmowa}"
    return Miejsce(klucz, _nazwa_kanalu(p, m.rozmowa))


def _komunikator(p: Praca) -> tuple[str, str]:
    if p.miejsce is not None and p.miejsce.kanal != "aplikacja":
        return p.miejsce.kanal, p.miejsce.zespol
    from openkamil import narzedzia

    return "slack", narzedzia._tozsamosc(p, "slack")[0]  # z okna i telefonu: ten sam Slack, do którego pójdzie wpis


def _klasa(p: Praca, rodzaj: str) -> str:
    if rodzaj in (KANAL, OSOBA):
        return ":".join((*_komunikator(p), "#" if rodzaj == KANAL else "@"))
    return _KLASA[rodzaj]


def _kanaly(p: Praca) -> list[dict]:
    from openkamil.kanaly import slack_wpis

    komunikator, zespol = _komunikator(p)
    return slack_wpis.kanaly_kamila(zespol) if komunikator == "slack" else []


def _nazwa_kanalu(p: Praca, id_: str) -> str:
    nazwa = next((str(k["name"]) for k in _kanaly(p) if k.get("id") == id_), "")
    return f"#{nazwa.lstrip('#')}" if nazwa else ""


def _konkretne(p: Praca, rodzaj: str, nazwa: str, id_: str, slowa: str) -> Miejsce:
    if rodzaj == KANAL:
        return _kanal(p, nazwa, id_)
    if rodzaj == OSOBA:
        return _osoba(p, nazwa, id_, slowa)
    if rodzaj == MAIL:
        return _mail(nazwa, id_, slowa)
    if rodzaj == STRONA:
        return _na_stronie(nazwa, id_, slowa)
    if rodzaj == FOLDER or (rodzaj == NOTATKI and (sciezki.pelna(id_) or id_.startswith("~"))):
        sciezka = zakres_gdzie._sprawdz(p, nazwa, id_ or nazwa, (slowa,))
        if not sciezki.pelna(sciezka):
            raise BladPamieci(f"gdzie: podaj w id pełną ścieżkę folderu „{nazwa}” (znajdziesz ją narzędziem dysku)")
        return Miejsce(decyzje.PLIK + sciezka, nazwa)
    if rodzaj == NOTATKI:
        return Miejsce(decyzje.NOTATKA + zakres_gdzie._sprawdz(p, nazwa, id_ or nazwa, (slowa,)), nazwa)
    if rodzaj == KALENDARZ:
        if id_ and not zakres_gdzie._tak_sie_nazywa(nazwa, id_):
            raise BladPamieci(f"gdzie: „{id_}” to nie kalendarz „{nazwa}”. W id podaj jego nazwę z listy kalendarzy")
        return Miejsce(decyzje.KALENDARZ + (id_ or nazwa), nazwa)
    if rodzaj == PROGRAM:
        return Miejsce(f"program:{nazwa}", nazwa)
    return _w_aplikacji(p, nazwa, id_, slowa)


def _kanal(p: Praca, nazwa: str, id_: str) -> Miejsce:
    komunikator, zespol = _komunikator(p)
    sama = nazwa.lstrip("#").casefold()
    for k in _kanaly(p):
        if str(k.get("name", "")).casefold() == sama or (id_ and k.get("id") == id_ == sama.upper()):
            return Miejsce(f"{komunikator}:{zespol}:{k['id']}", f"#{str(k['name']).lstrip('#')}")
    m = p.miejsce
    if (
        m is not None
        and _NUMER.match(id_)
        and (id_ == m.rozmowa or p.widziane is not None and p.widziane.jest(id_, sama))
    ):
        return Miejsce(f"{komunikator}:{zespol}:{id_}", nazwa)
    if komunikator != "slack" and id_ and p.widziane is not None and p.widziane.jest(id_, sama):
        return Miejsce(f"{komunikator}:{zespol}:{id_}", nazwa)
    raise BladPamieci(
        f"gdzie: nie ma kanału „{nazwa}”, na którym jestem. Sprawdź nazwę na liście kanałów albo zapytaj osobę raz"
    )


def _osoba(p: Praca, nazwa: str, id_: str, slowa: str) -> Miejsce:
    from openkamil.kanaly import slack_wpis

    komunikator, zespol = _komunikator(p)
    if id_ and id_ in slowa and _NUMER.match(id_):
        return Miejsce(f"{komunikator}:{zespol}:{id_}", nazwa)
    if komunikator == "slack":
        if (kto := slack_wpis.osoba_po_imieniu(p.zlecajacy, f"@{nazwa.lstrip('@')}")) is not None:
            return Miejsce(f"{komunikator}:{zespol}:{kto}", f"@{nazwa.lstrip('@')}")
    elif id_ and p.widziane is not None and p.widziane.jest(id_, nazwa):
        return Miejsce(f"{komunikator}:{zespol}:{id_}", nazwa)
    raise BladPamieci(
        f"gdzie: nie wiem, kto to „{nazwa}”. Podaj osobę z listy ludzi w komunikatorze albo mail z adresem"
    )


def _ten_adres(nazwa: str, adres: str) -> bool:
    """„Do recepcji” i recepcja@…, „Ali” i ala.nowak@…, „Nowak” i anowak@…: ta sama nazwa, najwyżej w innej odmianie."""
    czlony = zgoda_zasieg._slowa_bez_ogonkow(adres.rsplit(".", 1)[0].replace("@", " "))
    return any(
        x == n
        or (len(x) > 2 and (n.startswith(x) or n in (x[:-1], x[:-2]) or x[:-1] in (n[:-1], n[:-2])))
        or (len(n) > 3 and x.endswith(n))
        for n in zgoda_zasieg._slowa_bez_ogonkow(nazwa)
        if len(n) > 1
        for x in czlony
    )


def _mail(nazwa: str, id_: str, slowa: str) -> Miejsce:
    adres = _ADRES.search(id_) or _ADRES.search(nazwa)
    if adres is not None:
        a = adres[0].casefold()
        # Osoba podała sam adres albo imię, a adres znalazł Kamil: imię musi do niego pasować.
        if wlasne_slowa.jest_adres((slowa,), a) or _ten_adres(nazwa, a):
            return Miejsce(f"mail:{a}", a if a == nazwa.casefold() else f"{nazwa} ({a})")
        raise BladPamieci(f"gdzie: {a} nie wygląda na adres osoby „{nazwa}”. Podaj adres tej osoby")
    if (d := _DOMENA.match(id_ or nazwa)) is not None:
        return Miejsce(f"mail:@{d[1].casefold()}", f"@{d[1].casefold()}")
    raise BladPamieci(f"gdzie: podaj w id adres mailowy osoby „{nazwa}”")


def _strona(t: str, slowa: str) -> str:
    return next((s for s in zakres_strona.z_tekstu(t) if zakres_strona.w_slowach((slowa,), s)), "")


def _na_stronie(nazwa: str, id_: str, slowa: str) -> Miejsce:
    if s := _strona(nazwa, slowa) or _strona(id_, slowa):
        return Miejsce(s, s.removeprefix(decyzje.STRONA))
    for s in zakres_strona.z_tekstu(id_):  # „na Allegro”: nazwa ze słów osoby jest nazwą tej domeny
        host = s.removeprefix(decyzje.STRONA).split("/")[0]
        if "".join(re.findall(r"\w+", nazwa.casefold())) in [x.replace("-", "") for x in host.split(".")[:-1]]:
            return Miejsce(decyzje.STRONA + host, host)
    raise BladPamieci(f"gdzie: podaj w id adres strony „{nazwa}”, tak jak w przeglądarce")


def _w_aplikacji(p: Praca, nazwa: str, id_: str, slowa: str) -> Miejsce:
    """Id to nazwa aplikacji („notion”) albo aplikacja i miejsce w niej („notion/numer strony”)."""
    apka, _, reszta = (id_ or nazwa).partition("/")
    if reszta:
        if p.widziane is None or not p.widziane.jest(reszta, nazwa):
            raise BladPamieci(f"gdzie: nie widzę, że {reszta} to „{nazwa}”. Odczytaj najpierw to miejsce")
    elif not _jest(slowa, apka):
        raise BladPamieci(f"gdzie: osoba nie napisała o aplikacji „{apka}”")
    return Miejsce(f"{decyzje.APLIKACJA}{apka}{'/' if reszta else ''}{reszta}", nazwa)


def pominiete(cytat: str, miejsca: list[Miejsce]) -> list[str]:
    """Miejsca, które osoba nazwała w cytacie, a których nie ma na liście."""
    if any(not m.klasa for m in miejsca):
        return []
    znane = " ".join(f"{m.nazwa} {m.klucz}" for m in miejsca).casefold()
    return [x for x in zgoda_zasieg.miejsca(cytat) if x.lstrip("#@").rpartition(":")[2] not in znane]


__all__ = ["RODZAJE", "TUTAJ", "WSZEDZIE", "Miejsce", "pominiete", "ustal"]
