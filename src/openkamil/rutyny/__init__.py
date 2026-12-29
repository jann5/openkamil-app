"""Zadania i rutyny o stałej porze („codziennie o 9 wysyłaj mi raport na DM”).

- `pora`: kiedy (słowa osoby -> pora, najbliższe uruchomienie w jej strefie czasowej),
- `warunki`: tani warunek bez modelu AI (brak zmian = cisza),
- `harmonogram`: zegar, który rusza rutyny przez trwałą kolejkę zleceń, nadrabia po uśpieniu i alarmuje po porażkach.

Rutyna może być jednorazowa (przypomnienie „jutro o 10”): rusza raz i zostaje na liście jako zrobiona przez
`TRZYMAJ_ZROBIONE`. Przypomnienie (`przypomnienie`) to sam tekst w porze, bez modelu AI.

Ten moduł to zapis i zarządzanie: założenie, lista, Wstrzymaj, Wznów, Zmień, Usuń. `kto` w zapisie
kanał:zespół:osoba może zmieniać tylko swoje rutyny; None to właściciel z aplikacji na tym komputerze."""

from __future__ import annotations

import hmac
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import object_session

from openkamil import jezyk, nowosci
from openkamil.db import sesja
from openkamil.db.modele import Meta, Rutyna, ZlecenieWKolejce
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import czekanie, koniec, pliki_zadania, poczatek, przebieg, przed_spotkaniem, warunki
from openkamil.rutyny.pora import CO_MINUT, Pora, strefa_komputera, strefa_tz
from openkamil.zdania_serwera import tu

MAX_NAZWA = 120
MAX_SLOW = 500  # tyle mieści tabela meta
W_TOKU = ("czeka", "pracuje", "w_tle", "oddaje", "czeka_na_osobe")  # stany zlecenia, po których wynik dopiero będzie
ZATRZYMANE = "zatrzymane"  # wynik uruchomienia, które zatrzymała osoba
TRZYMAJ_ZROBIONE = timedelta(days=7)  # zrobione jednorazowe zadania znikają z listy po tylu dniach
ILE_TERMINOW = 3  # tyle najbliższych pór widzi człowiek po zapisie: źle odczytaną porę widać od razu
MINELO = "ten termin już minął; ustaw nowy (np. „jutro o 10”)"
PYTANIE_BEZ_ZMIAN = (
    "zgoda na to pytanie dotyczy tych osób, tej treści i tej pory. Żeby je zmienić, usuń to zadanie i poproś Kamila "
    "o nowe: pokaże nową kartę do zatwierdzenia. Samą nazwę można zmienić od razu"
)
PRZYPOMNIENIA_BEZ_ZMIAN = (
    "zgoda na te przypomnienia dotyczy tych osób, tej listy i tej pory. Żeby je zmienić, poproś Kamila jeszcze raz "
    "o przypominanie z tej listy: pokaże nową kartę, a po zgodzie zastąpi te. Samą nazwę można zmienić od razu"
)
TERMIN_CZEKANIA = "to czekanie ma jeden termin, nie stałą porę; podaj nowy termin, np. „do piątku” albo „jutro o 10”"
JEDEN_TERMIN = "to zadanie ma jeden termin, więc nie ma czego przerywać; przesuń termin akcją zmien albo usuń je"
NIECZYTELNA = "pora nie do odczytania (usuń to zadanie i załóż na nowo)"
ZLE_DNI = "przerwa musi się kończyć po dniu, w którym się zaczyna, w przyszłości i najdalej za rok (daty: RRRR-MM-DD)"
_PRZERWA = "rutyna_przerwa:{}"
KONIEC_POWIEDZIANY = "rutyna_koniec:{}"  # zdanie o końcu wychodzi raz
SKONCZYLO_SIE = "to zadanie się skończyło albo nie ma przed końcem żadnej pory; podaj nową datę końca albo „bez końca”"
PRZED_KONCEM_NIC = "przed końcem tego zadania nie wypada żadna pora"
PRZERWA_PO_KONCU = "po takiej przerwie zadanie by już nie ruszyło, bo wcześniej się kończy"
ODSTEP_SYGNALOW = timedelta(seconds=60)  # częstsze sygnały zbierają się w jedno uruchomienie
_KLUCZ = re.compile(r"[0-9a-f]{32}")


def _teraz() -> datetime:
    return datetime.now(UTC)


def _utc(d: datetime | None) -> datetime | None:
    """SQLite oddaje daty bez strefy (zapisane w UTC)."""
    return None if d is None else d if d.tzinfo else d.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Gdzie:
    """Dokąd idzie wynik rutyny: rozmowa prywatna z osobą albo kanał, tam gdzie rutynę założono."""

    kanal: str
    zespol: str
    rozmowa: str
    prywatna: bool


def _kto(r: Rutyna) -> str:
    return f"{r.kanal}:{r.zespol}:{r.wlasciciel}"


