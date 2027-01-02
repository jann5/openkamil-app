"""Wiadomość, w której osoba mówi, o co pytać, a czego nie: zdanie rozumie model i zapisuje je `zgoda_zapisz`.

Program na starcie tylko zauważa, że o tym mowa, i pilnuje kolejności: zanim Kamil cokolwiek zmieni, wyśle albo
uruchomi, raz odsyła model po zapis. Gdy model mimo to nic nie zapisze, program bierze ze słów wyłącznie to, co zgody
zawęża („od teraz pytaj”). Zgody ze słów sam nigdy nie zapisuje. Dopóki takie cofnięcie nie jest zapisane, inne prace
tej osoby pokazują kartę.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import re
import threading
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

from openkamil import decyzje, decyzje_opis, trwala_odmowa, wlasne_slowa, zasada_pytania, zdjecie_zasady, zgody
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.jezyk_okna import dwa, polacz, wersja

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)

NAZWA = "zgoda_zapisz"
_NAJDLUZEJ_S = 1800  # praca, która zniknęła bez końca, nie trzyma kart w nieskończoność

# Mowa o pytaniu. To nie rozstrzyga, co osoba powiedziała, tylko czy zapytać o to model: za szeroko kosztuje jedno
# wywołanie z nic=true, a za wąsko zostają dotychczasowe zasady i karta.
_O_PYTANIU = re.compile(
    r"\bbez\s+(?:mojej\s+)?(?:pyta\w*|zgod\w*|potwierdz\w*|zatwierdz\w*|kart\w*)|\b(?:nie|zawsze|najpierw|od\s+teraz|przed)\b"
    r"[^.!?\n]{0,40}\b(?:pyt|zapyt|dopyt)\w*|\b(?:za)?pytaj(?:cie)?\s+(?:mnie|o|przed|zawsze|najpierw|zanim)\b|"
    r"\bnie\s+(?:musisz|trzeba|potrzebujesz)\b[^.!?\n]{0,30}\b(?:pyta|zgod|potwierdz)\w*|\b(?:cofam|odwołuję|odwoluje)\b|"
    r"\b(?:without|no\s+need|don.?t|do\s+not|never|stop|always|first|before)\b[^.!?\n]{0,40}\b(?:ask|check\s+with\s+me|"
    r"confirm|approv)\w*|\b(?:ask|check\s+with)\s+me\b|\b(?:revoke|withdraw)\b|"
    r"\bohne\s+(?:zu\s+|nachzu|mich\s+zu\s+|rück)?frag\w*|\bfrage?n?\b[^.!?\n]{0,30}\b(?:nicht|mich|vorher|zuerst|erst)\b|"
    r"\b(?:sans|avant\s+de|toujours|ne)\b[^.!?\n]{0,30}\bdemand\w*|\b(?:sin|antes|siempre|no\s+me)\b[^.!?\n]{0,30}\bpregunt\w*",
    re.I,
)
_NA_RAZIE = re.compile(
    r"\b(?:jeszcze|na\s*razie|dopóki|dopoki|póki|nic|niczego|zaczekaj|poczekaj|wstrzymaj|yet|until|till|for\s+now|anything|"
    r"hold\s+off|noch|vorerst|erstmal)\b",
    re.I,
)
_WSTRZYMAJ = re.compile(r"\b(?:hold\s+off|wstrzymaj\s+się|wstrzymaj\s+sie|noch\s+nicht)\b", re.I)

_blokada = threading.Lock()
_cofane: dict[int, tuple[str, float]] = {}  # praca -> (osoba, od kiedy): jej cofnięcie czeka na zapis


def _tresc(tekst: str) -> str:
    return wlasne_slowa.wlasne(tekst)


def zaciska(tekst: str) -> bool:
    """Czy dotychczasowe rozpoznanie widzi tu cofnięcie zgody albo prośbę, żeby pytać."""
    from openkamil.zgoda_dopelnienie import bez_dopowiedzen

    if zdjecie_zasady.zgody(_tresc(tekst)):
        return True  # „zapomnij zasadę, że wysyłasz bez pytania”: to cofnięcie zgody
    tekst = zdjecie_zasady.bez_zdjec(tekst)
    z = zgody.rozpoznaj(bez_dopowiedzen(tekst))
    return (z is not None and z.intencja == zgody.COFNIJ) or bool(zasada_pytania.zasady(_tresc(tekst)))


def to_zgoda(tekst: str) -> bool:
    """Czy dotychczasowe rozpoznanie widzi w tych słowach zgodę („pisz bez pytania, oprócz umów”), a nie cofnięcie."""
    z = zgody.rozpoznaj(tekst)
    return z is not None and z.intencja == zgody.STALA


def o_pytaniu(tekst: str) -> bool:
    """Czy w tych słowach osoby jest mowa o tym, o co pytać albo czego na razie nie robić."""
    if not (t := _tresc(tekst)).strip():
        return zaciska(tekst)
    if zdjecie_zasady.zgody(t):
        return True
    t, tekst = zdjecie_zasady.bez_zdjec(t), zdjecie_zasady.bez_zdjec(tekst)
    if _O_PYTANIU.search(t) or _WSTRZYMAJ.search(t) or trwala_odmowa.jest(t):
        return True
    if _NA_RAZIE.search(t) and wlasne_slowa.zakazuje(t):
        return True
    return zgody.rozpoznaj(tekst) is not None or zgody.nie_pytaj(t) is not None or zaciska(tekst)


def zapisuje(p: Praca) -> bool:
    """Zgodę zmienia tylko osoba, która sama tu pisze: nie gość, nie stałe zadanie i nie jej drugi komputer."""
    if p.obcy or p.z_komputera is not None or p.rutyna is not None:
        return False
    return bool(p.slowa) and not p.przeglad and not p.pomocnik


def trwala(p: Praca, tekst: str | None = None, *, wszystko: bool = False) -> tuple[str, str | None]:
    """„Nie wysyłaj już na ten kanał”: zapisuje program, gdy zna miejsce. Słowa dopisane w trakcie stałego zadania też
    się liczą, bo napisała je jego osoba. Oddaje dopisek dla modelu i resztę wiadomości (None: nic nie zapisano)."""
    t = p.slowa[0] if tekst is None and p.slowa else tekst or ""
    dopisane = p.rutyna is not None and tekst is not None and p.z_komputera is None and not p.obcy
    if p.od_innej or not t.strip() or not (dopisane or zapisuje(p)):
        return "", None
    try:
        nota, reszta = trwala_odmowa.zapisz(p, t, wszystko=wszystko)
    except Exception:  # noqa: BLE001  (zlecenie idzie dalej, a sama praca i tak słucha odmowy)
        log.warning("nie zapisano odmowy na stałe", exc_info=True)
        return "", None
    return nota, reszta if nota else None


def zauwaz(p: Praca, tekst: str | None = None, *, reszta: str | None = None) -> str:
    """Dopisek dla modelu, gdy ta wiadomość mówi o pytaniu. Pusty: nie mówi albo jest już zapisana. `reszta`: co z niej
    zostało, gdy część zapisał już program."""
    t = p.slowa[0] if tekst is None and p.slowa else tekst or ""
    if not t.strip():
        return ""
    if not zapisuje(p):  # tu nikt nie zapisze decyzji osoby, więc zostaje samo zawężenie
        return _zawez(p, t)
    try:
        if not o_pytaniu(t if reszta is None else reszta):
            return _zdejmij(p) if zdjecie_zasady.o_zasadzie(_tresc(t)) else ""
        if _juz_zapisana(p, t):
            return ""
        zaciska_ = zaciska(t)
    except Exception:  # noqa: BLE001  (zlecenie idzie dalej)
        log.warning("nie sprawdzono, czy wiadomość mówi o pytaniu", exc_info=True)
        return ""
    p.o_pytaniu.append(t)
    p.zgody_zapisane = False
    p.odeslane_zgody.discard("start")
    if zaciska_:
        with _blokada:
            _cofane[id(p)] = (p.zlecajacy, time.monotonic())
    return (
        f"\n\n[OpenKamil: w tej wiadomości osoba mówi, o co ją pytać albo czego nie robić. Zacznij od {NAZWA}: zapisz to "
        "jej słowami, każdą rzecz i każdy wyjątek osobno. Zgodę na jedno całe zadanie z listą odbiorców zapisuje "
        "zadanie_zgoda. Gdy to nie jest decyzja o pytaniu, podaj nic=true. Bez zapisu niczego nie obiecuj."
        + (_JAK_ZDJAC if zdjecie_zasady.o_zasadzie(_tresc(t)) else "")
        + _obowiazuje(p)
        + "]"
    )


_JAK_ZDJAC = (
    f" Zasadę, której osoba już nie chce, tylko zdejmij: {NAZWA} z cofnij i jej numerem, powod=odwolanie, a gdy stoi w "
    "pamięci, także pamiec_zmien z pustą treścią. Nowej zasady ani odwrotnej z tych słów nie zapisuj."
)


def _zdejmij(p: Praca) -> str:
    """Osoba tylko zdejmuje zasadę: nie ma czego zapisywać, więc nic tu nie czeka na zapis."""
    return f"\n\n[OpenKamil: osoba chce zapomnieć zasadę.{_JAK_ZDJAC} O to nie pytaj.{_obowiazuje(p)}]"


def _obowiazuje(p: Praca) -> str:
    """Co już jest zapisane: model ma wiedzieć, co się zmieni i jaki numer cofnąć."""
    from openkamil import decyzje_dawne, decyzje_opis, zgoda_zapisz

    klucze = zasada_pytania.klucze(p.zlecajacy)
    wpisy = {zgoda_zapisz._nr(w): w for w in (*decyzje_dawne.widoki(klucze), *decyzje.czynne(klucze))}
    if not wpisy:
        return ""
    lista = "; ".join(f"{nr}: {decyzje_opis.opis(w)}" for nr, w in list(wpisy.items())[-10:])
    return f" Teraz obowiązuje: {lista}{'; i inne (zgody_lista)' if len(wpisy) > 10 else ''}."


def _klucz(p: Praca, tekst: str) -> str:
    skrot = hashlib.sha256(f"{p.zlecajacy}|{_slowa(tekst)}".encode()).hexdigest()[:40]
    return f"pytanie_kiedy:{skrot}"


def _juz_zapisana(p: Praca, tekst: str) -> bool:
    """Praca wznowiona po karcie albo po restarcie niesie tę samą wiadomość: drugi raz jej nie zapisujemy. Nie wie też,
    kiedy padły te słowa, a zgoda ze starszych słów niż późniejsze „pytaj mnie” nie może powstać, więc pierwsza praca
    zostawia ich czas."""
    with sesja() as s:
        m = s.get(Meta, _klucz(p, tekst))
        czas, _, gotowe = m.wartosc.partition("|") if m is not None else ("", "", "")
        dawniej = datetime.fromisoformat(czas) if czas else None
        if tekst != p.slowa[0]:
            return False
        if p.napisano is None:
            p.napisano = dawniej
        elif dawniej != p.napisano:
            s.merge(Meta(klucz=_klucz(p, tekst), wartosc=p.napisano.isoformat()))
            return False
        return bool(gotowe)


def _gotowe(p: Praca, teksty: list[str]) -> None:
    kiedy = (p.napisano or p.start).isoformat()
    with contextlib.suppress(Exception), sesja() as s:
        for t in dict.fromkeys(teksty):
            s.merge(Meta(klucz=_klucz(p, t), wartosc=f"{kiedy}|gotowe"))


def _slowa(t: str) -> str:
    return " ".join(re.findall(r"\w+", str(t or "").casefold()))


def zapisano(p: Praca) -> None:
    _gotowe(p, p.o_pytaniu)
    p.o_pytaniu.clear()
    p.zgody_zapisane = True
    _puszcz(p)


def _puszcz(p: Praca) -> None:
    with _blokada:
        _cofane.pop(id(p), None)


def pytac(p: Praca) -> bool:
    """Czy w tej pracy każda wysyłka czeka na kartę: osoba tak napisała albo właśnie cofa zgodę w innej rozmowie."""
    if p.pytaj_teraz:
        return True
    if not _cofane:
        return False
    teraz = time.monotonic()
    with _blokada:
        inne = {k for nr, (k, od) in _cofane.items() if nr != id(p) and teraz - od < _NAJDLUZEJ_S}
    return bool(inne) and bool(inne & set(zasada_pytania.klucze(p.zlecajacy)))


def przed_krokiem(p: Praca, n: Narzedzie, a: Any) -> str | None:
    """Zanim cokolwiek się zmieni: raz odsyła model po zapis. Potem zostaje samo zawężenie, bez zgody ze wzorów."""
    if not p.o_pytaniu:
        return None
    if n.nazwa in zasada_pytania.ZAPIS_ZGODY:
        if n.nazwa != NAZWA:  # zapis na całe zadanie i cofnięcie po numerze: reszta wiadomości działa jak dotąd
            if any(to_zgoda(t) for t in p.o_pytaniu):
                p.pytaj_teraz = False  # osoba rozstrzygnęła w trakcie pracy
            zawez_reszte(p)
            zapisano(p)
        return None
    if not _cos_robi(n, a):
        return None
    if "start" not in p.odeslane_zgody:
        p.odeslane_zgody.add("start")
        if p.uzyte and p.uzyte[-1] == n.nazwa:
            p.uzyte.pop()  # nic nie zrobiło
        return (
            f"Nic jeszcze nie zrobiono. Osoba napisała: „{' '.join(p.o_pytaniu[-1].split())[:300]}”. Najpierw zapisz "
            f"narzędziem {NAZWA}, o co masz pytać albo czego nie robić (gdy to nie o tym, nic=true), a potem wywołaj to "
            "samo jeszcze raz."
        )
    zawez_reszte(p)
    zapisano(p)
    return None


def _cos_robi(n: Narzedzie, a: Any) -> bool:
    if n.nazwa in decyzje.NARZEDZIA_POLECEN:
        return True
    if n.podglad is None:
        return n.zapisuje
    try:
        return n.bez_karty is None or not n.bez_karty(a if isinstance(a, dict) else {})
    except Exception:  # noqa: BLE001  (błędne argumenty odrzuci zwykła droga)
        return True


def zawez_reszte(p: Praca) -> str:
    """Z niezapisanych słów bierze to, co zawęża zgody. Oddaje dopisek o tym, co się zmieniło."""
    teksty, p.o_pytaniu = list(p.o_pytaniu), []
    try:
        _gotowe(p, teksty)
        return "".join(_zawez(p, t) for t in teksty)
    finally:
        _puszcz(p)


def _zawez(p: Praca, t: str) -> str:
    from openkamil import narzedzia

    if not zaciska(t):
        return trwala(p, t, wszystko=True)[0]
    p.sprawa_cofnieta = False
    cofniete = narzedzia._cofnij_slowami(p, t)
    for opis in zdjecie_zasady.zdjete_zgody(_tresc(t)):  # „zapomnij zasadę, że publikujesz na #social bez pytania”
        cofam = f"Cofam zgodę na: {opis}"
        zdjete = _zdejmij_zgody(p, t) + narzedzia._cofnij_slowami(p, cofam)
        cofniete += zdjete or zasada_pytania.ze_slow(p, cofam)  # żadna nie pasuje: lepiej zapytać niż przeoczyć
    return cofniete + zasada_pytania.ze_slow(p, t, razem=bool(cofniete))


def _zdejmij_zgody(p: Praca, t: str) -> str:
    """Kończy zgody, które osoba opisała w „zapomnij zasadę…”. To tylko zawęża, więc nie czeka na kartę."""
    moje = decyzje.czynne(zasada_pytania.klucze(p.zlecajacy))
    te = [w for w in moje if w.decyzja == decyzje.NIE_PYTAJ and zdjecie_zasady.kaze(wlasne_slowa.wlasne(t), [w])]
    opisy = [
        str(decyzje_opis.opis(w))
        for w in te
        if decyzje.cofnij(w.id, p.zlecajacy, decyzje.ODWOLANIE, t[:300], sama=True) is not None
    ]
    if not opisy:
        return ""
    return f"\n\n[OpenKamil: już nie obowiązuje: {'; '.join(opisy)}. To już zrobione. Powiedz to jednym zdaniem.]"


def po_odpowiedzi(p: Praca | None, odpowiedz: str) -> str:
    """Model skończył, a nie zapisał: program zawęża, co umie, i sam mówi osobie, co od teraz obowiązuje."""
    if p is None or not p.o_pytaniu:
        return ""
    try:
        dotad, prosby = len(p.cofniete_zgody), set(p.zapisane_prosby)
        zawez_reszte(p)
        opisy = [*p.cofniete_zgody[dotad:]]
        opisy += [str(z.opis) for z in zasada_pytania.lista(p.zlecajacy) if z.id in p.zapisane_prosby - prosby]
    except Exception:  # noqa: BLE001  (odpowiedź jest ważniejsza niż dopisek)
        log.warning("nie dokończono zapisu prośby o pytanie", exc_info=True)
        return ""
    if not opisy:
        return ""
    return str(wersja(polacz(dwa("Od teraz najpierw o to pytam:"), *(f"\n• {x}" for x in dict.fromkeys(opisy))), p.en))


def koniec(p: Praca) -> None:
    """Praca przerwana, zanim model cokolwiek zapisał: cofnięcie i tak ma zadziałać."""
    try:
        if p.o_pytaniu:
            zawez_reszte(p)
    except Exception:  # noqa: BLE001
        log.warning("nie zapisano cofnięcia po przerwanej pracy", exc_info=True)
    finally:
        _puszcz(p)
