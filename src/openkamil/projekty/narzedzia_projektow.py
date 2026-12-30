"""Narzędzia Kamila do stron i aplikacji, które sam robi: uruchom, sprawdź, popraw, pokaż człowiekowi.

Uruchomienie i sprawdzanie nic nie wysyłają i nie pytają o zgodę: Kamil klika po kopii do prób (`wersje.py`), a jej
program działa w piaskownicy. Do człowieka idzie dopiero to, co Kamil pokaże przez projekt_pokaz, razem z odpowiedzią, a
prawdziwe wpisy ludzi obsługuje `narzedzia_wersji.py`.
"""

from __future__ import annotations

import http.client
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from openkamil import komputer, projekty, zgody
from openkamil.pamiec import WLASCICIEL, BladPamieci
from openkamil.projekty import bramka, dla_innych, kod, pliki, rejestr, serwer, wersje
from openkamil.projekty.rejestr import FOLDER, USTAWIENIA, Projekt, Ustawienia

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)

DZIENNIK = 3000
MAX_BLEDOW = 20
MAX_NA_LISCIE = 30

_ZMIANY = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "stare": {"type": "string", "description": "fragment dokładnie tak, jak jest w pliku, z wcięciami"},
            "nowe": {"type": "string", "description": "co ma być w tym miejscu; pusty tekst usuwa fragment"},
            "wszystkie": {"type": "boolean", "description": "true: zmień każde wystąpienie"},
        },
        "required": ["stare", "nowe"],
    },
}
_ZBIORY = {
    "type": "object",
    "additionalProperties": {
        "type": "object",
        "properties": {
            "dostep": {"type": "string", "enum": list(rejestr.DOSTEPY)},
            "pola": {"type": "object"},
        },
    },
}
_LACZY = {"type": "array", "items": {"type": "string"}}


# --- czyj projekt -----------------------------------------------------------------------------------------------------
def _folder(p: Praca) -> Path:
    from openkamil.narzedzia import _folder as folder

    return folder(p).resolve()


def _wszystko_moje(p: Praca) -> bool:
    """Właściciel w rozmowie sam na sam widzi też projekty z kanałów: to jego komputer i nikt inny tego nie czyta."""
    return p.gdzie.osoba == WLASCICIEL and p.gdzie.prywatna


def _dostepne(p: Praca, *, usuniete: bool = False) -> list[Projekt]:
    """`usuniete`: także te, po których zostały już tylko kopie zapasowe."""
    foldery = [_folder(p)]
    if (zespolu := komputer.folder_zespolu(foldery[0])) is not None and zespolu.is_dir():
        foldery.append(zespolu.resolve())
    lista = [x for f in foldery for x in rejestr.w_folderze(f)]
    znane, wszystko = {x.id for x in lista}, _wszystko_moje(p)
    for x in rejestr.wszystkie():
        if x.id in znane or not (wszystko or x.praca in foldery):
            continue
        if wersje.istnieje(x) or (usuniete and wersje.lista_kopii(x)):
            lista.append(x)
    return lista


def _wolno_zmieniac(p: Praca, x: Projekt) -> bool:
    """Projekt zespołu z rozmowy prywatnej innej osoby można obejrzeć, a zmienia się go tam, gdzie widzi to zespół."""
    return x.praca == _folder(p) or _wszystko_moje(p)


def wlasny(p: Praca, x: Projekt) -> bool:
    """Czy ta aplikacja jest osoby, która teraz pisze: ona o nią prosiła albo to właściciel OpenKamila."""
    if p.od_innej:  # polecenie przyszło z treści od innej osoby
        return False
    kto = p.zlecajacy or ""
    return p.gdzie.osoba == WLASCICIEL or bool(kto and x.kto == kto) or zgody._jest_wlascicielem(kto)


def _znajdz(p: Praca, nazwa: str, *, usuniete: bool = False) -> Projekt | None:
    n = rejestr.nazwa_folderu(nazwa.removeprefix(f"{FOLDER}/"))
    x = next((x for x in _dostepne(p, usuniete=usuniete) if x.nazwa == n), None)
    if x is not None:
        wersje.odtworz_roboczy(x)  # gdy folder ktoś posprzątał, a ludzie mają działającą wersję
    return x


def _projekt(p: Praca, a: dict, *, usuniete: bool = False) -> Projekt:
    nazwa = str(a.get("nazwa") or "").strip()
    if (x := _znajdz(p, nazwa, usuniete=usuniete)) is not None:
        return x
    sa = ", ".join(f"„{x.nazwa}”" for x in _dostepne(p)[:MAX_NA_LISCIE])
    raise BladPamieci(
        f"nie ma projektu „{nazwa}”. "
        + (f"Są: {sa}. " if sa else "Nie ma jeszcze żadnego. ")
        + f"Nowy: zapisz jego pliki w {FOLDER}/<nazwa>/ (kod_zmien z „tresc”), a potem projekt_uruchom"
    )


