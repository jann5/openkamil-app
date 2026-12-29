"""Slack dla zlecenia z każdego miejsca: kto pyta, co może zobaczyć, i narzędzia slack_szukaj oraz slack_zareaguj.

Zlecenie ze Slacka czyta w imieniu osoby, która napisała. Z okna aplikacji, telefonu i poczty: w imieniu właściciela,
gdy wiemy, kim jest w Slacku, i tylko tam, gdzie odpowiedź czyta wyłącznie on."""

from __future__ import annotations

import logging
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from slack_sdk.errors import SlackApiError

from openkamil import karta_zbiorcza, pliki_rozmowy, po_zgodzie, przeczytane, zgody
from openkamil.kanaly.brak import NIE_WOLNO, POLACZENIE, UPRAWNIENIE, ZLE_PODANE, Brak
from openkamil.pamiec import BladPamieci, NieWiadomo
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.kanaly.slack_szukaj import Adres, Kim, Wynik
    from openkamil.narzedzia import Narzedzie, Podglad, Praca

log = logging.getLogger(__name__)

SZUKAJ, ZAREAGUJ = "slack_szukaj", "slack_zareaguj"
WIADOMOSCI, OSOBY, KANALY = "wiadomosci", "osoby", "kanaly"
PRYWATNIE = "D"  # odpowiedź czyta tylko osoba, a rozmowy w Slacku tu nie ma (okno aplikacji, telefon, poczta)


@dataclass(frozen=True)
class Dostep:
    """W czyim imieniu i skąd czytamy Slacka."""

    client: Any
    zespol: str
    osoba: str
    biezaca: str = PRYWATNIE
    watek: str | None = None
    czyta: str | None = None  # kto czyta odpowiedź w tej rozmowie prywatnej, gdy to nie `osoba`

    @property
    def tutaj(self) -> bool:
        """Zlecenie jest z rozmowy w Slacku, więc „ta rozmowa” coś znaczy."""
        return self.biezaca != PRYWATNIE

    @property
    def klucz(self) -> str:
        return f"slack:{self.zespol}:{self.osoba}"


def _czyja(client: Any, zespol: str, rozmowa: str) -> str:
    """Z kim jest ta rozmowa prywatna. Wynik stałego zadania i zlecenie, na które zgodził się właściciel, trafiają też do
    rozmowy innej osoby, a wtedy czyta je ona, a nie zlecający. BladPamieci (Brak): nie da się tego ustalić."""
    from openkamil.kanaly import slack_szukaj

    kim = slack_szukaj._kim(client)
    if (znana := przeczytane.z_kim(zespol, rozmowa, kim.id)) is not None:
        return znana
    try:
        wiad = client.conversations_history(channel=rozmowa, oldest="0", limit=200).get("messages") or []
    except SlackApiError as e:
        raise BladPamieci(slack_szukaj._co_dalej(e, kim, "tego, z kim jest ta rozmowa prywatna")) from e
    pisza = {m["user"] for m in wiad if m.get("user") and not m.get("bot_id")} - {kim.id}
    if len(pisza) != 1:
        raise BladPamieci(
            Brak(
                "Nie widzę, z kim jest ta rozmowa prywatna, więc nie pokazuję tu niczego z innych miejsc w Slacku. "
                "Wystarczy, że ta osoba napisze tu do Kamila choć jedno słowo; powiedz o tym w wyniku.",
                NIE_WOLNO,
            )
        )
    osoba = pisza.pop()
    przeczytane.prywatna_z(rozmowa, osoba)
    return osoba


def _pisze_stad(p: Praca) -> bool:
    """Własna wiadomość zlecającego z tej rozmowy: wiadomo, że jest jego. Stałe zadanie i zlecenie innej osoby
    (`od_innej`) takiej nie mają."""
    return bool(p.slowa) and p.rutyna is None and p.od_innej is None


def czyta_kto_inny(p: Praca, d: Dostep | None) -> bool:
    """Wynik trafi do rozmowy prywatnej innej osoby niż zlecająca (`d` None: nie wiadomo czyjej)."""
    m = p.miejsce
    if m is None or m.kanal != "slack" or m.rozmowa[:1] not in ("D", "U", "W") or _pisze_stad(p):
        return False
    return d is None or d.czyta is not None


