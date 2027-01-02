"""Karty Kamila jako tekst z przyciskami: wspólne dla komunikatorów bez własnego języka kart (Telegram, Discord).

Slack ma Block Kit, Teams ma Adaptive Cards. Telegram i Discord pokazują wiadomość z rzędami przycisków, więc karta to
tutaj tekst w Markdown i przyciski z krótkimi danymi (Telegram mieści 64 bajty, Discord 100 znaków):

- `z:<szkic>` Zatwierdź, `o:<szkic>` Odrzuć, `p:<szkic>` Popraw (komunikator pyta o uwagę),
- `z:<szkic>:<nr>` przycisk karty z wyborem (numer na liście `wybory`),
- `q:<ankieta>:<nr>:<odpowiedź>` odpowiedź z karty pytań (numer odpowiedzi na liście),
- `g:<prośba>` Gotowe, `a:<prośba>` Anuluj na karcie „Wymaga uwagi”,
- `s:<zlecenie>` Zatrzymaj pod wiadomością „Kamil pracuje…”,
- `d:<zlecenie>` Dokończ pod komunikatem o przerwanym zleceniu,
- `n:<zgoda>` Zmień i `w:<zgoda>` Zatrzymaj pod „Od teraz sam będę…” (zgoda na całe zadanie, zakres_przyciski.py).

Tu jest też to, co po kliknięciu jest takie samo w każdym komunikatorze (`klik`, `poprawka`), i rejestr kanałów, przez
który aplikacja zdejmuje przyciski z karty, gdy szkic rozstrzygnięto poza komunikatorem (`odswiez_karte`).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol

from openkamil import kopie_karty, pytania, szkice, zgoda
from openkamil import uwaga as prosby
from openkamil.kanaly import slowa_kart
from openkamil.kanaly.slowa_kart import (
    Slowa,
    _po_polsku,
    do_osoby,
    koniec_pytan,
    licznik_pytan,
    odpowiedz_na_karcie,
    odpowiedzi_na_karcie,
    opis,
    po_angielsku_tu,
    pola_formularza,
    pytanie_na_karcie,
    w_jezyku,
    zdecyduj_sam,
)
from openkamil.kanaly.slowa_kart import tytul as tytul_karty
from openkamil.rozmowa.model import AKCJA_DOKONCZ, AKCJA_NAPRAW, AKCJA_PROJEKT, Miejsce, Przycisk
from openkamil.rozmowa.postep import SLOWA_STANU, Stan, Widok
from openkamil.szkice import BLAD, CZEKA, WYGASL, ZATWIERDZONY, Rozstrzygniecie, WidokSzkicu

log = logging.getLogger(__name__)

MAX_KARTA = 3800  # gdy kanał nie poda swojego limitu
CALOSC_WYZEJ = "(…dalszy ciąg w wiadomości nad tą kartą)"
MAX_OPCJI = 10  # odpowiedzi do kliknięcia na jedno pytanie (reszta: własnymi słowami)
NAZWY = {"telegram": "Telegram", "discord": "Discord"}

TAK, NIE = "tak", "nie"  # styl przycisku: zielony / czerwony tam, gdzie komunikator to umie


@dataclass(frozen=True)
class Guzik:
    etykieta: str
    dane: str | None = None  # kliknięcie wraca do Kamila
    adres: str | None = None  # albo otwiera stronę
    styl: str = ""


@dataclass(frozen=True)
class Karta:
    tekst: str  # Markdown, jak odpowiedzi Kamila
    rzedy: tuple[tuple[Guzik, ...], ...] = ()
    przed: str = ""  # pełna treść w osobnej wiadomości przed kartą, gdy w karcie się nie mieści


Nazwa = Callable[[str], str | None]  # osoba → imię


def guzik_odpowiedzi(p: Przycisk) -> Guzik | None:
    """Przycisk pod odpowiedzią Kamila jako guzik: akcja w Kamilu („Dokończ”) albo adres strony."""
    if p.akcja == AKCJA_DOKONCZ:
        return Guzik(p.etykieta, f"d:{p.wartosc}", styl=TAK)
    if p.akcja == AKCJA_NAPRAW:  # Telegram mieści 64 bajty: przy dłuższym celu sam rodzaj, okno pokaże resztę
        dane = f"{NAPRAW}{p.wartosc}"
        return Guzik(p.etykieta, dane if len(dane.encode()) <= 64 else dane.rsplit(":", 1)[0], styl=TAK)
    if p.akcja == AKCJA_PROJEKT and len(dane := f"{PROJEKT}{p.wartosc}") <= 64:
        return Guzik(p.etykieta, dane, styl=TAK)
    return Guzik(p.etykieta, adres=p.adres) if p.adres else None


def kto_po_ludzku(kto: str | None, nazwa: Nazwa | None = None, j: Slowa = _po_polsku) -> str:
    """„telegram:<bot>:<osoba>” → imię osoby (gdy znane); właściciel w aplikacji → „w aplikacji OpenKamil”."""
    if kto and kto.count(":") >= 2 and kto.split(":", 1)[0] in NAZWY:
        osoba = kto.split(":", 2)[2]
        return (nazwa(osoba) if nazwa else None) or j("osoba, która zleciła")
    return j("w aplikacji OpenKamil")


def _blok(tekst: str) -> str:
    """Tekst dosłownie, w bloku kodu (bez formatowania z cudzej treści)."""
    return "```\n" + tekst.replace("```", "'''") + "\n```"


def _linia(tekst: str) -> str:
    return " ".join(str(tekst).split())


def dlugosc(tekst: str) -> int:
    """Długość tak, jak liczą ją komunikatory (UTF-16): emoji to dwa znaki."""
    return len(tekst.encode("utf-16-le")) // 2


def _poczatek(tekst: str, ile: int) -> str:
    return tekst.encode("utf-16-le")[: max(ile, 0) * 2].decode("utf-16-le", "ignore")


def _przytnij(tekst: str, ile: int) -> str:
    """Skrót zawsze ze znakiem „…”, żeby było widać, że to nie całość."""
    return tekst if dlugosc(tekst) <= ile else _poczatek(tekst, ile - 1).rstrip() + "…"


# --- karta zgody --------------------------------------------------------------------------------------------------------
def karta_zgody(sz: WidokSzkicu, limit: int = MAX_KARTA, uwaga: str = "") -> Karta:
    """Karta w granicach jednej wiadomości (`limit`): pytanie, przyciski i stopka są zawsze całe. Gdy treść się nie
    mieści, idzie cała w wiadomości przed kartą (`przed`), a karta mówi to wprost: nikt nie zatwierdza w ciemno.
    `uwaga`: czemu po kliknięciu karta dalej czeka."""
    o, j = opis(sz), w_jezyku(sz)
    pola = [(j("Co"), _linia(o.co)), (j("Komu"), _linia(o.komu or "")), (j("Gdzie"), _linia(o.gdzie or ""))]
    podglad = slowa_kart.bez_gwiazdek(sz, sz.samo_dzialanie.strip())
    wyzej, dol = j(CALOSC_WYZEJ), "".join(f"{_linia(x)}\n" for x in sz.dopisek.splitlines())

    def tresc(pola: list[tuple[str, str]], podglad: str) -> str:
        return "\n".join([*(f"**{n}:** {w}" for n, w in pola if w), *([_blok(podglad)] if podglad else [])])

    def karta(srodek: str) -> str:
        glowa = f"✋ **{j('Czeka na Twoją zgodę')}**\n" + (f"⚠️ {_przytnij(uwaga, 600)}\n" if uwaga else "")
        return f"{glowa}{srodek}\n{dol}{slowa_kart.podpis(sz)}"

    przed, tekst = "", karta(tresc(pola, podglad))
    if dlugosc(tekst) > limit:
        przed = f"📄 **{j('Szkic {}, do sprawdzenia:', sz.id)}**\n{tresc(pola, podglad)}"
        krotkie = [(n, _przytnij(w, 200)) for n, w in pola]
        zapas = limit - dlugosc(karta(tresc(krotkie, f"\n{wyzej}")))
        tekst = karta(tresc(krotkie, f"{_przytnij(podglad, zapas)}\n{wyzej}"))
    rzad = (
        Guzik(j("Zatwierdź"), f"z:{sz.id}", styl=TAK),
        Guzik(j("Odrzuć"), f"o:{sz.id}", styl=NIE),
        Guzik(j("Popraw"), f"p:{sz.id}"),
    )
    if sz.wybory:  # karta z wyborem: każda możliwość ma swój przycisk; własna odmowa: nie ma czego poprawiać
        mozliwosci = [Guzik(napis, f"z:{sz.id}:{i}") for i, (_, napis) in enumerate(sz.wybory)]
        rzad = (*mozliwosci, Guzik(sz.odmowa or j("Odrzuć"), f"o:{sz.id}"), *(() if sz.odmowa else rzad[2:]))
    return Karta(tekst, (rzad,), przed)


def karta_rozstrzygnieta(
    sz: WidokSzkicu, kto: str | None, uwaga: str | None = None, nazwa: Nazwa | None = None
) -> Karta:
    """Karta po decyzji: bez przycisków, najpierw wynik (te same słowa co w Slacku i Teams), potem kto zdecydował."""
    j = w_jezyku(sz)
    d = slowa_kart.po_decyzji(sz, _przytnij(_linia(uwaga), 500) if uwaga else None)
    tekst = f"{d.emoji} **{d.glowa}** {_przytnij(d.reszta, 1000)}".rstrip()
    decyzja = "" if kto == "" or sz.stan == WYGASL else f"{j('decyzja:')} {kto_po_ludzku(kto, nazwa, j)} · "
    return Karta(f"{tekst}\n{_przytnij(_linia(tytul_karty(sz)), 200)} · {decyzja}{j('szkic nr {}', sz.id)}")


# --- karta „Wymaga uwagi” -----------------------------------------------------------------------------------------------
def karta_prosby(p: prosby.Prosba) -> Karta:
    from openkamil.przegladarka import goscie, zdalnie

    j = w_jezyku(p)
    tytul, tresc, przed = _linia(tytul_karty(p)), (p.opis or "").strip(), ""
    if dlugosc(tytul) > 300 or dlugosc(tresc) > 900:
        przed = f"📄 **{j('Cała prośba:')}** {tytul}\n{tresc}".strip()
        tresc = f"{_przytnij(tresc, 900)}\n{j(CALOSC_WYZEJ)}".strip()
    linie = [f"✋ **{j('Wymaga uwagi.')}** {_przytnij(tytul, 300)}"]
    if tresc:
        linie.append(tresc)
    if okno := slowa_kart.okno_prosby(p):
        # Link w treści, nie w przycisku: adres jest na tym komputerze, a komunikatory nie przyjmują go w przycisku.
        linie.append(f"{okno[0]}: {okno[1]}")
    if telefon := slowa_kart.telefon_prosby(p):
        linie.append(f"{telefon[0]}: {telefon[1]}")
    if okno and p.z_przegladarki:
        linie.append(
            j(
                "Ten link pokaże stronę Kamila na żywo: logujesz się na niej bez Kamila, więc nie zobaczy on hasła. Otwórz "
                "go na telefonie albo komputerze, na którym masz połączonego Kamila."
            )
            if zdalnie.bez_ekranu()
            else j(
                "Ten link pokaże stronę Kamila na żywo: logujesz się na niej bez Kamila, więc nie zobaczy on hasła. Działa "
                "na komputerze, na którym pracuje Kamil."
            )
        )
    if p.z_przegladarki and not goscie.bez_wejscia(p):
        linie.append(j("Po „Gotowe” Kamil dokończy zadanie · ważne 10 minut"))
    else:
        linie.append(slowa_kart.wskazowka_prosby(p, okno=bool(okno)))
    rzad = (Guzik(j("Gotowe"), f"g:{p.id}", styl=TAK), Guzik(j("Anuluj"), f"a:{p.id}"))
    return Karta("\n".join(linie), (rzad,), przed)


def karta_prosby_zamknietej(p: prosby.Prosba, nazwa: Nazwa | None = None) -> Karta:
    j = w_jezyku(p)
    znak = {prosby.ZROBIONE: "✅", prosby.ANULOWANE: "❌"}.get(p.stan, "⌛")
    stan = j(prosby.STAN_PO_LUDZKU.get(p.stan, p.stan))
    przez = f" ({kto_po_ludzku(p.rozstrzygnal, nazwa, j)})" if p.rozstrzygnal else ""
    dalej = f" {j('Kamil dokańcza zadanie.')}" if p.stan == prosby.ZROBIONE else ""
    return Karta(f"{znak} **{stan}{przez}.**{dalej}\n{_przytnij(_linia(tytul_karty(p)), 300)}")


# --- karta pytań --------------------------------------------------------------------------------------------------------
def opcje(a: pytania.Ankieta) -> tuple[str, ...]:
    p = a.biezace
    return () if p is None else (*p.opcje[:MAX_OPCJI], *pytania.STALE)


def karta_pytan(a: pytania.Ankieta, wlasne: str = "odpowiedz na tę wiadomość", limit: int = MAX_KARTA) -> Karta:
    """Jedno pytanie naraz: odpowiedzi do kliknięcia, „Nie wiem”, „Zdecyduj sam”; własne słowa jako odpowiedź na kartę.
    `wlasne`: jak w tym komunikatorze odpowiada się własnymi słowami. Bieżące pytanie jest zawsze całe; w granicach
    `limit` skracają się wcześniejsze odpowiedzi."""
    p, j = a.biezace, w_jezyku(a)
    if a.formularz and p is not None:
        return _karta_formularza(a, wlasne, limit)
    naglowek = f"💬 {licznik_pytan(a)}"
    dol = [] if p is None else [f"**{_linia(p.tekst)}**", f"{j('Albo odpowiedz własnymi słowami')}: {j(wlasne)}."]
    if p is None:
        naglowek = "✅ **{}** {}".format(*koniec_pytan(a))
    pary = odpowiedzi_na_karcie(a)
    na_pare = (limit - dlugosc("\n".join([naglowek, *dol]))) // max(len(pary), 1) - 10  # 10: znaki wokół pary
    linie = [
        f"✔ {_przytnij(_linia(q), min(200, na_pare // 2))}: **{_przytnij(_linia(o), min(300, na_pare // 2))}**"
        for q, o in pary
    ]
    linie = [naglowek, *linie, *dol]
    if p is None:
        return Karta("\n".join(linie))
    rzedy = tuple(
        (Guzik(odpowiedz_na_karcie(a, o)[: pytania.MAX_OPCJA], f"q:{a.id}:{a.nr}:{i}"),) for i, o in enumerate(opcje(a))
    )
    return Karta("\n".join(linie), rzedy)


def _karta_formularza(a: pytania.Ankieta, wlasne: str, limit: int) -> Karta:
    """Komunikator bez okien: lista pól, a wszystkie dane osoba pisze w jednej wiadomości, własnymi słowami."""
    j = w_jezyku(a)
    gora = [f"💬 {licznik_pytan(a)}", f"**{_linia(a.tytul)}**"]
    dol = [f"{j('Podaj te dane w jednej wiadomości, w dowolnej kolejności')}: {j(wlasne)}."]
    na_pole = (limit - dlugosc("\n".join([*gora, *dol])) - 100) // len(a.pytania) - 10

    def pole(p: pytania.Pytanie, etykieta: str, propozycja: str) -> str:
        if p.rodzaj == "plik":
            etykieta = f"{etykieta} ({j('dołącz plik do wiadomości')})"
        elif p.opcje and p.rodzaj != "tak_nie":
            etykieta = f"{etykieta} ({' / '.join(p.opcje)})"
        wpisane = f": **{_przytnij(_linia(propozycja), min(200, na_pole // 2))}**" if propozycja else ""
        return f"• {_przytnij(_linia(etykieta), min(300, na_pole // 2))}{wpisane}"

    pola = [pole(p, *para) for p, para in zip(a.pytania, pola_formularza(a), strict=True)]
    guzik = Guzik(zdecyduj_sam(a), f"q:{a.id}:0:{ZDECYDUJ_SAM}")
    return Karta("\n".join([*gora, *pola, *dol]), ((guzik,),))


def tekst_pytan(a: pytania.Ankieta) -> str:
    j = w_jezyku(a)
    return " ".join(koniec_pytan(a)) if a.biezace is None else f"{j('Kamil pyta:')} {pytanie_na_karcie(a)}"


# --- „Kamil pracuje…” ---------------------------------------------------------------------------------------------------
STANY_POSTEPU = {s: f"{emoji} **{napis}**" for s, (_, emoji, napis) in SLOWA_STANU.items()}


def karta_postepu(w: Widok, limit: int = 3500) -> Karta:
    """Zdania Kamila (zrobione ✓, bieżące ▸), pod nimi stan i minuty; „Zatrzymaj”, póki Kamil pracuje."""
    j = w_jezyku(w)
    zrobione, biezace = list(w.linie), None
    if zrobione and w.stan in (Stan.PRACUJE, Stan.PRZERWANE, Stan.WSTRZYMANE):  # ▸: ten krok nie jest skończony
        biezace = zrobione.pop()
    linie = [f"✓ {t}" for t in zrobione]
    if biezace is not None:
        linie.append(f"▸ {biezace}")
    if w.stan is not Stan.ODPOWIEDZ:
        co = f" · {w.teraz}" if w.teraz else ""
        linie.append(slowa_kart.stan_pracy(j, STANY_POSTEPU[w.stan]) + (f" · {w.minuty} min" if w.minuty else "") + co)
    elif stan := w.po_pracy():
        linie.append(stan)
    tekst = "\n".join(linie)
    while len(linie) > 2 and dlugosc(tekst) > limit:  # najstarsze kroki odpadają, bieżący i stan zostają
        linie.pop(0)
        tekst = "\n".join(["…", *linie])
    if dlugosc(tekst) > limit and len(linie) == 1:
        tekst = _przytnij(tekst, limit - 5)
    elif dlugosc(tekst) > limit:
        tekst = "\n".join([_przytnij(linie[0], limit - dlugosc(linie[-1]) - 5), linie[-1]])
    rzedy = (
        ((Guzik(j("Zatrzymaj"), f"s:{w.zatrzymaj}", styl=NIE),),)
        if w.zatrzymaj is not None and w.stan is Stan.PRACUJE
        else ()
    )
    return Karta(tekst, rzedy)


# --- kliknięcia ---------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Klik:
    """Wynik kliknięcia: komunikat tylko dla klikającego, nowa treść klikniętej karty albo prośba o uwagę (Popraw)."""

    komunikat: str | None = None
    karta: Karta | None = None
    popraw: WidokSzkicu | None = None
    zmien: tuple[int, str] | None = None  # zgoda na całe zadanie i jej opis: zapytaj, co zmienić
    zdejmij: bool = False  # kliknięta wiadomość zostaje, ale bez przycisków


def wygrany(r: Rozstrzygniecie) -> bool:
    """Czy to kliknięcie rozstrzygnęło szkic (także zatwierdzenie, po którym wykonanie się nie udało)."""
    return r.ok or (r.stan == BLAD and r.szkic is not None and not r.tekst.startswith("Nic nie zrobiłem"))


ZDECYDUJ_SAM = 0  # jedyny guzik pod formularzem
NAPRAW = "f:"  # „Napraw”; dalej cel z naprawy.py, który ma w sobie „:” i „/”
PROJEKT = "u:"  # „Otwórz na komputerze: …”; dalej id projektu
_DANE = re.compile(r"^([zopqgasdnw]):([\w-]{1,40})(?::(\d{1,3})(?::(\d{1,3}))?)?$")


def klik(
    dane: str,
    kto: str,
    nazwa: Nazwa | None = None,
    wykonuje: Callable[[Karta], None] | None = None,
    rozmowa: str = "",
    limit: int = MAX_KARTA,
    prywatnie: bool = False,
) -> Klik:
    """Jedno kliknięcie przycisku Kamila. `kto` w zapisie zlecenia („telegram:<bot>:<osoba>”). `wykonuje`: karta
    „Zatwierdzone, wykonuję” od razu po kliknięciu, zanim działanie się skończy (np. wysyłka maila). Komunikat jest
    w języku karty, a bez niej w języku klikającego (jego wiadomości w `rozmowa`). `prywatnie`: to rozmowa jednej osoby z Kamilem."""
    if (dane or "").startswith(NAPRAW):
        from openkamil import naprawy

        r = naprawy.napraw(dane.removeprefix(NAPRAW), kto, prywatnie=prywatnie)
        return Klik(_do_klikajacego(r.tekst, kto, rozmowa, None), zdejmij=r.dziala)
    if (dane or "").startswith(PROJEKT):
        from openkamil.projekty import dla_innych

        return Klik(dla_innych.klik(dane.removeprefix(PROJEKT), kto, _klika_po_angielsku(kto, rozmowa)))
    k = _klik(dane, kto, nazwa, wykonuje, limit)
    if not k.komunikat:
        return k
    return replace(k, komunikat=_do_klikajacego(k.komunikat, kto, rozmowa, _karta_przycisku(dane)))


def _karta_przycisku(dane: str) -> object | None:
    m = _DANE.match(dane or "")
    rodzaj, id_ = (m.group(1), m.group(2)) if m else ("", "")
    if rodzaj and rodzaj in "zop" and id_.isdecimal():
        return szkice.szkic(int(id_))
    if rodzaj and rodzaj in "ga":
        return prosby.prosba(id_)
    return pytania.ankieta(id_) if rodzaj == "q" else None


def _klika_po_angielsku(kto: str, rozmowa: str) -> bool:
    kanal, zespol, osoba = (*kto.split(":", 2), "", "")[:3]
    return po_angielsku_tu(Miejsce(kanal, zespol, rozmowa, ""), osoba)


def _do_klikajacego(tekst: str, kto: str, rozmowa: str, karta: object | None) -> str:
    kanal, zespol, osoba = (*kto.split(":", 2), "", "")[:3]
    return do_osoby(tekst, Miejsce(kanal, zespol, rozmowa, ""), osoba, karta)


def _klik(
    dane: str, kto: str, nazwa: Nazwa | None, wykonuje: Callable[[Karta], None] | None, limit: int = MAX_KARTA
) -> Klik:
    m = _DANE.match(dane or "")
    if m is None:
        return Klik("Tego przycisku już nie obsługuję.")
    rodzaj, id_ = m.group(1), m.group(2)
    if rodzaj in "zop":
        try:
            nr = int(id_)
        except ValueError:
            return Klik(szkice.NIE_MA)
        return _klik_szkicu(rodzaj, nr, kto, nazwa, wykonuje, int(m.group(3)) if m.group(3) else None, limit)
    if rodzaj in "nw":
        from openkamil import zakres_przyciski

        return zakres_przyciski.klik_tekstowy(rodzaj == "n", int(id_) if id_.isdigit() else 0, kto)
    if rodzaj in "ga":
        r = prosby.rozstrzygnij(id_, prosby.ZROBIONE if rodzaj == "g" else prosby.ANULOWANE, kto)
        # Karta i wznowienie: przez odswiez_prosbe i wznow prośby.
        return Klik(None if r.ok else r.tekst)
    if rodzaj == "q":
        a = pytania.ankieta(id_)
        if a is None or m.group(4) is None:
            return Klik(pytania.NIE_MA)
        if a.formularz:
            from openkamil import formularz

            r = formularz.zdecyduj_sam(id_, kto)
            return Klik(None if r.ok else r.tekst)
        nr, i = int(m.group(3)), int(m.group(4))
        if nr != a.nr or i >= len(opcje(a)):
            return Klik("To pytanie ma już odpowiedź.")
        r = pytania.odpowiedz(id_, nr, opcje(a)[i], kto)  # karta: przez odswiez_pytania ankiety
        return Klik(None if r.ok else r.tekst)
    if rodzaj in "sd":
        from openkamil import kolejka

        try:
            nr = int(id_)
        except ValueError:
            return Klik("Tego zlecenia już nie ma.")
        if rodzaj == "d":
            r = kolejka.kolejka().dokoncz_zlecenie(nr, kto)
            return Klik(r.tekst, zdejmij=r.ok)  # ruszyło: bez przycisku, żeby nie kliknąć drugi raz
        return Klik(kolejka.kolejka().zatrzymaj_zlecenie(nr, kto).tekst)
    return Klik("Tego przycisku już nie obsługuję.")


def _po_decyzji(sz: WidokSzkicu, kto: str | None, uwaga: str | None, nazwa: Nazwa | None) -> Karta:
    if sz.stan in szkice.BEZ_PRZYCISKOW:
        zgoda.zamknij_karte(sz.id)
        kopie_karty.zgas(sz, kto, uwaga, poza=kopie_karty.KLIKNIETA)
    return karta_rozstrzygnieta(sz, kto, uwaga, nazwa)


def _klik_szkicu(
    rodzaj: str,
    id_: int,
    kto: str,
    nazwa: Nazwa | None,
    wykonuje: Callable[[Karta], None] | None,
    ktory: int | None = None,
    limit: int = MAX_KARTA,
) -> Klik:
    sz = szkice.szkic(id_)
    wybor = sz.wybory[ktory][0] if sz is not None and ktory is not None and ktory < len(sz.wybory) else None
    if rodzaj == "p":
        if sz is None or sz.stan != CZEKA or kto not in (sz.kto, sz.osoba):
            return Klik(szkice._dlaczego_nie(sz, kto, id_).tekst)  # noqa: SLF001  (ten sam komunikat co w Slacku)
        return Klik(popraw=sz)
    if rodzaj == "z" and wykonuje is not None and sz is not None and sz.stan == CZEKA and kto in (sz.kto, sz.osoba):
        try:
            wykonuje(karta_rozstrzygnieta(replace(sz, stan=ZATWIERDZONY), kto, None, nazwa))
        except Exception:  # noqa: BLE001  (karta pośrednia jest dodatkiem)
            log.debug("karta „wykonuję”", exc_info=True)
    r = szkice.zatwierdz(id_, kto, wybor=wybor) if rodzaj == "z" else szkice.odrzuc(id_, kto)
    if wygrany(r) and r.szkic is not None:
        return Klik(karta=_po_decyzji(r.szkic, kto, None, nazwa))
    sz = r.szkic
    if r.brak and sz is not None:  # nic nie ruszyło: karta wraca z przyciskami i mówi, co podłączyć
        return Klik(karta=karta_zgody(sz, limit, r.tekst))
    # Szkic rozstrzygnięty gdzie indziej (np. w aplikacji), a karta jeszcze z przyciskami: pokaż jego stan.
    if sz is not None and kto in (sz.kto, sz.osoba) and sz.stan in szkice.BEZ_PRZYCISKOW:
        if not zgoda.karta_zamknieta(sz.id) or zgoda.ma_kopie(sz.id):
            return Klik(r.tekst, _po_decyzji(sz, None, None, nazwa))
    return Klik(r.tekst)


def poprawka(
    id_: int, kto: str, uwaga: str, nazwa: Nazwa | None = None, rozmowa: str = ""
) -> tuple[Klik, WidokSzkicu | None]:
    """Uwaga do „Popraw”: szkic odrzucony z uwagą. Zwraca też szkic, gdy komunikator ma zlecić poprawkę
    (rozmowa.popraw w wątku szkicu)."""
    uwaga = (uwaga or "").strip()[:2000]
    if not uwaga:
        return Klik(_do_klikajacego("Napisz, co zmienić.", kto, rozmowa, szkice.szkic(id_))), None
    r = szkice.odrzuc(id_, kto, uwaga)
    if not wygrany(r) or r.szkic is None:
        return Klik(_do_klikajacego(r.tekst, kto, rozmowa, r.szkic or szkice.szkic(id_))), None
    return Klik(karta=_po_decyzji(r.szkic, kto, uwaga, nazwa)), r.szkic


# --- karta poza komunikatorem ------------------------------------------------------------------------------------------
class ZmienKarte(Protocol):
    def zmien_karte(self, rozmowa: str, wiadomosc: str, karta: Karta) -> None: ...

    def nazwa_osoby(self, osoba: str) -> str | None: ...


_kanaly: dict[str, ZmienKarte] = {}


def zarejestruj(nazwa: str, kanal: ZmienKarte | None) -> None:
    """Kanał tego procesu: przez niego aplikacja zdejmuje przyciski z karty po decyzji poza komunikatorem."""
    if kanal is None:
        _kanaly.pop(nazwa, None)
    else:
        _kanaly[nazwa] = kanal


def podlaczony(nazwa: str) -> bool:
    """Telegram albo Discord działa: jego karty da się teraz kliknąć i poprawić."""
    return nazwa in _kanaly


def odswiez_karte(id_: int, kto: str | None, uwaga: str | None = None) -> None:
    """Szkic z Telegrama albo Discorda rozstrzygnięty gdzie indziej (w aplikacji, zgodą w słowach): karta pokazuje
    wynik i traci przyciski."""
    sz = szkice.szkic(id_)
    if sz is None or (k := _kanaly.get(sz.kanal or "")) is None or (gdzie := zgoda.karta(id_)) is None:
        return
    if zgoda.karta_zamknieta(id_):
        return
    try:
        k.zmien_karte(gdzie[0], gdzie[1], _po_decyzji(sz, kto, uwaga, k.nazwa_osoby))
    except Exception:  # noqa: BLE001  (decyzja już zapisana; karta to dodatek)
        log.warning("karta zgody w %s", NAZWY.get(sz.kanal or "", sz.kanal), exc_info=True)


def pokaz_rozstrzygniete(
    nazwa: str, rozmowa: str, wiadomosc: str, sz: WidokSzkicu, kto: str | None, uwaga: str | None = None
) -> None:
    """Jedna wiadomość z kartą: wynik zamiast przycisków."""
    if (k := _kanaly.get(nazwa)) is None:
        raise ConnectionError(f"{NAZWY.get(nazwa, nazwa)} nie jest podłączony")
    k.zmien_karte(rozmowa, wiadomosc, karta_rozstrzygnieta(sz, kto, uwaga, k.nazwa_osoby))


# --- długie wiadomości --------------------------------------------------------------------------------------------------
def podziel(tekst: str, limit: int, miara: Callable[[str], int] = dlugosc) -> list[str]:
    """Długa odpowiedź w kilku wiadomościach. `miara`: ile część zajmie w komunikatorze. Część, która wychodzi dłuższa
    niż `limit`, bo ma emoji albo tabelę, dzieli się jeszcze raz, na odpowiednio krótsze kawałki."""

    def dziel(tekst: str, ciecie: int) -> list[str]:
        wynik: list[str] = []
        for c in _potnij(tekst, ciecie):
            if (ile := miara(c)) <= limit or ciecie < 60:
                wynik.append(c)
            else:
                wynik += dziel(c, ciecie * limit // ile - 20)
        return wynik

    return dziel(tekst, limit)


def zmiesc(tekst: str, limit: int, miara: Callable[[str], int] = dlugosc) -> str:
    """Jedna wiadomość w granicach limitu; ucięta zawsze ze znakiem „…”."""
    if miara(tekst) <= limit:
        return tekst
    czesci = podziel(tekst, limit - 2, miara)
    return f"{czesci[0]}\n…" if czesci else ""


def _potnij(tekst: str, limit: int) -> list[str]:
    """Cięcie na liniach, a bardzo długiej linii na spacjach; blok kodu przecięty w połowie zamyka się i otwiera
    w następnej części."""
    tekst = (tekst or "").strip()
    if len(tekst) <= limit:
        return [tekst] if tekst else []
    czesci: list[str] = []
    biezaca = ""
    for linia in tekst.split("\n"):
        while len(linia) > limit - 10:  # jedna bardzo długa linia
            if biezaca:
                czesci.append(biezaca)
                biezaca = ""
            ciecie = linia.rfind(" ", 0, limit - 10)
            ciecie = ciecie if ciecie > limit // 2 else limit - 10
            czesci.append(linia[:ciecie])
            linia = linia[ciecie:].lstrip()
        kandydat = f"{biezaca}\n{linia}" if biezaca else linia
        if len(kandydat) > limit - 10:
            czesci.append(biezaca)
            biezaca = linia
        else:
            biezaca = kandydat
    if biezaca:
        czesci.append(biezaca)
    # Bloki kodu: nieparzysta liczba ``` w części oznacza, że blok trwa dalej.
    wynik, otwarty = [], False
    for c in czesci:
        if otwarty:
            c = "```\n" + c
        if c.count("```") % 2 == 1:
            c += "\n```"
            otwarty = True
        else:
            otwarty = False
        wynik.append(c.strip())
    return [c for c in wynik if c]
