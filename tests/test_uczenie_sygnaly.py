"""Uczenie z sygnałów bez słów uwagi: „Popraw” na karcie szkicu, 👎 przy odpowiedzi Kamila (Kamil pyta jednym
zdaniem, co poprawić), ta sama prośba drugi raz, podobne zlecenie trzeci raz (propozycja procedury). Dane fikcyjne."""

from types import SimpleNamespace

from openkamil import pamiec, uczenie, zgoda
from openkamil.db import sesja
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import Miejsce
from openkamil.rozmowa.dziennik import dla_modelu, dopisz, historia
from openkamil.rozmowa.model import Rodzaj, Zdarzenie

from .atrapa_slacka import ANIA, BARTEK, KAMIL, ZESPOL
from .test_rozmowa import slack, wiadomosc  # noqa: F401

ANIA_G = Gdzie(f"slack:{ZESPOL}:{ANIA}", f"slack:{ZESPOL}", autor=ANIA)


def test_popraw_na_karcie_to_konkretna_uwaga_nawet_bez_historii():
    sz = SimpleNamespace(tytul="Mail do Piekarni", narzedzie="gmail_wyslij", podglad="Do: biuro@zloty-klos.example")
    tekst = zgoda.polecenie_poprawki(sz, "zły adres, ma być ewa@zloty-klos.example")
    u = uczenie.uwaga_w_rozmowie(tekst, (tekst,), byla_praca=False)
    assert u is not None and u.konkretna and "ewa@zloty-klos.example" in u.tekst and "Odrzucony szkic" in u.tekst
    assert "biuro@" not in u.tekst  # podgląd szkicu to nie słowa osoby
    assert uczenie.uwaga_w_rozmowie(zgoda.polecenie_poprawki(sz, "znowu zły adres"), ()).powtorka


def test_ta_sama_prosba_drugi_raz_to_sygnal():
    pierwsza = "Przygotuj zestawienie faktur Piekarni Złoty Kłos za listopad"
    druga = "przygotuj zestawienie faktur za listopad dla Piekarni Złoty Kłos"
    u = uczenie.uwaga_w_rozmowie(druga, (druga, pierwsza), historia="[UANIA] …\n[Kamil] Gotowe.")
    assert u is not None and not u.konkretna and "powtórzyła" in u.tekst
    assert uczenie.uwaga_w_rozmowie("Dzięki, a teraz wyślij ofertę logo", ("Dzięki…", pierwsza)) is None
    assert uczenie.uwaga_w_rozmowie("ok", ("ok", "ok")) is None


def test_nowa_wiadomosc_po_kciuku_w_dol():
    h = "[UANIA] przygotuj notatkę\n[Kamil] Notatka:\n- piątek 10:00 (reakcje: :thumbsdown::skin-tone-2: ×1)"
    u = uczenie.uwaga_w_rozmowie("godziny na początku linii", ("godziny…",), historia=h)
    assert u is not None and "👎" in u.tekst
    assert uczenie.uwaga_w_rozmowie("dzięki", ("dzięki",), historia=h.replace("thumbsdown", "+1")) is None
    # 👎 przy wiadomości, po której Kamil już odpowiedział inaczej, nie liczy się.
    assert (
        uczenie.uwaga_w_rozmowie("dzięki", ("dzięki",), historia=h + "\n[UANIA] a teraz oferta\n[Kamil] Jasne") is None
    )


def test_zla_reakcja():
    assert all(map(uczenie.zla_reakcja, ["-1", ":thumbsdown:", "thumbsdown::skin-tone-3", "dislike"]))
    assert not any(map(uczenie.zla_reakcja, ["+1", "eyes", None, ""]))


def _kamil_ts(m):
    with sesja() as s:
        return [w.wiadomosc for w in historia(s, m) if w.od_kamila]


def _reakcja(slack, kto, nazwa, ts, kanal="C1"):  # noqa: F811
    slack.wyslij(
        {
            "type": "reaction_added",
            "user": kto,
            "reaction": nazwa,
            "item": {"type": "message", "channel": kanal, "ts": ts},
        }
    )