def dostep(p: Praca) -> Dostep:
    """W czyim imieniu czytamy Slacka w tym zleceniu i kto przeczyta odpowiedź. W cudzej rozmowie prywatnej widać tylko
    to, co może zobaczyć i osoba, która zleca, i osoba z tej rozmowy. BladPamieci (Brak): nie da się, i co zamiast
    tego."""
    from openkamil import narzedzia
    from openkamil.kanaly import slack_rozmowa, slack_wpis

    m, czyta = p.miejsce, None
    if m is not None and m.kanal == "slack":
        czyta = po_zgodzie.czyta_inna(p)
        zespol, osoba, biezaca, watek = m.zespol, (p.kto or "").rsplit(":", 1)[-1], m.rozmowa, m.watek
        if slack_rozmowa.to_osoba(biezaca):
            # Rozmowa prywatna, której numeru (D…) jeszcze nie znamy: odpowiedź czyta tylko osoba o tym numerze.
            czyta = None if biezaca == osoba else biezaca
            biezaca, watek = PRYWATNIE, None
    else:
        zespol, osoba = narzedzia._tozsamosc(p, "slack")
        biezaca, watek = PRYWATNIE, None
        if not osoba:
            raise BladPamieci(
                Brak(
                    "Nie wiem, kim ta osoba jest w Slacku, więc nie wiem, co może tam zobaczyć. Niech napisze o tym do "
                    "Kamila w Slacku albo wklei tutaj, co jest potrzebne.",
                    UPRAWNIENIE,
                )
            )
        if not p.gdzie.tylko_osoba() or p.od_innej:
            raise BladPamieci(
                Brak(
                    "Odpowiedź stąd czytają też inni, a Slack pokazuje tu rzeczy jednej osoby. Zaproponuj jej, żeby "
                    "zapytała o to Kamila w rozmowie prywatnej albo w Slacku.",
                    NIE_WOLNO,
                )
            )
    if (client := slack_wpis.klient(zespol)) is None:
        raise BladPamieci(
            Brak(
                tu(
                    "Slack nie jest teraz połączony z tym komputerem, więc go nie czytam. Człowiek może połączyć go "
                    "ponownie w aplikacji OpenKamil; do tego czasu niech wklei tutaj, co jest potrzebne."
                ),
                POLACZENIE,
            )
        )
    if biezaca.startswith("D") and biezaca != PRYWATNIE:
        nieznany = czyta == po_zgodzie.INNA_OSOBA or (czyta is None and not _pisze_stad(p))
        if osoba and nieznany:
            kto = _czyja(client, zespol, biezaca)
            czyta = None if kto == osoba else kto
    return Dostep(client, zespol, osoba, biezaca, watek, czyta)


def pobierz(p: Praca, client: Any, lista: Any) -> str:
    """Pliki ze Slacka do plików zlecenia: tylko te, które narzędzia pokazały w tym zleceniu."""
    from openkamil.kanaly import slack_szukaj

    for id_, f in pliki_rozmowy.do_pobrania(p.wejscie).items():
        p.znalezione_w_slacku.setdefault(id_, f)  # starsze pliki tej rozmowy z listy na początku zlecenia
    linie = []
    numery = slack_szukaj.numery(lista)
    nieznane = [n for n in numery if n not in p.znalezione_w_slacku]
    if nieznane or not numery:
        linie.append(
            "Pobieram tylko pliki pokazane wcześniej w tym zleceniu (na liście plików albo w wyniku szukania)"
            + (f"; nie znam: {', '.join(nieznane)}." if nieznane else ".")
        )
    if do_pobrania := [p.znalezione_w_slacku[n] for n in numery if n in p.znalezione_w_slacku]:
        if p.wejscie is None:
            p.wejscie = Path(tempfile.mkdtemp(prefix="zalaczniki-"))
        linie.append(slack_szukaj.pobierz(client, do_pobrania, p.wejscie))
    return "\n".join(linie)


def adres_z(a: dict, *pola: str) -> Adres | None:
    """Pierwszy adres Slacka z tych pól: model wkleja link także w „czego” albo „kanal”."""
    from openkamil.kanaly import slack_szukaj

    return next((x for k in pola if a.get(k) and (x := slack_szukaj.adres(str(a[k])))), None)