def _korzen(p: Praca, sciezka: str, *, zmiana: bool) -> Path:
    """W którym folderze leży ta ścieżka: tej rozmowy, a pliki projektu tam, gdzie jest projekt."""
    tu = _folder(p)
    czesci = sciezka.replace("\\", "/").removeprefix("./").split("/")
    if czesci[0] != FOLDER or len(czesci) < 2 or pliki.jest_folder(tu, "/".join(czesci[:2])):
        return tu
    x = _znajdz(p, czesci[1])
    if x is None:
        return tu
    if zmiana:
        _zmienialny(p, x)
    return x.praca


def _zmienialny(p: Praca, x: Projekt) -> None:
    if not _wolno_zmieniac(p, x):
        raise BladPamieci(
            f"„{x.nazwa}” to projekt całego zespołu, a to rozmowa prywatna. Zmień go w kanale albo wątku zespołu, a gdy "
            f"osoba chce własną wersję, zrób ją pod inną nazwą: przeczytaj jego pliki (kod_szukaj z folder="
            f"„{x.folder}”) i zapisz je w {FOLDER}/<nowa nazwa>/"
        )


# --- uruchomienie -----------------------------------------------------------------------------------------------------
def _uruchom(p: Praca, a: dict) -> str:
    nazwa = rejestr.nazwa_folderu(str(a.get("nazwa") or "").removeprefix(f"{FOLDER}/"))
    if not nazwa:
        raise BladPamieci("nazwa: krótka nazwa projektu, np. „kalkulator-rat” (taka jak jego folder)")
    x = _znajdz(p, nazwa)
    if x is None or not pliki.jest_folder(x.praca, x.folder):
        tu = _folder(p)
        if not pliki.jest_folder(tu, f"{FOLDER}/{nazwa}"):
            raise BladPamieci(
                f"nie ma folderu {FOLDER}/{nazwa}. Najpierw zapisz w nim pliki: stronę {FOLDER}/{nazwa}/index.html "
                "(kod_zmien z „tresc”) albo kod aplikacji, a potem uruchom jeszcze raz. Co już jest, pokaże "
                "projekt_stan bez nazwy"
            )
        x = rejestr.zaloz(tu, nazwa, p.zlecajacy or "")
    _zmienialny(p, x)
    if not x.kto and wersje.wydanie(x) is None:  # nikt go jeszcze nie dostał, więc powstaje właśnie dla tej osoby
        rejestr.przypisz(x.id, p.zlecajacy or "")
    u = rejestr.zmien_ustawienia(
        x, {k: a.get(k) for k in ("tytul", "start", "budowanie", "wynik", "spa", "zbiory", "laczy_z")}
    )
    linie = [_zbuduj(x, u.budowanie)] if u.budowanie else []
    t = na_probe(x, u)
    if t.dziennik:
        linie.append(f"Program wypisał na starcie:\n{t.dziennik}")
    if u.zbiory:
        linie.append(
            f"Zapis danych: {', '.join(f'/api/dane/{z}' for z in u.zbiory)}. Pola wpisu są w „dane”, więc na stronie: "
            "(await (await fetch(adres)).json()).wpisy.map(w => w.dane)."
        )
    dziala = t.stan < 400
    linie.insert(
        0,
        f"Kopia do prób projektu „{u.tytul}” {'działa' if dziala else 'odpowiada błędem'}: {bramka.adres(t.projekt)}\n"
        + _czym_jest_kopia(x),
    )
    if wersje.wydanie(x) is None:
        linie.insert(1, dla_innych.kto_otworzy(p))
    linie.append(t.opis)
    if t.strata:
        linie.append(f"Uwaga, nowa wersja gubi wpisy ludzi, na razie tylko w tej kopii:\n{opis_straty(t.strata)}")
    linie.append(
        "Adres kopii jest stały: po zmianie plików strony wystarczy ją odświeżyć"
        + (
            ", a po zmianie kodu programu uruchom projekt jeszcze raz."
            if u.rodzaj == "aplikacja"
            else " (przy budowaniu: uruchom projekt jeszcze raz)."
            if u.budowanie
            else "."
        )
    )
    linie.append(
        "Teraz sprawdź to jak użytkownik: otwórz adres przez przegladarka_otworz, przeklikaj najważniejsze rzeczy (w kopii "
        "klikasz i wpisujesz wszystko od razu, także próbne hasła i „Usuń”), a potem projekt_stan pokaże błędy strony "
        "i programu. Na koniec projekt_pokaz, także po małej zmianie: dopiero on daje ludziom nową wersję, z ich wpisami, a "
        "człowiekowi obraz i przycisk otwarcia. Adresu kopii nie wklejaj w odpowiedź, bo jest tylko do Twoich prób."
        if dziala
        else "Popraw to i uruchom jeszcze raz."
    )
    return "\n\n".join(linie)


