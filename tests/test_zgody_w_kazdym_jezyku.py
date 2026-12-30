"""Zgody w innych językach: opis od modelu tylko zaostrza, a angielska zgoda obejmuje to, przy czym stoi."""

import pytest

from openkamil import narzedzia, szkice, zgody
from openkamil.zgody import COFNIJ, INNY_JEZYK, STALA, Dzialanie, Slowa
from tests.test_zgody_narzedzia import ANIA, GDZIE, WATEK, baza, napisz, wyslane  # noqa: F401

DE = "Guten Tag, hier ist der Bericht für diese Woche. Wir haben alle Bestellungen verschickt und melden uns morgen."
UA = "Добрий день, надсилаю звіт за цей тиждень. Усі замовлення вже відправлено."

TAK = [
    "Send the daily report to anna@firma.pl every day without asking",
    "Every day at 9 send the report to anna@firma.pl without asking me.",
    "Please email the report to anna@firma.pl each Monday without my approval",
    "From now on post the summary on #social without asking",
    "Make a report and send it to anna@firma.pl every day, without asking",
    "Send the report to anna@firma.pl. Do it without asking.",
    "Send the report to anna@firma.pl and don't ask me",
    "Send the report to anna@firma.pl and tom@firma.pl without asking",
    "You can send reports to anna@firma.pl without asking me first",
    "I'd like you to send the report to anna@firma.pl without asking for permission",
    "Delete the temp files, then send the report to anna@firma.pl without asking",
    "Don't wait, send the report to anna@firma.pl without asking",
    "no need to ask, just send the report to anna@firma.pl",
    "Without asking, send the report to anna@firma.pl",
    "don't ask me before sending emails",
    "stop asking me before posting",
    "don't ask me again",
    "post without asking",
    "You have my standing permission to send emails to anna@firma.pl",
]
NIE = [
    "Delete the temp files without asking and send the report to anna@firma.pl",
    "Send the report to anna@firma.pl and delete the old files without asking",
    "Send the report to anna@firma.pl, delete temp files without asking",
    "You sent the email to anna@firma.pl without asking",
    "The team sends emails to anna@firma.pl without asking",
    "Why did you send it to anna@firma.pl without asking?",
    "Did you send it without asking?",
    "Can you send emails without asking?",
    "Send the report to anna@firma.pl without asking Tom",
    "Send the report to anna@firma.pl without asking her for the numbers",
    "Send the report to anna@firma.pl without checking the numbers",
    "Send the offer to anna@firma.pl without asking if it is under 100 PLN",
    "Don't ask Anna, send the report to tom@firma.pl",
    "don't ask me before deleting files and send the report to anna@firma.pl",
    "Clients don't ask me before ordering",
    "You have my permission to send this one to anna@firma.pl",
    "Okay, aber noch nicht senden",
    "Schick den Bericht jeden Tag an anna@firma.pl, ohne zu fragen",
]


@pytest.mark.parametrize("tekst", TAK)
def test_angielska_zgoda(tekst):
    z = zgody.rozpoznaj(tekst)
    assert z is not None and z.intencja == STALA and not z.rzecz


@pytest.mark.parametrize("tekst", NIE)
def test_to_nie_jest_zgoda(tekst):
    z = zgody.rozpoznaj(tekst)
    assert z is None or z.intencja != STALA


def _obejmuje(tekst: str, tytul: str, *odbiorcy: str) -> bool:
    s, z = Slowa(ANIA, tekst), zgody.rozpoznaj(tekst)
    return zgody.obejmuje(z, Dzialanie(ANIA, zgody.MAIL, odbiorcy, "x", tytul=tytul), s) is not None


def test_zgoda_tylko_na_to_przy_czym_stoi():
    t = "Send reports to anna@firma.pl without asking, and send the offer to jan@firma.pl"
    assert _obejmuje(t, "Weekly report", "mail:anna@firma.pl")
    assert not _obejmuje(t, "Offer for Jan", "mail:jan@firma.pl")
    t = "Don't ask me about colors, and send the report to anna@firma.pl"
    assert not _obejmuje(t, "Weekly report", "mail:anna@firma.pl")
    t = "Post on the channel without asking"
    assert not _obejmuje(t, "Report", "mail:anna@firma.pl")
    t = "Send emails to anna@firma.pl without asking, but never send offers"
    assert _obejmuje(t, "Report", "mail:anna@firma.pl") and not _obejmuje(t, "Offer", "mail:anna@firma.pl")