def przeczytaj_adres(d: Dostep, x: Adres, tekst: str) -> Wynik | None:
    """Wiadomość z wątkiem albo plik spod adresu Slacka. None: to sam kanał."""
    from openkamil.kanaly import slack_szukaj

    if x.plik:
        return slack_szukaj.plik_z_linku(d.client, biezaca=d.biezaca, osoba=d.osoba, plik=x.plik, czyta=d.czyta)
    if x.ts:
        return slack_szukaj.czytaj_link(d.client, biezaca=d.biezaca, osoba=d.osoba, adres=tekst, czyta=d.czyta)
    return None


# Słowa, którymi człowiek prosi o przeglądarkę. Samo „strona” to za mało: bywa stroną dokumentu.
_PRZEGLADARKA = re.compile(r"przegl[aą]dar|browser|chrome|safari|firefox|\bbrave\b|\bedge\b|stron\w* slacka", re.I)


def prosi_o_przegladarke(p: Praca, cytat: object) -> bool:
    """Czy właściciel sam poprosił o przeglądarkę: jego słowa z tej rozmowy, w których ona pada."""
    from openkamil.narzedzia import zgoda_w_slowach

    if not cytat or not zgody._jest_wlascicielem(p.zlecajacy) or not _PRZEGLADARKA.search(str(cytat)):
        return False
    return zgoda_w_slowach(p, str(cytat), czytanie=True) is not None


def zamiast_strony(p: Praca, adres: str, na_prosbe: object = None) -> tuple[str, bool]:
    """(tekst, czy mimo to otworzyć stronę) dla adresu, który ma się otworzyć w przeglądarce. Rozmowę i plik ze Slacka
    czyta API, w granicach osoby. Gdy Slack wpuszcza po trochu, Kamil czeka jak każda aplikacja: strona nie jest
    sposobem na limit. Otwiera się tylko właścicielowi (w przeglądarce jest jego konto), gdy sam o nią prosi
    (`na_prosbe`: jego słowa) albo gdy API w ogóle tego nie pokaże. ("", True): to nie adres ze Slacka."""
    from openkamil.kanaly import slack_szukaj, zewnetrzne
    from openkamil.kanaly.brak import NIE_WOLNO, pomoze_strona

    if (x := slack_szukaj.adres(adres)) is None:
        return "", True
    if zewnetrzne.inna_rozmowa(p, {"link": adres}):
        return zewnetrzne.TYLKO_TA_ROZMOWA, False
    d = None
    try:
        d = dostep(p)
        w = przeczytaj_adres(d, x, adres) or slack_szukaj.szukaj(
            d.client,
            biezaca=d.biezaca,
            watek=None,
            osoba=d.osoba,
            czego="",
            kanal=x.kanal,
            dni=slack_szukaj.DNI,
            czyta=d.czyta,
        )
        powod = w.tekst if isinstance(w.tekst, Brak) else None
    except BladPamieci as e:
        powod = e.args[0] if e.args else str(e)
    if powod is not None and czyta_kto_inny(p, d):
        return f"Nie otwieram tej strony Slacka: tę rozmowę czyta inna osoba niż ta, która zleca. {powod}", False
    if getattr(powod, "rodzaj", "") != NIE_WOLNO and prosi_o_przegladarke(p, na_prosbe):
        return "Otwieram stronę Slacka, bo człowiek sam o nią prosi.", True
    if powod is None:
        p.znalezione_w_slacku.update(w.pliki)
        return (
            "To adres ze Slacka, więc nie otwieram go w przeglądarce: czyta go API. Dalej czytaj przez rozmowa_cala "
            f"albo {SZUKAJ}.\n{po_imieniu(d, w).tekst}",
            False,
        )
    if pomoze_strona(powod) and zgody._jest_wlascicielem(p.zlecajacy):
        return f"Przez API Slacka tego nie widać: {powod} Dlatego otwieram stronę.", True
    return f"Nie otwieram tej strony Slacka. {powod}", False


def po_imieniu(d: Dostep, w: Wynik) -> Wynik:
    """Poza Slackiem <@U…> nic człowiekowi nie mówi: w wyniku stoją imiona i nazwy kanałów."""
    from openkamil.kanaly import slack_szukaj, slack_wpis

    if d.tutaj or isinstance(w.tekst, Brak):
        return w
    return slack_szukaj.Wynik(slack_wpis.czytelny(d.klucz, w.tekst), w.pliki)