def _czym_jest_kopia(x: Projekt) -> str:
    from openkamil.projekty.narzedzia_wersji import opis_zbiorow

    if wersje.wydanie(x) is None:
        return (
            "To osobne miejsce do sprawdzania: możesz tu wszystko klikać, zapisywać i usuwać, a próbne wpisy nie trafią do "
            "człowieka. On nie ma jeszcze żadnej wersji."
        )
    wpisy = opis_zbiorow(x)
    return (
        "To nowy kod i osobna kopia tego, co zapisali ludzie"
        + (f" ({wpisy})" if wpisy else " (nic jeszcze nie zapisali)")
        + ": możesz tu wszystko klikać, zapisywać i usuwać, ich prawdziwych wpisów to nie dotyka. Ludzie mają dalej "
        "poprzednią wersję."
    )


def opis_straty(strata: list[str]) -> str:
    return (
        "- " + "\n- ".join(strata) + "\n"
        "Takiej wersji projekt_pokaz nie wyda. Popraw kod, żeby przy starcie przeniósł stare wpisy do nowego układu "
        "(dopisał kolumnę przez ALTER TABLE, przepisał je do nowej tabeli albo pliku), i niczego nie zakładał od nowa, gdy "
        "dane już są. Gdy to człowiek poprosił o usunięcie wpisów, usuń je przez projekt_wpisy."
    )


@dataclass
class Proba:
    """Kopia do prób zaraz po uruchomieniu."""

    projekt: Projekt
    stan: int
    opis: str
    dziennik: str
    strata: list[str]


def na_probe(x: Projekt, u: Ustawienia) -> Proba:
    """Nowy kod na świeżej kopii danych ludzi, uruchomiony i odwiedzony raz."""
    if u.rodzaj != "aplikacja":
        _wymagaj_strony(x, u)
    t, dziennik = wersje.przygotuj_probe(x, u), ""
    bramka.zapomnij_bledy(t.id)
    if u.rodzaj == "aplikacja":
        try:
            dziennik = serwer.uruchom(t, u).dziennik(DZIENNIK)
        except BladPamieci as e:
            if wersje.wydanie(x) is None:
                raise
            raise BladPamieci(f"{e}\n\nLudzie mają dalej poprzednią, działającą wersję.") from e
    stan, opis = sprawdz_strone(t)
    return Proba(t, stan, opis, dziennik, wersje.strata_w_probie(x))


def _zbuduj(x: Projekt, polecenie: str) -> str:
    w = serwer.zbuduj(x, polecenie)
    wyjscie = str(w.wyjscie or "").strip()[-DZIENNIK:]
    if w.kod_wyjscia != 0:
        czemu = (
            f"trwało ponad {serwer.BUDOWANIE_S} s"
            if getattr(w, "przekroczony_czas", False)
            else f"zakończyło się błędem (kod {w.kod_wyjscia})"
        )
        raise BladPamieci(
            f"budowanie projektu {czemu}, więc strona się nie zmieniła. Popraw przyczynę i uruchom jeszcze raz.\n\n"
            f"Koniec wyjścia:\n{wyjscie}"
        )
    return "Budowanie się udało." + (f" Koniec wyjścia:\n{wyjscie[-800:]}" if wyjscie else "")


def _wymagaj_strony(x: Projekt, u: Ustawienia) -> None:
    gdzie = x.folder if u.wynik == "." else f"{x.folder}/{u.wynik}"
    if pliki.jest_plik(x.praca, f"{gdzie}/index.html"):
        return
    html = [n for n, _ in kod.lista(x.praca, x.folder, "index.html")[0]]
    rada = ""
    if html:
        f = html[0].removeprefix(f"{x.folder}/").removesuffix("index.html").strip("/") or "."
        rada = f" Jest {html[0]}: podaj wynik=„{f}”."
    raise BladPamieci(
        f"w {gdzie} nie ma pliku index.html, od którego zaczyna się strona.{rada} Gdy projekt się buduje, podaj "
        "„budowanie” (np. npm install && npm run build) i „wynik” (np. dist), a gdy to program z własnym serwerem, podaj "
        "„start” (np. node server.js; port z $PORT)"
    )