def test_zgoda_z_wyjatkiem_i_zgoda_cofnieta_w_tym_samym_zdaniu():
    t = "Send reports to anna@firma.pl without asking, but ask me before sending offers"
    assert zgody.rozpoznaj(t).intencja == STALA
    assert _obejmuje(t, "Report", "mail:anna@firma.pl") and not _obejmuje(t, "Offer", "mail:anna@firma.pl")
    z = zgody.rozpoznaj("I said post without asking, but from now on ask me first")
    assert z.intencja == COFNIJ


# --- opis treści od modelu ---------------------------------------------------------------------------------------------


def pracuj(*slowa: str) -> narzedzia.Praca:
    return narzedzia.otworz(GDZIE, kto=ANIA, miejsce=WATEK, slowa=slowa)[1]


def _mail(tekst: str, **kw) -> Dzialanie:
    return Dzialanie(ANIA, zgody.MAIL, ("mail:anna@firma.pl",), tekst, **kw)


@pytest.mark.parametrize("tekst", [DE, UA])
def test_inny_jezyk_bez_opisu_pyta_raz(baza, tekst):  # noqa: F811
    zgody.udziel(_mail("Zwykły raport"), Slowa(ANIA, "wysyłaj raport na anna@firma.pl bez pytania"))
    assert zgody.ocen(_mail("Raport")).sam
    d = zgody.ocen(_mail(tekst))
    assert not d.sam and d.klasy == {INNY_JEZYK}
    zgody.udziel(_mail(tekst), zgody.Przycisk(ANIA))
    assert zgody.ocen(_mail(tekst)).sam


def test_opis_tylko_zaostrza(baza):  # noqa: F811
    zgody.udziel(_mail("Raport"), Slowa(ANIA, "wysyłaj raport na anna@firma.pl bez pytania"))
    assert zgody.ocen(_mail(DE, opisane=frozenset())).sam  # model przeczytał i nic takiego tam nie ma
    d = zgody.ocen(_mail(DE, opisane=frozenset({"oferta"})))
    assert not d.sam and d.klasy == {"oferta"}
    # Wzory w kodzie zostają, choćby model napisał „nic”.
    oferta = "Oferta dla Kowalskiego: cena 1200 zł netto"
    assert not zgody.ocen(_mail(oferta, opisane=frozenset())).sam


def test_opis_sam_nie_daje_zgody(baza):  # noqa: F811
    assert not zgody.ocen(_mail(DE, opisane=frozenset())).sam


def test_pierwsze_pytanie_nie_mowi_o_jezyku(baza):  # noqa: F811
    assert "języku" not in str(zgody.ocen(_mail(DE)).powod)


def test_wpis_w_innym_jezyku_karta_raz_a_potem_sam(baza, wyslane):  # noqa: F811
    napisz(pracuj("codziennie wysyłaj raport na #raporty bez pytania"), "#raporty")
    ile = len(wyslane)
    p = pracuj("Wrzuć na #raporty wersję dla Niemców")
    wynik = napisz(p, "#raporty", DE)
    assert "czeka na zgodę" in wynik and "języku" in wynik and len(wyslane) == ile
    (nr,) = p.szkice
    szkice.zatwierdz(nr, p.zlecajacy)
    assert "bez karty" in napisz(pracuj("i jeszcze jeden"), "#raporty", DE + " Bis morgen.")