# --- slack_szukaj -----------------------------------------------------------------------------------------------------
def _kto(d: Dostep, od_kogo: str) -> str:
    """Numer osoby z „od_kogo”: <@U…>, U… albo imię i nazwisko."""
    from openkamil.kanaly import slack_wpis

    if not (k := od_kogo.strip()):
        return ""
    if m := slack_wpis._OSOBA_LINK.match(k):
        return m.group(1)
    if slack_wpis._ID.match(k) and k[0] in "UW":
        return k
    return slack_wpis.osoba_po_imieniu(d.klucz, k if k.startswith("@") else f"@{k}") or ""


def _szukaj(p: Praca, a: dict) -> str:
    from openkamil.kanaly import slack_szukaj, slack_wszedzie

    d, linie = dostep(p), []
    co, czego = str(a.get("co") or WIADOMOSCI), str(a.get("czego") or "").strip()
    if a.get("pobierz"):
        linie.append(pobierz(p, d.client, a["pobierz"]))
        if not any(a.get(k) for k in ("czego", "kanal", "link", "od_kogo", "co")):
            return "\n".join(linie)
    if co == OSOBY:
        return "\n".join([*linie, slack_wszedzie.osoby(d.client, d.osoba, czego.lstrip("@"))])
    if co == KANALY:
        return "\n".join([*linie, slack_wszedzie.kanaly(d.client, d.biezaca, d.osoba, czego.lstrip("#"), d.czyta)])
    x = adres_z(a, "link", "czego", "kanal")
    if a.get("link") and x is None:
        raise BladPamieci(
            Brak("link: podaj link do wiadomości, kanału albo pliku ze Slacka („Kopiuj link”)", ZLE_PODANE)
        )
    if x is not None:
        tekst = next(str(a[k]) for k in ("link", "czego", "kanal") if a.get(k) and slack_szukaj.adres(str(a[k])) == x)
        if (w := przeczytaj_adres(d, x, tekst)) is not None:
            p.znalezione_w_slacku.update(w.pliki)
            return "\n".join([*linie, po_imieniu(d, w).tekst])
        a = {**a, "kanal": x.kanal}
        czego = "" if slack_szukaj.adres(czego) else czego
    kim = slack_szukaj._kim(d.client)
    if kanal := str(a.get("kanal") or "").strip():
        if kanal == "tutaj" and not d.tutaj:
            raise BladPamieci(Brak("kanal: podaj nazwę kanału, bo to zlecenie nie jest ze Slacka", ZLE_PODANE))
        rozmowa, opis = slack_szukaj.gdzie(d.client, d.biezaca, d.osoba, kanal, kim, d.czyta)
        if rozmowa is None:
            raise BladPamieci(opis)
        z = slack_wszedzie.Zakres({rozmowa: _nazwa(d, rozmowa)})
    else:
        z = slack_wszedzie.zakres(d.client, d.biezaca, d.osoba, d.czyta)
        if isinstance(z, Brak):
            raise BladPamieci(z)
    w = slack_wszedzie.przeszukaj(
        d.client,
        z,
        zespol=d.zespol,
        osoba=d.osoba,
        kim=kim,
        czego=czego,
        od_kogo=_kto(d, str(a.get("od_kogo") or "")),
        dni=a.get("dni") or slack_wszedzie.DNI,
    )
    p.znalezione_w_slacku.update(w.pliki)
    return "\n".join([*linie, w.tekst])


def _nazwa(d: Dostep, rozmowa: str) -> str:
    from openkamil.kanaly import slack_wpis

    if rozmowa.startswith("D"):
        return "rozmowa prywatna z Kamilem"
    nazwa = slack_wpis.czytelny(d.klucz, f"<#{rozmowa}>")
    return nazwa if nazwa.startswith("#") else f"kanał {rozmowa}"


# --- wątek i wiadomość, na które odpowiada albo reaguje Kamil ---------------------------------------------------------
@dataclass(frozen=True)
class Wiadomosc:
    kanal: str
    ts: str
    watek: str  # pierwsza wiadomość wątku, także gdy to ona sama
    autor: str
    tresc: str

    def skrot(self) -> str:
        return (f", {self.autor}" if self.autor else "") + (f": „{self.tresc}”" if self.tresc else "")


