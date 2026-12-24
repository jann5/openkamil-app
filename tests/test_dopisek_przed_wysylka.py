"""Dopisek osoby a wysyłka: narzędzie, które coś wysyła albo zmienia, sprawdza nowe słowa tuż przed działaniem."""

from openkamil import karta_zbiorcza, narzedzia, sterowanie, szkice
from openkamil.pamiec import Gdzie
from openkamil.sterowanie import Sterowanie
from tests.test_pisanie_z_aplikacji import slack  # noqa: F401

SLOWA = "Napisz na #marketing, że kino plenerowe w piątek o 20"
TRESC = "Kino plenerowe w piątek o 20."


def praca(st: Sterowanie, *slowa: str) -> narzedzia.Praca:
    return narzedzia.Praca(Gdzie("wlasciciel", "aplikacja"), slowa=slowa or (SLOWA,), dopiski=st.odbierz, bramka=st)


def napisz(p: narzedzia.Praca, tekst: str = TRESC, **pola) -> str:
    pola.setdefault(narzedzia.ZGODA, SLOWA)
    wynik, blad = narzedzia.wywolaj(p, "slack_napisz", {"kanal": "#marketing", "tekst": tekst, **pola})
    assert not blad, wynik
    return wynik


def teksty(slack) -> list[str]:  # noqa: F811
    return [tekst for _, tekst in slack.wpisy]


def test_dopisek_przed_wysylka_nic_nie_wychodzi_a_model_dostaje_slowa(slack):  # noqa: F811
    st = Sterowanie()
    p = praca(st)
    assert st.dopisz("czekaj, nie wysylaj jeszcze")
    wynik = napisz(p)
    assert wynik.startswith("Nie wysłano") and "czekaj, nie wysylaj jeszcze" in wynik
    assert slack.wpisy == [] and p.szkice == []
    assert p.slowa[0] == SLOWA and "czekaj, nie wysylaj jeszcze" in p.slowa
    assert "slack_napisz" not in p.uzyte
    assert narzedzia.dopiski_do_modelu(p) is None  # te same słowa nie idą drugi raz w tym samym wyniku


def test_zwykle_podziekowanie_nie_blokuje_na_stale_i_wysylka_idzie_raz(slack):  # noqa: F811
    st = Sterowanie()
    p = praca(st)
    st.dopisz("super, dzięki")
    assert napisz(p).startswith("Nie wysłano")
    wynik = napisz(p)
    assert teksty(slack) == [TRESC]
    assert "Wykonane o " in wynik
    assert st.do_tury() == []  # model przeczytał i działał dalej, więc nie dostaje tego drugi raz


def test_dopisek_w_drodze_do_programu_na_zywo_tez_zatrzymuje(slack):  # noqa: F811
    st = Sterowanie()
    wyslane: list[str] = []
    st.podlacz(lambda id_, tekst: wyslane.append(id_))
    p = praca(st)
    st.dopisz("nie, o 21")
    assert len(wyslane) == 1 and st.odbierz() == []  # wynik narzędzia sam by go nie pokazał
    wynik = napisz(p)
    assert wynik.startswith("Nie wysłano") and "nie, o 21" in wynik and slack.wpisy == []
    assert st.potwierdz(wyslane[0])  # program wziął wiadomość do rozmowy
    napisz(p, "Kino plenerowe w piątek o 21.")
    assert teksty(slack) == ["Kino plenerowe w piątek o 21."]


def test_to_samo_dzialanie_drugi_raz_przechodzi_takze_przed_potwierdzeniem(slack):  # noqa: F811
    st = Sterowanie()
    st.podlacz(lambda id_, tekst: None)
    p = praca(st)
    st.dopisz("super, dzięki")
    assert napisz(p).startswith("Nie wysłano")
    napisz(p)
    assert teksty(slack) == [TRESC]