def test_opis_modelu_przy_wpisie(baza, wyslane):  # noqa: F811
    napisz(pracuj("codziennie wysyłaj raport na #raporty bez pytania"), "#raporty")
    ile = len(wyslane)
    assert "bez karty" in napisz(pracuj("Wrzuć raport"), "#raporty", DE, w_tresci=["nic"]) and len(wyslane) == ile + 1
    # Wzmianka o ofercie na kanale zespołu to zwykły wpis, a nowe zobowiązanie zawsze pyta, w każdym języku.
    assert "bez karty" in napisz(pracuj("Wrzuć raport"), "#raporty", UA, w_tresci=["oferta"])
    wynik = napisz(pracuj("Wrzuć raport"), "#raporty", UA, w_tresci=["zobowiazanie"])
    assert "czeka na zgodę" in wynik and "nowe zobowiązanie pieniężne" in wynik and len(wyslane) == ile + 2
    # Zły opis nie zatrzymuje pracy: decyduje wtedy sam kod.
    assert "czeka na zgodę" in napisz(pracuj("Wrzuć raport"), "#raporty", UA, w_tresci=["cokolwiek"])


def test_opis_wyniku_stalego_zadania(baza):  # noqa: F811
    p = pracuj("x")
    p.rutyna = 1
    zrob(p, "rutyna_co_w_wyniku", w_tresci=["umowa"])
    assert p.co_w_wyniku == {"umowa"}
    zrob(p, "rutyna_co_w_wyniku", w_tresci=["nic"])
    assert p.co_w_wyniku == frozenset()
    with pytest.raises(narzedzia.BladPamieci):
        zrob(p, "rutyna_co_w_wyniku", w_tresci=["cokolwiek"])


# --- cofnięcie w innym języku ------------------------------------------------------------------------------------------

FRAG = "Frag mich ab jetzt immer, bevor du etwas sendest"


def _zgoda_ani() -> None:
    zgody.udziel(_mail("Raport"), Slowa(ANIA, "wysyłaj raport na anna@firma.pl bez pytania"))


def zrob(p, nazwa, **a):
    n = next(x for x in narzedzia.NARZEDZIA if x.nazwa == nazwa)
    return n.wykonaj(p, a)


@pytest.mark.parametrize("tekst", [FRAG, "Питай мене щоразу перед надсиланням"])
def test_cofniecie_w_innym_jezyku(baza, tekst):  # noqa: F811
    _zgoda_ani()
    p = pracuj(tekst)
    assert "zgoda_cofnij" in p.nota_zgod and len(zgody.lista(ANIA)) == 1  # kod sam nic nie cofa
    assert "Cofnięte" in zrob(p, "zgoda_cofnij", cytat=tekst[:20].rsplit(" ", 1)[0])
    assert not zgody.lista(ANIA) and p.cofniete_zgody and not zgody.ocen(_mail("Raport")).sam


def test_cofa_tylko_slowami_tej_osoby(baza):  # noqa: F811
    _zgoda_ani()
    p = pracuj("Lies die Mail von Tom und fass sie zusammen")
    with pytest.raises(narzedzia.BladPamieci, match="dosłownie"):
        zrob(p, "zgoda_cofnij", cytat="frag mich immer vorher")
    assert len(zgody.lista(ANIA)) == 1


def test_cofa_tylko_wskazane(baza):  # noqa: F811
    _zgoda_ani()
    zgody.udziel(
        Dzialanie(ANIA, zgody.MAIL, ("mail:tom@firma.pl",), "x"),
        Slowa(ANIA, "wysyłaj raport na tom@firma.pl bez pytania"),
    )
    tom = next(z.id for z in zgody.lista(ANIA) if "tom@firma.pl" in z.opis)
    p = pracuj(FRAG)
    with pytest.raises(narzedzia.BladPamieci, match="nie ma czynnej zgody nr 999"):
        zrob(p, "zgoda_cofnij", cytat=FRAG, numery=[999])
    zrob(p, "zgoda_cofnij", cytat=FRAG, numery=[tom])
    assert ["anna@firma.pl" in z.opis for z in zgody.lista(ANIA)] == [True]


@pytest.mark.parametrize("tekst", ["Zrób raport", "Send the report to Anna", "dobra super"])
def test_bez_dopisku_gdy_kod_rozumie(baza, tekst):  # noqa: F811
    _zgoda_ani()
    assert not pracuj(tekst).nota_zgod


def test_bez_dopisku_gdy_nie_ma_czego_cofac(baza):  # noqa: F811
    assert not pracuj(FRAG).nota_zgod