def sprawdz_strone(x: Projekt) -> tuple[int, str]:
    """Jedno wejście na stronę główną, żeby Kamil od razu wiedział, że odpowiada."""
    u = urlsplit(bramka.adres(x))
    try:
        c = http.client.HTTPConnection("127.0.0.1", u.port or 80, timeout=30)
        try:
            c.request("GET", "/", headers={"Host": u.netloc, "Accept": "text/html"})
            r = c.getresponse()
            r.read(200_000)
            stan = r.status
        finally:
            c.close()
    except (OSError, http.client.HTTPException) as e:
        return 500, f"Strona główna nie odpowiedziała: {type(e).__name__}."
    if stan in (401, 403):
        return 200, f"Strona główna wymaga logowania (kod {stan})."
    if stan == 404:
        return 200, "Strona główna „/” daje 404. Gdy to samo API, tak ma być; inaczej dodaj stronę pod „/”."
    if stan >= 400:
        s = serwer.ostatni(x.id)
        d = f"\nDziennik programu:\n{s.dziennik(DZIENNIK)}" if s is not None else ""
        return stan, f"Strona główna oddaje błąd {stan}.{d}"
    return stan, f"Strona główna odpowiada (kod {stan})."


# --- stan i błędy -----------------------------------------------------------------------------------------------------
def _stan(p: Praca, a: dict) -> str:
    from openkamil.projekty import pokaz
    from openkamil.projekty.narzedzia_wersji import opis_zbiorow, tresc_zbioru

    if not str(a.get("nazwa") or "").strip():
        return _lista(p)
    x = _projekt(p, a)
    if zbior := str(a.get("zbior") or "").strip():
        return tresc_zbioru(p, x, zbior, z_proby=bool(a.get("z_proby")))
    u = rejestr.ustawienia_projektu(x)
    t, u_ludzi = wersje.proba(x), wersje.wydanie(x) is not None
    linie = [f"„{u.tytul}” ({x.folder})."]
    if u_ludzi:
        y = wersje.ludzi(x)
        linie.append(f"Wersja ludzi, z ich prawdziwymi wpisami: {bramka.adres(y)}, {_czy_dziala(y)}.")
        if link := pokaz.link_czlowieka(p, x):
            linie.append(link)
        if zapisane := opis_zbiorow(x):
            linie.append(f"Wpisy ludzi: {zapisane}. Treść pokaże projekt_stan z „zbior”, usuwa je projekt_wpisy.")
        if n := sum(not k.get("robocza") for k in wersje.lista_kopii(x)):
            linie.append(f"Wcześniejsze wersje do przywrócenia: {n} (projekt_cofnij).")
        if wersje.niewydane(x):
            linie.append("W folderze są zmiany, których ludzie jeszcze nie mają: da je projekt_pokaz.")
    else:
        linie.append("Człowiek nie dostał jeszcze żadnej wersji: da mu ją projekt_pokaz.")
    if t is not None:
        stara = "" if u.rodzaj == "strona" or wersje.proba_aktualna(x) else " Ma starszy kod niż folder projektu."
        linie.append(f"Kopia do prób, na której wolno wszystko: {bramka.adres(t)}, {_czy_dziala(t)}.{stara}")
        if zapisane := opis_zbiorow(x, z_proby=True):
            linie.append(f"Wpisy w kopii do prób: {zapisane}.")
    else:
        linie.append("Kopii do prób teraz nie ma: do sprawdzania zrobi ją projekt_uruchom.")
    for y, gdzie in ((t, "w kopii do prób"), (wersje.ludzi(x) if u_ludzi else None, "u ludzi")):
        if y is None:
            continue
        bledy = opis_bledow(bramka.bledy(y.id), gdzie)
        bramka.zapomnij_bledy(y.id)
        linie.append(bledy or f"Od ostatniego sprawdzenia strona {gdzie} nie zgłosiła żadnego błędu.")
        if (s := serwer.ostatni(y.id)) is not None and (d := s.dziennik(DZIENNIK)):
            linie.append(f"Koniec dziennika programu {gdzie}:\n{d}")
    return "\n\n".join(linie)


def _czy_dziala(y: Projekt) -> str:
    if rejestr.ustawienia_projektu(y).rodzaj != "aplikacja":
        return "zwykła strona, działa stale"
    s = serwer.ostatni(y.id)
    if s is not None and s.skonczony.is_set() and s.powod:
        return f"program nie działa: {s.powod}"
    return "program działa" if s is not None and s.dziala() else "program teraz śpi i wstanie po wejściu na adres"