def do_watku(p: Praca, a: dict) -> Wiadomosc | None:
    """slack_napisz z polem watek: gdzie odpowiedzieć. Kanał i numer wątku trafiają do argumentów, więc po zgodzie
    odpowiedź pójdzie dokładnie pod wiadomość z karty."""
    a.pop("_watek", None)
    if not str(a.get("watek") or "").strip():
        return None
    w = wiadomosc(p, str(a["watek"]), "watek")
    if w.kanal.startswith("D"):
        raise BladPamieci("watek: to ta rozmowa prywatna, więc odpowiedz w niej zwyczajnie, bez slack_napisz")
    a["_watek"] = w.watek
    a["kanal"] = str(a.get("kanal") or "").strip() or f"<#{w.kanal}>"
    return w


def _wolno_pokazac(p: Praca, client: Any, d: Dostep | None, osoba: str, kanal: str) -> bool:
    """Czy na karcie w tej rozmowie może stać treść wiadomości z `kanal`. Bez pewności: nie, wystarczy nazwa kanału."""
    from openkamil.kanaly import slack_szukaj

    if d is not None:
        biezaca, czyta = d.biezaca, d.czyta
    else:
        biezaca, czyta = PRYWATNIE, None if p.gdzie.tylko_osoba() else po_zgodzie.INNA_OSOBA
    try:
        return slack_szukaj._moga_przeczytac(client, biezaca, osoba, kanal, czyta)
    except SlackApiError:
        return False


def wiadomosc(p: Praca, link: str, pole: str) -> Wiadomosc:
    """Wiadomość z linku, w której osoba może coś zrobić: jest na tym kanale i Kamil też. Inaczej BladPamieci."""
    from openkamil import narzedzia
    from openkamil.kanaly import slack_szukaj, slack_wpis

    x = slack_szukaj.adres(link)
    if x is None or not x.ts:
        raise BladPamieci(f"{pole}: podaj link do wiadomości ze Slacka; daje go rozmowa_szukaj i slack_szukaj")
    d = dostep(p) if p.miejsce is not None and p.miejsce.kanal == "slack" else None
    zespol, osoba = (d.zespol, d.osoba) if d is not None else narzedzia._tozsamosc(p, "slack")
    if (client := slack_wpis.klient(zespol)) is None:
        raise BladPamieci("Slack nie jest teraz połączony z tym komputerem. Nic nie zostało zrobione")
    if x.kanal.startswith("D") and not (p.miejsce is not None and p.miejsce.rozmowa == x.kanal):
        raise BladPamieci(f"{pole}: to rozmowa prywatna. Działam tylko w tej, w której padła prośba, i na kanałach")
    kim: Kim = slack_szukaj._kim(client)
    if x.kanal != (p.miejsce.rozmowa if p.miejsce is not None else None):
        # Skutek widać tylko na tamtym kanale, więc wystarczy, że osoba na nim jest, a w cudzej rozmowie też jej osoba.
        czyta = d.czyta if d is not None and d.biezaca.startswith("D") else None
        rozmowa, powod = slack_szukaj.gdzie(client, PRYWATNIE, osoba, x.kanal, kim, czyta)
        if rozmowa is None:
            raise BladPamieci(powod)
        if not _wolno_pokazac(p, client, d, osoba, x.kanal):
            return Wiadomosc(x.kanal, x.ts, x.watek or x.ts, "", "")
    try:
        wiad = client.conversations_replies(channel=x.kanal, ts=x.ts, limit=15).get("messages") or []
    except SlackApiError as e:
        if slack_szukaj._kod(e) != "ratelimited":
            raise BladPamieci(slack_szukaj._co_dalej(e, kim, "tej wiadomości")) from e
        return Wiadomosc(x.kanal, x.ts, x.watek or x.ts, "", "")  # adres wystarczy, podglądu treści nie będzie
    m = next((w for w in wiad if w.get("ts") == x.ts), None)
    if m is None:
        raise BladPamieci(slack_szukaj.NIE_MA_WIADOMOSCI)
    slack_wpis._nazwa_osoby(client, m.get("user") or "")
    autor = "Kamil" if m.get("user") == kim.id else slack_wpis._osoby.get(m.get("user") or "", "")
    tresc = slack_wpis.czytelny(f"slack:{zespol}:{osoba}", slack_szukaj._skrot(slack_szukaj._tresc(m)))
    return Wiadomosc(x.kanal, x.ts, m.get("thread_ts") or x.ts, autor, tresc)


