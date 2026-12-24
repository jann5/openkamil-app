"""Discord po przerwie: Kamil doczytuje i obsługuje to, co napisano, gdy komputer był wyłączony."""

import threading
import time

import pytest

from openkamil import config
from openkamil.__main__ import migruj
from openkamil.kanaly import discord_lokalny as dl
from openkamil.kanaly import discord_zaleglosci as dz
from openkamil.kanaly import karty_tekstowe as kt

from .atrapa_discorda import (
    ANIA,
    BOT,
    JANEK,
    OBCY,
    OGOLNY,
    SERWER,
    TAJNY,
    TOKEN,
    AtrapaDiscorda,
    dm,
    numer,
    serwer,
    wiadomosc,
)

H = 3600


class Discord(dl.DiscordNaKomputerze):
    """Prawdziwy odbiór; dodatkowo „ZNACZNIK” mówi testowi, że wątek wiadomości doszedł do tego miejsca kolejki."""

    def obsluz(self, t: str, d) -> str:  # noqa: ANN001
        if t == "ZNACZNIK":
            d.set()
            return "znacznik"
        return super().obsluz(t, d)


class Komputer:
    """Kamil na komputerze, który można wyłączyć i włączyć (ten sam plik danych i ta sama baza)."""

    def __init__(self, atrapa: AtrapaDiscorda):
        self.atrapa, self.zlecenia, self.m = atrapa, [], None

    def _wykonawca(self, z):  # noqa: ANN001, ANN202
        self.zlecenia.append(z)
        return "Gotowe."

    def wlacz(self, pierwszy: bool = False, **serwer_inne) -> None:
        self.m = Discord(config.ustawienia(), self._wykonawca, self.atrapa.adres, uruchom=lambda f: f())
        if pierwszy:
            self.m.polacz(TOKEN)
        else:
            assert self.m.start()
        self.polacz(**serwer_inne)

    def polacz(self, **serwer_inne) -> None:
        """Nowa sesja Gateway: READY, a potem serwer z numerami ostatnich wiadomości."""
        self.m._zdarzenie("READY", {"user": BOT, "guilds": [{"id": SERWER}]})  # noqa: SLF001
        g = {**serwer(), **serwer_inne}
        for c in [*g["channels"], *g["threads"]]:
            c["last_message_id"] = self.atrapa.ostatnia(c["id"])
        self.m._zdarzenie("GUILD_CREATE", g)  # noqa: SLF001
        self.poczekaj()

    def poczekaj(self) -> None:
        """Aż wątek wiadomości obsłuży wszystko, co było w kolejce (także to, co sam do niej dołożył)."""
        koniec, spokoj = time.time() + 15, 0
        while spokoj < 3:
            assert time.time() < koniec, "kolejka nie schodzi"
            pusta, zaraz = self.m._kolejka.empty(), threading.Event()  # noqa: SLF001
            self.m._kolejka.put(("ZNACZNIK", zaraz))  # noqa: SLF001
            assert zaraz.wait(15), "kolejka nie schodzi"
            spokoj = spokoj + 1 if pusta else 0

    def na_zywo(self, m: dict) -> None:
        self.m._zdarzenie("MESSAGE_CREATE", m)  # noqa: SLF001
        self.poczekaj()

    def wylacz(self) -> None:
        self.m.zamknij()

    def napisz(self, tekst: str, temu: float = 0, **inne) -> dict:
        """Ktoś pisze w Discordzie; Kamil dowie się o tym tylko z historii kanału."""
        m = wiadomosc(tekst, nr=str(numer(temu)) if temu else None, **inne)
        self.atrapa.historia.setdefault(m["channel_id"], []).append(m)
        return m

    @property
    def teksty(self) -> list[str]:
        return [z.tekst for z in self.zlecenia]


@pytest.fixture
def pc(monkeypatch):
    config.ustawienia.cache_clear()
    migruj()
    atrapa = AtrapaDiscorda()
    monkeypatch.setattr(dl.DiscordNaKomputerze, "_petla", lambda self, brama, stop: None)
    k = Komputer(atrapa)
    k.wlacz(pierwszy=True)
    yield k
    k.wylacz()
    kt.zarejestruj("discord", None)
    atrapa.zamknij()


def _dawno(k: Komputer, temu: float) -> None:
    """Komputer wyłączony `temu` sekund temu: taką ostatnią wiadomość widział."""
    k.wylacz()
    k.m._dane["widziane"] = str(numer(temu))  # noqa: SLF001
    k.m._zapisz()  # noqa: SLF001


def test_odpowiada_na_to_co_przyszlo_przy_wylaczonym_komputerze(pc):
    pc.na_zywo(wiadomosc("pierwsze"))
    _dawno(pc, 5 * H)
    pc.napisz("policz faktury", 3 * H)
    pc.napisz("sprawdź cennik", 2 * H, kanal=OGOLNY, oznacz=True)
    pc.napisz("to do kolegi, nie do Kamila", 1 * H, kanal=OGOLNY)
    pc.wlacz()
    assert sorted(pc.teksty) == ["pierwsze", "policz faktury", "sprawdź cennik"]
    zalegla = next(z for z in pc.zlecenia if z.tekst == "policz faktury")
    assert "Odpowiedź spóźniona" in zalegla.spoznienie
    assert any("Odpowiedź spóźniona" in str(w) for w in pc.atrapa.wyslane(dm(JANEK)))
    assert pc.m._dane["zalegle"] == {}  # noqa: SLF001