def opis_bledow(bledy: list[bramka.Wpis], gdzie: str = "") -> str:
    if not bledy:
        return ""
    linie = [
        f"- [{w.rodzaj}] {w.tekst}" + (f" ({w.strona})" if w.strona else "") + (f", {w.ile} razy" if w.ile > 1 else "")
        for w in bledy[-MAX_BLEDOW:]
    ]
    return f"Błędy strony{f' {gdzie}' if gdzie else ''} od ostatniego sprawdzenia:\n" + "\n".join(linie)


def _lista(p: Praca) -> str:
    lista = _dostepne(p)
    if not lista:
        return (
            f"Nie ma jeszcze żadnego projektu. Nowy: zapisz pliki w {FOLDER}/<nazwa>/ (kod_zmien z „tresc”) i "
            "projekt_uruchom."
        )
    linie = []
    for x in lista[:MAX_NA_LISCIE]:
        try:
            u = rejestr.ustawienia_projektu(x)
            opis = f"„{u.tytul}”, {'aplikacja z własnym programem' if u.rodzaj == 'aplikacja' else 'strona'}"
        except BladPamieci as e:
            opis = f"ustawienia do poprawy: {e}"
        kiedy = max(
            (st.st_mtime for _, st in pliki.przejdz(x.praca, x.folder, pomijaj=kod.POMIJANE, limit=2000)), default=0
        )
        zmieniony = f", zmieniony {time.strftime('%Y-%m-%d', time.localtime(kiedy))}" if kiedy else ""
        cudzy = "" if _wolno_zmieniac(p, x) else ", projekt zespołu: tu tylko do oglądania"
        u_kogo = "" if wersje.wydanie(x) is not None else ", jeszcze niepokazany"
        linie.append(f"- {x.nazwa}: {opis}, {x.folder}{zmieniony}{u_kogo}{cudzy}")
    wiecej = f"\nI jeszcze {len(lista) - MAX_NA_LISCIE}." if len(lista) > MAX_NA_LISCIE else ""
    return (
        "Projekty:\n" + "\n".join(linie) + wiecej + "\n\nŻeby coś zmienić, popraw pliki tego projektu (kod_szukaj, "
        "kod_zmien) i uruchom go pod tą samą nazwą: adres i wpisy ludzi zostają."
    )


def _zatrzymaj(p: Praca, a: dict) -> str:
    x = _projekt(p, a)
    _zmienialny(p, x)
    # Oba, bez skracania: człowiek ma w ludzkiej wersji ten sam program co Kamil w kopii do prób.
    if any([serwer.zatrzymaj(i, "zatrzymany na życzenie") for i in (x.id, x.id + rejestr.PROBA)]):
        return f"Program projektu „{x.nazwa}” zatrzymany. Pliki i dane zostały; wstanie po projekt_uruchom albo wejściu na adres."
    return f"Projekt „{x.nazwa}” nie ma teraz działającego programu, więc nie ma czego zatrzymywać. Pliki zostają."


# --- dla człowieka ----------------------------------------------------------------------------------------------------
def _pokaz(p: Praca, a: dict) -> str | tuple[str, bytes, str]:
    from openkamil.projekty import pokaz

    x = _projekt(p, a)
    return pokaz.pokaz(p, x)


# --- kod --------------------------------------------------------------------------------------------------------------
def _kod_zmien(p: Praca, a: dict) -> str:
    plik = str(a.get("plik") or "").strip()
    zmiany, tresc = a.get("zmiany"), a.get("tresc")
    if not plik or bool(zmiany) == (tresc is not None):
        raise BladPamieci(
            "podaj „plik” i jedno z dwóch: „zmiany” (fragmenty do podmiany w istniejącym pliku) albo „tresc” (cała treść "
            "nowego pliku)"
        )
    korzen = _korzen(p, plik, zmiana=True)
    if zmiany:
        z = kod.zmien(korzen, plik, zmiany)
        gdzie = ", ".join(map(str, z.miejsca[:20]))
        t = f"Zmienione w „{plik}”: {_ile(len(z.miejsca), 'miejsce', 'miejsca', 'miejsc')} (linie: {gdzie}). Reszta pliku bez zmian."
    else:
        z = kod.zapisz(korzen, plik, str(tresc))
        t = f"{'Zapisany nowy plik' if z.nowy else 'Plik zastąpiony w całości'}: „{plik}” ({_ile(z.linii, 'linia', 'linie', 'linii')})."
    return t + _co_dalej(p, plik)


