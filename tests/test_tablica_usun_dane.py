"""„Usuń moje dane”, gdy w Slacku stoją jeszcze tablice tej osoby: co znika, co zostaje i co przy zerwanym łączu."""

from urllib.error import URLError

import pytest

from openkamil import dane_osoby, listy, tablica
from openkamil import tablica_narzedzia as tn
from openkamil.dane_osoby import Ja, Usuniete
from openkamil.db import sesja
from openkamil.db.modele import Tablica
from openkamil.pamiec import WLASCICIEL
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_tablica import ANIA, KANAL, b, idz, lista, praca, tresc, wolaj, wystaw, zmien  # noqa: F401
from tests.test_zbieranie import biuro, blad  # noqa: F401

pytestmark = pytest.mark.usefixtures("najpierw_karta")
JA = Ja((WLASCICIEL, "slack:T1:U_SZEF"), (("slack", "T1", "U_SZEF"),))


def usun() -> list[str]:
    u = Usuniete()
    dane_osoby._usun_baze(JA, u)
    dane_osoby._pozegnaj_tablice(u)
    return u.nie_udalo_sie


def wiersze() -> list[Tablica]:
    with sesja() as s:
        return list(s.query(Tablica))


def prywatna(b) -> dict:  # noqa: F811
    lista(zakres="osoba", nazwa="Moje leczenie")
    wystaw(praca("D_U_SZEF"), lista="Moje leczenie", kanal="prywatnie", tytul="Moje leczenie")
    return next(w for w in b.slack.na("D_U_SZEF") if "Wysłać umowę" in str(w))


def test_lista_zespolu_zostaje_z_dopiskiem_a_cudza_tablica_dziala_dalej(b):  # noqa: F811
    lista()
    lista(nazwa="Biuro")
    wystaw()
    ani = wystaw(praca(KANAL, ANIA, "slack:T1:U_ANIA"), lista="Biuro")
    assert usun() == []
    moja, jej = b.slack.na()
    assert "Nie jest już odświeżana" in tresc(moja) and "Wysłać umowę" in tresc(moja)
    assert "Nie jest już odświeżana" not in tresc(jej)
    assert [t.id for t in wiersze()] == [ani.id] and ani.stan == tablica.ZYWA


def test_z_prywatnej_listy_nie_zostaje_nic_nawet_tytul(b):  # noqa: F811
    w = prywatna(b)
    assert usun() == []
    assert "Wysłać umowę" not in str(w) and "leczenie" not in str(w)
    assert "nie jest już odświeżana" in str(w) and wiersze() == []


def test_zakonczona_wczesniej_tez_traci_prywatna_tresc(b):  # noqa: F811
    w = prywatna(b)
    assert not wolaj(praca("D_U_SZEF"), tn.ZAMKNIJ, {})[1] and "Wysłać umowę" in str(w)
    assert usun() == []
    assert "Wysłać umowę" not in str(w) and wiersze() == []


def test_bez_sieci_osoba_wie_ze_cos_zostalo_a_program_konczy_sam(b):  # noqa: F811
    w = prywatna(b)
    b.slack.przy_zmianie = URLError("brak sieci")
    assert "tablice w Slacku" in usun()[0]
    (t,) = wiersze()  # to, co czeka, nie ma już nic o osobie
    assert (t.kto, t.tytul, t.wstep, t.lista) == ("slack:T1:", "Tablica", "", 0)
    assert tablica.wszystkie() == [] and "Nie ma tu żadnej" in wolaj(praca("D_U_SZEF"), tn.STAN, {})[0]
    lista(nazwa="Nowa")  # nowa lista może dostać numer usuniętej
    idz(b, minutes=5)
    assert "Wysłać umowę" in str(w)
    b.slack.przy_zmianie = None
    idz(b, hours=2)
    assert "Wysłać umowę" not in str(w) and wiersze() == []


def test_ukrycie_w_toku_nie_przepada_razem_z_danymi(b):  # noqa: F811
    lista(zakres="osoba")
    zmien(dla_zespolu=True)
    wystaw()
    b.slack.przy_zmianie = URLError("brak sieci")
    zmien(co="lista_cofnij")  # lista znów prywatna, a kanał nadal ją widzi
    assert usun()
    b.slack.przy_zmianie = None
    idz(b, hours=2)
    assert "Wysłać umowę" not in str(b.slack.na()[0]) and wiersze() == []


@pytest.mark.parametrize("moze", [True, False])
def test_slack_nie_pozwala_zmienic_starej_wiadomosci(b, monkeypatch, moze):  # noqa: F811
    w = prywatna(b)

    def usun_wiadomosc(channel, ts):
        if not moze:
            raise blad("cant_delete_message")
        b.slack.wiadomosci.remove(next(x for x in b.slack.wiadomosci if (x["channel"], x["ts"]) == (channel, ts)))

    monkeypatch.setattr(b.slack, "chat_delete", usun_wiadomosc, raising=False)
    b.slack.przy_zmianie = blad("edit_window_closed")
    assert bool(usun()) is not moze
    assert (w in b.slack.wiadomosci) is not moze and bool(wiersze()) is not moze


def test_wiadomosc_usunieta_recznie_albo_nigdy_niewyslana_nie_wraca(b):  # noqa: F811
    lista()
    wystaw()
    b.slack.wiadomosci.clear()
    assert usun() == [] and wiersze() == [] and b.slack.na() == []


def test_dane_usuniete_w_trakcie_wysylania(b, monkeypatch):  # noqa: F811
    from openkamil.kanaly import slack_tablica

    lista()
    wyslij = slack_tablica.wyslij

    def wolno(*a):
        ts = wyslij(*a)
        with sesja() as s:
            assert tablica.usun_osoby(s, "slack", "T1", "U_SZEF") == 1
        return ts

    monkeypatch.setattr(slack_tablica, "wyslij", wolno)
    with pytest.raises(IndexError):  # tablicy nie ma już dla nikogo
        wystaw()
    (t,) = wiersze()
    assert t.stan == tablica.ZEGNA and t.wiadomosc
    idz(b, minutes=5)
    assert "Nie jest już odświeżana" in tresc(b.slack.na()[0]) and wiersze() == []
    assert listy.moje(praca().gdzie, praca().miejsce)  # lista zespołu zostaje
