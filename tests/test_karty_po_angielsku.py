"""Kto zleca po angielsku, dostaje po angielsku całą kartę i wszystkie słowa programu w Slacku, Teams, Telegramie i
Discordzie. Zmienia się tylko to, co widać: przyciski niosą te same dane, a kliknięcie ma ten sam skutek."""

import ast
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from openkamil import jezyk_okna as jo
from openkamil import kolejka, narzedzia, pytania, szkice, uwaga, wlasne_slowa, zgoda
from openkamil.__main__ import migruj
from openkamil.kanaly import discord, karty_tekstowe, slack, slowa_kart, teams, telegram
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.przegladarka import strona
from openkamil.rozmowa import Odpowiedz
from openkamil.rozmowa.model import Wpis, Zlecenie
from openkamil.rozmowa.obsluga import PUSTE_ZLECENIE, Rozmowa
from openkamil.rozmowa.postep import Stan, Widok
from openkamil.rozmowa.przytoczone import bez, oznacz
from openkamil.teksty_en import KARTY, KAWALKI, ZDANIA
from openkamil.wykonawca import slowa_osoby

from . import (
    atrapa_discorda,
    atrapa_teams,
    atrapa_telegrama,
    test_discord,
    test_teams_karty,
    test_telegram,
    test_zgoda,
    test_zgoda_w_slowach,
)
from .test_discord import dc  # noqa: F401
from .test_teams_karty import t  # noqa: F401
from .test_telegram import tg  # noqa: F401
from .test_zgoda import slack as slack_na_zywo  # noqa: F401

KOD = Path(jo.__file__).parent
SLOWA_PL = re.compile(
    r"[ąćęłńóśźż]|\b(Zatwierd|Odrzu|Popraw|Gotowe|Zrobione|Komu|Gdzie|szkic|Kamil pracuje|Dzi)", re.IGNORECASE
)
TRESC = "Zrobione. Nie udało się. Odrzucone: faktura „Zażółć” za 1 zł"  # treść człowieka, która brzmi jak program


@pytest.fixture(params=[False, True], ids=["pl", "en"])
def en(request, monkeypatch):
    """Szkice z atrap wykonawcy w wybranym języku, z treścią, która wygląda jak zdania programu."""
    prawdziwe = szkice.zapisz

    def zapisz(gdzie, kto, narzedzie, argumenty, podglad, miejsce=None, **k):
        podglad = szkice.Podglad(podglad.tytul, jo.polacz(jo.dwa("Po co: {}", TRESC), podglad.tekst, sep="\n"), None)
        return prawdziwe(gdzie, kto, narzedzie, argumenty, podglad, miejsce, **{**k, "en": request.param})

    monkeypatch.setattr(szkice, "zapisz", zapisz)
    return request.param


# --- cztery kanały: jedna obsługa testu dla każdego -------------------------------------------------------------------
class NaSlacku:
    znaki, akcje = test_zgoda, (slack.AKCJA_ZATWIERDZ, slack.AKCJA_ODRZUC, slack.AKCJA_POPRAW)

    def __init__(self, s):
        self.s = s

    def karta(self):
        self.s.wyslij("dopisz linię")
        self.wpis = [w for w in self.s.atrapa.wyslane() if w.get("blocks")][-1]
        self.id = szkice.czekajace(test_zgoda.KTO_ANIA)[0].id
        b = test_zgoda.bloki(self.wpis)
        return b, {p["action_id"]: (p["text"]["text"], p["value"]) for p in test_zgoda.przyciski(b)}

    def kliknij(self, ktory, obcy=False):
        self.s.kliknij(self.akcje[ktory], self.id, **({"kto": test_zgoda.BARTEK} if obcy else {}))

    def po(self):
        return [test_zgoda.bloki(w) for w in self.s.wywolania("chat.update")]

    def tylko_dla_mnie(self):
        return [w["text"] for w in self.s.wywolania("chat.postEphemeral")]


