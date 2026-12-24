"""Mail ze strony poczty i zastąpiona karta: człowiek piszący po angielsku nie dostaje polskich zdań."""

import pytest

from openkamil import szkice
from openkamil.jezyk_okna import po_angielsku
from openkamil.poczta import smtp
from tests.test_poczta_na_stronie import okno, praca, wyslij  # noqa: F401
from tests.test_zakres import (  # noqa: F401
    JA,
    _odlozone,
    arkusz,
    dzien_pozniej,
    mail,
    poczta,
    uruchomienie,
    zadanie,
)


@pytest.mark.parametrize(
    ("strona", "pl", "en"),
    [
        (
            "wyslano",
            "Wysłane ze strony poczty ze skrzynki biuro@test.local do: jan@inna.pl. Temat: Faktura. "
            "Strona poczty pisze: „Wysłano wiadomość”.",
            "Sent from the mail page, from the mailbox biuro@test.local, to: jan@inna.pl. Subject: Faktura. "
            "The mail page says: “Wysłano wiadomość”.",
        ),
        (
            "Osiągnięto limit wysyłania wiadomości",
            "poczta nie przyjęła maila do: jan@inna.pl. Strona poczty pisze: „Osiągnięto limit wysyłania wiadomości”.",
            "the mail service didn’t accept the email to: jan@inna.pl. "
            "The mail page says: “Osiągnięto limit wysyłania wiadomości”.",
        ),
    ],
)
@pytest.mark.parametrize("polecenie", ["wyślij maila do Jana", "please send the email to Jan"])
def test_wynik_maila_ze_strony_w_jezyku_prosby(okno, strona, pl, en, polecenie):  # noqa: F811
    p = praca(polecenie)
    wyslij(p, okno("jan@inna.pl", po=strona))
    tekst = szkice.zatwierdz(p.szkice[0], p.kto).tekst
    po_en = polecenie.startswith("please")
    assert (en if po_en else pl) in tekst
    assert (pl if po_en else en) not in tekst


def test_starsza_karta_nazywa_nowsza_po_angielsku(poczta, arkusz, zadanie, monkeypatch):  # noqa: F811
    monkeypatch.setattr(smtp, "wyslij", lambda _konto, m: [m["To"]])
    starsza = _odlozone(poczta, arkusz, "x@obcy.com")
    dzien_pozniej()
    p = uruchomienie()
    arkusz[1](p)
    mail(p, "y@obcy.com")
    mail(p, "z@obcy.com")

    czeka = szkice.zatwierdz(starsza, JA).tekst
    assert "To jest teraz na nowszej karcie „3 działania na jednej karcie”" in czeka
    assert "“3 actions on one card”" in po_angielsku(czeka, karta=True)

    szkice.zatwierdz(p.szkice[0], JA)
    po = szkice.zatwierdz(starsza, JA).tekst
    assert "3 działania na jednej karcie" in po
    assert "3 actions on one card" in po_angielsku(po, karta=True)
