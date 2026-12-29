"""„Przekaż ten mail do księgowej jutro o 8”: o porze wychodzi to, co było na karcie, choćby w skrzynce już go nie było,
a podpis ktoś w tym czasie zmienił. SMTP i skrzynka są na niby."""

# ruff: noqa: F811  (fixtury z innych testów)

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from openkamil import narzedzia, przechowywanie, szkice, wysylka_pozniej
from openkamil.poczta import imap, konta, oryginal
from tests.test_poczta_wysylka import JA, KLIENT, baza  # noqa: F401
from tests.test_przekaz_maila import KSIEGOWA, OBRAZEK, html, mail, poczta, tekst  # noqa: F401
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_wysylka_pozniej import JUTRO_8, biuro, jedno, praca, zaplanowane  # noqa: F401

PROSBA = "Przekaż ten mail do księgowej jutro o 8"
STRONA = '<html><body><p>Kwota <b>120 zł</b></p><img src="cid:logo"></body></html>'


def popros(p: narzedzia.Praca, nazwa: str = "poczta_wyslij", **a) -> szkice.WidokSzkicu:
    wynik, blad = narzedzia.wywolaj(p, nazwa, {narzedzia.POKAZ: p.slowa[0], **a})
    assert not blad, wynik
    return szkice.szkic(p.szkice[-1])


def przekaz(poczta, **a) -> szkice.WidokSzkicu:
    """Karta przekazania faktury na jutro o 8."""
    uid = poczta.nowy(mail(html=STRONA, pliki=[("faktura.pdf", b"%PDF 1")]))
    a = {"do": KSIEGOWA, "tresc": "Proszę o zaksięgowanie.", "przekaz_uid": uid, "wyslij_o": "2026-12-17 08:00", **a}
    return popros(praca(PROSBA), **a)


def zmien_podpis() -> None:
    (k,) = konta.lista()
    konta.zmien(k.id, podpis="Ktoś Inny\nInna Firma", nazwa="Ktoś Inny")


def postarz(katalog: Path) -> None:
    dawno = (datetime.now(UTC) - timedelta(days=300)).timestamp()
    for x in (*katalog.rglob("*"), katalog):
        os.utime(x, (dawno, dawno))


def sprzatanie() -> int:
    teraz = datetime.now(UTC)
    return przechowywanie._stare_pliki(teraz - timedelta(days=30), teraz)


def z_karty(sz: szkice.WidokSzkicu) -> str:
    """Treść maila z karty: bez pory i pól nad pierwszą pustą linią."""
    return str(sz.podglad).split("\n\n", 2)[2].strip()


def test_przekazany_mail_wychodzi_o_porze_taki_jak_na_karcie(biuro, poczta):
    sz = przekaz(poczta)
    assert sz.podglad.startswith("Wyjdzie: ") and "Załączniki: faktura.pdf (1 KB)" in sz.podglad
    assert szkice.zatwierdz(sz.id, JA).ok and not poczta.wyslane
    kopia = Path(sz.argumenty[oryginal.KLUCZ]["plik"])
    assert kopia in wysylka_pozniej.trzymane()

    poczta.maile.clear()  # ktoś usunął mail ze skrzynki
    zmien_podpis()
    smiec = kopia.parent.parent / "stary" / "x.pdf"
    smiec.parent.mkdir()
    smiec.write_bytes(b"x")
    postarz(kopia.parent.parent)
    assert sprzatanie() == 1 and kopia.is_file() and not smiec.exists()

    biuro.uruchom()  # w nocy Kamil wstał od nowa
    biuro.o(JUTRO_8 - timedelta(minutes=1))
    assert not poczta.wyslane
    biuro.o(JUTRO_8)
    biuro.o(JUTRO_8 + timedelta(hours=1))
    assert len(poczta.wyslane) == 1 and biuro.wykonawca.zlecenia == [] and jedno().wynik == "ok"
    m = poczta.ostatni
    assert tekst(m).strip() == z_karty(sz)
    assert "Jan Nowak\nBiuro" in tekst(m) and "w załączniku faktura." in tekst(m)
    assert (m["To"], m["Subject"]) == (KSIEGOWA, "Fwd: Faktura za grudzień") and "Biuro Testowe" in m["From"]
    assert "<b>120 zł</b>" in html(m) and "Ktoś Inny" not in m.as_string()
    assert [(c.get_filename(), imap.bajty(c)) for c in imap.czesci_zalacznikow(m)] == [("faktura.pdf", b"%PDF 1")]
    assert [imap.bajty(c) for c in imap.liscie(m) if imap.cid(c) == "logo"] == [OBRAZEK]