class NaTeams:
    znaki, akcje = test_teams_karty, (teams.ZATWIERDZ, teams.ODRZUC)

    def __init__(self, s):
        self.s, self.odp = s, []

    def karta(self):
        self.s.wyslij(atrapa_teams.aktywnosc(self.s.atrapa, "1001", "dopisz"))
        ((self.nr, _, karta),) = self.s.atrapa.karty()
        self.id = szkice.czekajace(test_teams_karty.KTO_ANIA)[0].id
        return karta, {a.get("verb") or a["type"]: (a["title"], a.get("data")) for a in karta["actions"]}

    def kliknij(self, ktory, obcy=False):
        kto = {"autor": atrapa_teams.BARTEK, "imie": "Bartek"} if obcy else {}
        self.odp.append(self.s.kliknij(self.akcje[ktory], {"id": self.id}, self.nr, **kto))

    def po(self):
        return [k for _, _, k in self.s.atrapa.zmienione]

    def tylko_dla_mnie(self):
        return [o["value"] for o in self.odp if o["type"] == teams.ODPOWIEDZ_TEKST]


class NaTelegramie:
    znaki, atrapa = test_telegram, atrapa_telegrama

    def __init__(self, s):
        self.s = s

    def start(self):
        self.s.polacz_wlasciciela()

    def karta(self):
        self.start()
        self.s.odpowiedz = lambda z: Odpowiedz("Draft.", szkice=(self.znaki.nowy_szkic(z.miejsce),))
        self.s.wyslij(self.atrapa.wiadomosc("dopisz linię"))
        self.id = szkice.czekajace(self.znaki.KTO_JANEK)[0].id
        karta = self.znaki._karta(self.s)
        dane = self.znaki._przyciski(karta)
        self.dane, self.nr = list(dane.values()), zgoda.karta(self.id)[1]
        return karta, {d.split(":")[0]: (n, d.split(":")[1]) for n, d in dane.items()}

    def kliknij(self, ktory, obcy=False):
        self.s.kliknij(self.atrapa.klik(self.dane[ktory], self._nr()))

    def _nr(self):
        return int(self.nr)

    def po(self):
        return [e for e in self.znaki._edycje(self.s, self._nr())]

    def tylko_dla_mnie(self):
        return [p["text"] for n, p in self.s.atrapa.polecenia if n == "answerCallbackQuery" and p.get("text")]


class NaDiscordzie(NaTelegramie):
    znaki, atrapa = test_discord, atrapa_discorda

    def start(self):
        self.s.dodaj_serwer()

    def _nr(self):
        return self.nr

    def tylko_dla_mnie(self):
        return [p["content"] for _, p in self.s.atrapa.zapytania("POST", r"/webhooks/.*") if p.get("content")]


@pytest.fixture(params=["slack", "teams", "telegram", "discord"])
def kanal(request):
    klasa, fixtura = {
        "slack": (NaSlacku, "slack_na_zywo"),
        "teams": (NaTeams, "t"),
        "telegram": (NaTelegramie, "tg"),
        "discord": (NaDiscordzie, "dc"),
    }[request.param]
    return klasa(request.getfixturevalue(fixtura))


def _widac(co) -> str:
    """Tekst karty bez treści człowieka i bez pól technicznych."""
    widac = json.dumps(co, ensure_ascii=False).replace(json.dumps(TRESC, ensure_ascii=False)[1:-1], "")
    for probne in ("Dopisać linię do pliku proba.txt", "Dopisano linię do proba.txt.", "linia 1"):  # narzędzie testów
        widac = widac.replace(probne, "")
    return widac


_TECHNICZNE = re.compile(r'"(action_id|block_id|custom_id|callback_data|verb|value)": "[^"]*"')


def _w_jezyku(co, en: bool) -> None:
    calosc = json.dumps(co, ensure_ascii=False)
    assert "—" not in calosc
    if en:
        assert not SLOWA_PL.search(_TECHNICZNE.sub("", _widac(co))), calosc