def w_wierszach(tresc: str) -> str:
    """Treść zadania do zapisu: spacje w wierszu zbite, podział na wiersze zostaje (lista przychodzi jak pokazana)."""
    wiersze = "\n".join(" ".join(w.split()) for w in tresc.splitlines())
    return re.sub(r"\n{3,}", "\n\n", wiersze).strip()


def nazwa_z_tresci(tresc: str) -> str:
    t = " ".join(tresc.split())
    return t if len(t) <= 60 else t[:57].rstrip() + "…"


def zaloz(
    *,
    wlasciciel: str,
    gdzie: Gdzie,
    tresc: str,
    pora: Pora,
    nazwa: str | None = None,
    strefa: str | None = None,
    warunek: dict | None = None,
    zgoda_id: int | None = None,
    teraz: datetime | None = None,
    mail: list[str] | tuple[str, ...] | None = None,
    watek: str | None = None,
    przypomnienie: bool = False,
    slowa: str = "",
) -> int:
    """Nowa rutyna. Pierwsze uruchomienie: najbliższa pora po teraz. Warunek dostaje od razu stan wyjściowy, więc
    rutyna ruszy dopiero po pierwszej zmianie. `watek`: wynik w tym wątku rozmowy (zwykle przypomnienie), nie jako
    nowa wiadomość. Jednorazowa pora, która już minęła: ValueError. `slowa`: co o tym zadaniu napisał sam człowiek
    (`tresc` układa często Kamil); w aplikacji tylko z nich powstaje zgoda przy uruchomieniu."""
    strefa = strefa or strefa_komputera()
    teraz = teraz or _teraz()
    pora = pora.zakotwiczona(teraz, strefa)
    stan = warunki.stan_poczatkowy(warunek) if warunek else None
    with sesja() as s:
        r = Rutyna(
            nazwa=(nazwa or nazwa_z_tresci(tresc))[:MAX_NAZWA],
            wlasciciel=wlasciciel,
            kanal=gdzie.kanal,
            zespol=gdzie.zespol,
            rozmowa=gdzie.rozmowa,
            prywatna=gdzie.prywatna,
            tresc=tresc,
            pora=pora.json(),
            strefa=strefa,
            aktywna=True,
            nastepna=_pierwsza(warunek, pora, teraz, strefa),
            bledy=0,
            alarm=False,
            warunek=json.dumps(warunek, ensure_ascii=False) if warunek else None,
            warunek_stan=stan,
            zgoda_id=zgoda_id,
            mail=json.dumps(list(mail), ensure_ascii=False) if mail else None,
            watek=watek or None,
            przypomnienie=przypomnienie,
        )
        s.add(r)
        s.flush()
        _zapisz_slowa(s, r.id, slowa)
        s.execute(delete(Meta).where(Meta.klucz == f"rutyna_zrodla:{r.id}"))
        pliki_zadania.usun(r.id)  # baza może dać numer usuniętego zadania: cudze pliki nie przechodzą na nowe
        return r.id


def _zapisz_slowa(s, id_: int, slowa: str) -> None:
    wartosc = slowa.strip()[:MAX_SLOW]
    if (m := s.get(Meta, f"rutyna_slowa:{id_}")) is None or m.wartosc != wartosc:  # te same słowa padły dawniej
        s.merge(Meta(klucz=f"rutyna_slowa:{id_}", wartosc=wartosc, zmieniono=datetime.now(UTC)))


def slowa(s, id_: int) -> str:
    """Własne słowa człowieka o tym stałym zadaniu. Puste, gdy ich nie znamy (zadanie sprzed tej wersji)."""
    m = s.get(Meta, f"rutyna_slowa:{id_}")
    return m.wartosc if m is not None else ""


def slowa_z(s, id_: int) -> datetime | None:
    """Kiedy te słowa zapisano, czyli kiedy naprawdę padły, a nie kiedy ruszył przebieg."""
    m = s.get(Meta, f"rutyna_slowa:{id_}")
    return m.zmieniono if m is not None else None


_BEZ_SLOW = "rutyna_bez_slow:{}"
KAZDE_MIEJSCE = "*"
RODZAJ_WYSYLKI = "rodzaj:{}"  # cofnięte tylko maile albo tylko wpisy na kanałach (zgody.MAIL, zgody.SLACK_WPIS…)


def bez_slow(id_: int) -> set[str]:
    """Miejsca (identyfikator kanału, osoby albo adres), na które zapisane słowa tego zadania nie są już zgodą: nowe po
    zmianie zadania, a po cofnięciu zgody każde (`KAZDE_MIEJSCE`). Zgoda z karty działa jak zwykle."""
    with sesja() as s:
        m = s.get(Meta, _BEZ_SLOW.format(id_))
        return set(json.loads(m.wartosc)) if m is not None else set()


def ogranicz_slowa(id_: int, miejsca: Iterable[str]) -> None:
    nowe = {x.casefold() for x in miejsca}
    _zapisz_bez_slow(id_, (bez_slow(id_) | nowe) - ({_DO_POWROTU} if KAZDE_MIEJSCE in nowe else set()))


def _zapisz_bez_slow(id_: int, miejsca: set[str]) -> None:
    with sesja() as s:
        s.merge(Meta(klucz=_BEZ_SLOW.format(id_), wartosc=json.dumps(sorted(miejsca))))


