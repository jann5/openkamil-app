"""W której przeglądarce Kamil pracuje: wybór dla zlecenia, zapamiętany dla rozmowy, kanału albo stałego zadania.

Jedna przeglądarka: nic do wybierania i nic nowego nie widać. Gdy jest ich kilka, Kamil pracuje w tej, którą wskazano
albo zapamiętano dla tego miejsca. Bez wskazania bierze sam tę, która zna stronę, a dla nieznanej zwykłą wspólną, i mówi
którą: człowieka o to nie pyta. Pyta tylko, gdy ta sama strona jest w kilku na różnych kontach. Pamięć (wybory, konta
i zgody na skrzynki, bez haseł) leży w pliku obok listy przeglądarek, więc „Usuń moje dane” kasuje ją razem z nią.

Prywatna przeglądarka jest właściciela komputera albo, gdy tak zapisano w „osoby”, jednej innej osoby (zaloguje się w
niej do swojej poczty). Każdą widzi tylko ten, czyja jest.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from openkamil.pamiec import WLASCICIEL, BladPamieci
from openkamil.przegladarka import wlasna
from openkamil.przegladarka.przegladarki import BARWY, oczysc

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

PLIK = "przegladarki-pamiec.json"
WYBOROW = 1000  # najstarsze wypadają; Kamil wtedy zapyta jeszcze raz
KONT = 60  # na przeglądarkę
ZGOD = 200  # jednorazowe zgody na skrzynkę; najstarsze wypadają
W_KONTEKSCIE = 20  # tyle ostatnich kont widać w każdym zleceniu
TUTAJ, KANAL, TERAZ = "ta_rozmowa", "caly_kanal", "tylko_teraz"
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")

log = logging.getLogger(__name__)
_blokada = threading.RLock()


# --- plik -------------------------------------------------------------------------------------------------------------
def _plik() -> Path:
    from openkamil.config import ustawienia

    return Path(ustawienia().katalog_danych).resolve() / PLIK


# wybory: miejsce -> przeglądarka; konta: przeglądarka -> gdzie zalogowana; osoby: inna osoba -> jej prywatna
# przeglądarka; skrzynki: przeglądarka -> poczta, z której wolno korzystać innym; zgody: zlecenie -> skrzynka, tylko ten
# raz; nowe: przeglądarka, w której Kamil sam umieścił pocztę -> o tym jeszcze nie powiedział; oferty: wątek ->
# prywatna poczta, którą właściciel może w nim jednym kliknięciem udostępnić zespołowi.
_CZESCI = ("wybory", "konta", "osoby", "skrzynki", "zgody", "nowe", "oferty")


def _wczytaj() -> dict:
    try:
        d = json.loads(_plik().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    return {k: d[k] if isinstance(d.get(k), dict) else {} for k in _CZESCI}


def _zapisz(d: dict) -> None:
    plik = _plik()
    plik.parent.mkdir(parents=True, exist_ok=True)
    if len(d["wybory"]) > WYBOROW:
        najnowsze = sorted(d["wybory"].items(), key=lambda w: str(w[1].get("kiedy")))[-WYBOROW:]
        d["wybory"] = dict(najnowsze)
    tymczasowy = plik.with_name(f"{PLIK}.{os.getpid()}.tmp")
    with os.fdopen(os.open(tymczasowy, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    tymczasowy.replace(plik)


def wyczysc() -> None:
    with _blokada:
        _plik().unlink(missing_ok=True)


# --- zapamiętany wybór ------------------------------------------------------------------------------------------------
def _klucz_rutyny(id_: int) -> str:
    return f"rutyna:{id_}"


def _klucze(p: Praca) -> dict[str, str]:
    """Miejsca, dla których wybór może być zapamiętany, od najbliższego: stałe zadanie, wątek, kanał, rozmowa w
    aplikacji. {klucz: rodzaj miejsca}."""
    k: dict[str, str] = {}
    if p.rutyna is not None:
        k[_klucz_rutyny(p.rutyna)] = TUTAJ
    if m := p.miejsce:
        rozmowa = f"rozmowa:{m.kanal}:{m.zespol}:{m.rozmowa}"
        if m.watek:
            k[f"{rozmowa}:{m.watek}"] = TUTAJ
        k[rozmowa] = KANAL
    elif p.aplikacja:
        k[f"aplikacja:{p.aplikacja}"] = TUTAJ
    return k


def zapamietany(p: Praca) -> str | None:
    """Id przeglądarki zapamiętanej dla tego miejsca (może już nie istnieć)."""
    with _blokada:
        wybory = _wczytaj()["wybory"]
    return next((str(wybory[k].get("id")) for k in _klucze(p) if isinstance(wybory.get(k), dict)), None)


def _zapamietaj(klucz: str, id_: str) -> None:
    with _blokada:
        d = _wczytaj()
        d["wybory"][klucz] = {"id": id_, "kiedy": datetime.now(UTC).isoformat()}
        _zapisz(d)


def zapamietaj(p: Praca, id_: str, na: str = TUTAJ) -> bool:
    """Zapamiętuje wybór dla najbliższego miejsca (TUTAJ) albo całego kanału (KANAL). False: takiego miejsca nie ma."""
    klucz = next((k for k, rodzaj in _klucze(p).items() if rodzaj == na), None)
    if klucz is None:
        return False
    _zapamietaj(klucz, id_)
    return True


def do_rutyny(p: Praca) -> str:
    """Przeglądarka tej rozmowy dla stałego zadania, które się w niej zakłada. Pusto: nic jeszcze nie wybrano."""
    # To, co Kamil wybrał sam, zależało od strony: stałe zadanie wybierze tak samo, gdy ruszy.
    id_ = (None if p.przegladarka_sama else (p.przegladarka or {}).get("id")) or zapamietany(p) or ""
    # Własna przeglądarka człowieka pyta go o zgodę na ekranie, a przy stałym zadaniu nikogo tam nie ma.
    return "" if id_ in wlasna.IDS else id_


def przekaz_rutynie(id_: int, wybrana: str) -> None:
    """Stałe zadanie założone w rozmowie pracuje w tej samej przeglądarce co ta rozmowa."""
    if wybrana:
        _zapamietaj(_klucz_rutyny(id_), wybrana)


def rutyny(id_: int) -> str:
    """Przeglądarka zapamiętana dla tego stałego zadania. Pusto: żadna."""
    with _blokada:
        w = _wczytaj()["wybory"].get(_klucz_rutyny(id_))
    return str(w.get("id") or "") if isinstance(w, dict) else ""


# --- konta: kto jest zalogowany w której przeglądarce -----------------------------------------------------------------
def konta(id_: str) -> list[dict]:
    """[{"strona", "login"}] od ostatnio użytego. Login może być pusty (człowiek zalogował się sam). `adres` jest tylko
    przy stronie, której sama nazwa nie otworzy (poczta.firma.pl:2096); wpisy sprzed tego pola działają jak dotąd."""
    with _blokada:
        lista = _wczytaj()["konta"].get(id_)
    return [k for k in lista if isinstance(k, dict)] if isinstance(lista, list) else []


def _otwiera(adres: str | None, strona: str) -> str | None:
    """Początek adresu, gdy sama nazwa strony nie wystarczy, żeby ją otworzyć: inny port albo http. Pusto: wystarczy.
    None: nie wiadomo, bo to adres innej strony (np. osobnej strony logowania) albo żaden."""
    try:
        u = urlsplit(adres or "")
        port = u.port
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or _strona(u.hostname) != _strona(strona):
        return None
    if u.scheme == "https" and port in (None, 443):
        return ""
    return oczysc(f"{u.scheme}://{u.netloc.rpartition('@')[2]}")[:120]


def _z_adresem(k: dict, poczatek: str | None) -> dict:
    if poczatek is None:
        return k
    return {x: v for x, v in k.items() if x != "adres"} | ({"adres": poczatek} if poczatek else {})


def do_otwarcia(k: dict) -> str:
    """Adres, pod którym otwiera się strona tego konta."""
    return str(k.get("adres") or f"https://{k.get('strona') or ''}")


def zapamietany_adres(id_: str, host: str) -> str:
    """Zapamiętany adres strony `host` w tej przeglądarce, z portem. Pusto: nie ma jej tu albo wystarczy sama nazwa."""
    return next(
        (str(k["adres"]) for k in konta(id_) if k.get("adres") and _strona(k.get("strona")) == _strona(host)), ""
    )


def zapisz_konto(id_: str, strona: str, login: str = "", adres: str | None = None) -> None:
    """Konto, na które zalogowano się w tej przeglądarce. Bez loginu nie zaciera tego, co o stronie już wiadomo."""
    poczatek = _otwiera(adres, strona)
    strona, login = oczysc(strona)[:120], oczysc(login)[:120]
    if not strona:
        return
    with _blokada:
        d = _wczytaj()
        byly = konta(id_)
        ta = [k for k in byly if k.get("strona") == strona]
        if not login and ta:
            return
        if poczatek is None:  # adresu teraz nie widać: zostaje ten, który już był
            poczatek = next((k["adres"] for k in ta if k.get("adres")), None)
        d["konta"][id_] = [
            _z_adresem({"strona": strona, "login": login}, poczatek),
            *(k for k in byly if k not in ta or (k.get("login") and k["login"].casefold() != login.casefold())),
        ][:KONT]
        _zapisz(d)


def zauwazono_konto(id_: str, strona: str, login: str = "", adres: str | None = None) -> None:
    """Strona sama pokazała, że ktoś jest na niej zalogowany (człowiek mógł to zrobić dawno i bez nas). Taki wpis ma
    `widziane`: to pamięć, gdzie Kamil może od razu pracować, a nie podstawa zgody (zakres_strona._zalogowane)."""
    strona, login, poczatek = _strona(strona), oczysc(login)[:120], _otwiera(adres, strona)
    if not strona:
        return
    with _blokada:
        d = _wczytaj()
        byly = konta(id_)
        te = [k for k in byly if _strona(k.get("strona")) == strona]
        znane = next(
            (k for k in te if not login or str(k.get("login") or "").casefold() == login.casefold()),
            None,
        )
        to = znane or {"strona": strona, "login": login, "widziane": True}
        # Znany adres zastępuje wpis bez adresu; potwierdzone logowanie zostaje potwierdzone.
        puste = [k for k in te if k is not znane and not k.get("login")]
        to = _z_adresem({k: v for k, v in to.items() if k != "nie_dziala"}, poczatek)
        if puste and not any(k.get("widziane") for k in puste):
            to = {k: v for k, v in to.items() if k != "widziane"}
        nowe = [to, *(k for k in byly if k not in puste and k is not znane and k != to)]
        zmiana = _nazwij_skrzynki(d, id_, strona, login)
        if nowe != byly or zmiana:
            d["konta"][id_] = nowe[:KONT]
            _zapisz(d)


def wylogowano(id_: str, strona: str) -> None:
    """Ta strona znów chce logowania: Kamil przestaje mówić, że jest na niej zalogowany."""
    strona = _strona(strona)
    with _blokada:
        d = _wczytaj()
        byly = konta(id_)
        zostaja = [k for k in byly if _strona(k.get("strona")) != strona]
        # Zgoda na skrzynkę bez znanego adresu kończy się z logowaniem: następne może być do innej skrzynki.
        skrzynki = _skrzynki(d, id_)
        wazne = [s for s in skrzynki if s.get("login") or _strona(s.get("strona")) != strona]
        if len(zostaja) != len(byly) or len(wazne) != len(skrzynki):
            d["konta"][id_], d["skrzynki"][id_] = zostaja, wazne
            _zapisz(d)


def nie_dziala(id_: str, strona: str) -> None:
    """Strona, na której ktoś jest zalogowany, się nie otwiera. Zostaje w pamięci, ale z tą uwagą, żeby następne zadanie
    nie zaczynało od niej w ciemno; znika, gdy strona znów pokaże konto."""
    strona = _strona(strona)
    with _blokada:
        d = _wczytaj()
        byly = konta(id_)
        nowe = [k | {"nie_dziala": True} if _strona(k.get("strona")) == strona else k for k in byly]
        if nowe != byly:
            d["konta"][id_] = nowe
            _zapisz(d)


def dziala(id_: str, strona: str) -> None:
    """Strona znów się otworzyła: uwaga `nie_dziala` znika."""
    strona = _strona(strona)
    with _blokada:
        d = _wczytaj()
        byly = konta(id_)
        if any(k.get("nie_dziala") and _strona(k.get("strona")) == strona for k in byly):
            d["konta"][id_] = [
                {x: v for x, v in k.items() if x != "nie_dziala"} if _strona(k.get("strona")) == strona else k
                for k in byly
            ]
            _zapisz(d)


def _strona(host: object) -> str:
    return oczysc(host)[:120].casefold().removeprefix("www.")


def zapomnij(id_: str) -> None:
    """Usunięta przeglądarka: jej konta znikają. Zapamiętane wybory zostają, żeby Kamil powiedział, że jej nie ma."""
    with _blokada:
        d = _wczytaj()
        zmiana = [d[k].pop(id_, None) for k in ("konta", "skrzynki", "nowe")]
        czyja = [o for o, x in d["osoby"].items() if x == id_]
        for o in czyja:
            del d["osoby"][o]
        if czyja or any(x is not None for x in zmiana):
            _zapisz(d)


# --- skrzynki, z których wolno korzystać innym --------------------------------------------------------------------------
def _skrzynki(d: dict, id_: str) -> list[dict]:
    lista = d["skrzynki"].get(id_)
    return [s for s in lista if isinstance(s, dict)] if isinstance(lista, list) else []


def poczta_w(id_: str) -> list[dict]:
    """Konta pocztowe, na które ta przeglądarka jest zalogowana."""
    return [k for k in konta(id_) if strona_poczty(str(k.get("strona") or ""))]


def _nazwij_skrzynki(d: dict, id_: str, strona: str, login: str) -> bool:
    """Strona pokazała adres skrzynki udostępnionej, gdy adresu nie było widać: od teraz zgoda jest na ten adres."""
    ile = 0
    for s in _skrzynki(d, id_) if login else ():
        if not s.get("login") and _strona(s.get("strona")) == strona:
            s["login"], ile = login, ile + 1
    return ile > 0


def udostepnij_skrzynke(id_: str, strona: str, login: str = "", komu: str = "") -> None:
    """Z tej poczty mogą korzystać inni: wszyscy (skrzynka zespołu) albo tylko `komu` (to jej własna skrzynka)."""
    wpis = {"strona": _strona(strona), "login": oczysc(login)[:120], "komu": komu}
    with _blokada:
        d = _wczytaj()
        stare = [s for s in _skrzynki(d, id_) if s != wpis]
        d["skrzynki"][id_] = [wpis, *stare][:KONT]
        _zapisz(d)


def udostepnij_poczte(id_: str) -> None:
    """Cała poczta zalogowana w tej przeglądarce staje się pocztą zespołu."""
    for k in poczta_w(id_):
        udostepnij_skrzynke(id_, str(k["strona"]), str(k.get("login") or ""))


def cofnij_skrzynki(id_: str) -> bool:
    """Poczta z tej przeglądarki znów jest tylko właściciela. False: nie była udostępniona."""
    with _blokada:
        d = _wczytaj()
        byly = _skrzynki(d, id_)
        zostaja = [s for s in byly if s.get("komu")]
        d["zgody"] = {k: z for k, z in d["zgody"].items() if not (isinstance(z, dict) and z.get("id") == id_)}
        d["skrzynki"][id_] = zostaja
        _zapisz(d)
    return len(zostaja) != len(byly)


def pozwol_raz(zlecenie: str, osoba: str, id_: str, strona: str, login: str = "") -> None:
    """Zgoda właściciela na jedno zlecenie tej osoby."""
    with _blokada:
        d = _wczytaj()
        d["zgody"][zlecenie] = {
            "id": id_,
            "osoba": osoba,
            "strona": _strona(strona),
            "login": oczysc(login)[:120],
            "kiedy": datetime.now(UTC).isoformat(),
        }
        najnowsze = sorted(d["zgody"].items(), key=lambda z: str(z[1].get("kiedy")) if isinstance(z[1], dict) else "")
        d["zgody"] = dict(najnowsze[-ZGOD:])
        _zapisz(d)


def ta_sama_poczta(a: str, b: str) -> bool:
    """Outlook ma kilka adresów jednej skrzynki; poza tym strona to strona."""
    from openkamil.poczta.w_przegladarce import USLUGI

    a, b = _strona(a), _strona(b)
    return a == b or any(a in u.hosty and b in u.hosty for u in USLUGI.values())


def _pasuje(wpis: dict, host: str, login: str) -> bool:
    if not ta_sama_poczta(str(wpis.get("strona") or ""), host):
        return False
    ma = str(wpis.get("login") or "").casefold()
    return not ma or not login or ma == login.casefold()


def wolno_do_skrzynki(p: Praca, id_: str, host: str, login: str = "") -> bool:
    """Czy osoba z tego zlecenia może korzystać z poczty zalogowanej w tej przeglądarce. `login`: adres, który widać na
    stronie. Gdy go nie widać, a zna się tam kilka skrzynek, zgoda musi obejmować każdą."""
    if p.gdzie.osoba == WLASCICIEL or id_ in wlasna.IDS or czyje().get(id_) == p.gdzie.osoba:
        return True
    with _blokada:
        d = _wczytaj()
    zgoda = d["zgody"].get(p.zlecenie) if p.zlecenie else None
    if p.zlecenie is None:  # klik po „Zatwierdź” na karcie kończy zadanie, na które była zgoda, ale nie zna jego numeru
        zgoda = next((z for z in reversed(d["zgody"].values()) if z.get("osoba") == p.gdzie.osoba), None)
    dobre = [s for s in _skrzynki(d, id_) if s.get("komu") in ("", p.gdzie.osoba)]
    if isinstance(zgoda, dict) and zgoda.get("id") == id_ and zgoda.get("osoba") == p.gdzie.osoba:
        dobre.append(zgoda)
    dobre = [s for s in dobre if ta_sama_poczta(str(s.get("strona") or ""), host)]
    if login:
        return any(_pasuje(s, host, login) for s in dobre)
    znane = {str(k.get("login") or "") for k in konta(id_) if ta_sama_poczta(str(k.get("strona") or ""), host)}
    return bool(dobre) and all(any(_pasuje(s, host, x) for s in dobre) for x in znane)


def zespolowa(id_: str, host: str) -> bool:
    """Czy poczta zalogowana w tej przeglądarce to skrzynka zespołu, a nie czyjaś własna."""
    with _blokada:
        return any(not s.get("komu") and _pasuje(s, host, "") for s in _skrzynki(_wczytaj(), id_))


# --- czyja jest prywatna przeglądarka -----------------------------------------------------------------------------------
def czyje() -> dict[str, str]:
    """{id prywatnej przeglądarki: inna osoba, dla której powstała}. Bez wpisu prywatna jest właściciela komputera. Na
    serwerze każda osoba z zespołu ma jedną osobną przeglądarkę (osobna) i to ona jest jej prywatną."""
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    with _blokada:
        osoby = {str(id_): o for o, id_ in _wczytaj()["osoby"].items()}
    if npz.na_serwerze():
        osoby |= {w["id"]: w["osoba"] for w in _wszystkie() if w.get("osoba")}
    return osoby


def prywatne(osoba: str) -> list[dict]:
    """Prywatne przeglądarki tej osoby; najpierw ta, w której jest już jakaś poczta."""
    osoby = czyje()
    moje = [w for w in _wszystkie() if _czyjas(w) and (_osoba(w, osoby) or WLASCICIEL) == osoba]
    return sorted(moje, key=lambda w: not any(strona_poczty(str(k.get("strona"))) for k in konta(w["id"])))


def do_wlasnej_poczty(osoba: str, imie: str = "") -> tuple[dict, bool]:
    """Przeglądarka na własną pocztę tej osoby; gdy jej jeszcze nie ma, powstaje. Zwraca też, czy jest nowa."""
    if moje := prywatne(osoba):
        return moje[0], False
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    obca, imie = osoba != WLASCICIEL, oczysc(imie)
    if obca and npz.na_serwerze():
        return npz.osobna_przegladarka(osoba, imie or _jak_sie_nazywa(osoba)), True
    baza = f"Prywatna: {imie}"[:34].rstrip() if obca and imie else "Prywatna"
    zajete = {w["nazwa"].casefold() for w in _wszystkie()}
    nazwa = next(n for n in (baza, *(f"{baza} {i}" for i in range(2, 99))) if n.casefold() not in zajete)
    w = npz.dodaj_przegladarke(nazwa, None, True)
    if obca:
        with _blokada:
            d = _wczytaj()
            d["osoby"][osoba] = w["id"]
            _zapisz(d)
    return w, True


def zapowiedz_prywatna(id_: str) -> None:
    """Kamil sam umieścił tu pocztę: gdy człowiek się zaloguje, powie mu to jednym zdaniem (jeden raz)."""
    with _blokada:
        d = _wczytaj()
        d["nowe"][id_] = datetime.now(UTC).isoformat()
        _zapisz(d)


def powiedz_o_prywatnej(id_: str) -> bool:
    with _blokada:
        d = _wczytaj()
        if d["nowe"].pop(id_, None) is None:
            return False
        _zapisz(d)
        return True


def zaproponuj(watek: str, kto: str, id_: str) -> None:
    """W tym wątku `kto` może udostępnić zespołowi pocztę z `id_` przyciskiem pod odpowiedzią."""
    with _blokada:
        d = _wczytaj()
        d["oferty"][watek] = {"id": id_, "kto": kto, "kiedy": datetime.now(UTC).isoformat()}
        d["oferty"] = dict(list(d["oferty"].items())[-ZGOD:])
        _zapisz(d)


def oferta(watek: str, kto: str) -> str:
    """Id przeglądarki z takiej propozycji. Pusto, gdy jej nie ma, przeglądarki już nie ma albo nie jest prywatna, i gdy
    są w niej też inne konta: te właściciel musi najpierw zobaczyć na karcie."""
    with _blokada:
        o = _wczytaj()["oferty"].get(watek)
    if not isinstance(o, dict) or o.get("kto") != kto:
        return ""
    id_ = str(o.get("id") or "")
    sama_poczta = poczta_w(id_) and len(poczta_w(id_)) == len(konta(id_))
    return id_ if sama_poczta and any(w["id"] == id_ for w in prywatne(WLASCICIEL)) else ""


def zdejmij_oferte(watek: str) -> None:
    with _blokada:
        d = _wczytaj()
        if d["oferty"].pop(watek, None) is not None:
            _zapisz(d)


# --- lista dla tej osoby ----------------------------------------------------------------------------------------------
def _wlasciciel(p: Praca) -> bool:
    from openkamil.ekran.narzedzia_ekranu import wlasciciela

    return wlasciciela(p)


def _wszystkie() -> list[dict]:
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    return npz.przegladarki()


def widoczne(p: Praca) -> list[dict]:
    """Przeglądarki, z których Kamil może skorzystać w tym zleceniu. Prywatną i osobną widzi tylko ten, czyja jest."""
    lista = _wszystkie()
    if not any(_czyjas(w) for w in lista):
        return lista
    osoby, ja = czyje(), _wlasciciel(p)
    return [w for w in lista if not _czyjas(w) or (o == p.gdzie.osoba if (o := _osoba(w, osoby)) else ja)]


def _czyjas(w: dict) -> bool:
    """Nie dla całego zespołu: prywatna albo (na serwerze) osobna przeglądarka jednej osoby."""
    return bool(w.get("prywatna") or w.get("osoba"))


def _osoba(w: dict, osoby: dict[str, str]) -> str:
    """Inna osoba niż właściciel, do której należy ta przeglądarka; pusto: właściciela."""
    return w.get("osoba") or osoby.get(w["id"], "")


def osobna(p: Praca) -> dict | None:
    """Kamil na serwerze: osobna przeglądarka osoby z zespołu, która zleca. Loguje się w niej na swoje konta, a nie ma
    jak wejść na konta właściciela. None: zleca właściciel albo to nie serwer."""
    from openkamil.przegladarka import narzedzia_przegladarki as npz

    if p.gdzie.osoba == WLASCICIEL or not npz.na_serwerze():
        return None
    return npz.osobna_przegladarka(p.gdzie.osoba, _jak_sie_nazywa(p.gdzie.osoba))


def _jak_sie_nazywa(osoba: str) -> str:
    from openkamil import zespol

    if osoba.count(":") != 2:
        return ""
    try:
        return zespol.zespol().nazwa(*osoba.split(":")) or ""
    except Exception:  # noqa: BLE001 - bez imienia przeglądarka ma nazwę ogólną
        log.debug("imię do osobnej przeglądarki", exc_info=True)
        return ""


def pelny_opis(p: Praca, id_: str) -> bool:
    """Czy pokazać loginy z tej przeglądarki: właścicielowi wszystkie, innej osobie tylko z jej własnej."""
    return _wlasciciel(p) or czyje().get(id_) == p.gdzie.osoba


# Strona poczty po samej nazwie: mail.google.com, outlook.live.com, poczta.wp.pl, webmail.firma.pl.
_STRONA_POCZTY = re.compile(r"(?:^|\.)(?:e?mail|poczta|webmail|outlook|owa|roundcube)\d*\.")


def strona_poczty(host: str) -> bool:
    from openkamil.zakres_strona import poczta

    return bool(_STRONA_POCZTY.search(host.casefold())) or poczta(host)


def opis_kont(id_: str, ile: int = KONT, *, wlasciciel: bool = False) -> str:
    """Loginy i adresy widzi tylko właściciel. Zespół dostaje same strony, na których Kamil może od razu pracować, bez
    stron poczty: to, że właściciel ma tam skrzynkę, też jest jego sprawą. Skrzynkę zespołu widzą wszyscy."""
    with _blokada:
        wspolne = [s for s in _skrzynki(_wczytaj(), id_) if not s.get("komu")]
    if not wlasciciel:
        strony = {str(x.get("strona") or ""): str(x.get("adres") or x.get("strona") or "") for x in konta(id_)}
        jawne = [a for s, a in strony.items() if "." in s and " " not in s and not strona_poczty(s)]
        poczta = [a for s, a in strony.items() if strona_poczty(s) and any(_pasuje(w, s, "") for w in wspolne)]
        return ", ".join([*jawne, *(f"{a} (skrzynka zespołu)" for a in poczta)][:ile])
    opisy = []
    for x in konta(id_)[:ile]:
        strona, login = str(x.get("strona")), str(x.get("login") or "")
        zespolu = ", skrzynka zespołu" if any(_pasuje(w, strona, login) for w in wspolne) else ""
        uwagi = zespolu + (", ostatnio się nie otwierała" if x.get("nie_dziala") else "")
        gdzie = str(x.get("adres") or strona)
        opisy.append(f"{login} ({gdzie}{uwagi})" if login else gdzie + (f" ({uwagi[2:]})" if uwagi else ""))
    return ", ".join(opisy)


def wlasne(p: Praca) -> list[dict]:
    """Własne przeglądarki człowieka („Mój Chrome”), osobno od listy Kamila: nigdy nie są domyślne ani „jedną z kilku”.
    Tylko dla właściciela komputera i tylko, gdy jest komu kliknąć zgodę (nie w stałym zadaniu)."""
    return wlasna.lista() if p.rutyna is None and _wlasciciel(p) else []


def znajdz_wlasna(p: Praca, nazwa: object) -> dict | None:
    """„Mój Chrome” albo sam „Chrome”; przeglądarka Kamila o tej nazwie ma pierwszeństwo."""
    szukana = oczysc(nazwa).strip("„”\"'").casefold()
    if any(w["nazwa"].casefold() == szukana for w in widoczne(p)):
        return None
    return next((w for w in wlasne(p) if szukana in (w["nazwa"].casefold(), w["nazwa"].casefold().split()[-1])), None)


def wiersz(w: dict, *, wlasciciel: bool = False) -> str:
    linia = f"„{w['nazwa']}”"
    if w.get("wlasna"):
        return linia + " (własna przeglądarka człowieka, z jego logowaniami)"
    if w.get("prywatna"):
        linia += " (prywatna)"
    if w.get("osoba"):
        linia += " (osobna, tylko dla osoby, która teraz zleca)"
    k = opis_kont(w["id"], wlasciciel=wlasciciel)
    if not wlasciciel:
        return linia + (f": zalogowana na {k}" if k else "")
    return linia + (f": konta {k}" if k else ": kont jeszcze nie znam")


def znajdz(p: Praca, nazwa: object) -> dict:
    """Przeglądarka o tej nazwie albo z tym kontem (login lub adres e-mail). Niejednoznaczne i nieznane: błąd z listą."""
    szukana = oczysc(nazwa).strip("„”\"'").casefold()
    lista = widoczne(p)
    if not szukana:
        raise BladPamieci("podaj nazwę przeglądarki. " + _lista_do_bledu(p, lista))
    if pasuje := [w for w in lista if w["nazwa"].casefold() == szukana]:
        return pasuje[0]
    pasuje = [w for w in lista if any(str(k.get("login") or "").casefold() == szukana for k in konta(w["id"]))]
    if len(pasuje) == 1:
        return pasuje[0]
    if pasuje:
        nazwy = ", ".join(f"„{w['nazwa']}”" for w in pasuje)
        raise BladPamieci(f"konto {oczysc(nazwa)} jest w kilku przeglądarkach: {nazwy}. Podaj nazwę jednej z nich")
    if w := znajdz_wlasna(p, nazwa):
        raise BladPamieci(
            f"„{w['nazwa']}” to własna przeglądarka człowieka. Zaczynasz w niej pracę przez przegladarki_wybierz z jego "
            "prośbą, a jej nazwy, kont i samej przeglądarki nie zmieniasz ani nie usuwasz"
        )
    dodanie = (
        "zaproponuj dodanie (przegladarki_dodaj)"
        if _wlasciciel(p)
        else "że doda ją właściciel komputera, na którym pracujesz"
    )
    raise BladPamieci(
        f"nie ma przeglądarki „{oczysc(nazwa)}”. {_lista_do_bledu(p, lista)} Gdy to literówka albo inna nazwa tej samej "
        f"firmy, podaj nazwę z listy. Gdy człowiek chce osobną, powiedz mu, że jeszcze jej nie ma, i {dodanie}; nie rób "
        "tego zadania po cichu w innej"
    )


def _lista_do_bledu(p: Praca, lista: list[dict]) -> str:
    if not lista:
        return "Nie ma żadnej, z której możesz skorzystać."
    return "Są: " + "; ".join(wiersz(w, wlasciciel=pelny_opis(p, w["id"])) for w in lista) + "."


# --- wybór dla zlecenia -----------------------------------------------------------------------------------------------
def wskazana(p: Praca) -> bool:
    """Przeglądarkę wskazał człowiek (w tym zadaniu albo wcześniej, dla tego miejsca), a nie Kamil sam."""
    if p.przegladarka is not None:
        return not p.przegladarka_sama
    return zapamietany(p) is not None


def dla(p: Praca, host: str = "") -> dict:
    """Przeglądarka tego zlecenia. Wskazana ma pierwszeństwo; bez wskazania Kamil wybiera sam, od nowa dla każdej
    otwieranej strony (`host`). Błąd z listą: wskazanej już nie ma albo stronę zna kilka, na różnych kontach."""
    if p.przegladarka is not None and not (p.przegladarka_sama and host):
        return p.przegladarka
    lista = widoczne(p)
    if not lista and (w := osobna(p)):
        lista = [w]
    if not lista:
        raise BladPamieci(
            "przeglądarki Kamila są na tym komputerze prywatne, więc korzysta z nich tylko właściciel. Napisz to osobie; "
            "właściciel może udostępnić zespołowi jedną z nich (przegladarki_zmien)"
        )
    id_ = zapamietany(p)
    if id_ in wlasna.IDS:
        if w := next((w for w in wlasne(p) if w["id"] == id_), None):
            p.przegladarka, p.przegladarka_sama = w, False
            return w
        id_ = None  # ktoś inny w tej rozmowie albo stałe zadanie: przeglądarki człowieka dla nich nie ma
    if id_ is not None and any(w["id"] == id_ and w.get("osoba") not in (None, p.gdzie.osoba) for w in _wszystkie()):
        id_ = None  # w tym wątku pomagał ktoś inny, w swojej osobnej przeglądarce
    if id_ is None and p.odczyt_strony is None:  # osobną bierze, gdy trzeba się zalogować albo jest w niej to konto
        znana = znajace(p, host, [w for w in lista if w.get("osoba")]) if host else []
        lista = [w for w in lista if not w.get("osoba") or w in znana] or lista
    if len(lista) == 1 and id_ in (None, lista[0]["id"]):
        return lista[0]
    if id_ is not None:
        if w := next((w for w in lista if w["id"] == id_), None):
            p.przegladarka, p.przegladarka_sama = w, False
            return w
        if len(lista) == 1 or all(w["id"] != id_ for w in _wszystkie()):
            raise BladPamieci(
                "przeglądarki wybranej dla tego miejsca już nie ma albo jest prywatna, więc niczego nie otwarto. "
                + _jak_wybrac(p, lista)
            )
    w = _sam(p, lista, host)
    wejdz(p, w)
    return w


def wejdz(p: Praca, w: dict) -> None:
    """Kamil sam wybrał `w`: to nie jest wskazanie człowieka, więc następna strona może iść gdzie indziej."""
    _przejdz(p, w)
    p.przegladarka_sama = True


def _przejdz(p: Praca, w: dict) -> None:
    if (p.przegladarka or {}).get("id") != w["id"] and getattr(p.odczyt_strony, "przegladarka", w["id"]) != w["id"]:
        p.odczyt_strony, p.lista_kart = None, []  # numery były z innej przeglądarki
    p.przegladarka = w


def _sam(p: Praca, lista: list[dict], host: str) -> dict:
    teraz = (p.przegladarka or {}).get("id") or getattr(p.odczyt_strony, "przegladarka", None)
    obecna = next((w for w in lista if w["id"] == teraz), None)
    zwykla = next((w for w in lista if not _czyjas(w)), lista[0])
    if not host:
        return obecna or zwykla
    znaja = znajace(p, host, lista)
    if strona_poczty(host):
        prywatne = [w for w in znaja if _czyjas(w)]
        return next(iter(prywatne or ([obecna] if obecna in znaja else znaja)), zwykla)
    if obecna is not None and obecna in znaja:
        return obecna
    if len(_loginy_na(znaja, host)) > 1 and p.rutyna is None:
        raise BladPamieci(
            "na tej stronie jest kilka kont, każde w innej przeglądarce, a nie wiadomo, o które chodzi; nic nie otwarto. "
            + _jak_wybrac(p, lista)
        )
    if znaja:
        return znaja[0]
    return obecna if obecna is not None and not obecna.get("prywatna") else zwykla


def znajace(p: Praca, host: str, lista: list[dict] | None = None) -> list[dict]:
    """Przeglądarki zalogowane na tej stronie, a gdy żadna, to na innej stronie tej samej firmy (panel.firma.pl i
    app.firma.pl). Skrzynkę, z której tej osobie nie wolno korzystać, pomijamy."""
    lista = widoczne(p) if lista is None else lista
    poczta, strona = strona_poczty(host), _strona(host)
    if poczta:
        return [w for w in lista if zna_poczte(w["id"], host) and wolno_do_skrzynki(p, w["id"], host)]
    dokladnie = [w for w in lista if any(_strona(k.get("strona")) == strona for k in konta(w["id"]))]
    domena = _domena(strona)
    return dokladnie or [
        w
        for w in lista
        if any(_domena(s) == domena and not strona_poczty(s) for k in konta(w["id"]) if (s := _strona(k.get("strona"))))
    ]


def pamieta(p: Praca, host: str) -> bool:
    """Czy któraś przeglądarka tego zlecenia zna tę stronę jako zalogowaną."""
    strona = _strona(host)
    return any(_strona(k.get("strona")) == strona for w in widoczne(p) for k in konta(w["id"]))


def zalogowane_strony(p: Praca, poza: str) -> list[dict]:
    """Zapamiętane, działające strony (bez poczt) poza `poza`: [{"strona", "adres", "w", "ta_firma"}], najpierw te
    tej samej firmy. Loginów tu nie ma, więc lista jest dobra dla każdej osoby, która widzi te przeglądarki."""
    lista, poza = widoczne(p), _strona(poza)
    znane: dict[str, dict] = {}
    for w in lista:
        for k in konta(w["id"]):
            s = _strona(k.get("strona"))
            if "." not in s or " " in s or s == poza or strona_poczty(s) or k.get("nie_dziala"):
                continue
            znane.setdefault(
                s,
                {
                    "strona": s,
                    "adres": do_otwarcia(k),
                    "w": w["nazwa"] if len(lista) > 1 else "",
                    "ta_firma": _domena(s) == _domena(poza),
                },
            )
    return sorted(znane.values(), key=lambda x: not x["ta_firma"])


def strona_firmy(host: str) -> str:
    """firma.pl dla panel.firma.pl. Pusto: to już ona albo adres bez domeny (IP, localhost)."""
    strona = _strona(host)
    return d if (d := _domena(strona)) != strona and "." in d else ""


def zna_poczte(id_: str, host: str) -> bool:
    return any(ta_sama_poczta(str(k.get("strona") or ""), host) for k in konta(id_))


def swoja_poczta(p: Praca, id_: str, adres: str) -> bool:
    """Czy na tej stronie jest poczta, z której osoba korzysta: zapisane konto, adres podany w jej słowach albo program na
    tym komputerze. Obca strona może udawać okno maila, żeby zebrać jego treść, więc sam wygląd nie wystarcza."""
    from openkamil import wlasne_slowa, zakres_strona

    host = (urlsplit(adres).hostname or "").casefold()
    if host in ("localhost", "127.0.0.1", "::1") or zna_poczte(id_, host):
        return True
    podane = {x for t in p.slowa for x in zakres_strona.z_tekstu(wlasne_slowa.wlasne(t))}
    return bool(podane) and zakres_strona.objeta(zakres_strona.strona(adres), podane)


def _loginy_na(lista: list[dict], host: str) -> set[str]:
    strona = _strona(host)
    return {
        str(k["login"]).casefold()
        for w in lista
        for k in konta(w["id"])
        if k.get("login") and _strona(k.get("strona")) == strona
    }


def _domena(host: str) -> str:
    """firma.pl dla panel.firma.pl i firma.co.uk dla app.firma.co.uk; adres IP i zwykła nazwa zostają całe."""
    czesci = host.split(".")
    if len(czesci) < 3 or czesci[-1].isdigit():
        return host
    trzy = len(czesci[-1]) == 2 and czesci[-2] in ("com", "co", "net", "org", "gov", "edu", "ac")
    return ".".join(czesci[-3 if trzy else -2 :])


def o_wyborze(p: Praca, w: dict, host: str) -> str:
    """Zdanie do wyniku, gdy Kamil sam wybrał przeglądarkę: którą, dlaczego i jak wziąć inną. Pusto: jest tylko jedna."""
    lista = widoczne(p)
    if len(lista) < 2:
        return ""
    znaja = znajace(p, host, lista)
    powod = "jest w niej zalogowane to konto" if w in znaja else "żadna nie zna jeszcze tej strony, więc zwykła"
    inne = [x["nazwa"] for x in znaja if x["id"] != w["id"]]
    tez = f" To samo jest też zalogowane w: {', '.join(f'„{n}”' for n in inne)}." if inne else ""
    return (
        f"Przeglądarkę wybrałeś sam: „{w['nazwa']}” ({powod}).{tez} O wybór nie pytaj człowieka. Gdy wynik zależy od "
        "zalogowanego konta, napisz jednym zdaniem, w której to zrobiłeś; gdy chodziło o inną, podaj ją w polu przegladarka."
    )


def _jak_wybrac(p: Praca, lista: list[dict]) -> str:
    tekst = _lista_do_bledu(p, lista) + (
        " Gdy z tego, co napisał człowiek, z konta albo z ustaleń w rozmowie wynika, o którą chodzi, wybierz ją "
        "przegladarki_wybierz i dokończ zadanie. "
    )
    if p.rutyna is not None:
        return tekst + (
            f"To stałe zadanie, nikt teraz nie odpowie: gdy jego treść nie wskazuje innej, weź „{lista[0]['nazwa']}” "
            "(w niej pracowało do tej pory). Gdy wynik zależy od zalogowanego w niej konta, napisz jednym zdaniem, w "
            "której przeglądarce to zrobiłeś. Przy stronie, którą każdy widzi tak samo, nie pisz o przeglądarce."
        )
    return tekst + "Inaczej zapytaj człowieka raz, w której to zrobić; wybór zapamiętasz dla tej rozmowy."


def wybierz(p: Praca, w: dict, na: str = TUTAJ) -> str:
    """Od teraz to zlecenie pracuje w `w`. Zwraca zdanie, na jak długo to zapamiętano."""
    if p.przegladarka is None or p.przegladarka["id"] != w["id"]:
        p.odczyt_strony, p.lista_kart = None, []  # numery były z innej przeglądarki
    p.przegladarka, p.przegladarka_sama = w, False
    if na == TERAZ:
        return "Tylko do tego zadania."
    if zapamietaj(p, w["id"], na):
        gdzie = (
            "całego tego kanału" if na == KANAL else "tego stałego zadania" if p.rutyna is not None else "tej rozmowy"
        )
        return f"Zapamiętane dla {gdzie}."
    return "Tylko do tego zadania (tego miejsca nie da się zapamiętać)."


def wroc(p: Praca, id_: str) -> None:
    """Zlecenie wraca do przeglądarki, w której człowiek właśnie pomógł. Cudza prywatna: błąd."""
    lista = widoczne(p)
    w = next((w for w in lista if w["id"] == id_), None)
    if w is None:
        raise BladPamieci("ta karta jest w prywatnej przeglądarce innej osoby, więc nie możesz jej użyć")
    if len(lista) > 1:
        p.przegladarka_sama = p.przegladarka_sama or p.przegladarka is None
        p.przegladarka = w


def nazwa(p: Praca) -> str:
    """Nazwa wybranej przeglądarki, gdy jest z czego wybierać; inaczej pusty tekst."""
    return p.przegladarka["nazwa"] if p.przegladarka else ""


def barwa(p: Praca) -> str:
    """Kolor wybranej przeglądarki (#rrggbb) dla kafelka i podglądu; pusty, gdy nie ma z czego wybierać."""
    return BARWY.get(p.przegladarka.get("kolor") or "", "") if p.przegladarka else ""


def z_kontami(*, wlasciciel: bool = False) -> list[dict]:
    """Przeglądarki, których konta można pokazać: prywatną tylko właścicielowi, a prywatnej innej osoby nawet jemu nie.
    Gdy okno nie odpowiada: żadna."""
    try:
        lista = _wszystkie()
        osoby = czyje() if any(_czyjas(w) for w in lista) else {}
        return [w for w in lista if not _czyjas(w) or (wlasciciel and not _osoba(w, osoby))]
    except Exception:  # noqa: BLE001 - lista kont to podpowiedź, zlecenie ma ruszyć i bez niej
        log.debug("lista przeglądarek niedostępna", exc_info=True)
        return []


def poczty(p: Praca | None, poza: str = "") -> list[dict]:
    """Konta pocztowe już zalogowane, z których to zlecenie może skorzystać, poza stroną `poza`; najpierw te, które
    ostatnio się otwierały. Każde ma też nazwę przeglądarki, gdy jest ich kilka. Bez zlecenia: poczta właściciela."""
    lista = z_kontami(wlasciciel=True) if p is None or _wlasciciel(p) else widoczne(p)
    znane = [
        k | {"w": w["nazwa"] if len(lista) > 1 else ""}
        for w in lista
        for k in poczta_w(w["id"])
        if not (poza and ta_sama_poczta(str(k["strona"]), poza))
        and (p is None or wolno_do_skrzynki(p, w["id"], str(k["strona"]), str(k.get("login") or "")))
    ]
    return sorted(znane, key=lambda k: bool(k.get("nie_dziala")))


def opis_poczty(k: dict) -> str:
    """„ania@firma.pl na https://poczta.firma.pl:2096 w „Prywatna””."""
    login = f"{k['login']} na " if k.get("login") else ""
    return login + do_otwarcia(k) + (f" w „{k['w']}”" if k.get("w") else "")


def inne_poczty(p: Praca, host: str) -> list[str]:
    """Zalogowane poczty, których można użyć zamiast `host`. Bez tych, które ostatnio się nie otwierały."""
    return [opis_poczty(k) for k in poczty(p, host) if not k.get("nie_dziala")]


def do_kontekstu(*, wlasciciel: bool = False) -> str:
    """Gdzie jest już zalogowane, do każdego zlecenia (loginy tylko właścicielowi). Pusto: jeszcze nic nie wiadomo."""
    lista = z_kontami(wlasciciel=wlasciciel)
    opisy = [(w["nazwa"], opis_kont(w["id"], W_KONTEKSCIE, wlasciciel=wlasciciel)) for w in lista]
    opisy = [(n, o) for n, o in opisy if o]
    if len(lista) == 1:
        return "".join(o for _, o in opisy)
    return "; ".join(f"„{n}”: {o}" for n, o in opisy)


def adres_z_tytulu(tytul: str) -> str:
    m = EMAIL.search(tytul or "")
    return m.group(0).lower() if m else ""
