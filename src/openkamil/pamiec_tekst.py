"""Tekst w pamięci Kamila: polskie słowa w jednej postaci, żeby „fakturę”, „faktury” i „fakturach” były tym samym.

Bez zewnętrznych bibliotek i bez sieci. Lekki stemmer (obcina typowe końcówki) wystarcza do łączenia duplikatów,
rozpoznawania nazw klientów w odmianie („z Hurtowni Demo” → „Hurtownia Demo”) i do wyszukiwania. Gdzie końcówka zmienia
rdzeń („oferta” / „ofercie”), pomagają trójki znaków (`trojki`).
"""

from __future__ import annotations

import difflib
import re
import unicodedata

# Najdłuższe najpierw. Działa na tekście bez ogonków (ą→a, ę→e, ł→l, ó→o…).
_KONCOWKI = tuple(
    sorted(
        set(
            # rzeczowniki i przymiotniki
            "owie ami ach om ow owi em ie ia ii io iu y i a u o e ego emu ymi ich ych imi iego iemu owa owe owy owej "
            "owym owych ej ym im osc osci ania anie aniu eniu enie enia aniem eniem "
            # czasowniki
            "amy acie aja ac ala al alo ali aly emy ecie eja ic ila il imy uje uja ujemy owac owal owala owali ywac "
            "ywal".split()
        ),
        key=len,
        reverse=True,
    )
)
STOP = frozenset(
    "i w we z ze do na o od po za ze sie to jest sa a ale lub oraz czy jak tak dla przez przy u by byl byla bylo "
    "ten ta te tego tej tym ktory ktora ktore co mi mu jej ich go the of and to in on for is are".split()
)
_ZNAKI = str.maketrans({"ł": "l", "Ł": "l"})


def bez_ogonkow(t: str) -> str:
    t = (t or "").translate(_ZNAKI)
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c)).casefold()


def rdzen(slowo: str) -> str:
    """Rdzeń jednego słowa (już bez ogonków, małymi literami)."""
    if slowo.isdigit():
        return slowo
    minimum = 3 if len(slowo) >= 5 else 2
    for k in _KONCOWKI:
        if slowo.endswith(k) and len(slowo) - len(k) >= minimum:
            return slowo[: -len(k)]
    return slowo


def slowa(t: str) -> list[str]:
    return re.findall(r"\w+", bez_ogonkow(t))


def rdzenie(t: str, *, ze_stop: bool = False) -> list[str]:
    """Rdzenie słów w kolejności (z powtórzeniami). Bez słów pomocniczych, chyba że `ze_stop`."""
    return [rdzen(w) for w in slowa(t) if ze_stop or w.isdigit() or (w not in STOP and len(w) > 1)]


def zbior(t: str) -> frozenset[str]:
    return frozenset(rdzenie(t))


def normalny(t: str) -> str:
    """Jedna postać tekstu do porównań: bez ogonków, rdzenie słów, pojedyncze spacje."""
    return " ".join(rdzenie(t))


def duplikat(a: str, b: str) -> bool:
    """Ten sam fakt innymi słowami w tej samej formie gramatycznej („Faktury do Oli.” = „faktury do oli”)."""
    za, zb = zbior(a), zbior(b)
    if {w for w in za if w.isdigit()} != {w for w in zb if w.isdigit()}:
        return False  # inna kwota, data albo liczba to inny fakt („14 dni” ≠ „30 dni”)
    if za and za == zb:
        return True
    na, nb = normalny(a), normalny(b)
    return bool(na) and difflib.SequenceMatcher(a=na, b=nb, autojunk=False).ratio() >= 0.95


def ten_sam(a: str, b: str, wspolny_temat: bool = False) -> bool:
    """`duplikat`, a przy wspólnym temacie także to samo innym zdaniem, z dopiskiem w nawiasie: te same liczby
    i te same słowa poza nawiasami."""
    if duplikat(a, b):
        return True
    bez = [re.sub(r"\([^()]*\)", " ", t) for t in (a, b)]
    return wspolny_temat and duplikat(*bez) and _liczby(a) == _liczby(b)


def _liczby(t: str) -> frozenset[str]:
    return frozenset(w for w in zbior(t) if w.isdigit())


def trojki(t: str) -> frozenset[str]:
    s = f"  {' '.join(slowa(t))} "
    return frozenset(s[i : i + 3] for i in range(len(s) - 2))


def podobienstwo_nazw(a: str, b: str) -> float:
    """0..1: jak bardzo dwie nazwy są tym samym („Hurtownia Demo” / „hurtowni demo” / „Hurt. Demo”)."""
    if normalny(a) == normalny(b):
        return 1.0
    ta, tb = trojki(a), trojki(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def zawiera_nazwe(tekst_rdzenie: list[str], nazwa: str) -> bool:
    """Czy nazwa (w dowolnej odmianie) pada w tekście: ciąg rdzeni nazwy jest kawałkiem ciągu rdzeni tekstu."""
    n = rdzenie(nazwa, ze_stop=True)
    n = [x for x in n if x not in STOP] or n
    if not n:
        return False
    if len(n) == 1 and len(n[0]) < 3:
        return False  # „AB” i podobne skróty łapałyby przypadkowe słowa
    d = len(n)
    return any(tekst_rdzenie[i : i + d] == n for i in range(len(tekst_rdzenie) - d + 1))