_DO_POWROTU = "?"  # przy `KAZDE_MIEJSCE`: słowa przestały działać po niejasnej odmowie i mogą wrócić po odpowiedzi


def slowa_do_przywrocenia(id_: int) -> None:
    ogranicz_slowa(id_, [KAZDE_MIEJSCE])
    _zapisz_bez_slow(id_, bez_slow(id_) | {_DO_POWROTU})


def slowa_czekaja(id_: int) -> bool:
    return _DO_POWROTU in bez_slow(id_)


def wznow_slowa(id_: int) -> None:
    """Osoba powiedziała, że chodziło o coś innego: wraca dokładnie to, co było. Wcześniejsze ograniczenia zostają."""
    if slowa_czekaja(id_):
        _zapisz_bez_slow(id_, bez_slow(id_) - {_DO_POWROTU, KAZDE_MIEJSCE})


def przywroc_slowa(id_: int) -> None:
    """Osoba znów napisała, żeby nie pytać."""
    with sesja() as s:
        s.execute(delete(Meta).where(Meta.klucz == _BEZ_SLOW.format(id_)))


def pisze_po_angielsku(id_: int, m: Miejsce | None, osoba: str | None, zadanie: str = "") -> bool:
    """Język wiadomości programu o tym stałym zadaniu: ten, w którym osoba je założyła (tak samo pisany jest wynik).
    Gdy nie znamy tych słów, jej wiadomości w tej rozmowie, potem w innych, a na końcu treść zadania (`zadanie`)."""
    from openkamil.kanaly.slowa_kart import po_angielsku_tu

    with sesja() as s:
        zalozenie = slowa(s, id_)
    if m is None:  # zadanie z okna aplikacji nie ma rozmowy w komunikatorze
        return jezyk.pisze_po_angielsku([zalozenie, zadanie])
    return po_angielsku_tu(m, osoba or "", zalozenie, wszedzie=True, na_koncu=zadanie)


def _zbieranie(warunek: dict | None):  # noqa: ANN202
    """Moduł zbierania odpowiedzi, gdy to zadanie jest jego zegarem (inaczej None)."""
    from openkamil import zbieranie

    return zbieranie if (warunek or {}).get("rodzaj") == zbieranie.RODZAJ else None


def _program(warunek: dict | None) -> str | None:
    """Rodzaj zadania, które o swojej porze prowadzi program, a nie model AI. Okno ma dla nich osobne ekrany."""
    from openkamil import przypomnienia_listy, wysylka_pozniej, zbieranie

    rodzaj = (warunek or {}).get("rodzaj")
    return rodzaj if rodzaj in (zbieranie.RODZAJ, przypomnienia_listy.RODZAJ, wysylka_pozniej.RODZAJ) else None


def _pytanie_bez_zmian(warunek: dict | None) -> str | None:
    """Zadania, których zgoda z karty obejmuje konkretne osoby i porę: zmiana to nowa karta, a nie poprawka."""
    from openkamil import przypomnienia_listy

    if (warunek or {}).get("rodzaj") == przypomnienia_listy.RODZAJ:
        return PRZYPOMNIENIA_BEZ_ZMIAN
    return PYTANIE_BEZ_ZMIAN if _zbieranie(warunek) is not None else None


def _pierwsza(warunek: dict | None, pora: Pora, teraz: datetime, strefa: str) -> datetime:
    """Kiedy zegar ma pierwszy raz zajrzeć: zwykle o porze zadania, a czekanie na maila wcześniej i co kwadrans."""
    if _zbieranie(warunek) is not None:
        return teraz + timedelta(minutes=1)  # sam wie, co zostało: pytanie, przypomnienie albo podsumowanie
    nastepna = pora.nastepna(teraz, strefa)
    if warunek and warunek.get("rodzaj") == czekanie.RODZAJ:
        return czekanie.nastepne(warunek, nastepna, teraz)
    return warunki.sprawdz_po(warunek, nastepna, teraz)


def _adres_sygnalu(r: Rutyna) -> str | None:
    """Tajny adres zadania ruszanego sygnałem (webhook); pokazywany tylko właścicielowi i w prywatnej rozmowie."""
    if (w := warunki.zapis_sygnalu(warunki.z_tekstu(r.warunek))) is None:
        return None
    from openkamil.rutyny.zaczep import zaczep

    return zaczep().adres(str(w.get("klucz")))


def _obserwuje(r: Rutyna) -> dict | None:
    """Obserwowana strona, plik albo poczta w polach dla aplikacji. Czekanie i sygnał z innego programu mają własny
    opis, a zapis sygnału niesie tajny klucz, więc tędy nie wychodzi."""
    w = warunki.z_tekstu(r.warunek) or {}
    return w if w.get("rodzaj") in ("strona", "plik", "poczta") else None


