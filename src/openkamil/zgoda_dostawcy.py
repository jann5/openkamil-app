"""Zgoda na pokazanie pracy drugiemu dostawcy AI: druga opinia i obrazy na koncie, na którym Kamil nie pracuje.

Treść zlecenia trafia wtedy do drugiej firmy. Konto zapasowe tego nie obejmuje: człowiek ustawił je na wypadek limitu.
- Prośba wprost w zleceniu („sprawdź to też w ChatGPT”) wystarcza; rozpoznaje ją `druga_opinia.prosba_o`.
  To samo znaczy kliknięta odpowiedź na pytanie Kamila, która nazywa dostawcę, i „też niech sprawdzi” po takiej prośbie.
- Bez niej jedna karta: „Tak, zawsze”, „Tylko teraz”, „Nie”. Zadanie nie czeka, idzie dalej na głównym koncie, a po
  zgodzie wraca do Kamila. Po „Nie” nie pytamy przez `CISZA`.
- „Tak, zawsze” to zwykła zgoda stała (zgody.py) tej osoby na tego dostawcę. Obejmuje obie rzeczy i cofa się w
  ustawieniach, przy koncie zapasowym.
- Pliki idą tylko te, które człowiek zobaczył z nazwy na karcie tego zlecenia (także przy „Tak, zawsze”) albo które
  Kamil wskazał po prośbie wprost. Przy następnym pliku pytamy znowu.
- Stałe zadanie nie ma kogo zapytać: bez zapisanej zgody nic nie wychodzi, a Kamil pisze o tym w wyniku.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import select

from openkamil import powtorki, szkice, zgody
from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.jezyk_okna import polacz, z_przekladem
from openkamil.pamiec import BladPamieci
from openkamil.pomocnicy_pliki import klucz
from openkamil.rutyny import zrodla_wysylki
from openkamil.szkice import WYBOR, Podglad

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

NAZWA = "konto_ai_zgoda"
ZAWSZE, TERAZ = "zawsze", "teraz"
CISZA = timedelta(days=30)  # po „Nie” sami nie pytamy; człowiek może w każdej chwili poprosić własnymi słowami
# Rozmowa w aplikacji nie wraca sama po kliknięciu, tylko z następną wiadomością: „Tylko teraz” obejmuje ją raz.
NASTEPNA = timedelta(hours=1)
UZYTE = "_uzyte"  # w argumentach karty: zlecenie, w którym wykorzystano takie „Tylko teraz”
SAM_NIE_WROCI = "_sam_nie_wroci"  # w argumentach karty: po kliknięciu człowiek musi się odezwać
OPINIA, OBRAZ = "opinia", "obraz"
RODZAJ, PLIKI = "_rodzaj", "_pliki"  # w argumentach karty: co i z jakimi plikami miało tam pójść

FIRMY = {
    "chatgpt": "ChatGPT (OpenAI)",
    "claude": "Claude (Anthropic)",
    "copilot": "GitHub Copilot",
    "gemini": "Gemini (Google)",
    "cursor": "Cursor",
    "grok": "Grok (xAI)",
}
# Strony, na których można z tą firmą rozmawiać: wklejona tam treść to ta sama wysyłka co przez konto.
STRONY = {
    "chatgpt": ("chatgpt.com", "chat.openai.com"),
    "claude": ("claude.ai",),
    "copilot": ("github.com/copilot",),
    "gemini": ("gemini.google.com",),
    "cursor": ("cursor.com",),
    "grok": ("grok.com",),
}
_TYTUL = {
    OPINIA: ("Sprawdzić odpowiedź także w {n}?", "Check this answer in {n} too?"),
    OBRAZ: ("Zrobić obraz w {n}?", "Make the image in {n}?"),
}
_CO = {
    OPINIA: (
        "Pójdzie tam Twoje pytanie, moja odpowiedź i dane potrzebne do jej sprawdzenia.",
        "Your question, my answer and the data needed to check it would go there.",
    ),
    OBRAZ: ("Pójdzie tam opis obrazu.", "The image description would go there."),
}
_PLIKI = ("Pójdą też pliki: {pliki}.", "These files would go too: {pliki}.")
_BEZ_PLIKOW = ("Żaden plik tam nie pójdzie.", "No files would go there.")
_ZAKRES = (
    "„Tak, zawsze” obejmuje sprawdzanie odpowiedzi i obrazy, a o każdy plik i tak zapytam. Cofniesz to w ustawieniach, "
    "przy koncie zapasowym.",
    "“Yes, always” covers checking answers and images, but I will still ask about every file. You can undo it in settings, "
    "next to the backup account.",
)
_WYBORY = (
    ((ZAWSZE, "Tak, zawsze"), (TERAZ, "Tylko teraz")),
    ((ZAWSZE, "Yes, always"), (TERAZ, "Only this time")),
)
_ODMOWA = ("Nie", "No")
_ZAPISANE = {
    ZAWSZE: (
        "Od teraz używam {n} do sprawdzania odpowiedzi i do obrazów bez pytania, a o każdy plik zapytam. Cofniesz to w "
        "ustawieniach, przy koncie zapasowym.",
        "From now on I use {n} to check answers and make images without asking, but I will ask about every file. You can "
        "undo it in settings, next to the backup account.",
    ),
    TERAZ: ("{n} dostanie tylko to jedno zadanie.", "{n} gets this one task only."),
}
_NAPISZ = ("Napisz mi tu „dokończ”, a zrobię to od razu.", "Write “go on” here and I’ll do it right away.")
_PLAN = {
    OPINIA: "wywołaj druga_opinia jeszcze raz i popraw odpowiedź, jeśli uwagi są słuszne",
    OBRAZ: "wywołaj grafika_utworz jeszcze raz z tym samym opisem i oddaj obraz",
}
_BEZ = {
    OPINIA: "Dokończ zlecenie bez tego sprawdzenia i oddaj wynik.",
    OBRAZ: "Dokończ resztę zlecenia bez tego obrazu. Gdy wystarczy wykres, schemat, plakat z tekstem albo prosta ikona, "
    "zrób to od razu sam programem.",
}

_STRONA = "Strona {n} w przeglądarce to ta sama wysyłka, więc tam też nic nie wklejaj."


def nazwa(dostawca: str) -> str:
    return zgody.NAZWY_DOSTAWCOW.get(dostawca, dostawca)


def _dzialanie(kto: str, dostawca: str, tytul: str = "") -> zgody.Dzialanie:
    return zgody.Dzialanie(kto, zgody.DOSTAWCA_AI, (f"ai:{dostawca}",), tytul=tytul)


def _karty(kto: str) -> list[szkice.WidokSzkicu]:
    """Karty z tym pytaniem u tej osoby, od najnowszej."""
    with sesja() as s:
        q = select(Szkic).where(Szkic.kto == kto, Szkic.narzedzie == NAZWA).order_by(Szkic.id.desc()).limit(100)
        return [szkice._widok(w) for w in s.scalars(q)]


def czyja_strona(host: str, sciezka: str = "") -> str | None:
    """Dostawca AI, na którego stronie można z nim rozmawiać pod tym adresem."""
    for d, strony in STRONY.items():
        for s in strony:
            h, _, poczatek = s.partition("/")
            if (host == h or host.endswith(f".{h}")) and f"{sciezka}/".startswith(f"/{poczatek}/" if poczatek else "/"):
                return d
    return None


def _czekajace(karty: list[szkice.WidokSzkicu]) -> list[szkice.WidokSzkicu]:
    return [sz for sz in karty if sz.stan == szkice.CZEKA and sz.utworzono > datetime.now(UTC) - szkice.WAZNOSC]


def _odmowil(karty: list[szkice.WidokSzkicu]) -> bool:
    """Czy ostatnia decyzja na tych kartach to „Nie” sprzed mniej niż `CISZA`."""
    ostatnia = next(
        (sz for sz in karty if sz.stan in (szkice.WYKONANY, szkice.ODRZUCONY) and not sz.zdjal_program), None
    )
    return (
        ostatnia is not None
        and ostatnia.stan == szkice.ODRZUCONY
        and (ostatnia.rozstrzygnieto or ostatnia.utworzono) > datetime.now(UTC) - CISZA
    )


def wstrzymana(p: Praca, dostawca: str) -> str:
    """Dlaczego Kamil nie może teraz sam iść na stronę tej firmy; pusto: może. Gdy człowiek w tej wiadomości sam ją
    nazwał, decyduje on, chyba że karta z pytaniem powstała dopiero przy tej odpowiedzi."""
    karty = [sz for sz in _karty(p.zlecajacy) if sz.argumenty.get("dostawca") == dostawca]
    czekaja = _czekajace(karty)
    if not any(sz.id in p.szkice for sz in czekaja):
        slowa = " ".join(p.slowa).casefold()
        if any(x.casefold() in slowa for x in (nazwa(dostawca), *STRONY[dostawca])):
            return ""
    if czekaja:
        return "karta z pytaniem o zgodę na wysłanie tam pracy czeka na kliknięcie."
    return "człowiek nie zgodził się na wysyłanie tam pracy." if _odmowil(karty) else ""


def _obejmuje(sz: szkice.WidokSzkicu, dostawca: str, rodzaj: str, pliki: tuple[str, ...]) -> bool:
    """Czy karta mówiła o tym wszystkim, co ma teraz pójść. Karta sprzed 22.12.2026 nie zapisała plików."""
    a = sz.argumenty
    if a.get("dostawca") != dostawca or a.get(RODZAJ, rodzaj) != rodzaj:
        return False
    return {klucz(n) for n in pliki} <= {klucz(n) for n in a.get(PLIKI) or ()}


def _z_tego_zlecenia(p: Praca, sz: szkice.WidokSzkicu) -> bool:
    """Czy zgoda kliknięta na tej karcie dotyczy zlecenia `p`."""
    if sz.stan != szkice.WYKONANY:
        return False
    if p.zlecenie and powtorki._ten_sam(powtorki.numer(sz), p.zlecenie):
        return True
    if p.miejsce is not None or sz.watek or p.rutyna is not None or sz.rozstrzygnieto is None:
        return False
    return sz.rozstrzygnieto > datetime.now(UTC) - NASTEPNA and sz.argumenty.get(UZYTE) in (None, p.zlecenie)


def _karta_na(
    p: Praca, karty: list[szkice.WidokSzkicu], dostawca: str, rodzaj: str, pliki: tuple[str, ...]
) -> szkice.WidokSzkicu | None:
    """Kliknięta w tym zleceniu karta, na której było to wszystko. „Tak, zawsze” działa, dopóki nie jest cofnięte."""
    for sz in karty:
        if _obejmuje(sz, dostawca, rodzaj, pliki) and _z_tego_zlecenia(p, sz):
            wybor = sz.argumenty.get(WYBOR)
            if wybor == TERAZ or (wybor == ZAWSZE and zgody.na_dostawce(p.zlecajacy, dostawca) is not None):
                return sz
    return None


def dozwoleni(p: Praca, rodzaj: str, pliki: tuple[str, ...] = ()) -> frozenset[str]:
    """Dostawcy, którym ta osoba pozwoliła kliknięciem pokazać to, co ma teraz pójść (`rodzaj` i nazwy plików). Zgoda na
    stałe wystarcza, gdy nie idzie żaden plik."""
    stali = {d for d in FIRMY if not pliki and zgody.na_dostawce(p.zlecajacy, d) is not None}
    karty = _karty(p.zlecajacy)
    return frozenset(d for d in FIRMY if d in stali or _karta_na(p, karty, d, rodzaj, pliki) is not None)


def wykorzystaj(p: Praca, dostawca: str, tytul: str, rodzaj: str, pliki: tuple[str, ...] = ()) -> None:
    """Praca idzie do tego dostawcy na podstawie kliknięcia: ślad w dzienniku, a „Tylko teraz” z aplikacji się zużywa."""
    if (sz := _karta_na(p, _karty(p.zlecajacy), dostawca, rodzaj, pliki)) is not None:
        szkice.uzupelnij(sz.id, {UZYTE: p.zlecenie})
        return
    if (z := zgody.na_dostawce(p.zlecajacy, dostawca)) is not None:
        decyzja = zgody.Decyzja(True, zgody.BEZ_PYTANIA, f"zgoda stała nr {z.id}", z.id)
        zgody.zapisz_slad(_dzialanie(p.zlecajacy, dostawca, tytul), decyzja)


def jest_czlowiek(p: Praca) -> bool:
    """Czy osoba, która zleca, czeka na odpowiedź w tej rozmowie i może kliknąć kartę. Klik w propozycję pod
    odpowiedzią nie jest jej słowami, ale ona tu jest."""
    from openkamil import nastepny_krok  # tu, bo nastepny_krok sięga po warstwę rozmowy

    if p.rutyna is not None or p.pomocnik or p.przeglad:
        return False
    return any(t.strip() for t in p.slowa) or bool(nastepny_krok.klikniety(p))


def zapytaj(p: Praca, dostawca: str, rodzaj: str, pliki: tuple[str, ...] = ()) -> str:
    """Karta z pytaniem, gdy jest kogo zapytać i jeszcze nie pytaliśmy. Zwraca, co ma teraz zrobić Kamil."""
    n = nazwa(dostawca)
    strona = _STRONA.format(n=n)
    na_stale = bool(pliki) and zgody.na_dostawce(p.zlecajacy, dostawca) is not None  # jest, ale nie obejmuje plików
    if not jest_czlowiek(p):
        czego = (
            f"Zapisana zgoda na {n} nie obejmuje plików"
            if na_stale
            else f"Nie ma zapisanej zgody na wysyłanie pracy do {n}"
        )
        return (
            f"{czego}, a w tym zleceniu nie ma kogo o nią zapytać, więc nic tam "
            f"nie poszło. {strona} {_BEZ[rodzaj]} W wyniku napisz jednym zdaniem, czego bez tej zgody zabrakło."
        )
    karty = [sz for sz in _karty(p.zlecajacy) if sz.argumenty.get("dostawca") == dostawca]
    czekaja = _czekajace(karty)
    if any(_obejmuje(sz, dostawca, rodzaj, pliki) for sz in czekaja):
        return f"Karta z pytaniem o zgodę na {n} już czeka na kliknięcie. Nie pytaj drugi raz. {strona} {_BEZ[rodzaj]}"
    if _odmowil(karty):
        return (
            f"Człowiek nie zgodził się na wysyłanie pracy do {n}. Nie pytaj o to ponownie. {strona} {_BEZ[rodzaj]} Gdy "
            f"sam zapyta, powiedz, że może w każdej chwili poprosić słowami, np. „zrób to w {n}”."
        )
    from openkamil import narzedzia

    en = p.en  # język osoby, która zleca, jak na każdej karcie
    # Karta z tej samej odpowiedzi, której człowiek jeszcze nie widział: jedno pytanie o wszystkie pliki naraz.
    for sz in czekaja:
        if sz.id in p.szkice and _obejmuje(sz, dostawca, rodzaj, ()) and szkice.usun_czekajacy(sz.id):
            p.szkice.remove(sz.id)
            pliki = tuple({klucz(x): x for x in (*(sz.argumenty.get(PLIKI) or ()), *pliki)}.values())
    podglad = szkice.w_obu(lambda e: _podglad(dostawca, rodzaj, pliki, e))
    slad = ":".join((NAZWA, dostawca, rodzaj, *sorted(klucz(x) for x in pliki)))
    argumenty = {
        "dostawca": dostawca,
        RODZAJ: rodzaj,
        PLIKI: [*pliki],
        **powtorki.znacznik(p.zlecenie, slad, p.aplikacja, zrodla_wysylki.zadanie(p)),
    }
    sz = szkice.zapisz(p.gdzie, p.zlecajacy, NAZWA, argumenty, podglad, p.miejsce, en=en)
    plan = _PLAN[rodzaj] + (f". Pliki, na które jest zgoda: {', '.join(pliki)}" if pliki else "")
    _, wroci = narzedzia._na_karte(p, narzedzia._po_nazwie(NAZWA), sz, plan, podglad)
    if not wroci:
        szkice.uzupelnij(sz.id, {SAM_NIE_WROCI: True})
    dalej = "Po zgodzie dostaniesz to zadanie jeszcze raz" if wroci else "Po zgodzie zrobisz to w następnej wiadomości"
    czemu = (
        "zapisane „Tak, zawsze” nie obejmuje plików"
        if na_stale
        else "konto zapasowe jest zgodą tylko na przejęcie pracy po limicie, a podłączenie konta nie jest zgodą"
    )
    return (
        f"Do {n} nic nie poszło: {czemu}. Pod Twoją odpowiedzią stoi karta z pytaniem, więc sam o to nie pytaj i na nią nie czekaj. "
        "Nic się tu nie zepsuło: człowiekowi pisz, że to czeka na jego zgodę, a nie że się nie udało. "
        f"{strona} {_BEZ[rodzaj]} {dalej}."
    )


def _podglad(dostawca: str, rodzaj: str, pliki: tuple[str, ...], en: bool) -> Podglad:
    jakie = _PLIKI[en].format(pliki=", ".join(pliki)) if pliki else _BEZ_PLIKOW[en]
    return Podglad(
        _TYTUL[rodzaj][en].format(n=nazwa(dostawca)),
        f"{_CO[rodzaj][en]} {jakie}\n{_ZAKRES[en]}",
        komu=FIRMY[dostawca],
        wybory=_WYBORY[en],
        odmowa=_ODMOWA[en],
    )


def _wykonaj(p: Praca, a: dict) -> str:
    """Kliknięte „Tak, zawsze” albo „Tylko teraz”. Samo wysłanie robi potem Kamil, gdy wróci do zadania."""
    dostawca, wybor = a["dostawca"], a.get(WYBOR)
    if dostawca not in FIRMY:
        raise BladPamieci("nie znam tego dostawcy AI")
    wybor = wybor if wybor in _ZAPISANE else TERAZ
    if wybor == ZAWSZE:
        opis = f"sprawdzanie odpowiedzi i obrazy w {nazwa(dostawca)} bez pytania, bez plików"
        zgody.udziel(_dzialanie(p.zlecajacy, dostawca), zgody.Przycisk(p.zlecajacy), opis=opis)
    wynik = z_przekladem(*(t.format(n=nazwa(dostawca)) for t in _ZAPISANE[wybor]))
    return polacz(wynik, " ", z_przekladem(*_NAPISZ)) if a.get(SAM_NIE_WROCI) else wynik


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NAZWA,
            "Zgoda człowieka na drugiego dostawcę AI. Kartę tworzy tylko OpenKamil.",
            {"dostawca": ({"type": "string", "enum": list(FIRMY)}, True, "dostawca AI")},
            _wykonaj,
            w_katalogu=True,
            podglad=lambda p, a: _podglad(a["dostawca"], OPINIA, (), False),
            tylko_karta=True,
            skutek=zgody.Skutek(wybor="to pytanie o samą zgodę, więc odpowiadasz na nie na karcie"),
            dla=lambda p: False,  # cel karty, nie narzędzie modelu
        )
    ]