@pytest.mark.parametrize("ktory", [0, 1], ids=["zatwierdz", "odrzuc"])
def test_klikniecie_ma_ten_sam_skutek_w_obu_jezykach(kanal, en, ktory):
    karta, przyciski = kanal.karta()
    assert json.dumps(TRESC, ensure_ascii=False)[1:-1] in json.dumps(karta, ensure_ascii=False)  # treść co do znaku
    nazwy = [n for n, _ in przyciski.values()][:3]
    assert nazwy == (["Approve", "Reject", "Change"] if en else ["Zatwierdź", "Odrzuć", "Popraw"])
    assert all(str(kanal.id) in json.dumps(d) for _, d in list(przyciski.values())[:2])
    assert ("Waiting for your approval" in _widac(karta)) == en
    assert ("Why: " if en else "Po co: ") + "Zrobione." in json.dumps(karta, ensure_ascii=False)
    _w_jezyku(karta, en)

    kanal.kliknij(ktory)
    assert kanal.znaki.linie() == (["linia 1"] if ktory == 0 else [])
    assert szkice.szkic(kanal.id).stan == (szkice.WYKONANY if ktory == 0 else szkice.ODRZUCONY)
    po = kanal.po()[-1]
    assert (("Done" if ktory == 0 else "Rejected") if en else ("Zrobione" if ktory == 0 else "Odrzucone")) in _widac(po)
    _w_jezyku(po, en)

    kanal.kliknij(0)  # drugie kliknięcie nic nie robi, a odpowiedź i karta zostają w tym samym języku
    assert kanal.znaki.linie() == (["linia 1"] if ktory == 0 else [])
    _w_jezyku(kanal.po()[-1], en)
    _w_jezyku(kanal.tylko_dla_mnie(), en)


def test_dane_przyciskow_sa_takie_same(kanal, en):
    _, przyciski = kanal.karta()
    klucze = {
        NaSlacku: {slack.AKCJA_ZATWIERDZ, slack.AKCJA_ODRZUC, slack.AKCJA_POPRAW},
        NaTeams: {teams.ZATWIERDZ, teams.ODRZUC, "Action.ShowCard"},
        NaTelegramie: {"z", "o", "p"},
        NaDiscordzie: {"z", "o", "p"},
    }[type(kanal)]
    assert set(przyciski) == klucze


def test_cudze_klikniecie_nic_nie_zatwierdza_i_mowi_jezykiem_karty(slack_na_zywo, t, en):  # noqa: F811
    for k in (NaSlacku(slack_na_zywo), NaTeams(t)):
        k.karta()
        k.kliknij(0, obcy=True)
        assert szkice.szkic(k.id).stan == szkice.CZEKA and k.po() == []
        (tekst,) = k.tylko_dla_mnie()
        assert ("Only the person who asked" in tekst) == en
        _w_jezyku(tekst, en)


# --- język ustala osoba, która zleca ----------------------------------------------------------------------------------
def test_jezyk_karty_z_jej_slow_i_bez_tresci_ludzi():
    sz = SimpleNamespace(en=True, tytul="Wysłać maila do Zrobione: Nie udało się")
    assert slowa_kart.tytul(sz) == "Send an email to Zrobione: Nie udało się"
    sz.tytul = "Wysłać maila do a@b.pl: Faktura gotowa. Nie udało się."
    assert slowa_kart.tytul(sz) == "Send an email to a@b.pl: Faktura gotowa. Nie udało się."
    sz.en = False
    assert slowa_kart.tytul(sz) == sz.tytul


def test_podglad_dwujezyczny_ma_polski_tekst_bez_zmian_i_pola_doslownie():
    x = jo.dwa("Po co: {}", "Zrobione.")
    assert x == "Po co: Zrobione." and x.en == "Why: Zrobione."
    x = jo.dwa("Po co: {}", jo.dwa("(Kamil nie podał)"))
    assert x == "Po co: (Kamil nie podał)" and x.en == "Why: (Kamil didn’t say)"
    calosc = jo.polacz(jo.dwa("Od: {}", "{0}"), "Gotowe", sep="\n")  # klamry w treści to nie miejsce na wartość
    assert calosc == "Od: {0}\nGotowe" and calosc.en == "From: {0}\nGotowe"
    assert jo.wersja(calosc, False) == str(calosc) and jo.wersja("Gotowe", True) == "Gotowe"


def test_krotkie_slowa_kart_nie_rusza_okna_aplikacji():
    for t_ in ("Co", "Komu", "Gotowe", "plik umowa.pdf", "Do: Ola"):
        assert jo.po_angielsku(t_) == t_ and jo.po_angielsku(t_, podpis=True) == t_