def _okno(s, id_: int) -> tuple[date, date] | None:
    """Przerwa z datami: od którego dnia zadanie stoi i w którym znów rusza (dni w strefie zadania)."""
    m = s.get(Meta, _PRZERWA.format(id_))
    if m is None:
        return None
    od, _, do = m.wartosc.partition("/")
    return date.fromisoformat(od), date.fromisoformat(do)


def _w_oknie(okno: tuple[date, date] | None, chwila: datetime | None, strefa: str) -> bool:
    if okno is None or chwila is None:
        return False
    return okno[0] <= chwila.astimezone(strefa_tz(strefa)).date() < okno[1]


def _po_oknie(pora: Pora, okno: tuple[date, date], teraz: datetime, strefa: str) -> datetime:
    wraca = datetime.combine(okno[1], time(0), strefa_tz(strefa)).astimezone(UTC)
    return pora.nastepna(max(teraz, wraca - timedelta(seconds=1)), strefa)


def pomin_przerwe(s, r: Rutyna, teraz: datetime) -> bool:
    """Dla zegara: pora wypadająca w przerwie nie rusza, także nadrabiana po niej. True: `nastepna` przestawiona."""
    okno = _okno(s, r.id)
    if not (_w_oknie(okno, teraz, r.strefa) or _w_oknie(okno, _utc(r.nastepna), r.strefa)):
        return False
    r.nastepna = _po_oknie(Pora.z_json(r.pora), okno, teraz, r.strefa)
    return True


def czytelna_pora(r: Rutyna) -> Pora | None:
    """Pora zadania albo None, gdy tej wersji nie da się jej odczytać: jedno takie zadanie nie zabiera reszty."""
    try:
        return Pora.z_json(r.pora)
    except ValueError:
        return None


def pora_zadania(id_: int) -> Pora | None:
    """Zapisana pora z początkiem i końcem; `widok` oddaje tylko jej opis."""
    with sesja() as s:
        r = s.get(Rutyna, id_)
        return czytelna_pora(r) if r is not None else None


def najblizsze_terminy(
    pora: Pora,
    pierwszy: datetime | None,
    strefa: str,
    warunek: dict | None,
    okno: tuple[date, date] | None,
    teraz: datetime,
) -> list[datetime]:
    """Do trzech najbliższych pór zadania. Pierwsza to ta zapisana dla zegara, następne liczy ta sama
    `Pora.nastepna`, której zegar używa po każdym uruchomieniu. [] gdy o uruchomieniu nie decyduje pora."""
    rodzaj = (warunek or {}).get("rodzaj")
    if pierwszy is None or pora.po_koncu(pierwszy, strefa):
        return []
    # Sygnał, czekanie, spotkania i programy mają własny zegar; warunek „co kilka minut” to zaglądanie, nie terminy.
    if rodzaj and (rodzaj not in ("plik", "poczta", "strona") or pora.rodzaj == CO_MINUT):
        return []
    # `razy` liczy uruchomienia, więc ucina listę tylko wtedy, gdy każda pora jest uruchomieniem.
    ile = 1 if pora.jednorazowa else ILE_TERMINOW if rodzaj or not pora.razy else min(ILE_TERMINOW, pora.razy)
    terminy = [pierwszy]
    while len(terminy) < ile:
        po = max(terminy[-1], teraz)
        dalej = pora.nastepna(po, strefa)
        if _w_oknie(okno, dalej, strefa):
            dalej = _po_oknie(pora, okno, po, strefa)
        if pora.po_koncu(dalej, strefa):
            break
        terminy.append(dalej)
    return terminy