def test_odwolane_przekazanie_nie_trzyma_kopii(biuro, poczta):
    sz = przekaz(poczta)
    assert szkice.zatwierdz(sz.id, JA).ok
    kopia = Path(sz.argumenty[oryginal.KLUCZ]["plik"])
    from openkamil import rutyny

    rutyny.usun(jedno().id)
    postarz(kopia.parent)
    assert sprzatanie() == 1 and not kopia.exists()
    biuro.o(JUTRO_8)
    assert not poczta.wyslane


def test_odpowiedz_z_cytatem_o_porze_po_zniknieciu_maila(biuro, poczta):
    a = {"do": "anna@firma.test", "tresc": "Dziękuję.", "odpowiedz_na_uid": poczta.nowy(mail())}
    sz = popros(praca("Odpisz jej jutro o 8"), wyslij_o="2026-12-17 08:00", **a)
    assert szkice.zatwierdz(sz.id, JA).ok
    poczta.maile.clear()
    zmien_podpis()
    biuro.o(JUTRO_8)
    t = tekst(poczta.ostatni)
    assert t.startswith("Dziękuję.\n\nJan Nowak\nBiuro\n\nW dniu ") and "> w załączniku faktura." in t
    assert poczta.ostatni["In-Reply-To"] == "<f1@firma.test>"


@pytest.mark.parametrize("pozniej", [False, True])
def test_podpis_zmieniony_po_pokazaniu_karty_nie_zmienia_maila(biuro, poczta, pozniej):
    """Tak samo bez pory: karta mogła czekać na kliknięcie cały dzień."""
    kiedy = {"wyslij_o": "2026-12-17 08:00"} if pozniej else {}
    sz = popros(praca("Napisz do klienta jutro o 8"), do=KLIENT, temat="Oferta", tresc="Dzień dobry", **kiedy)
    if pozniej:
        assert szkice.zatwierdz(sz.id, JA).ok
        zmien_podpis()
        biuro.o(JUTRO_8)
    else:
        zmien_podpis()
        assert szkice.zatwierdz(sz.id, JA).ok
    m = poczta.ostatni
    assert tekst(m) == "Dzień dobry\n\n-- \nJan Nowak\nBiuro\n" and "Biuro Testowe" in m["From"]
    nastepny = popros(praca("Napisz do klienta"), do=KLIENT, temat="Druga", tresc="Dzień dobry")
    assert "Ktoś Inny\nInna Firma" in nastepny.podglad  # nowa karta ma już nowy podpis


def test_podpis_serii_maili_tez_jest_z_karty(biuro, poczta):
    dane = {"kolumny": ["E-mail"], "wiersze": [["a@test.local"], ["b@test.local"]]}
    a = {"dane": dane, "temat": "Zebranie", "tresc": "Dzień dobry.", "wyslij_o": "2026-12-17 08:00"}
    sz = popros(praca("Napisz do nich jutro o 8"), "poczta_seria", **a)
    assert szkice.zatwierdz(sz.id, JA).ok and len(zaplanowane()) == 1
    zmien_podpis()
    biuro.o(JUTRO_8)
    assert len(poczta.wyslane) == 2
    assert all(tekst(m) == "Dzień dobry.\n\n-- \nJan Nowak\nBiuro\n" for m in poczta.wyslane)