def test_formularz_na_karcie_ma_angielskie_slowa_a_wpisane_wartosci_sa_doslowne():
    pole = {"rola": "text", "wartosc": ""}
    pola = [
        {**pole, "nazwa": "Imię", "wartosc": "Zaznaczone"},
        {**pole, "nazwa": "", "wartosc": "W formularzu:\nPuste zostają: x"},
        {"rola": "checkbox", "nazwa": "Regulamin", "wartosc": "zaznaczone"},
        {"rola": "checkbox", "nazwa": "Newsletter", "wartosc": "niezaznaczone"},
        *({**pole, "nazwa": f"Pole {i}"} for i in range(10)),
    ]
    x = strona.pola_na_karcie(pola)
    puste = ", ".join(f"Pole {i}" for i in range(8))
    wpisane = "W formularzu:\nPuste zostają: x"
    assert x == (
        f"W formularzu:\n• Imię: Zaznaczone\n• pole bez nazwy:\n{wpisane}\n• Zaznaczone: Regulamin\n"
        f"Niezaznaczone: Newsletter\nPuste zostają: {puste} i jeszcze 2"
    )
    assert x.en == (
        f"In the form:\n• Imię: Zaznaczone\n• unnamed field:\n{wpisane}\n• Selected: Regulamin\n"
        f"Not selected: Newsletter\nLeft empty: {puste} and 2 more"
    )


@pytest.mark.parametrize(
    ("pl", "po_en"),
    [
        ("ostatnio sprawdzone 22.12 o 9:05, nic nowego", "last checked 22.12 at 9:05, nothing new"),
        (
            "W wątku jest więcej niż 10 plików; wziąłem 10 najnowszych.",
            "There are more than 10 files in the thread; I took the 10 newest.",
        ),
    ],
)
def test_nowe_komunikaty_maja_angielska_wersje(pl, po_en):
    assert jo.po_angielsku(pl, karta=True) == po_en


# --- każdy stan i każde zdanie ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("stan", list(Stan))
@pytest.mark.parametrize("en_", [False, True])
def test_kazdy_stan_pracy_ma_swoj_napis_w_kazdym_kanale(stan, en_):
    w = Widok(stan, 12, ("Sprawdzam.",), en=en_)
    for tekst in (
        json.dumps(slack.bloki_postepu(w), ensure_ascii=False),
        teams.tekst_postepu(w),
        str(karty_tekstowe.karta_postepu(w)),
    ):
        reszta = tekst.replace("Sprawdzam.", "")
        assert re.search(r"[^\W\d_]{4}", reszta)
        assert not (en_ and SLOWA_PL.search(re.sub(r"'data': '[^']*'", "", reszta))), tekst


def _wzory(n: ast.AST):
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        yield n.value
    elif isinstance(n, ast.JoinedStr):
        yield "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in n.values)
    elif isinstance(n, ast.IfExp):
        yield from _wzory(n.body)
        yield from _wzory(n.orelse)


def _na_kartach():
    """Każdy stały napis, który idzie na kartę: `dwa(…)`, `j(…)`, odpowiedź na kliknięcie i tytuł `Podglad(…)`."""
    for plik in sorted(KOD.rglob("*.py")):
        if plik.name == "podglad_okna.py":  # inny `Podglad`: obraz okna
            continue
        for n in ast.walk(ast.parse(plik.read_text())):
            f = getattr(n.func, "id", getattr(n.func, "attr", "")) if isinstance(n, ast.Call) else ""
            if f in ("dwa", "j", "do_osoby", "dla_osoby", "_tylko_dla", "Podglad"):
                for a in n.args[:1] if f in ("dwa", "j", "Podglad") else n.args:
                    for z in _wzory(a):
                        if re.search(r"[^\W\d_]{2}", z.replace("{}", "")):
                            yield f"{plik.relative_to(KOD).as_posix()}: {z}", z


def test_kazdy_napis_na_karcie_ma_angielskie_zdanie():
    lista = {jo._klucz(z.replace("{=}", "{}")) for z in {**ZDANIA, **KAWALKI, **KARTY}}
    napisy = list(_na_kartach())
    assert len(napisy) > 150
    brak = sorted({gdzie for gdzie, z in napisy if jo._klucz(z) not in lista})
    assert not brak, "Dopisz angielskie zdanie w src/openkamil/teksty_en.py:\n" + "\n".join(brak)


def test_kazdy_wzor_podgladu_daje_angielski_tekst():
    """`dwa` samo znajduje swoje zdanie: wzór z miejscem na słowa człowieka (`{=}`) też."""
    wzory = {
        n.args[0].value
        for p in KOD.rglob("*.py")
        for n in ast.walk(ast.parse(p.read_text()))
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "dwa" and isinstance(n.args[0], ast.Constant)
    }
    assert len(wzory) > 70
    assert not [w for w in wzory if re.search(r"[^\W\d_]{2}", w) and jo._klucz(w) not in jo._wzory()]