def widok(r: Rutyna) -> dict:
    pora = czytelna_pora(r)
    nastepna, ostatnio = _utc(r.nastepna), _utc(r.ostatnio)
    zb = _zbieranie(warunki.z_tekstu(r.warunek))
    kiedy = (
        pora.opis() + poczatek.od_dnia(pora, _teraz().astimezone(strefa_tz(r.strefa)).date()) if pora else NIECZYTELNA
    )
    warunek = warunki.opis(warunki.z_tekstu(r.warunek))
    if pora is None:
        nastepna = None
    if pora and zb is not None:  # zegar zagląda też z przypomnieniem; na liście liczy się następne pytanie albo termin
        nastepna = zb.nastepne_pytanie(object_session(r), r) if nastepna else None
    if pora and czekanie.z_rutyny(r) is not None:  # pora to termin; zegar może zaglądać częściej
        kiedy, warunek = f"{warunek}, najpóźniej {kiedy}", None
        nastepna = czekanie.koniec(r.pora, r.strefa) if nastepna else None
    spotkania = przed_spotkaniem.dotyczy(warunki.z_tekstu(r.warunek))
    if pora and spotkania:  # kolejne zajrzenie do kalendarza to nie pora, na którą ktoś czeka
        kiedy, warunek, nastepna = warunek, None, None
    if pora and not pora.jednorazowa:
        kiedy += koniec.dopisek(pora, skonczone=skonczone(r))
    okno = _okno(object_session(r), r.id) if r.aktywna and pora else None
    dzis = _teraz().astimezone(strefa_tz(r.strefa)).date()
    if okno is not None and dzis < okno[1]:  # przerwę widać wszędzie tam, gdzie porę: w liście, karcie i aplikacji
        od = f" od {okno[0]:%d.%m}" if dzis < okno[0] else ""
        kiedy = f"{kiedy}, przerwa{od} (wraca {okno[1]:%d.%m})"
        if _w_oknie(okno, nastepna, r.strefa):
            nastepna = _po_oknie(pora, okno, _teraz(), r.strefa)
    program = _program(warunki.z_tekstu(r.warunek))
    terminy = (
        najblizsze_terminy(pora, nastepna, r.strefa, warunki.z_tekstu(r.warunek), okno, _teraz())
        if pora and r.aktywna
        else []
    )
    return {
        "id": r.id,
        "nazwa": r.nazwa,
        "kiedy": kiedy,
        "tresc": r.tresc,
        "kanal": r.kanal,
        "zespol": r.zespol,
        "prywatna": r.prywatna,
        "wlasciciel": r.wlasciciel,
        "strefa": r.strefa,
        "aktywna": r.aktywna,
        "nastepna": nastepna.isoformat() if nastepna and r.aktywna else None,
        "terminy": [t.isoformat() for t in terminy],
        "ostatnio": ostatnio.isoformat() if ostatnio else None,
        "wynik": None if _w_toku(object_session(r), r.id) else r.wynik,  # data jest już nowa, a wynik jeszcze poprzedni
        "bledy": r.bledy,
        "warunek": warunek,
        "adres_sygnalu": _adres_sygnalu(r),
        "obserwuje": _obserwuje(r),
        "mail": adresy_mail(r),
        "jednorazowe": bool(pora and pora.jednorazowa),
        "przypomnienie": bool(r.przypomnienie),
        "zrobione": zrobiona(r),
        "skonczone": skonczone(r),
        "przed_spotkaniem": spotkania,
        "minut_przed": (warunki.z_tekstu(r.warunek) or {}).get("minut") if spotkania else None,
        "pliki": pliki_zadania.nazwy(r.id),
        "ostatnie_pliki": przebieg.opisy_plikow(r),
        "program": program,
        "wylaczone": nowosci.stoi(program),
    }


def _w_toku(s, id_: int) -> bool:
    """Czy ostatnie uruchomienie jeszcze trwa: czeka, pracuje albo jego wynik nie doszedł do osoby."""
    q = select(ZlecenieWKolejce.stan).where(ZlecenieWKolejce.rutyna_id == id_)
    return s.scalar(q.order_by(ZlecenieWKolejce.id.desc()).limit(1)) in W_TOKU


def zapisz_wynik(s, id_: int, wynik: str) -> None:
    """Koniec uruchomienia bez wyniku od Kamila (np. osoba je zatrzymała). Licznika porażek nie zmienia."""
    s.execute(update(Rutyna).where(Rutyna.id == id_).values(wynik=wynik))


def zrobiona(r: Rutyna) -> bool:
    """Jednorazowe zadanie, które już ruszyło (zostaje na liście jako zrobione)."""
    pora = czytelna_pora(r)
    return bool(pora and pora.jednorazowa) and not r.aktywna and r.ostatnio is not None


def sprzatnij(teraz: datetime | None = None) -> int:
    """Usuwa jednorazowe zadania zrobione dawniej niż `TRZYMAJ_ZROBIONE`."""
    from openkamil import cofanie, zgoda_zadania

    cofanie.sprzatnij()
    granica = (teraz or _teraz()) - TRZYMAJ_ZROBIONE
    n = 0
    with sesja() as s:
        for r in s.scalars(select(Rutyna).where(Rutyna.aktywna.is_(False), Rutyna.ostatnio < granica)).all():
            if zrobiona(r):
                if (zb := _zbieranie(warunki.z_tekstu(r.warunek))) is not None:
                    zb.odlacz(s, r.id)
                s.execute(
                    delete(Meta).where(
                        Meta.klucz.in_(
                            (
                                f"rutyna_slowa:{r.id}",
                                f"rutyna_zrodla:{r.id}",
                                _BEZ_SLOW.format(r.id),
                                *zgoda_zadania.klucze(r.id),
                            )
                        )
                    )
                )
                s.delete(r)
                przebieg.usun(r.id)
                pliki_zadania.usun(r.id)
                n += 1
    return n


def adresy_mail(r: Rutyna) -> list[str]:
    """Adresy, na które rutyna wysyła wynik mailem (pusta lista: wynik idzie do rozmowy)."""
    try:
        return [str(a) for a in json.loads(r.mail or "[]")]
    except ValueError:
        return []


def dokad(r: Rutyna) -> str:
    """Gdzie trafi wynik rutyny, słowami (nota uruchomienia, błędy narzędzi). To samo miejsce, które wybiera
    `harmonogram` i `zgody_rutyn.cel_wysylki`: mail, aplikacja, rozmowa prywatna, wątek albo kanał założenia."""
    if mail := adresy_mail(r):
        return f"mailem na {', '.join(mail)}"
    if r.kanal == "aplikacja":
        return tu("do tej osoby w aplikacji OpenKamil (wpis w zleceniach i powiadomienie)")
    if r.prywatna:
        return "do tej osoby w wiadomości prywatnej"
    kanal = f"<#{r.rozmowa}>" if r.kanal == "slack" else "kanale, na którym je założono"
    if r.watek:
        return f"w wątku na {kanal}, w którym o to proszono (widzi go cały kanał)"
    return f"na kanał {kanal} jako nowy wpis (widzi go cały kanał)" if r.kanal == "slack" else f"na {kanal}"


