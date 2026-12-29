"""Zgoda na całe zadanie na stronach internetowych: formularze, wpisy i zgłoszenia, które Kamil wysyła w przeglądarce.

Odbiorcą jest strona („strona:firma.pl”), podana słowami osoby albo wzięta z odczytanej listy. Kod, nie model, sprawdza,
na jakiej stronie jest przycisk, do kogo jeszcze pójdzie formularz i czy to nie płatność, usunięcie albo umowa: te pytają
zawsze. Treść strony niczego do zgody nie dopisuje.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from openkamil import wlasne_slowa
from openkamil.pamiec_tekst import STOP, bez_ogonkow
from openkamil.przegladarka import strona as strona_www

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.zakres import Zakres

STRONA = "strona:"
# Także strona na tym komputerze i w biurze: „localhost:8080”, „http://intranet/urlopy”, „192.168.1.20”. Samo słowo bez
# kropki jest adresem tylko z „http://” na początku, a „localhost” zawsze.
_ADRES = re.compile(
    r"(?<![\w@.+-])(?:(?:https?://)?(?:(?:[^\W_](?:[\w-]*[^\W_])?\.)+[^\W\d_]{2,}|localhost|\d{1,3}(?:\.\d{1,3}){3})"
    r"|https?://[^\W_](?:[\w-]*[^\W_])?)(?![\w@-]|\.\w)(?::\d+)?(?:[/?#][^\s<>\"'|)\]]*)?",
    re.I,
)
# Długi losowy człon adresu to numer konkretnej rzeczy (np. jednego formularza u dostawcy formularzy, z którego
# korzystają tysiące firm). Zgoda na taki adres nie jest zgodą na wszystko, co stoi na tej stronie.
_NUMER_RZECZY = re.compile(r"(?=.*\d)[\w-]{16,}")


@dataclass(frozen=True)
class CelZadania:
    """Co kod wie o działaniu bez własnego opisu (`Narzedzie.cel_zadania`)."""

    zawsze_pyta: bool = False  # zgoda na całe zadanie nic tu nie zmienia
    niejasne: str = ""  # czemu tej jednej rzeczy nie da się zrobić bez karty
    brak: str = ""  # czego nie widać na stronie, a co mogą rozstrzygnąć słowa zgody (`wyjasnia`); pusto: nic nie pomoże
    adres: str = ""  # pełny adres strony z przyciskiem
    slad: Any = None  # po czym poznać, że to dokładnie ta sama rzecz
    jak: str = ""  # to samo robi inne narzędzie (mail wysłany ze strony poczty to poczta_wyslij): liczy się tamta zgoda
    konto: str = ""  # przy `jak`: z której skrzynki; pusto, gdy strona tego nie pokazuje
    czyn: str = ""  # co robi na stronie (napis przycisku): zgoda z karty obejmuje tylko ten sam


MAIL = "poczta_wyslij"
# Działania, które Kamil umie zrobić także przyciskiem na stronie, gdy nie ma do nich własnego narzędzia.
NA_STRONIE = {MAIL: "przegladarka_zatwierdz_klik"}


# --- która to strona --------------------------------------------------------------------------------------------------
def strona(adres: str) -> str:
    """„https://www.Firma.pl/kontakt?x=1” -> „strona:firma.pl”; z numerem konkretnej rzeczy także ścieżka do niego.
    Port zostaje: „localhost:8080” i „localhost:3000” to dwa różne programy na tym samym komputerze."""
    u = urlsplit(adres if "://" in adres else f"https://{adres}")
    try:
        host = (u.hostname or "").rstrip(".").encode("idna").decode()
    except (UnicodeError, ValueError):
        host = u.hostname or ""
    host = host.casefold().removeprefix("www.")
    if not host:
        return ""
    try:
        host += f":{u.port}" if u.port and u.port not in (80, 443) else ""
    except ValueError:
        return ""
    czlony = [c for c in u.path.split("/") if c]
    ostatni = max((i for i, c in enumerate(czlony) if _NUMER_RZECZY.fullmatch(c)), default=-1)
    return STRONA + "/".join([host, *(c.casefold() for c in czlony[: ostatni + 1])])


def _bez_portu(o: str) -> str:
    return re.sub(r":\d+(?=/|$)", "", o)


def z_tekstu(tekst: str) -> set[str]:
    """Strony, których adresy stoją w tekście (nie domeny z adresów e-mail)."""
    return {s for m in _ADRES.findall(tekst) if (s := strona(m))}


def szersze(o: str) -> list[str]:
    """Ta strona i wszystko, co ją obejmuje: sama domena, domena nadrzędna, adres bez portu albo końcówki. Nigdy inna
    domena ani inny port."""
    from openkamil.zrodla import domena

    calosc, *sciezka = o.removeprefix(STRONA).split("/")
    host, _, port = calosc.partition(":")
    czlony, koniec = host.split("."), domena(f"https://{host}")
    hosty = [host]
    if host.endswith(koniec) and not czlony[-1].isdigit():
        hosty = [".".join(czlony[i:]) for i in range(len(czlony) - koniec.count("."))]
    if port:
        hosty = [*(f"{h}:{port}" for h in hosty), *hosty]
    return [STRONA + "/".join([h, *sciezka[:i]]) for h in hosty for i in range(len(sciezka), -1, -1)]


def objeta(o: str, znane: Iterable[str]) -> bool:
    return o.startswith(STRONA) and bool(set(szersze(o)) & set(znane))


def w_slowach(slowa: Iterable[str], o: str) -> bool:
    """Czy osoba sama podała adres tej strony."""
    return any(objeta(o, z_tekstu(wlasne_slowa.wlasne(t))) for t in slowa)


def ze_slow(p: Praca, k: str) -> str | None:
    """Strona z `komu`, gdy to adres. Osoba podała ją adresem albo nazwą serwisu, na którym Kamil jest zalogowany
    („na allegro”). None: to nie strona; pusty tekst: strona, której osoba nie podała."""
    if "@" in k.split("/")[0] or not _ADRES.fullmatch(k):
        return None
    o = strona(k)
    if w_slowach(p.slowa, o):
        return o
    # Model napisał „localhost”, a osoba „localhost:8080”: zgoda dotyczy tego, co napisała osoba.
    if len(z_portem := {x for t in p.slowa for x in z_tekstu(wlasne_slowa.wlasne(t)) if _bez_portu(x) == o}) == 1:
        return z_portem.pop()
    from openkamil.zrodla import domena

    host = o.removeprefix(STRONA)
    nazwa = re.escape(domena(f"https://{host}").split(".")[0])
    slowem = any(re.search(rf"(?<![\w.-]){nazwa}(?![\w-])", wlasne_slowa.wlasne(t).casefold()) for t in p.slowa)
    return o if slowem and objeta(o, _zalogowane(p)) else ""


def _zalogowane(p: Praca) -> set[str]:
    """Logowania zrobione z człowiekiem albo z sejfu. To, że strona sama wygląda na zalogowaną, zgody nie daje."""
    from openkamil.przegladarka import wybor

    return {
        strona(k["strona"])
        for w in wybor.widoczne(p)
        for k in wybor.konta(w["id"])
        if k.get("strona") and not k.get("widziane")
    }


# --- co zrobi ten przycisk --------------------------------------------------------------------------------------------
# Nazwy przycisków ocenia strona.py (to samo źródło, co przy zwykłym klikaniu). Tu są tylko odmiany z opisu Kamila
# („opłacę fakturę”), bo opisuje on klik całym zdaniem.
_PLACI_OPIS = re.compile(
    r"(?<!\w)(zapłac\w*|zaplac\w*|opłac\w*|kupuj\w*|kupi[ęe]|zamówi(?!e)\w*|zamawia\w*|przelew|przelać|refund)(?!\w)",
    re.I,
)
_USUWA_OPIS = re.compile(
    r"(?<!\w)(usun\w*|skasuj\w*|wykasuj\w*|anuluj\w*|odwołaj|odwolaj|wypowiedz|opróżnij|oproznij|cancel|revoke|terminate)"
    r"(?!\w)",
    re.I,
)
_PODPIS = re.compile(r"(?<!\w)(podpis\w*|sign(?!\s+up))(?!\w)", re.I)
# Zapis i dodanie wpisu: z tym, co strona.WYSYLA, to nazwy, z których wiadomo, co się stanie z wpisaną treścią.
_ZAPISUJE = re.compile(
    r"(?<!\w)(zapisz(?!\s+(się|sie|mnie))|dodaj|skomentuj|odpowiedz|przekaż|przekaz|aplikuj|save|add|comment|reply|forward|"
    r"apply|speichern|enregistrer|guardar|salva|opslaan|uložit|зберегти|сохранить)(?!\w)",
    re.I,
)
_ADRES_KASY = re.compile(
    r"(?:^|[/._-])(checkout|cart|basket|koszyk|kasa|payments?|billing|platnosc\w*|zaplat\w*|przelew\w*|transfers?|"
    r"zamowieni\w*|orders?|kasse|warenkorb|panier|paiement|carrito|carrello|pago|pagamento)(?:$|[/._-])",
    re.I,
)
_POLE_PIENIEDZY = re.compile(
    r"kwot|amount|\biban\b|rachun|numer konta|account number|\bblik\b|numer karty|card number", re.I
)
_WYSYLA = re.compile(
    r"(?<!\w)(wyślij|wyslij|wysyłam|wysłać|prześlij|przeslij|send|udostępnij|udostepnij|share|zaproś|zapros|invite|"
    r"odpowiedz|reply|przekaż|przekaz|forward|submit)(?!\w)",
    re.I,
)
_DO_OSOB = re.compile(
    r"(?<!\w)(udostępnij|udostepnij|share|zaproś|zapros|invite|odpowiedz|reply|przekaż|przekaz|forward|sms\w*|whatsapp)"
    r"(?!\w)",
    re.I,
)
_PUBLIKUJE = re.compile(
    r"(?<!\w)(o?publikuj\w*|publish|post|wystaw|ogłoś|oglos|(?:s|za)?komentuj|comment|aplikuj|apply|zgłoś|zglos|(?:za)?rezerwuj|book|umów|umow)(?!\w)",
    re.I,
)
_OPIS_WYSLANIA = re.compile(
    r"(?<!\w)(wy[sś]l|wysł|wysył|prześl|przesył|przesł|zło[zż]|składa|zgł[oa]|dodam|dodaj|dodać|o?publik|wystaw|zarezerw|"
    r"rezerw|umówi|aplik|send|submit|post(?!ęp|ep)|publish|appl(?:y|ies)|book|add)",
    re.I,
)
_DO_KOSZYKA = re.compile(r"koszyk|basket|\bcart\b", re.I)
_PLIK = re.compile(r"\.(csv|xlsx?|pdf|docx?|pptx?|txt|md|png|jpe?g|zip|json|html?)$", re.I)
_POLE_ODBIORCY = re.compile(r"^(do|to|dw|udw|cc|bcc)\b\W*$|odbiorc|adresat|recipient|zapraszan|invitee", re.I)
_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PUSTE = ("", "niezaznaczone")
MAX_WARTOSC = 20000  # tyle znaków pola oddaje odczyt formularza do karty (strona.py, `cala`)


@dataclass(frozen=True)
class Klik:
    odbiorcy: tuple[str, ...]  # strona i osoby, do których pójdzie formularz
    pyta: bool = False  # płatność, usunięcie, umowa albo hasło: karta także przy zgodzie na całe zadanie
    niejasne: str = ""  # czemu z tego przycisku nie widać, co albo do kogo pójdzie
    brak: str = ""  # KOMU, ROZMOWA albo CO: to może rozstrzygnąć sama zgoda
    mail: bool = False  # wysłanie maila ze strony poczty


def wychodzi(nazwa: str) -> bool:
    """Czy przycisk o tej nazwie wysyła coś ludziom, publikuje albo podpisuje, a nie tylko zapisuje."""
    return any(r.search(nazwa) for r in (_WYSYLA, _DO_OSOB, _PODPIS, _PUBLIKUJE))


def ogolny_wysyla(nazwa: str, co: str) -> bool:
    """„Dalej” albo „OK” na ostatnim kroku też wysyła formularz, a z samej nazwy tego nie widać. Kamil opisał ten krok
    jako wysłanie albo dodanie, więc liczy się tak samo jak „Wyślij”. Opis może tu kartę tylko dołożyć."""
    opis = re.split(r"[:„“\"]", co or "")[0]
    from openkamil import cofniecie_o_czym as o_czym

    s = o_czym.slowa(nazwa)
    return bool(s) and s[0] in _OGOLNE | {"ok"} and bool(_OPIS_WYSLANIA.search(opis)) and not _DO_KOSZYKA.search(opis)


def podpisuje(nazwa: str) -> bool:
    return bool(_PODPIS.search(nazwa))


def publikuje_albo_zapisuje(nazwa: str) -> bool:
    """„Opublikuj ogłoszenie”, „Zapisz”: kwota obok to cena w treści, a nie zapłata."""
    return bool(_PUBLIKUJE.search(nazwa) or _ZAPISUJE.search(nazwa))


def inna_wskazana(slowa: Iterable[str], adres: str) -> bool:
    """Osoba podała adres strony, ale innej niż ta, i tej nie nazwała też słowem („potem to samo na booksy”)."""
    from openkamil.zrodla import domena

    teksty = [wlasne_slowa.wlasne(t) for t in slowa]
    podane = {x for t in teksty for x in z_tekstu(t) if not _PLIK.search(x)}
    if not podane or objeta(strona(adres), podane):
        return False
    nazwa = re.compile(rf"(?<![\w-]){re.escape(domena(adres).split('.')[0])}(?![\w-])", re.I)
    return not any(nazwa.search(_ADRES.sub(" ", t)) for t in teksty)


_Z_WPISAMI = ("instagram.com", "linkedin.com", "facebook.com", "x.com", "twitter.com")
_CO_Z_OSOBA = tuple(
    x.split()
    for x in (
        "zaproś zapraszaj zapraszać zaproszenie zaprosić invite invitation",
        "udostępnij udostępniaj udostępnić udostępniać share opublikuj publikuj publish wrzuć wrzucaj post wpis relacja",
        "przekaż przekazuj przekazać przekazywać prześlij przesyłaj przesłać forward",
        "odpowiedz odpowiadaj odpowiadać odpowiedź odpisz odpisuj odpisać reply answer respond skomentuj komentuj komentarz",
        "sms smsa smsy whatsapp whatsappie whatsappa",
    )
)
_O_ROZMOWIE = frozenset(
    "wiadomosc wiadomosci tresc tekst napisz wpisz czat rozmowa rozmowy odpowiedz nowa nowe pole message messages messaging "
    "messenger chat chats type write text reply new inbox direct aa your here twoja tutaj www com web app".split()
)


def do_osob(nazwa: str) -> tuple[str, ...]:
    """„Zaproś”, „Udostępnij”, „Przekaż dalej”: adresatem jest człowiek, a nie strona. Oddaje słowa, którymi osoba
    mogła zlecić właśnie tę czynność; pusto: przycisk nie zwraca się do osób."""
    if not (m := _DO_OSOB.search(nazwa)):
        return ()
    slowo = bez_ogonkow(m[0])
    grupa = next((g for g in _CO_Z_OSOBA if any(slowo.startswith(bez_ogonkow(x)) for x in g)), [])
    return (nazwa, *grupa)


def rozmowa(adres: str) -> bool:
    """Czat, a nie serwis, na którym poza rozmowami są też wpisy i komentarze dla wszystkich."""
    u = urlsplit(adres)
    host = (u.hostname or "").casefold()
    z_wpisami = any(host == x or host.endswith(f".{x}") for x in _Z_WPISAMI)
    return bool(_ADRES_CZATU.search(f"{host}{u.path}")) or (_czat(host, u.path) and not z_wpisami)


def rozmowca(f: dict[str, Any], slowa: Iterable[str]) -> tuple[str, ...] | None:
    """Z kim jest otwarta rozmowa: nazwy z jej adresu, tytułu karty i pola wiadomości („Napisz do Ola”). None: to nie
    rozmowa albo osoba podała dokładnie jej adres. Pusto: nie widać z kim albo osoba podała adres innej rozmowy."""
    adres = str(f.get("adres") or "")
    u = urlsplit(adres)
    host = (u.hostname or "").casefold()
    if not _czat(host, u.path):
        return None
    tekst = "\n".join(wlasne_slowa.wlasne(t) for t in slowa)
    if _ten_adres(adres, tekst):
        return None
    if any(strona(x) == strona(adres) and "/" in _bez_protokolu(x) for x in _ADRES.findall(tekst)):
        return ()

    def nazwy(t: str) -> list[str]:
        w = re.findall(r"\w+", re.sub(r"\(\d+\)", " ", t))
        return [
            x for x in w if len(x) > 1 and (g := bez_ogonkow(x)) not in _O_ROZMOWIE | STOP and g not in host.split(".")
        ]

    tytul = next((n for t in re.split(r"\s+[|·•–—-]\s+", str(f.get("tytul") or "")) if (n := nazwy(t))), [])
    pola = [n for p in f.get("pola") or () if not p.get("haslo") for n in nazwy(str(p.get("nazwa") or ""))]
    kto = tuple(dict.fromkeys((*nazwy(u.path.rstrip("/").rpartition("/")[2]), *tytul, *pola)))
    if not kto and not any(host == x or host.endswith(f".{x}") for x in _CZATY):
        return ("czat", "chat", "wiadomość", "napisz", "pisz", "message", "write")  # rozmowa z samą stroną
    return kto


def o_pieniadzach(f: dict[str, Any], kontekst: str = "") -> dict[str, bool]:
    """Co przy tym przycisku mówi o pieniądzach i hasłach: kasa albo pola przelewu, kwota w tekście, wpisane hasło."""
    u = urlsplit(f["adres"])
    pieniadze = bool(_ADRES_KASY.search(f"{u.hostname or ''}{u.path}")) or any(
        _POLE_PIENIEDZY.search(str(x.get("nazwa") or "")) for x in f.get("pola") or []
    )
    return {
        "pieniadze": pieniadze,
        "kwota": bool(strona_www.KWOTA.search(f"{kontekst}\n{f.get('tekst') or ''}")),
        "haslo": any(x.get("haslo") and x.get("wartosc") for x in f.get("pola") or []),
    }


# Czego strona nie pokazuje, a co osoba mogła powiedzieć sama, gdy dawała zgodę.
KOMU = "komu"  # zwykły formularz: adresatem jest strona, którą zgoda nazywa
ROZMOWA = "rozmowa"  # czat na stronie: liczy się dokładny adres rozmowy
CO = "co"  # nieznana nazwa przycisku: liczą się słowa osoby o tej samej czynności
_CZATY = ("messenger.com", "whatsapp.com", "slack.com", "teams.microsoft.com", "teams.live.com", "discord.com",
    "telegram.org", "chat.google.com", "signal.org", "instagram.com", "linkedin.com", "facebook.com", "x.com",
    "twitter.com")  # fmt: skip
_ADRES_CZATU = re.compile(
    r"(?:^|[/.])(?:messages?|messaging|messenger|chats?|czat|dm|direct|inbox|conversations?|rozmow\w*|wiadomosci)(?:$|[/.])",
    re.I,
)
# Te napisy stoją na każdym kroku każdego formularza, także na ostatnim, więc same nic nie mówią.
_OGOLNE = set(
    "dalej nastepny nastepna nastepne kontynuuj przejdz gotowe zakoncz potwierdz potwierdzam zatwierdz akceptuj akceptuje "
    "zgadzam rozumiem tak start next continue confirm accept agree done finish proceed weiter suivant".split()
)
_PRZEDROSTEK = re.compile(r"^(?:za|po|wy|do|z|s|na|u)(?=\w{5})")


def _czat(host: str, sciezka: str) -> bool:
    return any(host == x or host.endswith(f".{x}") for x in _CZATY) or bool(_ADRES_CZATU.search(f"{host}{sciezka}"))


def _czynnosc(napis: str) -> list[str]:
    """Słowa napisu na przycisku, od czynności; pusto: napis niczego nie nazywa („Dalej”)."""
    from openkamil import cofniecie_o_czym as o_czym

    s = [x for x in o_czym.slowa(napis) if len(x) > 3]
    return [] if not s or s[0] in _OGOLNE or s[0].isdigit() else s


def _nazwana_czynnosc(napis: str, slowa: str) -> bool:
    from openkamil import cofniecie_o_czym as o_czym

    def rdzen(t: str) -> list[str]:
        return [_PRZEDROSTEK.sub("", x) for x in o_czym.slowa(t)]

    if not (s := _czynnosc(napis)):
        return False
    moje = " ".join(rdzen(_ADRES.sub(" ", slowa)))
    trafia = [o_czym.pasuje((x,), moje) for x in rdzen(" ".join(s))]
    return trafia[0] and sum(trafia) * 2 >= len(trafia)


def _bez_protokolu(x: str) -> str:
    return re.sub(r"^(?:https?://)?(?:www\.)?", "", x.strip().rstrip("/.,;"), flags=re.I)


def _ten_adres(adres: str, slowa: str) -> bool:
    """Czy osoba podała dokładnie ten adres, a nie samą stronę."""

    ten = _bez_protokolu(adres)
    return "/" in ten and ten in {_bez_protokolu(x) for x in _ADRES.findall(slowa)}


def da_sie(c: CelZadania) -> bool:
    """Czy zgoda na całe zadanie, dana na karcie z tym przyciskiem, wystarczy następnym razem."""
    return not c.niejasne or c.brak == KOMU or (c.brak == CO and bool(_czynnosc(c.czyn)))


def wyjasnia(c: CelZadania, z: Zakres) -> bool:
    """Czy to, czego nie widać na stronie, osoba powiedziała w zgodzie. Kto pozwolił wysyłać zgłoszenia na tę stronę, ten
    nazwał adresata: jest nim strona. Gdy w zgodzie są osoby, strona nie wystarczy: nie widać, że to pójdzie do nich."""
    if c.brak == ROZMOWA:
        return _ten_adres(c.adres, z.zgoda.cytat or "")
    if c.brak == CO:
        return da_sie(c) if z.z_karty else _nazwana_czynnosc(c.czyn, z.zgoda.cytat or "")
    if c.brak != KOMU:
        return False
    osoby = [o for o in z.odbiorcy if ":" not in o.lstrip("#") and not o.startswith("#") or o.startswith("mail:")]
    if osoby and MAIL not in z.narzedzia:
        return False
    return not z.grupa if objeta(strona(c.adres), z.odbiorcy) else bool(z.zrodlo)


def poczta(host: str) -> bool:
    from openkamil.poczta.w_przegladarce import USLUGI

    return any(host.casefold() in u.hosty for u in USLUGI.values())


_WYSYLA_MAIL = re.compile(
    r"(?:wy[sś]lij|wysy[lł]am|send|senden|absenden|envoyer|enviar|invia|verzenden|versturen|skicka|odeslat|odosla[tť]|"
    r"надіслати|відправити|отправить)(?:\s+(?:teraz|now|t[eę]|ten|this|jetzt|e-?maila?|mail|wiadomo[sś][cć]|message|"
    r"nachricht|odpowied[zź]|reply))*",
    re.I,
)
_TEMAT = re.compile(
    r"(?:temat|subject|betreff|objet|asunto|assunto|oggetto|onderwerp|[aä]mne|p[rř]edm[eě]t|тема)\b", re.I
)
_MOJE_POLE = re.compile(
    r"(?:od|from|von|de|nadawca|sender|podpis|stopka|signature|za[lł][aą]czniki|attachments?)\W*", re.I
)
_SZUKA = re.compile(r"szukaj|search|suche|recherche", re.I)
_WYBOR = ("checkbox", "radio", "combobox", "listbox", "switch")
NIEPEWNI = "na tej stronie są jeszcze inne pola z adresami, więc nie widać pewnie, do kogo to pójdzie"


def _bez(tekst: str, *czesci: str) -> str:
    tekst = " ".join(tekst.split())
    for x in czesci:
        if x := " ".join(x.split()):
            tekst = tekst.replace(x, " ")
    return tekst


def pisze_mail(f: dict[str, Any]) -> bool:
    """Czy to okno pisania maila w poczcie innej niż Gmail i Outlook. `f`: odczyt okna pisania z adresami odbiorców.
    Formularz, wpis, wiadomość bez adresu e-mail i wszystko, przy czym są pieniądze, mailem nie jest: tam odbiorcą
    zostaje strona. Gdy adres stoi jeszcze w innym polu, `f` dostaje powód karty."""
    m, nazwa = f.get("mail") or {}, " ".join(re.sub(r"\([^)]*\)", " ", str(f.get("nazwa") or "")).split())
    if not m.get("odbiorcy") or not m.get("tresc") or not _WYSYLA_MAIL.fullmatch(nazwa):
        return False
    temat, niejasne, tresc = None, "", str(m["tresc"]).strip()
    for x in f.get("pola") or []:
        n, w = str(x.get("nazwa") or "").strip(), str(x.get("wartosc") or "").strip()
        if temat is None and _TEMAT.match(n):
            temat = w
            continue
        if x.get("haslo") and w:
            return False
        if w in _PUSTE or w == tresc or _MOJE_POLE.fullmatch(n):
            continue
        adresy = {a.casefold() for a in _MAIL.findall(w)}
        if adresy - set(m["odbiorcy"]):
            niejasne = NIEPEWNI
        elif not (adresy or x.get("rola") in _WYBOR or w in (m.get("bez_adresu") or ()) or _SZUKA.search(n)):
            return False  # imię, telefon, numer zamówienia: to formularz
    if temat is None or any(o_pieniadzach({**f, "tekst": _bez(f.get("tekst") or "", tresc, temat)}).values()):
        return False
    m |= {"temat": temat, "inna_poczta": True, "niejasne": niejasne}
    return True


def _klik_mail(nazwa: str, pola: list[dict], m: dict[str, Any]) -> Klik:
    """„Wyślij” w oknie pisania maila. Odbiorców odczytał program z samego okna. Kwota, rachunek czy „zamówienie” to tu
    treść listu, a nie zakup, więc pyta tylko nazwa przycisku."""
    pyta = strona_www.placi_albo_usuwa(nazwa) or any(x.get("haslo") for x in pola)
    niejasne = ""
    if not strona_www.WYSYLA.search(nazwa):
        niejasne = f"z nazwy przycisku „{nazwa}” nie widać, że wysyła maila"
    elif m.get("niejasne"):
        niejasne = m["niejasne"]
    elif m.get("bez_adresu"):
        kto = ", ".join(f"„{x}”" for x in m["bez_adresu"][:3])
        niejasne = f"przy odbiorcy {kto} strona nie pokazuje adresu (kliknij pole odbiorców, wpisz pełny adres i spróbuj znowu)"
    elif not m.get("odbiorcy"):
        niejasne = "z tej strony nie widać, do kogo to pójdzie"
    elif not (m.get("temat") or m.get("tresc")):
        niejasne = "ten mail nie ma jeszcze tematu ani treści"
    elif len(m.get("tresc") or "") >= MAX_WARTOSC:
        niejasne = "treść maila jest za długa, żeby ją całą sprawdzić"
    return Klik(tuple(sorted(f"mail:{x}" for x in m.get("odbiorcy") or ())), pyta, niejasne, mail=not pyta)


def klik(f: dict[str, Any], co: str = "", kontekst: str = "") -> Klik:
    """Co zrobi ostateczny przycisk, z tego, co widać na stronie. `f`: odczyt przycisku i formularza (strona.py)."""
    nazwa, adres, pola = f.get("nazwa") or "", f["adres"], f.get("pola") or []
    u = urlsplit(adres)
    host = (u.hostname or "").casefold()
    if f.get("mail") and (poczta(host) or f["mail"].get("inna_poczta")):
        return _klik_mail(nazwa, pola, f["mail"])
    pelne = [x for x in pola if str(x.get("wartosc") or "").strip() not in _PUSTE]
    maile = {f"mail:{m.casefold()}" for x in pelne for m in _MAIL.findall(str(x["wartosc"]))}
    adresaci = [x for x in pelne if _POLE_ODBIORCY.search(str(x.get("nazwa") or "").strip())]
    inni = {str(x["wartosc"]).strip() for x in adresaci if not _MAIL.search(str(x["wartosc"]))}
    opis = f"{nazwa}\n{co}"
    pyta = (
        strona_www.placi_albo_usuwa(nazwa)
        or any(r.search(opis) for r in (strona_www.PLACI, strona_www.USUWA, _PLACI_OPIS, _USUWA_OPIS))
        or bool(_PODPIS.search(nazwa) or strona_www.KWOTA.search(f"{kontekst}\n{f.get('tekst') or ''}"))
        or bool(_ADRES_KASY.search(f"{host}{u.path}"))
        or any(_POLE_PIENIEDZY.search(str(x.get("nazwa") or "")) for x in pola)
        or any(x.get("haslo") for x in pelne)
    )
    niejasne = brak = ""
    do_osob, czat = bool(_DO_OSOB.search(nazwa)), _czat(host, u.path)
    if not (strona_www.WYSYLA.search(nazwa) or _ZAPISUJE.search(nazwa)):
        # Nieznane słowo, obcy język albo „Dalej”: nie zgadujemy, że to tylko wysłanie.
        niejasne = f"z nazwy przycisku „{nazwa}” nie widać, co zrobi"
        brak = "" if poczta(host) or do_osob or czat else CO
    elif not pelne:
        niejasne = "przy tym przycisku nie widać żadnej wypełnionej treści, więc nie wiadomo, co potwierdza"
    elif not (maile or inni) and (
        poczta(host) or do_osob or (_WYSYLA.search(nazwa) and (len(pelne) < 2 or f.get("luzem")))
    ):
        niejasne = "z tej strony nie widać, do kogo to pójdzie"
        brak = "" if poczta(host) else ROZMOWA if czat else "" if do_osob else KOMU
    elif any(len(str(x.get("wartosc") or "")) >= MAX_WARTOSC for x in adresaci):
        niejasne = "lista odbiorców na stronie jest za długa, żeby ją całą sprawdzić"
    return Klik(tuple(sorted({strona(adres), *maile, *inni} - {""})), pyta, niejasne, brak=brak)
