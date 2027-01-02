"""Prośby Kamila o pomoc człowieka („wymaga uwagi”): logowanie, kod z SMS-a, test „nie jestem robotem”, passkey…

Kamil prosi narzędziem przegladarka_pokaz_czlowiekowi. Aplikacja zaczyna wtedy przejęcie okna (most przeglądarki): pasek
okna mówi człowiekowi, czemu Kamil prosi, a do końca przejęcia Kamil nie klika i nie pisze na tej karcie. Gdy zlecenie
skończy się, a prośba dalej czeka, pod odpowiedzią na czacie jest karta „Wymaga uwagi” z przyciskami „Przejmij
przeglądarkę” (podgląd karty na żywo, przegladarka/na_zywo.py), Gotowe i Anuluj. „Gotowe” (na czacie, w podglądzie albo
w pasku okna) wznawia pracę w tym samym wątku: Kamil dostaje zlecenie „człowiek skończył, dokończ”. Rozstrzyga tylko
osoba, która zleciła zadanie.

Ta sama karta służy też prośbie o możliwość (narzędzie popros_o_mozliwosc): Kamilowi brakuje podłączenia albo
udostępnienia (poczta, foldery, Notion…), więc mówi człowiekowi, co kliknąć. Taka prośba nie ma okna przeglądarki ani
przycisku „Przejmij przeglądarkę”; „Gotowe” wznawia pracę tak samo, a Kamil najpierw sprawdza, czy możliwość już jest.
Gdy wiadomo, której usługi brakuje (`usluga`, polaczenia.py), karta ma przycisk „Połącz…”, a po podłączeniu prośba
zamyka się sama i Kamil wraca do zadania bez klikania „Gotowe”.
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from openkamil.rozmowa.model import Miejsce

log = logging.getLogger(__name__)

CZEKA, ZROBIONE, ANULOWANE, WYGASLO = "czeka", "zrobione", "anulowane", "wygaslo"
POWODY = {
    "logowanie": "zaloguj się na stronie",
    "kod_sms": "wpisz kod z SMS-a albo e-maila",
    "captcha": "rozwiąż test „nie jestem robotem”",
    "passkey": "potwierdź kluczem dostępu (passkey) albo w telefonie",
    "platnosc": "potwierdź płatność",
    "logowanie_zablokowane": "zaloguj się w osobnym oknie (strona nie pozwala zalogować się w zwykłym)",
    "pobranie": "pomóż pobrać plik z tej strony",
    "uprawnienie": "zdecyduj, czy ta strona może użyć mikrofonu, kamery, schowka albo położenia",
    "http": "wpisz login i hasło w okienku strony",
    "inne": "pomóż na stronie",
}
MOZLIWOSC = "mozliwosc"  # prośba o włączenie możliwości (bez przeglądarki); nie jest powodem narzędzi przeglądarki
STAN_PO_LUDZKU = {ZROBIONE: "Gotowe", ANULOWANE: "Anulowano", WYGASLO: "Wygasło (minęło 10 minut)"}
ODSTEP_S = 2.0  # jak często pytamy most o stan przejęć, gdy któreś ma kartę na czacie
ODSTEP_USLUG_S = 10.0  # to samo, gdy czekają już tylko starsze prośby o podłączenie usługi
SWIEZA_S = 15 * 60  # tyle od prośby człowiek zwykle właśnie coś podłącza
NIE_MA = "Ta prośba już nie działa. Jeśli to już zrobione, napisz mi „gotowe” w tym wątku, a dokończę zadanie."
TRZYMAMY_S = 7 * 24 * 3600  # prośba o możliwość czeka tyle, co karta zgody i karta pytań
WAZNOSC_S = 15 * 60  # most kończy przejęcie po 10 minutach; tu sprzątamy z zapasem


@dataclass
class Prosba:
    id: str  # losowe id przejęcia w moście („j” i 12 znaków), inne po każdym uruchomieniu
    powod: str
    opis: str
    strona: str  # host karty
    kto: str  # kto zlecił („slack:T1:U1”); tylko on rozstrzyga na czacie
    osoba: str  # osoba z miejsca zlecenia (ta sama zasada co przy szkicach)
    utworzono: float
    stan: str = CZEKA
    rozstrzygnal: str | None = None
    przegladarka: str = ""  # nazwa przeglądarki Kamila, gdy jest ich kilka („Firma B”)
    barwa: str = ""  # jej kolor (#rrggbb): ta sama kropka w pasku okna, na kafelku i w podglądzie
    en: bool = False  # karta po angielsku: język osoby, która zlecała
    # Ustawia warstwa rozmowy, gdy prośba ma kartę na czacie:
    miejsce: Miejsce | None = None
    zadanie: str = ""
    slowa: str | None = None  # co z `zadanie` napisał sam człowiek (stałe zadanie układa często Kamil); None: całość
    wiadomosc: str | None = None  # karta na czacie (w Slacku ts wiadomości)
    wznow: Callable[[Prosba], None] | None = None  # „Gotowe”: Kamil dokańcza zadanie w wątku
    odswiez: Callable[[Prosba], None] | None = None  # karta na czacie traci przyciski i pokazuje wynik
    zapis: Callable[[], None] | None = None  # stan karty przy zleceniu, żeby przetrwała restart (karty_po_restarcie.py)
    usluga: str = ""  # czego brakuje (polaczenia.py: „poczta”, „notion”, „aplikacja:<id>”): karta ma „Połącz…”
    bylo: tuple[str, ...] = ()  # co było podłączone w chwili prośby; coś nowego = człowiek właśnie podłączył
    czego: str = ""  # usługa albo narzędzie: po „Gotowe” sprawdzamy, czy już jest (także gdy karta nie ma „Połącz…”)
    rozmowa: str = ""  # rozmowa z okna aplikacji albo telefonu, z której jest prośba (bez karty na czacie)
    zalogowany: bool = False  # zamknęła się sama po zalogowaniu z telefonu, bez „Gotowe”
    podlaczona: bool = False  # zamknęła się sama po podłączeniu, bez „Gotowe”
    odebrana: bool = False  # ktoś już wraca do zadania (serwer albo jedno z okien): nikt nie zacznie go drugi raz
    # Po restarcie komunikator łączy się po starcie: do tej chwili nie ma jak wrócić do zadania.
    mozna_wznowic: Callable[[], bool] | None = None

    @property
    def z_przegladarki(self) -> bool:
        """Prośba z okna przeglądarki Kamila (przejęcie w moście); prośba o możliwość go nie ma."""
        return self.powod != MOZLIWOSC

    @property
    def tytul(self) -> str:
        if not self.z_przegladarki:
            # Bez słów modelu zostaje nazwa narzędzia („notatki_czytaj”): to nie jest nic dla człowieka.
            co = "" if "_" in self.strona else self.strona
            return f"Kamil potrzebuje: {co}" if co else "Kamil potrzebuje Twojej pomocy"
        co = POWODY.get(self.powod, POWODY["inne"])
        gdzie = ", ".join(x for x in (self.strona, self.przegladarka and f"przeglądarka „{self.przegladarka}”") if x)
        return f"Kamil prosi: {co}" + (f" ({gdzie})" if gdzie else "")


@dataclass(frozen=True)
class Wynik:
    ok: bool
    tekst: str
    prosba: Prosba | None = None


_prosby: dict[str, Prosba] = {}
_blokada = threading.Lock()
_przebieg = threading.Lock()  # pętla i strona „Połącz…” sprawdzają usługi po kolei
_watek: threading.Thread | None = None
# Most przeglądarki: (id) -> stan przejęcia („czeka”, „zrobione”, „anulowane”, „wygaslo”, „nie_ma”) i (id, stan) -> None.
_stan_mostu: Callable[[str], str] | None = None
_koniec_mostu: Callable[[str, str], None] | None = None


def ustaw_most(stan: Callable[[str], str], koniec: Callable[[str, str], None]) -> None:
    """Narzędzia przeglądarki podają, jak pytać most o przejęcia (testy podstawiają własne)."""
    global _stan_mostu, _koniec_mostu
    _stan_mostu, _koniec_mostu = stan, koniec


def zapisz(
    id_: str,
    powod: str,
    opis: str,
    strona: str,
    kto: str,
    osoba: str,
    przegladarka: str = "",
    barwa: str = "",
    en: bool = False,
) -> Prosba:
    with _blokada:
        _sprzataj()
        p = _prosby.get(id_)
        if p is not None and p.stan == CZEKA:  # ta sama karta, nowa prośba: most zostawia jedno przejęcie
            p.powod, p.opis, p.strona, p.przegladarka, p.barwa, p.en = powod, opis, strona, przegladarka, barwa, en
            if p.miejsce is None:
                p.wznow = None  # pyta nowa praca: sama doczeka końca albo podłączy się na nowo
            return p
        p = Prosba(id_, powod, opis, strona, kto, osoba, time.time(), przegladarka=przegladarka, barwa=barwa, en=en)
        _prosby[id_] = p
        return p


def mozliwosc(
    co: str,
    jak: str,
    kto: str,
    osoba: str,
    en: bool = False,
    usluga: str = "",
    rozmowa: str = "",
    czego: str = "",
) -> Prosba:
    """Prośba o możliwość: „co” w tytule karty, „jak” (czemu i co kliknąć) w treści. Ta sama prośba w tej samej rozmowie
    nie tworzy drugiej karty. `usluga`: to, co człowiek podłączy przyciskiem „Połącz…” (polaczenia.py). `rozmowa`:
    rozmowa z okna aplikacji; każda ma własną prośbę, bo po podłączeniu każda wraca do swojego zadania.
    `czego`: usługa albo narzędzie do sprawdzenia po „Gotowe”."""
    from openkamil import polaczenia

    bylo = tuple(polaczenia.stan(usluga)) if usluga else ()
    with _blokada:
        _sprzataj()
        for p in _prosby.values():
            ta_sama = p.powod == MOZLIWOSC and p.strona == co and p.kto == kto and p.rozmowa == rozmowa
            if ta_sama and p.stan == CZEKA and p.miejsce is None:
                p.opis, p.czego = jak, czego
                if p.usluga != usluga:
                    p.usluga, p.bylo = usluga, bylo
                return p
        p = Prosba(f"m{secrets.token_hex(6)}", MOZLIWOSC, jak, co, kto, osoba, time.time(), en=en)
        p.usluga, p.bylo, p.rozmowa, p.czego = usluga, bylo, rozmowa, czego
        _prosby[p.id] = p
        return p


def wycofaj(ids: list[str]) -> int:
    """Kamil zrobił zadanie bez tego, o co prosił: prośby o możliwość z tego zlecenia znikają, zanim powstanie karta."""
    with _blokada:
        do_usuniecia = [
            p for i in ids if (p := _prosby.get(i)) is not None and p.powod == MOZLIWOSC and p.miejsce is None
        ]
        for p in do_usuniecia:
            del _prosby[p.id]
            p.stan = ANULOWANE
    for p in do_usuniecia:
        if p.zapis is not None:  # prośba z wcześniejszej wiadomości w tej rozmowie
            p.zapis()
    return len(do_usuniecia)


def z_okna() -> list[Prosba]:
    """Prośby o możliwość bez karty na czacie: z okna aplikacji i z telefonu."""
    with _blokada:
        return [p for p in _prosby.values() if p.miejsce is None and p.zadanie and not p.z_przegladarki]


def z_rozmowy(rozmowa: str) -> list[Prosba]:
    """Prośby z tej rozmowy w oknie aplikacji, także zanim Kamil skończył zlecenie."""
    with _blokada:
        return [p for p in _prosby.values() if rozmowa and p.rozmowa == rozmowa and p.miejsce is None]


def porzadki() -> None:
    with _blokada:
        _sprzataj()


def przywroc(p: Prosba) -> None:
    """Karta sprzed ponownego uruchomienia (karty_po_restarcie.py)."""
    with _blokada:
        _prosby.setdefault(p.id, p)
    if p.usluga and p.miejsce is not None:
        _pilnuj()  # człowiek mógł podłączyć usługę, gdy aplikacja była zamknięta


def prosba(id_: str) -> Prosba | None:
    with _blokada:
        return _prosby.get(id_)


def czekajace(ids: list[str] | tuple[str, ...]) -> list[Prosba]:
    with _blokada:
        return [p for i in dict.fromkeys(ids) if (p := _prosby.get(i)) is not None and p.stan == CZEKA]


def czekajace_na(kto: str) -> list[Prosba]:
    """Prośby o pomoc, na które czeka ta osoba (Biurko)."""
    with _blokada:
        return [p for p in _prosby.values() if p.stan == CZEKA and kto in (p.kto, p.osoba)]


def odcisk() -> tuple:
    """Zmienia się z każdą prośbą i jej końcem (biurko.puls)."""
    with _blokada:
        return tuple((p.id, p.wiadomosc) for p in _prosby.values() if p.stan == CZEKA)


def przypisz(
    id_: str,
    *,
    miejsce: Miejsce,
    zadanie: str,
    wznow: Callable[[Prosba], None],
    odswiez: Callable[[Prosba], None] | None,
    slowa: str | None = None,
) -> Prosba | None:
    """Prośba dostała kartę na czacie: od teraz pilnujemy jej końca także w pasku okna."""
    with _blokada:
        p = _prosby.get(id_)
        if p is None or p.stan != CZEKA:
            return None
        p.miejsce, p.zadanie, p.slowa, p.wznow, p.odswiez = miejsce, zadanie, slowa, wznow, odswiez
    _pilnuj()
    return p


def przypisz_rozmowie(
    id_: str, *, rozmowa: str, zadanie: str, slowa: str, wznow: Callable[[Prosba], None], en: bool | None = None
) -> None:
    """Prośba z rozmowy w aplikacji, której Kamil sam już nie doczeka: jej końca pilnujemy tak jak karty na czacie."""
    with _blokada:
        p = _prosby.get(id_)
        if p is None or not p.z_przegladarki or p.miejsce is not None or p.stan not in (CZEKA, ZROBIONE) or p.odebrana:
            return
        p.rozmowa, p.zadanie, p.slowa, p.wznow = rozmowa, zadanie, slowa, wznow
        p.en = p.en if en is None else en
        juz = p.stan == ZROBIONE  # człowiek skończył, zanim Kamil oddał wynik
        _zajmij(p)
    if juz:
        _wroc_do_zadania(p)
    else:
        _pilnuj()


def _zajmij(p: Prosba) -> None:
    """Pod blokadą, razem z końcem prośby: od tej chwili okno nie dostanie polecenia, które wykonuje już serwer."""
    if p.stan == ZROBIONE and p.miejsce is None and p.wznow is not None:
        p.odebrana = True


def dla_okna(p: Prosba) -> bool:
    """Do zadania ma wrócić okno i nikt jeszcze tego nie zrobił."""
    return p.stan == ZROBIONE and _wraca_okno(p) and not p.odebrana


def _wraca_okno(p: Prosba) -> bool:
    """Prośba bez karty na czacie albo kafelek stałego zadania w aplikacji, gdy kolejka nie dała rady do niego wrócić."""
    return p.miejsce is None or p.wznow is None


def _kafelek(p: Prosba) -> bool:
    """Prośba stałego zadania z wynikiem w aplikacji: kartą jest kafelek w oknie."""
    from openkamil.rutyny import aplikacja

    return p.miejsce is not None and p.miejsce.kanal == aplikacja.KANAL


def ustaw_zadanie(id_: str, zadanie: str) -> None:
    """Prośba z okna aplikacji (bez karty na czacie): treść zlecenia do wznowienia po „Gotowe”."""
    with _blokada:
        p = _prosby.get(id_)
        if p is not None and p.stan == CZEKA:
            p.zadanie = zadanie


def zakonczona(id_: str, stan: str) -> None:
    """Kamil sam doczekał końca (narzędzie czekania): bez karty i bez wznawiania."""
    with _blokada:
        p = _prosby.get(id_)
        if p is not None and p.stan == CZEKA:
            p.stan = stan if stan in STAN_PO_LUDZKU else WYGASLO


def sprawdz(id_: str, kto: str) -> Wynik:
    """Czy ta osoba może teraz pomóc w tej prośbie (wejść do okna z karty). Niczego nie zmienia."""
    with _blokada:
        p = _prosby.get(id_)
        if p is None:
            return Wynik(False, NIE_MA)
        if kto not in (p.kto, p.osoba):
            return Wynik(False, "Tę stronę może przejąć tylko osoba, która zleciła zadanie.", p)
        if p.stan != CZEKA:
            return Wynik(False, f"Ta prośba jest już zamknięta: {STAN_PO_LUDZKU.get(p.stan, p.stan).lower()}.", p)
        return Wynik(True, "", p)


def _nie_twoja(p: Prosba | None, kto: str) -> Wynik | None:
    """Odmowa, gdy tej prośby nie ma, nie jest tej osoby albo jest już zamknięta."""
    if p is None:
        return Wynik(False, NIE_MA)
    if kto not in (p.kto, p.osoba):
        return Wynik(False, "Tę prośbę może zamknąć tylko osoba, która zleciła zadanie.", p)
    if p.stan != CZEKA:
        return Wynik(False, f"Ta prośba jest już zamknięta: {STAN_PO_LUDZKU.get(p.stan, p.stan).lower()}.", p)
    return None


def _nadal_brakuje(p: Prosba) -> str:
    """Co powiedzieć po „Gotowe”, gdy dalej nie widać tego, o co prosił Kamil; pusty napis: można pracować dalej."""
    from openkamil import polaczenia, zgody
    from openkamil.jezyk_okna import wersja

    brak = polaczenia.nadal_brakuje(p.czego or p.usluga)
    if brak is None:
        return ""
    mailem = p.miejsce is not None and p.miejsce.kanal == "email"
    return wersja(brak.po_gotowe(zgody._jest_wlascicielem(p.kto), mailem), p.en)


def rozstrzygnij(id_: str, stan: str, kto: str) -> Wynik:
    """Klik „Gotowe” albo „Anuluj” na karcie czatu. Działa raz i tylko dla osoby, która zleciła zadanie. „Gotowe” bez
    podłączenia niczego nie zamyka: karta czeka dalej, a człowiek czyta, czego nie widać."""
    p = prosba(id_)
    if p is None or not p.usluga or not _kafelek(p):
        return _rozstrzygnij(id_, stan, kto)
    with _przebieg:  # inaczej pętla mogłaby w tej chwili wrócić do zadania po drugiej usłudze
        w = _rozstrzygnij(id_, stan, kto, po=False)
        if w.ok:
            for x in _o_usluge():
                # Druga usługa z tego samego zadania jest już podłączona: praca rusza raz, za obie.
                if p.stan == ZROBIONE and _praca(x) == _praca(p) and _podlaczona(x):
                    _po_koncu(x, wznawiaj=False)
            _po_koncu(p)
        return w


def _rozstrzygnij(id_: str, stan: str, kto: str, po: bool = True) -> Wynik:
    stan = ZROBIONE if stan == ZROBIONE else ANULOWANE
    with _blokada:
        p = _prosby.get(id_)
        if (nie := _nie_twoja(p, kto)) is not None:
            return nie
    if stan == ZROBIONE and not p.z_przegladarki and (nadal := _nadal_brakuje(p)):  # odczyt usług poza blokadą
        return Wynik(False, nadal, p)
    with _blokada:
        if (nie := _nie_twoja(p, kto)) is not None:  # w tym czasie prośbę mogło zamknąć samo podłączenie
            return nie
        p.stan, p.rozstrzygnal = stan, kto
        _zajmij(p)
    if _koniec_mostu is not None and p.z_przegladarki:
        try:
            _koniec_mostu(id_, stan)
        except Exception:  # noqa: BLE001 - aplikacja mogła się zamknąć; karta i tak się zamyka
            log.warning("nie udało się zamknąć przejęcia %s w aplikacji", id_)
    if po:
        _po_koncu(p)
    return Wynik(True, STAN_PO_LUDZKU[stan], p)


_czekaja: dict[str, list[Callable[[str], None]]] = {}  # jak w szkice.py: kto czeka na koniec prośby


def przy_koncu(id_: str, f: Callable[[str], None]) -> None:
    """`f(stan)`, gdy człowiek zamknie prośbę na karcie."""
    _czekaja.setdefault(id_, []).append(f)


def _po_koncu(p: Prosba, wznawiaj: bool = True) -> None:
    for f in _czekaja.pop(p.id, []):
        try:
            f(p.stan)
        except Exception:
            log.exception("po karcie prośby %s", p.id)
    if p.odswiez is not None:
        try:
            p.odswiez(p)
        except Exception:
            log.exception("karta prośby %s", p.id)
    if p.stan == ZROBIONE and p.wznow is not None and wznawiaj:
        _wroc_do_zadania(p)
    if p.zapis is not None:
        p.zapis()  # po wznowieniu: praca jest już w kolejce, zanim karta zniknie z zapisu


def _wroc_do_zadania(p: Prosba) -> None:
    try:
        p.wznow(p)
    except Exception:
        log.exception("wznowienie po prośbie %s", p.id)
        if p.miejsce is None:
            p.odebrana = False  # zostaje okno
        elif _kafelek(p):
            p.wznow = None  # tak samo


_PO_GOTOWE = "Człowiek kliknął „Gotowe”:"  # ten początek ma też polecenie po samym podłączeniu usługi
_PO_LOGOWANIU = "Człowiek zalogował się z telefonu:"


def zadanie_z(tekst: str) -> str:
    """Samo zadanie z polecenia po „Gotowe” (`polecenie_wznowienia`); inny tekst bez zmian."""
    if not tekst.startswith((_PO_GOTOWE, _PO_LOGOWANIU)):
        return tekst
    czesci = re.split(r"(?:dokończ zadanie|Zadanie): ", tekst, maxsplit=1)
    return czesci[-1]


def polecenie_wznowienia(p: Prosba) -> str:
    if not p.z_przegladarki:
        from openkamil import polaczenia
        from openkamil.rozmowa.spoznienie import po_przerwie

        # Skrzynka zalogowana w przeglądarce Kamila nie włącza narzędzi poczty: czyta się ją na stronie.
        jak = polaczenia.jak_uzyc(p.usluga) if p.podlaczona else ""
        dawno = po_przerwie(p.utworzono)
        return (
            f"{_PO_GOTOWE} włączył to, o co prosiłeś ({p.strona or 'możliwość'}). "
            + (f"{dawno} " if dawno else "")
            + (f"{jak} " if jak else "")
            + "Najpierw sprawdź narzedzia_szukaj, czy potrzebne narzędzie już jest; jeśli tak, dokończ zadanie, a "
            f"jeśli dalej go nie ma, {'zrób to tą drogą, a gdy i ona nie działa, ' if jak else ''}napisz jednym "
            f"zdaniem, co jeszcze trzeba kliknąć. Zadanie: {p.zadanie[:3000]}"
        )
    co = POWODY.get(p.powod, POWODY["inne"])
    gdzie = f" na stronie {p.strona}" if p.strona else ""
    sprawdz = "Sprawdź kartę (przegladarka_odczyt)"
    if p.przegladarka:
        gdzie += f", w przeglądarce „{p.przegladarka}”"
        sprawdz = f"Pracuj dalej w tej samej (przegladarki_wybierz z nazwa=„{p.przegladarka}”), sprawdź kartę (przegladarka_odczyt)"
    else:
        gdzie += ", w przeglądarce Kamila"
    poczatek = _PO_LOGOWANIU if p.zalogowany else _PO_GOTOWE
    return f"{poczatek} zrobił to, o co prosiłeś ({co}){gdzie}. {sprawdz} i dokończ zadanie: {p.zadanie[:3000]}"


# --- pilnowanie końca w pasku okna ------------------------------------------------------------------------------------
def _z_karta() -> list[Prosba]:
    with _blokada:
        return [
            p
            for p in _prosby.values()
            if p.stan == CZEKA and p.z_przegladarki and (p.miejsce is not None or p.wznow is not None)
        ]


def sprawdz_teraz() -> int:
    """Raz pyta most o prośby, po których wracamy do zadania; zamyka te, które człowiek skończył w pasku okna. Zwraca, ile dalej czeka."""
    teraz = _z_karta()
    if _stan_mostu is None:
        return len(teraz)
    for p in teraz:
        try:
            s = _stan_mostu(p.id)
        except Exception:  # noqa: BLE001 - aplikacja chwilowo nie odpowiada: spróbujemy za chwilę
            if time.time() - p.utworzono < WAZNOSC_S:
                continue
            s = WYGASLO
        if s == CZEKA:
            continue
        with _blokada:
            if p.stan != CZEKA:
                continue
            p.stan = s if s in STAN_PO_LUDZKU else WYGASLO
            _zajmij(p)
        _po_koncu(p)
    return len(_z_karta())


def _o_usluge() -> list[Prosba]:
    with _blokada:
        return [p for p in _prosby.values() if p.stan == CZEKA and p.usluga and p.miejsce is not None]


def _praca(p: Prosba) -> tuple[str, str, str]:
    """Zadanie, do którego wraca karta: dwie z tą samą pracą wznawiają ją razem raz."""
    return p.kto, str(p.miejsce), zadanie_z(p.zadanie)


def _podlaczona(p: Prosba) -> bool:
    """Zamyka prośbę, gdy jej usługa jest już podłączona. Bez wznawiania: to robi ten, kto pyta."""
    from openkamil import polaczenia

    if not polaczenia.podlaczona(p.usluga, p.bylo):
        return False
    with _blokada:
        if p.stan != CZEKA:
            return False
        p.stan, p.podlaczona = ZROBIONE, True
        return True


def sprawdz_usluge(id_: str) -> None:
    """Okno aplikacji albo strona „Połącz…” pyta o jedną prośbę: nie czeka na następny obrót pętli."""
    from openkamil import polaczenia

    p = prosba(id_)
    if p is None or p.stan != CZEKA or not p.usluga:
        return
    if p.miejsce is not None:
        sprawdz_uslugi()
        return
    if p.usluga == polaczenia.POCZTA:
        polaczenia.sprawdz_logowania()
    if _podlaczona(p):
        _po_koncu(p)


def odbierz_wznowienie(id_: str) -> bool:
    """Okno aplikacji wraca do zadania po podłączeniu. Prawda tylko raz na zadanie, choćby pytały dwa okna albo dwie
    prośby z tego samego zadania były gotowe naraz."""
    p = prosba(id_)
    if p is None or p.stan != ZROBIONE or not _wraca_okno(p):
        return False

    def praca(x: Prosba) -> tuple[str, str, str]:
        return x.kto, x.rozmowa, zadanie_z(x.zadanie)

    with _blokada:
        razem = [x for x in _prosby.values() if x.usluga and _wraca_okno(x) and praca(x) == praca(p)]
    for x in razem:
        if x.stan == CZEKA:
            _podlaczona(x)
    with _blokada:
        if p.odebrana:
            return False
        for x in (p, *razem):
            x.odebrana = x.odebrana or x.stan == ZROBIONE
    for x in {x.id: x for x in (p, *razem)}.values():
        if x.zapis is not None:
            x.zapis()
    return True


def sprawdz_uslugi() -> int:
    """Karty na czacie z „Połącz…”: usługa podłączona, więc karta się zamyka, a Kamil kończy zadanie. Ile dalej czeka."""
    from openkamil import polaczenia

    with _przebieg:
        return _sprawdz_uslugi(polaczenia)


def _sprawdz_uslugi(polaczenia) -> int:  # noqa: ANN001
    czekaja = [p for p in _o_usluge() if p.mozna_wznowic is None or p.mozna_wznowic()]
    if any(p.usluga == polaczenia.POCZTA for p in czekaja):
        polaczenia.sprawdz_logowania()
    wznowione = set()
    for p in czekaja:
        if not _podlaczona(p):
            continue
        # Dwie karty z jednego zadania o tę samą usługę: praca rusza raz, inaczej zrobiłaby wszystko podwójnie.
        praca = _praca(p)
        _po_koncu(p, wznawiaj=praca not in wznowione)
        wznowione.add(praca)
    return len(_o_usluge())


def _odstep() -> float:
    if _z_karta() or any(time.time() - p.utworzono < SWIEZA_S for p in _o_usluge()):
        return ODSTEP_S
    return max(ODSTEP_S, ODSTEP_USLUG_S)


def _petla() -> None:
    global _watek
    while True:
        time.sleep(_odstep())
        try:
            zostalo = sprawdz_teraz() + sprawdz_uslugi()
        except Exception:
            log.exception("pilnowanie próśb")
            zostalo = len(_z_karta()) + len(_o_usluge())
        with _blokada:
            if not zostalo:
                _watek = None
                return


def _pilnuj() -> None:
    global _watek
    with _blokada:
        if _watek is not None and _watek.is_alive():
            return
        _watek = threading.Thread(target=_petla, name="kamil-prosby", daemon=True)
        _watek.start()


def _sprzataj() -> None:
    teraz = time.time()
    for k in [k for k, p in _prosby.items() if teraz - p.utworzono > (24 * 3600 if p.z_przegladarki else TRZYMAMY_S)]:
        del _prosby[k]