def test_dopisek_w_trakcie_wysylki_wynik_podaje_prawdziwa_kolejnosc(slack, monkeypatch):  # noqa: F811
    st = Sterowanie()
    p = praca(st)
    zwykle = slack.chat_postMessage

    def wolne(channel, text, **kw):
        st.dopisz("czekaj, nie wysylaj jeszcze")
        zwykle(channel, text, **kw)

    monkeypatch.setattr(slack, "chat_postMessage", wolne)
    wynik = napisz(p)
    assert teksty(slack) == [TRESC]
    godzina_dopisku = sterowanie.godzina(st.dopiski[0].kiedy)
    assert "Wykonane o " in wynik and godzina_dopisku in wynik and "czekaj, nie wysylaj jeszcze" in wynik
    assert not wynik.startswith("Nie wysłano")


def test_dopisek_po_wysylce_zatrzymuje_nastepna_ale_nie_odczyt(slack):  # noqa: F811
    st = Sterowanie()
    p = praca(st)
    assert "Wykonane o " in napisz(p)
    st.dopisz("nie, o 21")
    wynik, blad = narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "pamiec_lista"})
    assert not blad and "Nie wysłano" not in wynik, wynik
    assert napisz(p, "Zmiana godziny: 21.").startswith("Nie wysłano")
    assert teksty(slack) == [TRESC]


def test_wywolania_z_jednej_odpowiedzi_po_dopisku_w_wyniku_odczytu(slack):  # noqa: F811
    """Model zlecił naraz odczyt i wysyłkę: słowa weszły w wynik odczytu, ale wysyłka powstała bez nich."""
    st = Sterowanie()
    p = praca(st)
    st.dopisz("jednak we wtorek")
    assert "jednak we wtorek" in narzedzia.dopiski_do_modelu(p)
    assert napisz(p).startswith("Nie wysłano") and slack.wpisy == []
    napisz(p)
    assert teksty(slack) == [TRESC]


def test_po_chwili_od_przeczytania_wysylka_idzie_od_razu(slack, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sterowanie, "OKNO_SERII_S", 0.0)
    st = Sterowanie()
    p = praca(st)
    st.dopisz("super, dzięki")
    narzedzia.dopiski_do_modelu(p)
    assert "Wykonane o " in napisz(p)
    assert teksty(slack) == [TRESC]


def test_zmieniona_tresc_dostaje_nowa_karte_a_stara_znika(slack):  # noqa: F811
    st = Sterowanie()
    p = praca(st)
    assert "czeka na zgodę" in napisz(p, zgoda_czlowieka="")
    stary = p.szkice[0]
    st.dopisz("nie, o 21")
    assert napisz(p, "Kino plenerowe w piątek o 21.", zgoda_czlowieka="").startswith("Nie wysłano")
    wynik = napisz(p, "Kino plenerowe w piątek o 21.", zgoda_czlowieka="")
    assert "czeka na zgodę" in wynik and "wycofałem" in wynik
    (nowy,) = p.szkice
    assert nowy != stary and szkice.szkic(stary) is None
    assert not szkice.zatwierdz(stary, p.zlecajacy).ok and slack.wpisy == []
    assert szkice.zatwierdz(nowy, p.zlecajacy).ok
    assert teksty(slack) == ["Kino plenerowe w piątek o 21."]


def test_inna_sprawa_na_ten_sam_kanal_zostaje_na_karcie(slack):  # noqa: F811
    st = Sterowanie()
    p = praca(st)
    sala = "Od poniedziałku sala konferencyjna jest zamknięta z powodu remontu, spotkania przenosimy do biblioteki."
    napisz(p, sala, zgoda_czlowieka="")
    st.dopisz("super, dodaj jeszcze wpis o kinie")
    assert napisz(p, zgoda_czlowieka="").startswith("Nie wysłano")
    assert "wycofałem" not in napisz(p, zgoda_czlowieka="")
    assert szkice.zatwierdz(p.szkice[0], p.zlecajacy).ok
    assert sorted(teksty(slack)) == sorted([sala, TRESC])