def test_karty_nie_powtarzaja_zdan_z_innych_list():
    inne = {jo._klucz(z.replace("{=}", "{}")) for z in {**ZDANIA, **KAWALKI}}
    assert not [z for z in KARTY if jo._klucz(z.replace("{=}", "{}")) in inne]


def test_stale_slowa_modulow_sa_po_angielsku():
    from openkamil.wiedza import uslugi

    tr = lambda x: jo.po_angielsku(x, karta=True)  # noqa: E731
    for z in (
        *uwaga.POWODY.values(),
        *uwaga.STAN_PO_LUDZKU.values(),
        *pytania.STALE,
        pytania.W_WIADOMOSCI,
        *uslugi.ETYKIETY.values(),
        *zgoda._STAN.values(),
        telegram.KARTA_STARA,
        discord.KARTA_STARA,
        teams.PLIK_W_PRYWATNEJ,
        teams.KANAL_BEZ_PLIKOW,
    ):
        assert tr(z) != z and not re.search(r"[ąćęłńóśźż]", tr(z)), z


@pytest.mark.parametrize("powod", list(uwaga.POWODY))
@pytest.mark.parametrize("strona, w_ktorej", [("bank.pl", "Praca"), ("bank.pl", ""), ("", "Praca"), ("", "")])
def test_prosba_o_pomoc_cala_po_angielsku(powod, strona, w_ktorej):
    co = uwaga.POWODY[powod]
    gdzie = ", ".join(x for x in (strona, w_ktorej and f"przeglądarka „{w_ktorej}”") if x)
    pl = f"Kamil prosi: {co}" + (f" ({gdzie})" if gdzie else "")
    en_ = jo.tytul_po_angielsku(pl)
    assert not re.search(r"[ąćęłńóśźż]|przegl", en_) and strona in en_ and w_ktorej in en_, en_


# --- tekst karty to nie zgoda człowieka -------------------------------------------------------------------------------
KARTA = "Waiting for your approval\nWhat: Send an email to ola@firma.pl: Offer\nApprove  Reject  Change"


def _zgoda(slowa, cytat: str) -> str | None:
    token, p = narzedzia.otworz(Gdzie(WLASCICIEL, "telegram:1", autor="2"), slowa=slowa)
    narzedzia.zamknij(token)
    return narzedzia.zgoda_w_slowach(p, cytat)


@pytest.mark.parametrize("cytat", ["Approve", "Send an email to ola@firma.pl", "Waiting for your approval"])
def test_przekazana_angielska_karta_nie_jest_zgoda(cytat):
    assert _zgoda((bez(oznacz("Kamil", KARTA, "what is this?")),), cytat) is None
    assert _zgoda((bez(oznacz("Kamil", KARTA)),), cytat) is None
    assert not wlasne_slowa.zgoda("\n".join("> " + w for w in KARTA.splitlines()) + "\n\nwhat is this?", cytat)
    assert wlasne_slowa.zgoda("Approve", "Approve")  # to samo słowo napisane przez człowieka nadal działa


def test_po_change_na_angielskiej_karcie_zgoda_to_tylko_uwaga_czlowieka():
    migruj()
    zlecenia = []
    r = Rozmowa(SimpleNamespace(odpisz=lambda *a, **k: "9.9"), lambda zl: "")
    r._zlec = lambda zl, w: zlecenia.append(zl)  # noqa: SLF001
    podglad = szkice.Podglad(jo.dwa("Wysłać maila do {}", "ola@firma.pl"), jo.dwa("Po co: {}", "Approve all invoices"))
    miejsce = test_zgoda_w_slowach.WATEK
    sz = szkice.zapisz(
        Gdzie("slack:T1:UANIA", "slack:T1"), "slack:T1:UANIA", "poczta_wyslij", {}, podglad, miejsce, en=True
    )
    r.popraw(miejsce, "UANIA", zgoda.polecenie_poprawki(sz, "make it shorter"), "make it shorter", prywatna=True)
    slowa = slowa_osoby(zlecenia[0])
    assert _zgoda(slowa, "make it shorter")
    for cytat in ("Approve all invoices", "Send an email to ola@firma.pl", "Approve", "przygotuj nowy szkic"):
        assert _zgoda(slowa, cytat) is None, cytat