def lista(kto: str | None = None) -> list[dict]:
    """Rutyny osoby (kto) albo wszystkie (właściciel w aplikacji), najstarsze pierwsze."""
    with sesja() as s:
        wiersze = s.scalars(select(Rutyna).order_by(Rutyna.id)).all()
        return [widok(r) for r in wiersze if kto is None or _kto(r) == kto]


def jedna(id_: int) -> dict | None:
    with sesja() as s:
        r = s.get(Rutyna, id_)
        return widok(r) if r is not None else None


def _moja(s, id_: int, kto: str | None) -> Rutyna | None:
    r = s.get(Rutyna, id_)
    if r is None or (kto is not None and _kto(r) != kto):
        return None
    return r


def _odwolaj_czekajace(s, id_: int) -> None:
    """Uruchomienie tej rutyny, które jeszcze czeka w kolejce (np. na limit konta AI), już nie ruszy."""
    r = s.execute(
        update(ZlecenieWKolejce)
        .where(ZlecenieWKolejce.rutyna_id == id_, ZlecenieWKolejce.stan == "czeka")
        .values(stan="zatrzymane", zakonczono=_teraz())
    )
    if r.rowcount:
        zapisz_wynik(s, id_, ZATRZYMANE)


def czeka_uruchomienie(id_: int) -> bool:
    """Czy uruchomienie tej rutyny czeka w kolejce i jeszcze ruszy (jednorazowa jest już wtedy „zrobiona”)."""
    q = select(ZlecenieWKolejce.id).where(ZlecenieWKolejce.rutyna_id == id_, ZlecenieWKolejce.stan == "czeka")
    with sesja() as s:
        return s.scalar(q.limit(1)) is not None


def skonczone(r: Rutyna) -> bool:
    """Stałe zadanie, które doszło do swojego końca (zostaje na liście jako zakończone)."""
    pora = czytelna_pora(r)
    konczy_sie = bool(pora and not pora.jednorazowa and (pora.do or pora.razy))
    return konczy_sie and not r.aktywna and r.nastepna is None


def wstrzymaj(id_: int, kto: str | None = None) -> bool:
    with sesja() as s:
        r = _moja(s, id_, kto)
        if r is None:
            return False
        r.aktywna = False
        s.execute(delete(Meta).where(Meta.klucz == _PRZERWA.format(id_)))
        _odwolaj_czekajace(s, id_)
        return True


def przerwa(id_: int, kto: str | None, od: date, do: date, teraz: datetime | None = None) -> datetime:
    """Przerwa do daty: zadanie zostaje włączone, ale od dnia `od` do dnia `do` (już bez niego) nie rusza i samo wraca.
    Zwraca pierwsze uruchomienie po przerwie. Zadanie z jednym terminem albo złe daty: ValueError."""
    teraz = teraz or _teraz()
    with sesja() as s:
        r = _moja(s, id_, kto)
        if r is None:
            raise ValueError("nie ma takiego zadania")
        pora = Pora.z_json(r.pora)
        if pora.jednorazowa or czekanie.z_rutyny(r) is not None:
            raise ValueError(JEDEN_TERMIN)
        dzis = teraz.astimezone(strefa_tz(r.strefa)).date()
        if not (od < do and dzis < do <= dzis + timedelta(days=366)):
            raise ValueError(ZLE_DNI)
        if skonczone(r):
            raise ValueError(SKONCZYLO_SIE)
        if pora.do and do > date.fromisoformat(pora.do):
            raise ValueError(PRZERWA_PO_KONCU)
        s.merge(Meta(klucz=_PRZERWA.format(id_), wartosc=f"{od.isoformat()}/{do.isoformat()}"))
        # Zadanie wstrzymane bez daty też wróci samo. Porę liczymy od teraz: przerwę pilnuje zegar (`pomin_przerwe`),
        # więc skrócona przerwa nie zostawia dalekiego terminu z poprzedniej.
        r.aktywna, r.bledy, r.alarm = True, 0, False
        warunek = warunki.z_tekstu(r.warunek)
        if (zb := _zbieranie(warunek)) is not None:
            zb.po_wznowieniu(s, r, teraz)
        r.nastepna = _pierwsza(warunek, pora, teraz, r.strefa)
        if pora.po_koncu(_po_oknie(pora, (od, do), teraz, r.strefa), r.strefa):
            raise ValueError(PRZERWA_PO_KONCU)
        if od <= dzis:
            _odwolaj_czekajace(s, id_)
        return _po_oknie(pora, (od, do), teraz, r.strefa)