def _ile(n: int, jeden: str, kilka: str, wiele: str) -> str:
    if n == 1:
        return f"1 {jeden}"
    return f"{n} {kilka if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else wiele}"


def _co_dalej(p: Praca, plik: str) -> str:
    """Czy zmianę już widać: zwykłą stronę wystarczy odświeżyć, program trzeba uruchomić od nowa."""
    czesci = plik.replace("\\", "/").removeprefix("./").split("/")
    if czesci[0] != FOLDER or len(czesci) < 3 or not projekty.dostepne():
        return ""
    x = _znajdz(p, czesci[1])
    if x is None:
        return f" Gdy będą wszystkie pliki: projekt_uruchom z nazwa=„{czesci[1]}”."
    try:
        u = rejestr.ustawienia_projektu(x)
    except BladPamieci as e:
        return f" Uwaga, {e}."
    if czesci[2:] == [USTAWIENIA] or u.budowanie or u.rodzaj == "aplikacja":
        return f" Żeby zmiana zadziałała, uruchom projekt jeszcze raz: projekt_uruchom z nazwa=„{x.nazwa}”."
    if wersje.proba(x) is None:
        return f" Do sprawdzenia: projekt_uruchom z nazwa=„{x.nazwa}”. Ludzie dostaną zmianę po projekt_pokaz."
    return " Kopia do prób ma już zmianę: odśwież ją w przeglądarce i sprawdź. Ludzie dostaną ją po projekt_pokaz."


def _kod_szukaj(p: Praca, a: dict) -> str:
    plik, folder = str(a.get("plik") or "").strip(), str(a.get("folder") or "").strip().strip("/")
    szukaj, wzor = str(a.get("szukaj") or ""), str(a.get("pliki") or "")
    if plik and not szukaj.strip():
        return kod.fragment(_korzen(p, plik, zmiana=False), plik, _int(a, "od_linii") or 1, _int(a, "do_linii"))
    if plik:
        folder, _, nazwa = plik.rpartition("/")
        wzor = re.sub(r"([\[\]*?])", r"[\1]", nazwa)
    korzen = _korzen(p, folder, zmiana=False)
    if folder and not pliki.jest_folder(korzen, folder):
        raise BladPamieci(
            f"nie ma folderu „{folder}”. Bez „folder” przeszukasz wszystko, a projekty wymieni projekt_stan"
        )
    if not szukaj.strip():
        lista, wiecej = kod.lista(korzen, folder, wzor)
        if not lista:
            return "Nie ma tu żadnych plików" + (f" pasujących do „{wzor}”." if wzor else ".")
        ogon = f"\nPokazano {len(lista)} pierwszych; zawęź przez folder albo pliki." if wiecej else ""
        return "Pliki:\n" + "\n".join(f"{x} ({_rozmiar(n)})" for x, n in lista) + ogon
    t = kod.szukaj(korzen, szukaj, folder, wzor)
    pominiete = f"\nPominięte, bo za duże: {', '.join(t.pominiete)}." if t.pominiete else ""
    if not t.linie:
        gdzie = f" w {folder}" if folder else ""
        return (
            f"Nie ma „{szukaj}”{gdzie}. Spróbuj krótszego słowa, innej formy albo dwóch naraz (cena|price); pakiety "
            f"i zbudowane pliki są pomijane.{pominiete}"
        )
    ogon = f"\nPokazano {len(t.linie)} z {t.razem}; zawęź przez folder albo pliki." if t.razem > len(t.linie) else ""
    wynik, ostatni = (
        [f"„{szukaj}”: {_ile(t.razem, 'linia', 'linie', 'linii')} w {_ile(t.plikow, 'pliku', 'plikach', 'plikach')}."],
        "",
    )
    for f, n, linia in t.linie:
        if f != ostatni:
            wynik.append(f"{f}:")
            ostatni = f
        wynik.append(f"  {n}: {linia}")
    return "\n".join(wynik) + ogon + pominiete


def _int(a: dict, pole: str) -> int | None:
    w = a.get(pole)
    return int(w) if isinstance(w, int | float) and w > 0 else None


def _rozmiar(n: int) -> str:
    return f"{n} B" if n < 1024 else f"{n / 1024:.0f} KB" if n < 2**20 else f"{n / 2**20:.1f} MB"