# --- slack_zareaguj ---------------------------------------------------------------------------------------------------
# Najczęstsze emotki, gdy model poda znak zamiast nazwy. Pozostałe podaje nazwą, tak jak w Slacku.
EMOTKI = {
    "👍": "+1", "👎": "-1", "✅": "white_check_mark", "☑": "ballot_box_with_check", "✔": "heavy_check_mark",
    "❌": "x", "❤": "heart", "🎉": "tada", "👀": "eyes", "🙏": "pray", "🔥": "fire", "🚀": "rocket", "👏": "clap",
    "💯": "100", "😂": "joy", "😄": "smile", "😀": "grinning", "😊": "blush", "🙂": "slightly_smiling_face",
    "😉": "wink", "😍": "heart_eyes", "😢": "cry", "😮": "open_mouth", "🤔": "thinking_face", "👋": "wave",
    "👌": "ok_hand", "💪": "muscle", "🙌": "raised_hands", "🤝": "handshake", "⭐": "star", "💡": "bulb",
    "⚠": "warning", "❗": "exclamation", "❓": "question", "⏳": "hourglass_flowing_sand", "📌": "pushpin",
    "🤖": "robot_face", "🥳": "partying_face", "😅": "sweat_smile", "🎂": "birthday",
}  # fmt: skip
_BLEDY = {
    "invalid_name": "nie ma w tym Slacku emotki „{e}”. Podaj nazwę taką, jaką pokazuje Slack, np. +1, tada, eyes",
    "message_not_found": "tej wiadomości już nie ma w Slacku",
    "no_item_specified": "tej wiadomości już nie ma w Slacku",
    "not_in_channel": "Kamila nie ma na tym kanale. Osoba doda go tam poleceniem /invite @Kamil",
    "channel_not_found": "Kamila nie ma na tym kanale. Osoba doda go tam poleceniem /invite @Kamil",
    "is_archived": "ten kanał jest zarchiwizowany",
    "thread_locked": "ten wątek jest zamknięty",
    "too_many_emoji": "ta wiadomość ma już najwięcej różnych emotek, ile pozwala Slack",
    "too_many_reactions": "ta wiadomość ma już najwięcej reakcji, ile pozwala Slack",
    "missing_scope": "Kamil nie ma w tym Slacku uprawnienia do reakcji",
}


def _emotka(tekst: str) -> str:
    t = (tekst or "").strip().strip(":").replace("\ufe0f", "").strip()
    t = EMOTKI.get(t, t).casefold()
    if not t or any(z.isspace() for z in t) or not t.isascii():
        raise BladPamieci("emotka: podaj jedną, nazwą jak w Slacku, np. +1, white_check_mark, tada, eyes")
    return t


def _podglad_reakcji(p: Praca, a: dict) -> Podglad:
    from openkamil import narzedzia

    e, w = _emotka(a.get("emotka") or ""), wiadomosc(p, str(a.get("link") or ""), "link")
    gdzie = _nazwa_do_karty(p, w.kanal)
    tytul = f"{'Zdjąć' if a.get('zdejmij') else 'Dodać'} reakcję :{e}: w Slacku"
    return narzedzia.Podglad(tytul, f":{e}: przy wiadomości{w.skrot()}", komu=gdzie, dokad="Slack, jako reakcja Kamila")


def _nazwa_do_karty(p: Praca, kanal: str) -> str:
    from openkamil import narzedzia
    from openkamil.kanaly import slack_wpis

    return slack_wpis.czytelny(narzedzia._klucz_w_slacku(p), f"<#{kanal}>") if kanal[:1] != "D" else "ta rozmowa"


def _dzialanie_reakcji(p: Praca, a: dict) -> zgody.Dzialanie:
    from openkamil import narzedzia
    from openkamil.kanaly import slack_szukaj

    x = slack_szukaj.adres(str(a.get("link") or ""))
    return zgody.Dzialanie(
        p.zlecajacy,
        zgody.SLACK_WPIS,
        (f"slack:{narzedzia._tozsamosc(p, 'slack')[0]}:{x.kanal if x else ''}",),
        f"reakcja :{str(a.get('emotka') or '').strip(': ')}:",
        narzedzie=ZAREAGUJ,
        zespol=p.gdzie.zespol,
        tytul="reakcja na wiadomość w Slacku",
    )