def test_kciuk_w_dol_kamil_pyta_raz_a_odpowiedz_to_uwaga(slack):  # noqa: F811
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> przygotuj szkic maila do Piekarni Złoty Kłos"))
    m = Miejsce("slack", ZESPOL, "C1", "1.1")
    odp = _kamil_ts(m)[0]
    przed = len(slack.klient.wyslane())
    _reakcja(slack, BARTEK, "-1", odp)  # nie prowadzi wątku: jego odpowiedź i tak nie byłaby zleceniem
    _reakcja(slack, ANIA, "+1", odp)
    _reakcja(slack, ANIA, "-1", "1.1")  # przy własnej wiadomości
    assert len(slack.klient.wyslane()) == przed
    _reakcja(slack, ANIA, "thumbsdown", odp)
    wyslane = slack.klient.wyslane()
    assert len(wyslane) == przed + 1 and wyslane[-1]["text"] == uczenie.PYTANIE_PO_REAKCJI
    assert wyslane[-1]["thread_ts"] == "1.1"
    _reakcja(slack, ANIA, "-1", odp)  # drugi kciuk: bez drugiego pytania
    assert len(slack.klient.wyslane()) == przed + 1
    # Ania odpowiada w wątku: to zlecenie, a w historii jest pytanie Kamila, więc uwaga z lekcją.
    slack.wyslij(wiadomosc("1.5", "adres ma być ewa@zloty-klos.example", watek="1.1"))
    zl = slack.zlecenia[-1]
    h = dla_modelu(zl.historia[:-1])
    assert uczenie.PYTANIE_PO_REAKCJI in h
    u = uczenie.uwaga_w_rozmowie(zl.tekst, (zl.tekst,), historia=h)
    assert u is not None and u.konkretna and "ewa@zloty-klos.example" in u.tekst


def test_kciuk_w_dol_w_rozmowie_prywatnej(slack):  # noqa: F811
    slack.wyslij(wiadomosc("2.1", "napisz notatkę o piątku", kanal="D1", typ="im"))
    odp = _kamil_ts(Miejsce("slack", ZESPOL, "D1", "2.1"))[0]
    przed = len(slack.klient.wyslane())
    _reakcja(slack, ANIA, "-1", odp, kanal="D1")
    assert slack.klient.wyslane()[-1]["text"] == uczenie.PYTANIE_PO_REAKCJI and len(slack.klient.wyslane()) == przed + 1


def _wiadomosc_w_dzienniku(watek, tekst, autor=ANIA):
    with sesja() as s:
        dopisz(s, Zdarzenie("slack", ZESPOL, "C1", watek, Rodzaj.WIADOMOSC, watek, autor=autor, tekst=tekst), watek)


def test_trzecie_podobne_zlecenie_proponuje_procedure():
    from openkamil.__main__ import migruj

    migruj()
    _wiadomosc_w_dzienniku("10.1", "Zrób raport sprzedaży tygodniowy dla zarządu z podziałem na klientów")
    _wiadomosc_w_dzienniku("11.1", "raport sprzedaży tygodniowy dla zarządu, podział na klientów")
    _wiadomosc_w_dzienniku("12.1", "Zrób raport sprzedaży tygodniowy dla zarządu", autor=BARTEK)  # inna osoba
    _wiadomosc_w_dzienniku("13.1", "Wyślij ofertę na logo Piekarni Złoty Kłos")  # inna sprawa
    teraz = "Zrób tygodniowy raport sprzedaży dla zarządu z podziałem na klientów"
    _wiadomosc_w_dzienniku("14.1", teraz)
    n = uczenie.podobne_zlecenia("slack", ZESPOL, ANIA, teraz, watek="14.1")
    assert n == 2
    dopisek = uczenie.propozycja_procedury(ANIA_G, teraz, n)
    assert "trzeci raz" in dopisek and "procedura_zapisz" in dopisek and "gdy osoba się zgodzi" in dopisek
    assert "procedura_zaproponuj" in dopisek
    # Czwarte i następne też: o to, żeby pytanie padło raz, dba uczenie_sposob.
    assert uczenie.propozycja_procedury(ANIA_G, teraz, 3) == dopisek
    assert uczenie.propozycja_procedury(ANIA_G, teraz, 1) == ""
    pamiec.zapisz_procedure(
        ANIA_G, "raport sprzedaży", "1. Pobierz faktury. 2. Podziel na klientów.", opis="tygodniowy raport dla zarządu"
    )
    assert uczenie.propozycja_procedury(ANIA_G, teraz, n) == ""  # procedura już jest