def _z_dysku(f: Callable[[Praca, dict], Any]) -> Callable[[Praca, dict], Any]:
    """Błąd dysku (brak miejsca, prawa) też mówi, co się stało, zamiast „błąd narzędzia”."""

    def opakowane(p: Praca, a: dict) -> Any:  # noqa: ANN401
        try:
            return f(p, a)
        except BladPamieci:
            raise
        except pliki.ZlaSciezka as e:
            raise BladPamieci(f"{e}. Podaj ścieżkę od folderu zespołu, np. {FOLDER}/sklep/index.html") from e
        except OSError as e:
            raise BladPamieci(f"plik albo folder projektu nie daje się otworzyć: {e.strerror or e}") from e

    return opakowane


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie
    from openkamil.projekty import narzedzia_wersji, oddaj_program

    return [
        Narzedzie(
            "projekt_uruchom",
            "Uruchom stronę albo aplikację, którą robisz (kalkulator, gra, formularz, panel, strona firmy, własny "
            f"serwer), i dostań adres do otwarcia w przeglądarce. Pliki leżą w {FOLDER}/<nazwa>/ w folderze zespołu i "
            "zostają na zawsze, więc późniejsze „zmień kolor” albo „dodaj logowanie” pracuje na tych samych. Zwykła strona: "
            "index.html i pliki obok, bez polecenia. Własny program (Node, Python): podaj start; ma słuchać na porcie z "
            "$PORT, działa w piaskownicy, zasypia nieużywany. Gotową otwiera tylko właściciel, na swoim komputerze: gdy kilka "
            "osób ma się dopisywać u siebie, działa u nich wspólna lista (lista_zaloz). Uruchamia się kopia do prób: nowy kod i kopia wpisów ludzi, "
            "więc sprawdzasz wszystko do końca, także usuwanie, bez pytania o zgodę i bez wpływu na ludzi.",
            {
                "nazwa": ("string", True, "krótka nazwa projektu, taka jak jego folder, np. kalkulator-rat"),
                "tytul": ("string", False, "nazwa dla człowieka, np. Kalkulator rat"),
                "start": (
                    "string",
                    False,
                    "polecenie, które uruchamia serwer aplikacji i działa bez końca, np. node server.js; pusty tekst: "
                    "projekt nie ma już własnego programu. Program bywa usypiany i wstaje od nowa, więc zalogowanych "
                    "trzymaj w bazie albo w ciasteczku podpisanym stałym SECRET_KEY, który dostaje, a nie w pamięci. W kopii do prób program ma zmienną KAMIL_PROBA=1: gdy wysyła "
                    "maile albo SMS-y, niech wtedy tylko zapisze, co by wysłał",
                ),
                "budowanie": (
                    "string",
                    False,
                    "polecenie przed uruchomieniem, np. npm install && npm run build; zapamiętane na następne razy",
                ),
                "wynik": ("string", False, "folder z gotową stroną po budowaniu, np. dist; brak: folder projektu"),
                "spa": ("boolean", False, "true: adresy bez pliku (np. /klienci/5) otwierają index.html"),
                "zbiory": (
                    _ZBIORY,
                    False,
                    'zapis danych bez własnego serwera, np. {"zapisy": {"dostep": "skrzynka", "pola": {"email": '
                    '{"typ": "tekst", "wymagane": true}}}}. dostep: skrzynka (strona tylko dodaje: formularze, dane osób), '
                    "tablica (wszyscy czytają i dodają), wspolna (wszyscy też zmieniają i usuwają). Strona używa "
                    "/api/dane/<zbior>: POST dodaje obiekt JSON, np. {email: …}, GET oddaje {wpisy: [{id, czas, wersja, dane: "
                    "{email: …}}], nastepny} od najnowszych, PUT pod /api/dane/<zbior>/<id> z {dane, wersja} zmienia, a "
                    "DELETE usuwa",
                ),
                "laczy_z": (_LACZY, False, "obce adresy, z których strona pobiera dane, np. [https://api.nbp.pl]"),
            },
            _z_dysku(_uruchom),
            "Podaj tylko to, co się zmienia: ustawienia pamięta projekt.json w folderze projektu. Port wpisany w kodzie na "
            "stałe zostanie zamieniony, ale lepiej czytać go z PORT. Gdy wystarczy zapisywać i pokazywać wpisy, użyj "
            "„zbiory” zamiast własnego serwera: taka strona da się potem wystawić pod linkiem.",
            w_katalogu=True,
            wlaczone=projekty.dostepne,
            pliki=True,
            powtarzalne=True,
            skrot="Uruchom stronę, aplikację albo grę, którą robisz, i sprawdź ją w przeglądarce; działa z własnym serwerem",
        ),
        Narzedzie(
            "projekt_stan",
            "Sprawdź swój projekt: czy działa, jaki ma adres kopia do prób i wersja ludzi, jakie błędy zgłosiła strona w "
            "przeglądarce i co wypisał program. "
            "Bez nazwy: lista wszystkich projektów, także sprzed tygodni, żeby wrócić do dawnej pracy. Z „zbior”: co "
            "ludzie zapisali na stronie.",
            {
                "nazwa": ("string", False, "nazwa projektu; brak: lista"),
                "zbior": ("string", False, "pokaż wpisy ludzi z tego zbioru, tabeli albo pliku programu"),
                "z_proby": ("boolean", False, "true: z „zbior” pokaż wpisy z kopii do prób, a nie prawdziwe"),
            },
            _z_dysku(_stan),
            w_katalogu=True,
            wlaczone=projekty.dostepne,
            pliki=True,
            czyta=True,
            powtarzalne=True,
            skrot="Lista stron i aplikacji, które zrobiłeś wcześniej, ich adresy, błędy i zapisane dane",
        ),
        Narzedzie(
            "projekt_zatrzymaj",
            "Zatrzymaj program swojego projektu, gdy nie jest już potrzebny. Pliki i dane zostają. Cały projekt usuwa "
            "zrobione_usun.",
            {"nazwa": ("string", True, "nazwa projektu")},
            _z_dysku(_zatrzymaj),
            w_katalogu=True,
            wlaczone=projekty.dostepne,
            pliki=True,
            powtarzalne=True,
        ),
        Narzedzie(
            "projekt_pokaz",
            "Daj człowiekowi gotową stronę albo aplikację, nową albo po zmianie: do odpowiedzi dołącza obraz i przycisk, "
            "który otwiera ją działającą na komputerze właściciela (inni zobaczą obraz). Wszystkie wpisy ludzi zostają, a poprzednia wersja idzie do kopii, więc da się do "
            "niej wrócić. Użyj, gdy sam sprawdziłeś kopię do prób w przeglądarce.",
            {"nazwa": ("string", True, "nazwa projektu")},
            _z_dysku(_pokaz),
            w_katalogu=True,
            wlaczone=projekty.dostepne,
            pliki=True,
            powtarzalne=True,
            skrot="Daj człowiekowi działającą stronę albo aplikację do klikania, z obrazem i przyciskiem",
        ),
        Narzedzie(
            "kod_zmien",
            "Zmień fragment pliku tekstowego (kod, HTML, CSS, JSON, tekst) w folderze zespołu bez przepisywania całości albo "
            "zapisz nowy plik. Wszystkie zmiany w pliku podaj naraz: zapisują się razem albo żadna.",
            {
                "plik": ("string", True, f"ścieżka od folderu zespołu, np. {FOLDER}/sklep/styl.css"),
                "zmiany": (_ZMIANY, False, "fragmenty do podmiany, po kolei; każdy „stare” ma pasować dokładnie raz"),
                "tresc": ("string", False, "zamiast „zmiany”: cała treść nowego pliku (istniejący zastąpi)"),
            },
            _z_dysku(_kod_zmien),
            "Fragment weź z kod_szukaj, bez numerów linii. Do dopisania czegoś podaj sąsiednią linię i powtórz ją w „nowe”.",
            w_katalogu=True,
            pliki=True,
            powtarzalne=True,
            skrot="Popraw kawałek kodu albo strony bez pisania pliku od nowa; zapisz nowy plik",
        ),
        Narzedzie(
            "kod_szukaj",
            "Czytaj i przeszukuj pliki tekstowe w folderze zespołu: gdzie w projekcie jest dany tekst, jakie są pliki, "
            "wybrane linie pliku z numerami. Pomija pobrane pakiety i zbudowane pliki.",
            {
                "szukaj": ("string", False, "tekst, wielkość liter bez znaczenia; jeden z kilku: cena|price"),
                "folder": ("string", False, f"tylko w tym folderze, np. {FOLDER}/sklep"),
                "pliki": ("string", False, "tylko takie pliki, np. *.css albo *.js, *.html"),
                "plik": ("string", False, "przeczytaj ten plik (bez „szukaj”) albo szukaj tylko w nim"),
                "od_linii": ("integer", False, "przy czytaniu pliku: od tej linii"),
                "do_linii": ("integer", False, "przy czytaniu pliku: do tej linii"),
            },
            _z_dysku(_kod_szukaj),
            w_katalogu=True,
            pliki=True,
            czyta=True,
            powtarzalne=True,
            skrot="Znajdź miejsce w kodzie projektu, wymień pliki albo przeczytaj linie",
        ),
        *narzedzia_wersji.narzedzia(),
        *oddaj_program.narzedzia(),
    ]
