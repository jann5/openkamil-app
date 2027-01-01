"""Czego zlecenie z drugiego komputera nie może użyć i które karty są groźne.

Człowiek siedzi przy laptopie, a praca idzie w domu, gdzie przy ekranie może nie być nikogo. Dlatego hasła, tokeny,
konta AI i zgody zostają poza zasięgiem laptopa, a rzeczy trwałe (stałe zadania, podłączenia) ustawia się w domu.
Zgody liczy ten sam mechanizm co zawsze (`zgody.ocen`). Tu jest tylko lista narzędzi i to, czy karta zatwierdzona na
laptopie wymaga jeszcze potwierdzenia systemem (Touch ID, Windows Hello albo hasło komputera)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from openkamil import karta_zbiorcza, pytania, uczenie, zgody
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil import szkice
    from openkamil.narzedzia import Narzedzie, Praca

KLUCZ = "_z_komputera"  # znacznik programu przy karcie; model nie może go podać ani zmienić

_HASLA = (
    "hasła i kody nie są dostępne dla zleceń z drugiego komputera. Jak dalej: zrób resztę, a w odpowiedzi napisz, "
    "do czego człowiek ma się zalogować przy tym komputerze."
)
_ZGODY = (
    "zgody i dostępy zmienia się tylko przy tym komputerze albo z telefonu, nie z drugiego komputera. Jak dalej: "
    "wykonaj samą rzecz, a jej karta pokaże się człowiekowi na obu komputerach."
)
_PODLACZENIA = (
    "konta i podłączenia ustawia się przy tym komputerze, nie z drugiego. Jak dalej: napisz w odpowiedzi, co trzeba "
    "podłączyć, a teraz zrób to inną drogą, jeśli jest."
)
_STALE = tu(
    "zlecenie z drugiego komputera nie zakłada ani nie zmienia stałych zadań i przypomnień. Jak dalej: zrób to raz "
    "teraz, a w odpowiedzi napisz, że stałe zadanie ustawia się w rozmowie z Kamilem na tym komputerze."
)
_PYTANIA = (
    "przy tym komputerze może nikogo nie być. Jak dalej: napisz pytanie w odpowiedzi, a Kamil na drugim komputerze "
    "zapyta człowieka i przyśle dalszy ciąg."
)
_CZLOWIEK = (
    "przy tym komputerze może nikogo nie być. Jak dalej: zrób, co się da, a w odpowiedzi napisz, co człowiek ma "
    "kliknąć przy tym komputerze."
)
_LANCUCH = "zlecenie z drugiego komputera nie idzie dalej na kolejny komputer. Jak dalej: zrób je tutaj."

NIEDOSTEPNE: dict[str, str] = {
    nazwa: powod
    for powod, nazwy in (
        (_HASLA, "przegladarka_wpisz_haslo przegladarka_hasla przegladarka_wpisz_kod przegladarka_zaloguj"),
        (
            _ZGODY,
            "konto_ai_zgoda zgody_lista zgoda_cofnij zgoda_zapisz zadanie_zgoda zadanie_zgoda_karta zgoda_podpowiedz_karta skrzynka_zgoda "
            "szkice_zatwierdz powloka_adresy ekran_popros_o_zgode popros_o_mozliwosc",
        ),
        (
            _PODLACZENIA,
            "aplikacja_podlacz aplikacja_odlacz kalendarz_podlacz kalendarz_odlacz kanal_wiedza_wlacz "
            "przegladarki_dodaj ustawienia_kamila",
        ),
        (
            _STALE,
            "rutyna_zaloz rutyna_zmien rutyna_zaproponuj rutyna_plik_dla_osoby rutyna_wpis zadanie_zrodla "
            "przypomnienie_ustaw przypomnienia_zaproponuj czekaj_na_odpowiedz",
        ),
        (_PYTANIA, "pytania_zadaj pytania_odpowiedz"),
        (_CZLOWIEK, "przegladarka_czekaj_na_czlowieka przegladarka_pokaz_czlowiekowi"),
        (_LANCUCH, "drugi_komputer"),
    )
    for nazwa in nazwy.split()
}

# Narzędzia, które zawsze pokazują kartę, ale tylko coś dodają albo da się to cofnąć. Każde inne narzędzie bez opisu
# działania jest groźne, także to, które dojdzie później: brak na liście kosztuje jeden dotyk, a pomyłka więcej.
ZWYKLE_KARTY = frozenset(
    "obsidian_zapisz obsidian_dopisz wiedza_zmien mac_kalendarz_zmien poczta_podpis zespol_oddaj zespol_zlecenie "
    "zbierz_odpowiedzi tablica_wystaw lista_przypominaj nowa_osoba_wyslij kanal_odpowiedz".split()
)


def niedostepne(p: Praca, n: Narzedzie) -> str | None:
    """Czemu tego narzędzia nie ma w zleceniu z drugiego komputera i co zrobić zamiast; None, gdy jest."""
    return NIEDOSTEPNE.get(n.nazwa) if p.z_komputera is not None else None


def _grozne(n: Narzedzie, d: zgody.Dzialanie | None) -> bool:
    if d is not None and d.rodzaj in zgody.ZAWSZE_PYTAJ:
        return True
    return d is None and n.nazwa not in ZWYKLE_KARTY


def znacznik(n: Narzedzie, d: zgody.Dzialanie | None, laptop: str) -> dict[str, dict]:
    """Dopisek do karty: z którego komputera przyszło zlecenie i czy zgoda na laptopie wymaga potwierdzenia systemem."""
    return {KLUCZ: {"grozna": _grozne(n, d), "laptop": laptop}}


def _znaczniki(sz: szkice.WidokSzkicu) -> list[dict]:
    pozycje = [dict(x.get("argumenty") or {}) for x in karta_zbiorcza.pozycje(sz)] or [dict(sz.argumenty)]
    return [z if isinstance(z := a.get(KLUCZ), dict) else {} for a in pozycje]


def grozna(sz: szkice.WidokSzkicu) -> bool:
    """Karta zbiorcza jest groźna, gdy groźna jest choć jedna jej część. Karta bez dopisku też jest groźna."""
    return any(z.get("grozna") is not False for z in _znaczniki(sz))


def z_laptopa(sz: szkice.WidokSzkicu) -> str | None:
    """Nazwa komputera, z którego przyszło zlecenie; None: karta z pracy na tym komputerze."""
    return next((str(z["laptop"]) for z in _znaczniki(sz) if z.get("laptop")), None)


def wlasne_slowa(slowa: Iterable[str]) -> tuple[str, ...]:
    """Tylko to, co człowiek napisał sam. Tekst złożony przez program (odpowiedzi z karty pytań, „Popraw” na karcie)
    cytuje model albo szkic, więc odpada: w domu nie może udawać słów właściciela. Pierwsza pozycja zostaje, choćby
    pusta: mówi, że zleca właściciel, ale sam nic nie napisał."""
    czyste = ["" if t.startswith(pytania.NAGLOWEK) or uczenie.tresc_uwagi(t) is not None else t.strip() for t in slowa]
    return tuple(t for i, t in enumerate(czyste) if t or i == 0) or ("",)