def test_drugie_wlaczenie_nie_odpowiada_drugi_raz(pc):
    _dawno(pc, 5 * H)
    pc.napisz("policz faktury", 3 * H)
    pc.wlacz()
    _dawno(pc, 5 * H)  # nawet gdy zapis numeru przepadł, dziennik rozmowy zna tę wiadomość
    pc.wlacz()
    pc.polacz()  # nowa sesja Gateway bez wyłączania
    assert pc.teksty == ["policz faktury"]


def test_pierwsze_polaczenie_nie_rusza_dawnych_rozmow():
    config.ustawienia.cache_clear()
    migruj()
    atrapa = AtrapaDiscorda()
    k = Komputer(atrapa)
    petla, dl.DiscordNaKomputerze._petla = dl.DiscordNaKomputerze._petla, lambda self, brama, stop: None  # noqa: SLF001
    try:
        k.napisz("stare zlecenie", 1 * H, kanal=OGOLNY, oznacz=True)
        k.napisz("stare prywatne", 1 * H)
        k.wlacz(pierwszy=True)
        assert k.teksty == []
    finally:
        dl.DiscordNaKomputerze._petla = petla  # noqa: SLF001
        k.wylacz()
        kt.zarejestruj("discord", None)
        atrapa.zamknij()


def test_nowy_watek_i_kanal_prywatny_z_przerwy(pc):
    _dawno(pc, 5 * H)
    watek = {"id": "300000000000000077", "type": 11, "parent_id": OGOLNY, "guild_id": SERWER, "name": "Targi"}
    pc.napisz("przygotuj listę gości", 2 * H, kanal=watek["id"], oznacz=True)
    pc.napisz("podsumuj wyniki", 1 * H, kanal=TAJNY, oznacz=True)
    pc.wlacz(threads=[watek])
    w = {z.tekst: z.miejsce for z in pc.zlecenia}
    assert w["przygotuj listę gości"].rozmowa == OGOLNY and w["przygotuj listę gości"].watek == watek["id"]
    assert w["podsumuj wyniki"].rozmowa == TAJNY


def test_pierwsza_prywatna_wiadomosc_osoby_z_zespolu(pc):
    pc.na_zywo(wiadomosc("cześć wszystkim", od=ANIA, kanal=OGOLNY))
    _dawno(pc, 5 * H)
    pc.napisz("a co z moim urlopem?", 1 * H, od=ANIA)
    pc.napisz("hej", 1 * H, od=OBCY)
    pc.wlacz()
    assert pc.teksty == ["a co z moim urlopem?"]
    assert pc.atrapa.wyslane(dm(OBCY)) == []


def test_starsze_niz_trzy_dni_zostaja(pc):
    _dawno(pc, 9 * 24 * H)
    pc.napisz("sprzed tygodnia", 7 * 24 * H)
    pc.napisz("z wczoraj", 24 * H)
    pc.wlacz()
    assert pc.teksty == ["z wczoraj"]


def test_duzo_rozmow_na_kanale_nie_gubi_zlecenia_na_koncu(pc):
    _dawno(pc, 5 * H)
    for i in range(620):
        pc.napisz(f"rozmowa {i}", 4 * H - i, kanal=OGOLNY, od=ANIA)
    pc.napisz("zrób zestawienie", 1 * H, kanal=OGOLNY, oznacz=True)
    pc.wlacz()
    assert pc.teksty == ["zrób zestawienie"]


def test_brak_internetu_w_trakcie_dokancza_pozniej(pc, monkeypatch):
    monkeypatch.setattr(dz, "PONOW_PO_S", (0.05,))
    pc.na_zywo(wiadomosc("pierwsze"))
    _dawno(pc, 5 * H)
    pc.napisz("policz faktury", 3 * H)
    adres = f"GET /channels/{dm(JANEK)}/messages"
    pc.atrapa.bledy[adres] = [(500, None)]
    pc.wlacz()
    koniec = time.time() + 5
    while "policz faktury" not in pc.teksty and time.time() < koniec:
        time.sleep(0.02)
    assert pc.teksty == ["pierwsze", "policz faktury"]


def test_nieudane_nadrabianie_wraca_przy_nastepnym_wlaczeniu(pc, monkeypatch):
    monkeypatch.setattr(dz, "PONOW_PO_S", ())
    pc.na_zywo(wiadomosc("pierwsze"))
    _dawno(pc, 5 * H)
    pc.napisz("policz faktury", 3 * H)
    pc.atrapa.bledy[f"GET /channels/{dm(JANEK)}/messages"] = [(500, None)]
    pc.wlacz()
    pc.na_zywo(wiadomosc("nowe", od=ANIA, kanal=OGOLNY, oznacz=True))  # przesuwa numer ostatniej widzianej
    assert "policz faktury" not in pc.teksty
    pc.wylacz()
    pc.wlacz()
    assert "policz faktury" in pc.teksty


def test_kanal_bez_prawa_do_historii_nie_blokuje_innych(pc):
    _dawno(pc, 5 * H)
    pc.napisz("tajne", 2 * H, kanal=TAJNY, oznacz=True)
    pc.napisz("jawne", 1 * H, kanal=OGOLNY, oznacz=True)
    pc.atrapa.bledy[f"GET /channels/{TAJNY}/messages"] = [(403, 50001)]
    pc.wlacz()
    assert pc.teksty == ["jawne"] and pc.m._dane["zalegle"] == {}  # noqa: SLF001


def test_wiadomosc_na_zywo_bez_dopisku(pc):
    pc.na_zywo(wiadomosc("na żywo"))
    assert pc.zlecenia[0].spoznienie is None