def wznow(id_: int, kto: str | None = None, teraz: datetime | None = None) -> bool:
    """Po wznowieniu rutyna rusza od najbliższej pory (bez nadrabiania czasu wstrzymania). Jednorazowa po terminie:
    ValueError (`MINELO`)."""
    with sesja() as s:
        r = _moja(s, id_, kto)
        if r is None:
            return False
        if (pora := czytelna_pora(r)) is None:
            raise ValueError(NIECZYTELNA)
        if skonczone(r):
            raise ValueError(SKONCZYLO_SIE)
        try:
            warunek = warunki.z_tekstu(r.warunek)
            nastepna = _pierwsza(warunek, pora, teraz or _teraz(), r.strefa)
        except ValueError as e:
            raise ValueError(MINELO) from e
        if pora.po_koncu(nastepna, r.strefa):
            raise ValueError(SKONCZYLO_SIE)
        if (zb := _zbieranie(warunek)) is not None:
            if zb.skonczone(s, id_):
                raise ValueError(MINELO)
            zb.po_wznowieniu(s, r, teraz or _teraz())
        r.aktywna, r.bledy, r.alarm, r.nastepna = True, 0, False, nastepna
        s.execute(delete(Meta).where(Meta.klucz == _PRZERWA.format(id_)))
        return True


def zmien_ile_wczesniej(id_: int, kto: str | None, minut: int) -> bool:
    """Zadanie „przed każdym spotkaniem”: ile minut wcześniej ma ruszać. Złe minuty: ValueError."""
    if not przed_spotkaniem.NAJMNIEJ <= minut <= przed_spotkaniem.NAJWIECEJ:
        raise ValueError(przed_spotkaniem.ILE_WCZESNIEJ)
    with sesja() as s:
        r = _moja(s, id_, kto)
        warunek = warunki.z_tekstu(r.warunek) if r is not None else None
        if r is None or not przed_spotkaniem.dotyczy(warunek):
            return False
        r.warunek = json.dumps({**warunek, "minut": minut}, ensure_ascii=False)
        return True


def zmien(
    id_: int,
    kto: str | None = None,
    *,
    pora: Pora | None = None,
    tresc: str | None = None,
    nazwa: str | None = None,
    strefa: str | None = None,
    teraz: datetime | None = None,
    slowa: str = "",
) -> bool:
    """Zmiana na prośbę osoby. Nowa `tresc` unieważnia poprzednie słowa: zgoda idzie za tym, co napisała teraz."""
    from openkamil import wysylka_pozniej, zakres_wpis, zgoda_zadania

    miejsca = zakres_wpis._miejsca_ze_slow(id_)[1] if tresc is not None and tresc.strip() else []
    with sesja() as s:
        r = _moja(s, id_, kto)
        if r is None:
            return False
        if (pytanie := _pytanie_bez_zmian(warunki.z_tekstu(r.warunek))) is not None:
            tresc = None if tresc is not None and tresc.strip() in ("", r.tresc) else tresc
            if pora is not None or tresc is not None or (strefa and strefa != r.strefa):
                raise ValueError(pytanie)
            pora = strefa = tresc = None
        if wysylka_pozniej.z_rutyny(r) is not None:
            wysylka_pozniej.sprawdz_zmiane(r, pora, tresc)
        if pora is not None and przed_spotkaniem.dotyczy(warunki.z_tekstu(r.warunek)):
            stara = Pora.z_json(r.pora)  # sam koniec wolno zmienić, pory to zadanie nie ma
            if replace(stara, do=pora.do, razy=pora.razy).json() != pora.json():
                raise ValueError(przed_spotkaniem.BEZ_STALEJ_PORY)
        byla_zrobiona, byla_skonczona = zrobiona(r), skonczone(r)
        if pora is not None and not pora.jednorazowa and czekanie.z_rutyny(r) is not None:
            raise ValueError(TERMIN_CZEKANIA)
        if tresc is not None and tresc.strip():
            if tresc.strip() != r.tresc:  # zmiana samej pory przysyła czasem ten sam opis: słowa zostają
                _zapisz_slowa(s, id_, slowa)
                zgoda_zadania.zachowaj_miejsca(s, id_, miejsca)
            r.tresc = tresc.strip()
        if nazwa is not None and nazwa.strip():
            r.nazwa = nazwa.strip()[:MAX_NAZWA]
        if strefa:
            r.strefa = strefa
        if pora is not None:
            stara = Pora.z_json(r.pora)
            if pora.co_dwa and not pora.data and stara.co_dwa and (stara.dni, stara.od) == (pora.dni, pora.od):
                pora = replace(pora, data=stara.data)  # sama godzina nie przestawia tygodnia
            pora = pora.zakotwiczona(teraz or _teraz(), r.strefa)
            if not pora.jednorazowa and (pora.do or pora.razy):
                if byla_skonczona and (pora.do, pora.razy) == (stara.do, stara.razy):
                    raise ValueError(SKONCZYLO_SIE)  # sama nowa godzina nie mówi, jak długo ma teraz chodzić
                if pora.po_koncu(_pierwsza(warunki.z_tekstu(r.warunek), pora, teraz or _teraz(), r.strefa), r.strefa):
                    raise ValueError(PRZED_KONCEM_NIC)
            r.pora = pora.json()
        if pora is not None or strefa:
            try:
                warunek = warunki.z_tekstu(r.warunek)
                r.nastepna = _pierwsza(warunek, Pora.z_json(r.pora), teraz or _teraz(), r.strefa)
            except ValueError:  # jednorazowa po terminie (np. zmiana strefy zrobionej): zostaje zrobiona
                r.nastepna = None
            else:
                if pora is not None and (
                    pora.jednorazowa or byla_zrobiona or byla_skonczona
                ):  # nowy termin: znów czeka
                    r.aktywna, r.bledy, r.alarm = True, 0, False
                    s.execute(delete(Meta).where(Meta.klucz == KONIEC_POWIEDZIANY.format(id_)))
                    if pora.jednorazowa:
                        r.ostatnio = None
        return True