def _zareaguj(p: Praca, a: dict) -> str:
    from openkamil import narzedzia
    from openkamil.kanaly import slack_szukaj, slack_wpis

    e, x = _emotka(a.get("emotka") or ""), slack_szukaj.adres(str(a.get("link") or ""))
    client = slack_wpis.klient(narzedzia._tozsamosc(p, "slack")[0])
    if x is None or not x.ts or client is None:
        raise BladPamieci("Slack nie jest teraz połączony z tym komputerem. Nic nie zostało zrobione")
    zdejmij = bool(a.get("zdejmij"))
    try:
        (client.reactions_remove if zdejmij else client.reactions_add)(channel=x.kanal, timestamp=x.ts, name=e)
    except SlackApiError as blad:
        kod = slack_szukaj._kod(blad)
        if kod == "already_reacted":
            return f"Reakcja :{e}: od Kamila już tam jest."
        if kod == "no_reaction":
            return f"Reakcji :{e}: od Kamila tam nie było. Cudzych reakcji nie da się zdjąć."
        if kod in slack_wpis._NIEPEWNE:
            raise NieWiadomo("Slack nie potwierdził reakcji. Nie wiadomo, czy jest.") from None
        raise BladPamieci(_BLEDY.get(kod, f"Slack nie przyjął reakcji ({kod})").format(e=e)) from None
    return f"Reakcja :{e}: {'zdjęta' if zdejmij else 'dodana'}."


def narzedzia() -> list[Narzedzie]:
    from openkamil.kanaly import slack_wszedzie
    from openkamil.narzedzia import ZGODA, Narzedzie

    return [
        Narzedzie(
            SZUKAJ,
            "Szukaj w całym Slacku przez API, bez przeglądarki i logowania: wiadomości i pliki ze wszystkich kanałów, na "
            "których są osoba zlecająca i Kamil, osoby i kanały. Z link czyta wiadomość z wątkiem, kanał albo plik. "
            "Działa z każdego miejsca, także z okna aplikacji. Wynik podaje linki i mówi, czego nie sprawdził i co "
            "wtedy zrobić. Tylko czyta.",
            {
                "czego": ("string", False, "słowa, których szukać, albo imię czy nazwa; puste: najnowsze po kolei"),
                "co": (
                    {"type": "string", "enum": [WIADOMOSCI, OSOBY, KANALY]},
                    False,
                    "czego szukasz; domyślnie wiadomosci (razem z plikami)",
                ),
                "kanal": ("string", False, "tylko ten kanał: #nazwa, <#C…> albo link; puste: wszystkie dostępne"),
                "od_kogo": ("string", False, "tylko od tej osoby: imię i nazwisko albo <@U…>"),
                "link": ("string", False, "dowolny link ze Slacka: do wiadomości, kanału albo pliku"),
                "dni": ("integer", False, f"jak daleko wstecz, domyślnie {slack_wszedzie.DNI}, najwyżej 365"),
                "pobierz": (
                    {"type": "array", "items": {"type": "string"}},
                    False,
                    'numery plików z wyniku, np. ["F0123ABCD"]: kopiuje je do plików zlecenia',
                ),
            },
            _szukaj,
            "Slacka czytaj tędy, nie przez przeglądarkę. Cały długi wątek albo kanał po kolei: rozmowa_cala.",
            kanal="slack",
            zewszad=True,
            pliki=True,
            czyta=True,
        ),
        Narzedzie(
            ZAREAGUJ,
            "Dodaj emotkę pod wiadomością w Slacku albo zdejmij swoją, jako Kamil. Gdy osoba sama o to prosi (jej słowa "
            f"w {ZGODA}), dzieje się od razu; inaczej najpierw zatwierdza kartę.",
            {
                "link": ("string", True, "link do wiadomości; daje go rozmowa_szukaj i slack_szukaj"),
                "emotka": ("string", True, "nazwa jak w Slacku, np. +1, white_check_mark, tada, albo sam znak 👍"),
                "zdejmij": ("boolean", False, "true: zdejmij reakcję Kamila"),
            },
            _zareaguj,
            podglad=_podglad_reakcji,
            wraca=False,
            razem=karta_zbiorcza.lista,
            kanal="slack",
            w_zakresie="pisać na Slacku",
            w_katalogu=True,
            zewszad=True,
            dzialanie=_dzialanie_reakcji,
        ),
    ]