def test_karta_ktora_juz_czekala_nie_ginie_przez_dopisek(slack):  # noqa: F811
    st = Sterowanie()
    p = praca(st)
    napisz(p, zgoda_czlowieka="")
    st.dopisz("super, dzięki")
    assert napisz(p).startswith("Nie wysłano")
    assert [szkice.szkic(i).stan for i in p.szkice] == [szkice.CZEKA]
    st.dopisz("nie wysyłaj tego")
    wynik, blad = narzedzia.wywolaj(
        p, "narzedzia_wywolaj", {"nazwa": narzedzia.WYCOFAJ, "argumenty": {"numer": p.szkice[0]}}
    )
    assert not blad and p.szkice == [] and slack.wpisy == [], wynik


def test_miedzy_kolejnymi_wysylkami_w_serii(slack, monkeypatch):  # noqa: F811
    st = Sterowanie()
    przed = praca(Sterowanie(), "Przygotuj dwa wpisy na #marketing")
    napisz(przed, "Pierwszy wpis.", zgoda_czlowieka="")
    napisz(przed, "Drugi, całkiem inny komunikat o sali.", zgoda_czlowieka="")
    p = praca(st, "zatwierdzam wszystkie")
    zwykle = slack.chat_postMessage

    def z_dopiskiem(channel, text, **kw):
        zwykle(channel, text, **kw)
        if len(slack.wpisy) == 1:
            st.dopisz("czekaj, tego drugiego nie")

    monkeypatch.setattr(slack, "chat_postMessage", z_dopiskiem)
    wynik, blad = narzedzia.wywolaj(p, "szkice_zatwierdz", {narzedzia.ZGODA: "zatwierdzam wszystkie"})
    assert not blad, wynik
    # oba wpisy stały na jednej karcie: pierwszy wyszedł, drugi nie ruszył, a Kamil wie który i co napisał człowiek
    assert len(slack.wpisy) == 1 and "czekaj, tego drugiego nie" in wynik
    assert "Udało się 1 z 2" in wynik and "Pozostałych (1) nie zaczynałem" in wynik and "wywołaj narzędzie" in wynik
    assert "czekaj, tego drugiego nie" in p.slowa and narzedzia.dopiski_do_modelu(p) is None
    karta = szkice.szkic(przed.szkice[0])
    assert [x.stan for x in karta_zbiorcza.osobno(karta)] == [szkice.WYKONANY, szkice.BLAD]
    assert "nowa wiadomość." in karta.wynik and "wywołaj narzędzie" not in karta.wynik


def test_miedzy_kolejnymi_kartami(slack, monkeypatch):  # noqa: F811
    st = Sterowanie()
    karty = []
    for t in ("Pierwszy wpis.", "Drugi, całkiem inny komunikat o sali."):
        przed = praca(Sterowanie(), "Przygotuj wpis na #marketing")
        napisz(przed, t, zgoda_czlowieka="")
        karty += przed.szkice
    zwykle = slack.chat_postMessage

    def z_dopiskiem(channel, text, **kw):
        zwykle(channel, text, **kw)
        if len(slack.wpisy) == 1:
            st.dopisz("czekaj, tego drugiego nie")

    monkeypatch.setattr(slack, "chat_postMessage", z_dopiskiem)
    p = praca(st, "zatwierdzam wszystkie")
    wynik, blad = narzedzia.wywolaj(p, "szkice_zatwierdz", {narzedzia.ZGODA: "zatwierdzam wszystkie"})
    assert not blad and len(slack.wpisy) == 1 and "Nie wysłano" in wynik and "czekaj, tego drugiego nie" in wynik
    assert "Do tej chwili z tego wywołania wyszło:" in wynik
    assert [szkice.szkic(i).stan for i in karty].count(szkice.CZEKA) == 1


def test_sprawdzane_sa_wszystkie_narzedzia_poza_tymi_ktore_tylko_czytaja():
    assert not [n.nazwa for n in narzedzia.NARZEDZIA if n.czyta and (n.podglad or n.zapisuje)]
    czytaja = {n.nazwa for n in narzedzia.NARZEDZIA if n.czyta}
    for nazwa in ("slack_napisz", "przegladarka_kliknij", "przypomnienie_ustaw", "plik_wyslij", "szkice_zatwierdz"):
        assert any(n.nazwa == nazwa for n in narzedzia.NARZEDZIA), nazwa
        assert nazwa not in czytaja