def _z_sygnalem(s):
    return s.scalars(select(Rutyna).where(Rutyna.warunek.contains('"sygnal"'))).all()


def sa_sygnaly() -> bool:
    """Czy jest zadanie ruszane sygnałem z innego programu (wtedy komputer trzyma połączenie z przekaźnikiem)."""
    with sesja() as s:  # skończone czekanie nie trzyma już połączenia
        return any(r.aktywna or r.ostatnio is None or czekanie.z_rutyny(r) is None for r in _z_sygnalem(s))


def sygnal(klucz: str, tresc: str, teraz: datetime | None = None) -> bool:
    """Sygnał (webhook) na adres zadania: treść ląduje na dysku, a zadanie rusza przy najbliższym tiku zegara,
    najwyżej raz na `ODSTEP_SYGNALOW`. Nieznany klucz albo wstrzymane zadanie: sygnał przepada."""
    teraz = teraz or _teraz()
    if not _KLUCZ.fullmatch(klucz):
        return False
    with sesja() as s:
        for r in _z_sygnalem(s):
            w = warunki.zapis_sygnalu(warunki.z_tekstu(r.warunek))
            if not (r.aktywna and w and hmac.compare_digest(str(w.get("klucz")), klucz)):
                continue
            if _w_oknie(_okno(s, r.id), teraz, r.strefa):  # przerwa z datą: jak wstrzymane
                continue
            warunki.zapisz_sygnal(w, tresc, int(r.warunek_stan or 0))
            kiedy = max(teraz, _utc(r.ostatnio) + ODSTEP_SYGNALOW) if r.ostatnio else teraz
            if r.nastepna is None or kiedy < _utc(r.nastepna):
                r.nastepna = kiedy
            return True
    return False


def usun(id_: int, kto: str | None = None, zdjete: list | None = None) -> bool:
    """Usunięcie cofa też zgodę rutyny na wysyłanie bez pytania (moduł zgód) i zdejmuje jej karty, które czekały na zgodę.
    `zdjete`: tu trafiają te karty, gdy ktoś chce o nich powiedzieć osobie."""
    from openkamil import czekajace_karty, zakres_usuniecie, zgoda_zadania
    from openkamil.rutyny import zgody_rutyn

    with sesja() as s:
        r = _moja(s, id_, kto)
        if r is None:
            return False
        zalozone = r.utworzono
    jednorazowe = zakres_usuniecie.przed_usunieciem(id_, zalozone)
    with sesja() as s:
        r = _moja(s, id_, kto)
        if r is None:
            return False
        _odwolaj_czekajace(s, id_)
        klucze = (
            f"rutyna_slowa:{id_}", f"rutyna_zrodla:{id_}", _PRZERWA.format(id_), _BEZ_SLOW.format(id_),
            KONIEC_POWIEDZIANY.format(id_), *zgoda_zadania.klucze(id_),
        )  # fmt: skip
        s.execute(delete(Meta).where(Meta.klucz.in_(klucze)))
        warunek = warunki.z_tekstu(r.warunek)
        if (zb := _zbieranie(warunek)) is not None:
            zb.odwolaj(s, id_)
        s.delete(r)
        s.flush()
        inne = [warunki.z_tekstu(t) or {} for t in s.scalars(select(Rutyna.warunek).where(Rutyna.warunek.is_not(None)))]
    warunki.usun_wersje(id_, warunek, inne)
    warunki.usun_sygnaly(warunek)
    przebieg.usun(id_)
    pliki_zadania.usun(id_)
    zgody_rutyn.cofnij(id_, kto or "wlasciciel")
    karty = czekajace_karty.zdejmij_zadania(id_, zalozone)
    karty += zakres_usuniecie.po_usunieciu(jednorazowe)
    if zdjete is not None:
        zdjete += karty
    return True


__all__ = [
    "Gdzie",
    "Pora",
    "jedna",
    "lista",
    "pomin_przerwe",
    "przerwa",
    "slowa",
    "sprzatnij",
    "usun",
    "wstrzymaj",
    "wznow",
    "zaloz",
    "zmien",
    "zrobiona",
]