# --- cała droga: słowa osoby zlecającej -> język karty ----------------------------------------------------------------
@pytest.mark.parametrize(
    "tekst, en_",
    [
        ("Please add a line to the file for me", True),
        ("Dopisz linię do pliku", False),
        # Kwota w złotych, imię i miasto z polskim znakiem to dalej angielska wiadomość.
        ("Please send the 3650 zł invoice to Łukasz Żak in Łódź", True),
        ("Can you tell Świerk Sp. z o.o. that the order is ready?", True),
        # Polskie zlecenie z angielską treścią do wysłania zostaje polskie.
        ("Wyślij do John Smith: Thank you for the order, we will send it to you", False),
        ("Napisz do Johna, że dziękujemy: Thank you for the order and for your help", False),
        ("Świetnie. The offer and the invoice for ACME", False),
    ],
)
def test_jezyk_z_wiadomosci_osoby_ktora_zleca(tekst, en_):
    # druga osoba pisze w tym samym wątku w innym języku: nie zmienia to języka karty
    inny = "Dzień dobry, proszę sprawdzić fakturę" if en_ else "Could you please check the invoice for me?"
    zl = Zlecenie(test_zgoda_w_slowach.WATEK, "UANIA", tekst, [Wpis("1.1", "UBARTEK", inny)], prywatna=False)
    assert kolejka.zleca_po_angielsku(zl) is en_
    assert (kolejka.po_ludzku(PUSTE_ZLECENIE, zl) == PUSTE_ZLECENIE) is not en_


WYNIKI = [
    ("Wpis jest na kanale #oferty.", "The post is in the channel #oferty."),
    ("Wysłane w Telegramie: grupa Zespół Łódź.", "Sent in Telegram: group Zespół Łódź."),
    ("Wysłane na Discordzie: prywatnie, odbiorca: Żaneta.", "Sent on Discord: privately, to: Żaneta."),
    (
        "Wysłano z ja@firma.pl do ty@firma.pl: „Zażółć umowę”. Numer wiadomości (do sprawdzania odpowiedzi): <1@x>",
        "Sent from ja@firma.pl to ty@firma.pl: “Zażółć umowę”. Message number (for checking replies): <1@x>",
    ),
    (
        "Szkic „Umowa” jest w folderze Szkice skrzynki ja@firma.pl. Nic nie zostało wysłane.",
        "The draft “Umowa” is in the folder Szkice of the mailbox ja@firma.pl. Nothing was sent.",
    ),
    (
        "Zarchiwizowano 3 wiadomości z INBOX (są w Archiwum).",
        "Archived messages: 3, from INBOX (they are in Archiwum).",
    ),
    ("Oznaczono 2 wiadomości w INBOX gwiazdką.", "Starred in INBOX: 2."),
    ("Zapisano notatkę Oferty/Łódź.md w Obsidianie.", "Saved the note Oferty/Łódź.md in Obsidian."),
    ("Zrobione w bazie „Sklep”: zmiana w tabeli x. Wierszy: 4.", "Done in the database “Sklep”: "),
    ("Kliknięto „Wyślij” na stronie x.pl. Teraz: Dziękujemy (https://x.pl/ok).", "Clicked “Wyślij” on the page x.pl."),
    ("Gotowe w Notion.\nGotowe. Nic nie zostało wysłane.", "Done in Notion.\nGotowe. Nic nie zostało wysłane."),
    (
        "Polecenie zakończone błędem (kod 2). Wyjście:\nNic nie zostało wysłane.",
        "Command ended with an error (code 2). Output:\nNic nie zostało wysłane.",
    ),
    ("Gotowe w Notion.\n" + "Nic nie zostało zrobione. " * 400, "Done in Notion.\nNic nie zostało zrobione. Nic"),
]


@pytest.mark.parametrize(("pl", "en"), WYNIKI)
def test_wynik_po_zatwierdzeniu_jest_w_jezyku_karty_a_tekst_z_innego_programu_doslowny(pl, en):
    def karta(po_angielsku):
        sz = SimpleNamespace(id=7, stan=szkice.WYKONANY, wynik=pl, tytul="x", argumenty={}, wybory=(), en=po_angielsku)
        return slowa_kart.po_decyzji(sz).reszta, karty_tekstowe.karta_rozstrzygnieta(sz, None).tekst

    slack, tekstowa = karta(True)
    assert slack.startswith(en)
    assert en[:300] in tekstowa
    slack, tekstowa = karta(False)
    assert slack == pl.strip()
    assert pl[:300] in tekstowa
