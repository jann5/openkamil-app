"""Pytanie, które strona zadaje po zatwierdzonym kliknięciu („Na pewno?”): czy mówi o tym samym co karta.

Człowiek zatwierdził już konkretną rzecz. Gdy strona pyta jeszcze raz dokładnie o nią, Kamil potwierdza to sam i tylko
raz. Gdy mówi o czymś innym albo o czymś więcej, decyduje nowa karta. Zasady są te same dla okienka przeglądarki i dla
okienka narysowanego na stronie.
"""

from __future__ import annotations

import re

from openkamil.przegladarka import strona, zakup

# „Na pewno usunąć wszystkie pliki?” po zgodzie na jeden plik: to większy zakres, więc nowa karta.
WSZYSTKO = re.compile(
    r"(?<!\w)(wszystk\w*|wszelk\w*|cał[aąeyo]\w*|all|every\w*|entire|whole|alle|tous|toutes|todos|tutti)(?!\w)", re.I
)
_PYTANIE = re.compile(r"[^.!?\n]*\?")
_SLOWO = re.compile(r"[^\W\d_]{3,}")
# Słowa, którymi strony pytają o to samo jeszcze raz. Reszta słów pytania ma być na karcie.
_ZWYKLE = frozenset(
    """
    czy pewno napewno pewny pewna pewni jesteś jesteście chcesz chcecie chce chcą chciałbyś chciałabyś potwierdzasz
    potwierdź potwierdzić potwierdzam potwierdzenie zatwierdź zatwierdzić proszę teraz ten tej tego temu tym tych też
    jego jej ich twoje twój twoja twoją twojego twojej swój swoje swoją swojego moje mój moja moją dla oraz albo lub nie
    tak się tylko już jeszcze raz jest będzie będą zostanie zostaną może można mogą tę operacja operacji operację
    operacją akcja akcji akcję czynność czynności stałe zawsze trwale trwałe cofnąć przywrócić odzyskać dało kontynuować
    kontynuujesz ostrzeżenie uwaga anuluj zamknij wybrany wybraną wybrane wybranego element elementu pozycję pozycja
    pozycji jeśli żeby aby wpis wpisu rekord rekordu wiersz wiersza
    are you sure want would like really please confirm the this that these those your with from and for not yes can cannot
    could will was has have been being undone reversed recovered restored action operation proceed continue warning
    attention cancel close now just once more again item selected permanently permanent forever irreversible does
    entry record row
    sind sie sicher möchten wirklich diese diesen dieses dieser ihre ihren wollen soll sollen nicht mehr rückgängig
    gemacht werden kann kannst den die das der dem und endgültig eintrag element datensatz zeile
    êtes vous sûr sûre voulez vraiment cette ces votre vos cet est définitivement action peut être annulée une des les entrée élément ligne enregistrement
    seguro segura que desea quiere este esta estos puede deshacer una los las del para acción entrada elemento registro fila
    sei sicuro sicura vuoi davvero questo questa questi azione può essere annullata della delle gli voce riga
    """.split()
)
# Te same nazwy w liczbie mnogiej to już więcej niż jedna rzecz: „Usunąć wpisy?” po zgodzie na jeden wpis.
_WIELE = frozenset(
    """
    wpisy wpisów wpisami rekordy rekordów rekordami wiersze wierszy wierszami elementy elementów elementami pozycje
    pozycjami entries records rows items elements einträge elemente datensätze zeilen entrées éléments lignes
    enregistrements entradas elementos registros filas voci righe elementi
    """.split()
)
# To, co znika razem z rzeczą, o której mowa. „Wszystkie dane konta” albo „wszystkie dane klientów” to nie to.
_ZAWARTOSC = re.compile(
    r"(?<!\w)(wszystkie|całą|cała|all|the entire|the whole)\s+((jego|jej|its|of its|the)\s+)?"
    r"(dane|zawartość|data|contents?|information|informacje)\s+(?=(zostan|będ|znikn|will|is|are)\w*)",
    re.I,
)
_RZECZ = re.compile(r"^(kont[oa]|account|profil\w*)$", re.I)  # samo słowo jest już osobną rzeczą, nie potwierdzeniem


KROTKIE = 5
_SAMOGLOSKI = "aąeęioóuy"


def pytanie(tekst: str) -> str:
    """Zdania ze znakiem zapytania, a gdy ich nie ma, cały tekst."""
    return " ".join(_PYTANIE.findall(tekst)) or tekst


def _odmiana(a: str, b: str) -> bool:
    """„zamówienie” i „zamówienia”, „plik” i „plików”, „Ewa” i „Ewy”: to samo słowo w innej formie."""
    krotsze, dluzsze = sorted((a, b), key=len)
    wspolne = next((i for i, (x, y) in enumerate(zip(krotsze, dluzsze, strict=False)) if x != y), len(krotsze))
    if wspolne >= max(3, len(dluzsze) - 2):
        return True
    # W krótkim imieniu cała różnica to końcówka: „Ola”, „Oli”, „Olą”. „Ola” i „Olaf” to już dwie osoby.
    rdzen = krotsze.rstrip(_SAMOGLOSKI)
    return len(dluzsze) <= KROTKIE and 2 <= len(rdzen) == wspolne and dluzsze.rstrip(_SAMOGLOSKI) == rdzen


def obce_slowa(tekst: str, znane: str, *, zakup_na_karcie: bool = False) -> list[str]:
    """Słowa z pytania strony, których nie ma na karcie i które nie są zwykłym „czy na pewno”."""
    karta = {s.casefold() for s in _SLOWO.findall(znane)}
    obce = []
    for s in dict.fromkeys(x.casefold() for x in _SLOWO.findall(zakup.bez_kwot(tekst))):
        if s in _ZWYKLE or s in karta or (s not in _WIELE and any(_odmiana(s, k) for k in karta)):
            continue
        if not _RZECZ.match(s) and strona.nazywa_czynnosc(s):
            continue
        if zakup_na_karcie and strona.nazywa_zakup(s):
            continue
        obce.append(s)
    return obce


def _o_tej_rzeczy(tekst: str, znane: str) -> bool:
    """Pytanie samo nazywa rzecz z karty („Usunąć projekt „Alfa”?”), a nie tylko pyta „Na pewno?”."""
    karta = {s.casefold() for s in _SLOWO.findall(znane)}
    slowa = {s.casefold() for s in _SLOWO.findall(tekst)} - _ZWYKLE
    return any(not strona.nazywa_czynnosc(s) and any(_odmiana(s, k) for k in karta) for s in slowa)


def wieksze(tekst: str, znane: str) -> bool:
    """Okienko mówi o wszystkim, a karta nie. „Usunąć projekt „Alfa”? Wszystkie dane zostaną skasowane.” to dalej ta
    jedna rzecz: jej zawartość. „Na pewno? Znikną wszystkie zamówienia.” to już więcej."""
    if WSZYSTKO.search(znane):
        return False
    if _o_tej_rzeczy(pytanie(tekst), znane) and _PYTANIE.search(tekst):
        tekst = _ZAWARTOSC.sub(" ", tekst)
    return bool(WSZYSTKO.search(tekst))


def neutralne(nazwa: str, tekst: str) -> bool:
    """„Tak” pod samym „Na pewno?”: dopytanie o kliknięcie, które otworzyło to okienko."""
    return bool(strona.zgadza_sie(nazwa) and strona.jest_pytaniem(tekst))
