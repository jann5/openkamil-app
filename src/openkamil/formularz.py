"""Formularz: kilka brakujących danych w jednym oknie zamiast serii pytań.

To ta sama ankieta co karta z pytaniami (`pytania.py`): jedna na zlecenie, odpowiada na nią osoba, która zleciła, karta
przetrwa ponowne uruchomienie, a po wysłaniu Kamil dokańcza zadanie w tej samej sesji. Inne jest tylko to, że wszystkie
pola widać naraz, Kamil wpisuje w nie propozycje, a puste pole niczego nie blokuje.

Dwie rzeczy rozstrzyga program, a nie opis od modelu:
- hasło, klucz albo PIN nie przejdzie przez zwykłe pole (`tajne`): treść trafiłaby do rozmowy i do modelu. Hasło do
  strony ma własny rodzaj pola, który prowadzi do Haseł Kamila (`tajne_pole.py`);
- pole, od którego zależy skutek na zewnątrz (`na_zewnatrz`: adresat, kwota, data wysyłki, co usunąć), nie wypełnia się
  ciszą. Model może takie pole tylko dołożyć, nigdy zdjąć.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date
from typing import TYPE_CHECKING

from openkamil import pytania, tajne_pole
from openkamil.jezyk_okna import dwa, wersja
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from pathlib import Path

    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)

MAX_POL = 8
MAX_ETYKIETA = 120
MAX_TYTUL = 100
MAX_OPCJI = 12
TAK_NIE = "tak_nie"
WYBOR = "wybor"
WYBOR_KILKA = "wybor_kilka"
DATA_GODZINA = "data_godzina"
OSOBA = "osoba"
PLIK = "plik"
TAJNE_POLE = tajne_pole.RODZAJ
RODZAJE = (
    *("tekst", "dlugi_tekst", "liczba", "kwota", "data", "godzina", DATA_GODZINA, "email"),
    *(WYBOR, WYBOR_KILKA, TAK_NIE, OSOBA, PLIK, TAJNE_POLE),
)
KILKA = "; "  # między kilkoma wybranymi odpowiedziami
_ZAWSZE_NA_ZEWNATRZ = ("kwota", "email", TAJNE_POLE)

_NA_ZEWNATRZ = re.compile(
    r"adresat|odbiorc|\bkomu\b|\bdo kogo\b|\bkwot|\bcen(?:a|y|e|ie|owy|owa)?\b|\bbudzet|\bzaplat|\bplatnos|\bprzelew"
    r"|\biban\b|\b(?:numer|nr) (?:konta|rachunku)|\bwysyl|\bwysl|\bpublik|\bopublik|\busun|\bskasow|\bkasow"
    r"|\brecipient|\bto whom\b|\bamount|\bprice|\bbudget|\bpay|\baccount number|\bsend|\bpublish|\bdelet|\bremov"
)
_TAJNE = re.compile(
    r"\bhasl(?:o|a|em)\s*(?:$|[:(?,./]|i\b|oraz\b|do\b|od\b|dostep|logow|administrat|uzytkown|konta\b|wi-?fi)"
    r"|\bpass(?:word|code|phrase)|\bpin\b|\bcv[vc]2?\b|\bblik\b"
    r"|\bklucz\w* (?:do )?(?:api|dostep|prywatn|tajn|licencyjn)|\bapi[ -]?key|\b(?:secret|private|access) key|\bclient secret"
    r"|\btoken\w*(?: api| dostep\w*| do\b.*)?\s*$|\b(?:access|api|bearer|auth) token"
    r"|\bkod\w* (?:z )?(?:sms|weryfikac|jednoraz|autoryz|2fa|logow)|\b(?:verification|one-time|2fa|sms|login) code"
    r"|\b(?:numer|nr) karty\s*(?:$|[:(?]|plat|kredyt|debet)|\b(?:credit|debit) card|\bcard number"
)
TAJNE = (
    "pole „{}” prosi o hasło albo klucz, a to, co człowiek tu wpisze, trafia do rozmowy. Zrób to bezpiecznie: hasło do "
    "strony to rodzaj „tajne” z polem „strona”, klucz do usługi to rodzaj „tajne” z polem „aplikacja” (id z "
    "aplikacja_podlacz), kod z SMS-a albo PIN człowiek wpisuje sam w Twojej przeglądarce "
    "(przegladarka_pokaz_czlowiekowi, co=logowanie), a numeru karty nie zbierasz wcale. "
    "Pozostałe pola możesz zadać formularzem"
)
SEKRET_W_POLU = "To wygląda na hasło albo klucz. Nie wpisuj go tutaj. Kamil otworzy Ci na to bezpieczne okno."
NIE_ZAPISANE = tu("Tego hasła nie ma jeszcze w Hasłach Kamila. Zapisz je w aplikacji OpenKamil i wyślij jeszcze raz.")
NIE_ZAPISANY_KLUCZ = tu(
    "Tego klucza jeszcze nie ma. Wpisz go w aplikacji OpenKamil (Ustawienia → Aplikacje i poczta) i wyślij jeszcze raz."
)
_LOGOWANIE = re.compile(r"hasl|logow|password|log ?in|sign ?in")
_KLUCZ = re.compile(r"klucz|\bkey\b|\btoken|\bapi\b|\bsecret\b|\bhasl\w* (?:do )?api")
_SEKRET = re.compile(  # wartość, a nie etykieta: „hasło: Zima2026!”, klucz do usługi
    r"\b(?:hasl[oa]|password|passwd|pin)\s*(?:[:=]|to\b|is\b)\s*(?=\S*[\d!@#$%^&*])\S{4,}"
    r"|\bsk[-_](?:live|test|ant|proj)?[-_a-z0-9]{16,}|\bxox[abprs]-[a-z0-9-]{10,}|\bgh[pousr]_[a-z0-9]{20,}"
    r"|\bakia[0-9a-z]{16}\b|-----begin [a-z ]*private key-----"
)
_KWOTA = re.compile(r"[^\d\s]{0,4}\s?\d[\d\s.,'’]*(?:\s?[^\W\d_]{1,12}\.?|\s?[$€£¥])?")
_LICZBA = re.compile(r"[-+]?\d[\d\s.,'’]*\s?%?")
_GODZINA = re.compile(r"([01]?\d|2[0-3])[:.]([0-5]\d)")
_EMAIL = re.compile(r"[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>.]{2,}")


def _bez_ogonkow(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.casefold().replace("ł", "l"))
    return "".join(z for z in t if not unicodedata.combining(z))


def na_zewnatrz(etykieta: str, rodzaj: str = "") -> bool:
    """Od tej danej zależy coś, co wychodzi do ludzi, kosztuje albo znika. Kamil jej nie zgaduje."""
    return rodzaj in _ZAWSZE_NA_ZEWNATRZ or bool(_NA_ZEWNATRZ.search(_bez_ogonkow(etykieta)))


def tajne(etykieta: str) -> bool:
    return bool(_TAJNE.search(_bez_ogonkow(etykieta)))


def sekret(tresc: str) -> bool:
    """Ktoś wpisał hasło albo klucz do zwykłego pola: dalej nie idzie, bo trafiłoby do modelu."""
    return bool(_SEKRET.search(_bez_ogonkow(tresc)))


def _propozycja(p: pytania.Pytanie, surowa: object, i: int) -> str:
    if isinstance(surowa, list):
        surowa = KILKA.join(str(x) for x in surowa)
    t = pytania._czysty(surowa, pytania.MAX_WLASNA)
    if not t or p.rodzaj in (PLIK, TAJNE_POLE):  # tego nie da się wpisać za człowieka
        return ""
    t, blad = _wartosc(p, t)
    if blad:
        raise pytania.BladPytan(f"pole {i}: zła propozycja. {blad}")
    return t


def _cel(p: dict, i: int) -> str:
    """Dokąd trafi hasło albo klucz: dokładnie jedna strona albo jedna podłączona usługa."""
    strona, usluga = p.get("strona"), p.get("aplikacja")
    cel = "" if strona and usluga else tajne_pole.cel_klucza(usluga) if usluga else tajne_pole.cel(strona)
    if not cel:
        powod = tajne_pole.NIE_NA_KLUCZ.format(usluga) if usluga and not strona else tajne_pole.BEZ_CELU
        raise pytania.BladPytan(f"pole {i}: {powod}")
    return cel


def sprawdz_pola(surowe: object) -> tuple[pytania.Pytanie, ...]:
    """Pola z wywołania narzędzia. Złe wracają do modelu z powodem i drogą dalej."""
    if not isinstance(surowe, list) or not surowe:
        raise pytania.BladPytan(f"podaj listę pól (1–{MAX_POL})")
    if len(surowe) > MAX_POL:
        raise pytania.BladPytan(
            f"najwyżej {MAX_POL} pól: zostaw te, bez których nie zrobisz zlecenia, resztę dobierz sam"
        )
    wynik: list[pytania.Pytanie] = []
    for i, p in enumerate(surowe, 1):
        if not isinstance(p, dict) or not (etykieta := pytania._czysty(p.get("etykieta"), MAX_ETYKIETA)):
            raise pytania.BladPytan(f"pole {i}: podaj etykietę, czyli co wpisać")
        rodzaj = str(p.get("rodzaj") or "tekst")
        wolno = _KLUCZ if p.get("aplikacja") else _LOGOWANIE
        if tajne(etykieta) and (rodzaj != TAJNE_POLE or not wolno.search(_bez_ogonkow(etykieta))):
            raise pytania.BladPytan(TAJNE.format(etykieta))
        if etykieta.casefold() in {w.tekst.casefold() for w in wynik}:
            raise pytania.BladPytan(f"pole {i}: „{etykieta}” już jest w formularzu")
        if rodzaj not in RODZAJE:
            raise pytania.BladPytan(f"pole {i}: rodzaj to jeden z: {', '.join(RODZAJE)}")
        cel = _cel(p, i) if rodzaj == TAJNE_POLE else ""
        opcje: tuple[str, ...] = ()
        if rodzaj == TAK_NIE:
            opcje = ("Tak", "Nie")
        elif rodzaj in (WYBOR, WYBOR_KILKA):
            surowe_opcje = p.get("opcje") if isinstance(p.get("opcje"), list) else []
            czyste = (pytania._czysty(str(x).replace(";", ","), pytania.MAX_OPCJA) for x in surowe_opcje)
            opcje = tuple(dict.fromkeys(o for o in czyste if o))
            if not 2 <= len(opcje) <= MAX_OPCJI:
                raise pytania.BladPytan(f"pole {i}: przy wyborze podaj 2–{MAX_OPCJI} różnych opcji")
        pole = pytania.Pytanie(
            etykieta, opcje, rodzaj, na_zewnatrz=na_zewnatrz(etykieta, rodzaj) or bool(p.get("na_zewnatrz")), cel=cel
        )
        wynik.append(replace(pole, propozycja=_propozycja(pole, p.get("propozycja"), i)))
    return tuple(wynik)


def _data(t: str) -> date | None:
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", t):
        r, mies, d = m.groups()
    elif m := re.fullmatch(r"(\d{1,2})[./](\d{1,2})[./](\d{4})", t):
        d, mies, r = m.groups()
    else:
        return None
    try:
        return date(int(r), int(mies), int(d))
    except ValueError:
        return None


def _z_listy(p: pytania.Pytanie, t: str) -> str:
    return next((o for o in p.opcje if o.casefold() == t.strip().casefold()), "")


def _kilka(p: pytania.Pytanie, t: str) -> tuple[str, str]:
    """Kilka odpowiedzi z listy. W komunikatorze bez okna osoba oddziela je średnikiem albo przecinkiem."""
    czesci = [t] if _z_listy(p, t) else [x for x in t.split(";") if x.strip()]
    if len(czesci) == 1 and not _z_listy(p, czesci[0]):
        czesci = [x for x in t.split(",") if x.strip()]
    wybrane = [_z_listy(p, x) for x in czesci]
    if not all(wybrane):
        return "", dwa("Wybierz odpowiedzi z listy.")
    return KILKA.join(o for o in p.opcje if o in wybrane), ""


def _data_godzina(t: str) -> tuple[str, str]:
    dzien, _, pora = t.replace("T", " ", 1).partition(" ")
    d, m = _data(dzien.rstrip(",")), _GODZINA.fullmatch(pora.strip().removeprefix("o ").strip())
    if d and m:
        return f"{d.isoformat()} {int(m[1]):02d}:{m[2]}", ""
    return "", dwa("Wpisz dzień i godzinę, np. 31.12.2026 14:30.")


def _zapisane(p: pytania.Pytanie) -> str:
    return pytania.KLUCZ_ZAPISANY if tajne_pole.aplikacja(p.cel) else pytania.ZAPISANE


def _wartosc(p: pytania.Pytanie, wartosc: object) -> tuple[str, str]:
    """(wartość do zapisania, błąd dla osoby). Puste pole jest w porządku: Kamil dowie się, że go nie wypełniono."""
    t = pytania._czysty(wartosc, pytania.MAX_WLASNA)
    if p.rodzaj == TAJNE_POLE:  # nigdy z formularza: czy hasło już jest, wiedzą tylko Hasła Kamila
        return ("", dwa(SEKRET_W_POLU)) if t else (_zapisane(p) if tajne_pole.zapisane(p.cel) else "", "")
    if not t:
        return "", ""
    if sekret(t):
        return "", dwa(SEKRET_W_POLU)
    if p.rodzaj == WYBOR_KILKA:
        return _kilka(p, t)
    if p.rodzaj == DATA_GODZINA:
        return _data_godzina(t)
    if p.opcje:
        pasuje = _z_listy(p, t)
        return pasuje, "" if pasuje else dwa("Wybierz jedną z odpowiedzi na liście.")
    if p.rodzaj == "data":
        d = _data(t)
        return (d.isoformat(), "") if d else ("", dwa("Wpisz datę, np. 31.12.2026."))
    if p.rodzaj == "godzina":
        m = _GODZINA.fullmatch(t)
        return (f"{int(m[1]):02d}:{m[2]}", "") if m else ("", dwa("Wpisz godzinę, np. 14:30."))
    if p.rodzaj == "liczba" and not _LICZBA.fullmatch(t):
        return "", dwa("Wpisz liczbę, np. 25.")
    if p.rodzaj == "kwota" and not _KWOTA.fullmatch(t):
        return "", dwa("Wpisz kwotę, np. 1200 zł.")
    if p.rodzaj == "email":
        adresy = [a for a in re.split(r"[\s,;]+", t) if a]
        if not all(_EMAIL.fullmatch(a) for a in adresy):
            return "", dwa("Wpisz cały adres e-mail, np. jan@firma.pl.")
        return ", ".join(adresy), ""
    return t, ""


@dataclass(frozen=True)
class WynikFormularza:
    ok: bool
    tekst: str = ""
    bledy: dict[int, str] = field(default_factory=dict)  # numer pola → co poprawić
    ankieta: pytania.Ankieta | None = None


def po_ludzku(p: pytania.Pytanie, odpowiedz: str, en: bool) -> str:
    """Odpowiedź taka, jaką widzi osoba: dla Kamila data zostaje zapisana jednoznacznie (2027-01-16)."""
    if odpowiedz in pytania.ZAPISANO:
        return str(wersja(dwa(odpowiedz), en))
    if p.rodzaj not in ("data", DATA_GODZINA):
        return odpowiedz
    dzien, _, pora = odpowiedz.partition(" ")
    try:
        d = date.fromisoformat(dzien)
    except ValueError:  # „zdecyduj sam” albo odpowiedź słowami
        return odpowiedz
    return " ".join(x for x in (f"{d.day} {d:%b %Y}" if en else f"{d:%d.%m.%Y}", pora) if x)


def _odczytaj(a: pytania.Ankieta, wartosci: dict[int, str]) -> tuple[list[str], dict[int, str]]:
    gotowe, bledy = [], {}
    for i, p in enumerate(a.pytania):
        w, blad = _wartosc(p, wartosci.get(i))
        gotowe.append(w)
        if blad:
            bledy[i] = blad
    if not bledy and not any(gotowe):
        bledy[0] = dwa(
            (NIE_ZAPISANY_KLUCZ if tajne_pole.aplikacja(a.pytania[0].cel) else NIE_ZAPISANE)
            if all(p.rodzaj == TAJNE_POLE for p in a.pytania)
            else "Wypełnij choć jedno pole. Pozostałe możesz zostawić puste."
        )
    return gotowe, bledy


def bledy(id_: str, wartosci: dict[int, str], kto: str) -> dict[int, str]:
    """Co osoba ma poprawić, zanim formularz się zamknie. Cudzy albo zamknięty formularz niczego nie zdradza."""
    a = pytania.ankieta(id_)
    if a is None or a.stan != pytania.CZEKA or kto not in (a.kto, a.osoba):
        return {}
    return _odczytaj(a, wartosci)[1]


def wyslij(id_: str, wartosci: dict[int, str], kto: str, pliki: Path | None = None) -> WynikFormularza:
    """Wszystkie pola naraz. Przy błędzie nic się nie zapisuje, a osoba poprawia tylko wskazane pola. `pliki`: katalog
    z dołączonymi; w polu jest wtedy ich nazwa."""
    a = pytania.ankieta(id_)
    if a is None or not a.formularz:
        return WynikFormularza(False, pytania.NIE_MA)
    if zle := bledy(id_, wartosci, kto):
        return WynikFormularza(False, next(iter(zle.values())), zle, a)
    r = pytania.wyslij(id_, _bez_hasla(a, _odczytaj(a, wartosci)[0]), kto, pliki)
    return WynikFormularza(r.ok, r.tekst, {}, r.ankieta)


def _bez_hasla(a: pytania.Ankieta, odpowiedzi: list[str]) -> list[str]:
    def brak(p: pytania.Pytanie) -> str:
        return pytania.BEZ_KLUCZA if tajne_pole.aplikacja(p.cel) else pytania.ODMOWA if p.rodzaj == TAJNE_POLE else ""

    return [o or brak(p) for p, o in zip(a.pytania, odpowiedzi, strict=True)]


def zdecyduj_sam(id_: str, kto: str) -> WynikFormularza:
    """„Zdecyduj sam” zamiast wypełniania: propozycje Kamila zostają, resztę wybiera sam. To nie jest zgoda na wysyłkę
    ani płatność: o nią Kamil pyta wtedy, gdy dojdzie do skutku (`zgody.ocen`)."""
    a = pytania.ankieta(id_)
    if a is None or not a.formularz:
        return WynikFormularza(False, pytania.NIE_MA)
    odpowiedzi = [_wartosc(p, "")[0] if p.rodzaj == TAJNE_POLE else p.propozycja or pytania.ZDECYDUJ for p in a.pytania]
    r = pytania.wyslij(id_, _bez_hasla(a, odpowiedzi), kto)
    return WynikFormularza(r.ok, r.tekst, {}, r.ankieta)


# --- narzędzie ----------------------------------------------------------------------------------------------------------
JUZ_CZEKA = (
    "formularz z tego zlecenia już czeka na człowieka, więc drugiego nie ma. Zrób to, co od niego nie zależy, i zakończ "
    "jednym krótkim zdaniem. Dane dostaniesz same"
)
WIDAC = (
    "Człowiek już widzi formularz, a Ty pracuj dalej: zrób teraz wszystko, co od tych danych nie zależy. Nie czekaj i "
    "nie sprawdzaj, dane dostaniesz same, gdy tylko przyjdą. Gdy bez nich nie ma już nic do zrobienia, zakończ jednym "
    f"krótkim zdaniem: {pytania.KONIEC_GDY_CZEKASZ} (bez powtarzania pól i bez „powyżej” czy „poniżej”); po "
    "odpowiedzi dokończysz całość."
)
POD_ODPOWIEDZIA = (
    "Formularz pojawi się pod Twoją odpowiedzią. Teraz zakończ pracę jednym krótkim zdaniem: "
    f"{pytania.KONIEC_GDY_CZEKASZ} (bez powtarzania pól i bez „powyżej” czy „poniżej”). Wypełnione dane dostaniesz w "
    "tej samej rozmowie i wtedy dokończysz zlecenie."
)


def _pokazany(p: Praca, id_: str) -> bool:
    """Formularz od razu na oczach człowieka, a praca idzie dalej. Rutyna i pomocnik pokazują go dopiero z wynikiem."""
    pokaz = getattr(p.bramka, "przy_formularzu", None)
    if pokaz is None or p.pytania:
        return False
    try:
        return bool(pokaz(id_))
    except BladPamieci:  # nie ma gdzie go pokazać: Kamil dowiaduje się od razu
        pytania.wycofaj(id_)
        raise
    except Exception:
        log.exception("formularz %s w trakcie pracy", id_)
        return False


def _zadaj(p: Praca, a: dict) -> str:
    from openkamil import narzedzia

    zlecenie = getattr(p.bramka, "id", None)
    czekaja = [*pytania.czekajace(p.formularze), *pytania.formularze_pracy(zlecenie)]
    if czekaja:
        p.formularze += [f.id for f in czekaja if f.id not in p.formularze]
        raise BladPamieci(JUZ_CZEKA)
    try:
        pola = sprawdz_pola(a.get("pola"))
    except pytania.BladPytan as e:
        raise BladPamieci(str(e)) from e
    for pole in pola:
        if pole.cel:
            tajne_pole.sprawdz(p, pole.cel)
    tytul = pytania._czysty(a.get("tytul"), MAX_TYTUL)
    if not tytul:
        raise BladPamieci("podaj tytuł: czego dotyczą dane, np. „Dane do umowy”")
    if p.pytania:
        narzedzia.karta_konczy_prace(p)  # karta z pytaniami już czeka
    # Pokazany w trakcie pracy: cisza liczy się dopiero od jej końca.
    f = pytania.zapisz(pola, p.zlecajacy, p.gdzie.osoba, p.en, tytul, zlecenie, w_toku=zlecenie is not None)
    if widac := _pokazany(p, f.id):
        p.formularze.append(f.id)
    else:
        f.w_toku = False
        try:
            narzedzia.karta_konczy_prace(p)
        except BladPamieci:
            pytania.wycofaj(f.id)
            raise
        p.pytania.append(f.id)
    czekam = [x.tekst for x in pola if x.na_zewnatrz]
    return (
        (WIDAC if widac else POD_ODPOWIEDZIA)
        + (
            ""
            if f.czeka_bez_konca
            else " Gdy nikt go nie wypełni w 10 minut od końca Twojej pracy, dokończysz z własnym wyborem."
        )
        + (f" Tych danych nie zgadujesz nigdy: {', '.join(f'„{x}”' for x in czekam)}." if czekam else "")
    )


PUSTYCH_OD = 3  # jedno czy dwa puste miejsca Kamil po prostu wymieni w odpowiedzi
_NIE_PYTAJ = re.compile(r"podpis|signature|signed", re.I)


def przy_plikach(p: Praca) -> str:
    """Zdanie dla Kamila, gdy oddaje dokument Worda z pustymi miejscami: tu najłatwiej o serię pytań na końcu albo o
    plik, którego nikt nie dokończy. Pusty tekst: nie ma o co prosić, prośba już czeka albo osoba
    właśnie na nią odpowiedziała i resztę świadomie zostawiła pustą."""
    from openkamil import narzedzia

    zlecenie = getattr(p.bramka, "id", None)
    if p.formularze or p.pytania or pytania.karty_pracy(zlecenie) or pytania.odpowiedziany(p.miejsce, zlecenie):
        return ""
    if not any(n.nazwa == "formularz_zadaj" and n.dostepne(p) for n in narzedzia.NARZEDZIA):
        return ""
    ile = max((_puste(f) for f in p.wybor.gotowe() if f.suffix.lower() == ".docx"), default=0)
    if ile < PUSTYCH_OD:
        return ""
    return (
        f"W dokumencie są jeszcze puste miejsca ({ile}). Gdy osoba chciała pusty wzór albo już odpowiedziała, że nie "
        "poda danych, to w porządku. Gdy ma to być gotowy dokument, poproś ją teraz raz przez formularz_zadaj (katalog "
        f"narzędzi) o najważniejsze z nich, najwyżej {MAX_POL}, z propozycją tam, gdzie coś już wiesz. Formularz "
        "zastępuje listę braków w odpowiedzi. Po wypełnieniu uzupełnij ten sam plik."
    )


def _puste(plik: Path) -> int:
    from openkamil import niewypelnione, pliki

    try:
        tresc = pliki.docx_tekst(plik)
    except Exception:  # podpowiedź nie może zatrzymać oddania pliku
        log.info("nie sprawdziłem pustych miejsc w %s", plik.suffix, exc_info=True)
        return 0
    return sum(not _NIE_PYTAJ.search(m) for m in niewypelnione.znajdz(tresc))


POLA = {
    "type": "array",
    "minItems": 1,
    "maxItems": MAX_POL,
    "items": {
        "type": "object",
        "properties": {
            "etykieta": {"type": "string", "description": "co wpisać, np. „Nazwa firmy klienta”"},
            "rodzaj": {"type": "string", "enum": list(RODZAJE), "description": "brak: tekst"},
            "opcje": {"type": "array", "items": {"type": "string"}, "description": "przy wybor i wybor_kilka"},
            "propozycja": {
                "type": "string",
                "description": "to, co już wiesz albo byś przyjął; osoba tylko poprawia. Kilka z listy oddziel średnikiem",
            },
            "strona": {"type": "string", "description": "tylko przy tajne: adres strony, do której jest hasło"},
            "aplikacja": {
                "type": "string",
                "description": "tylko przy tajne, zamiast strony: id usługi z aplikacja_podlacz, do której jest klucz",
            },
            "na_zewnatrz": {
                "type": "boolean",
                "description": "true: od tej danej zależy coś, co wyjdzie do ludzi, kosztuje albo zniknie",
            },
        },
        "required": ["etykieta"],
        "additionalProperties": False,
    },
}


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import APLIKACJA, KOMUNIKATORY, Narzedzie

    return [
        Narzedzie(
            "formularz_zadaj",
            f"Poproś raz, jednym formularzem (do {MAX_POL} pól), o kilka rzeczy, które zna tylko człowiek i bez których "
            "wynik byłby zły: np. dane umowy, terminy, kogo dotyczy, plik. Najpierw poszukaj ich w rozmowie, pamięci, "
            "plikach i aplikacjach; co znajdziesz, wpisz jako propozycję. Nie używaj go, gdy brakuje drobiazgu, który da "
            "się potem zmienić (przyjmij go i powiedz to w wyniku), ani do potwierdzenia wysyłki czy usunięcia. Wywołaj "
            "od razu, gdy widzisz braki albo osoba pyta, czego potrzebujesz, i rób dalej to, co od nich nie zależy. Hasło "
            "do strony: "
            "rodzaj tajne (osoba zapisuje login i hasło w Hasłach Kamila, a Ty dostajesz tylko „zapisane”). Klucz do "
            "usługi z aplikacja_podlacz: rodzaj tajne z aplikacja; o nowy prosisz tylko, gdy usługa odrzuciła stary. Kodów "
            "i numerów kart tędy nie zbierasz. Rodzaj osoba to ktoś z zespołu; ludzi z zewnątrz pytaj polem tekst.",
            {
                "tytul": ("string", True, "czego dotyczą dane, np. „Dane do umowy najmu”"),
                "pola": (POLA, True, "pola w kolejności, najwyżej tyle, ile naprawdę brakuje"),
            },
            _zadaj,
            w_katalogu=True,
            kanal=(*KOMUNIKATORY, APLIKACJA),
        )
    ]
