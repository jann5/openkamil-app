"""„bez pytania” i „nie pytaj” dają zgodę tylko na to, przy czym stoją. „Nie wysyłaj, dopóki nie zatwierdzę”
to cofnięcie, a przy jednej rzeczy tylko prośba, żeby poczekać z nią."""

import pytest

from openkamil import narzedzia, zgody
from tests.test_zgody_narzedzia import ANIA, baza, napisz, praca, wyslane  # noqa: F401

# Zgoda na wysyłanie, bez zawężenia.
TAK = [
    "wysyłaj bez pytania",
    "Wyślij to Kowalskiemu, i następne też bez pytania.",
    "nie pytaj mnie o to",
    "Już nie musisz mnie pytać, wysyłaj",
    "przestań pytać o raport",
    "masz stałą zgodę na te maile",
    "masz stałą zgodę",
    "Wysyłaj codziennie raport na anna@firma.pl bez pytania",
    "Wyślij raport do anna@firma.pl, dalej wysyłaj bez pytania",
    "do anna@firma.pl wysyłaj bez pytania",
    "tutaj wrzucaj bez pytania",
    "maile wysyłaj bez pytania",
    "Wyślij raport na anna@firma.pl. Kolejne raporty też wysyłaj bez pytania.",
    "Wyślij raport na anna@firma.pl. Bez pytania.",
    "bez pytania wysyłaj raport na anna@firma.pl",
    "Możesz bez pytania wysyłać raporty na anna@firma.pl",
    "Raporty możesz wysyłać na anna@firma.pl bez pytania",
    "Pozwalam na wysyłanie raportów na anna@firma.pl bez pytania",
    "Wysyłaj maile i podsumowanie na anna@firma.pl bez pytania",
    "Wysyłaj raport na anna@firma.pl co miesiąc bez pytania",
    "Zrób raport i wyślij go na anna@firma.pl bez pytania",
    "Usuń pliki tymczasowe i wyślij raport na anna@firma.pl bez pytania",
    "Usuń pliki bez pytania i raport też wysyłaj na anna@firma.pl, nie pytaj mnie",
    "nie pytaj, tylko wysyłaj raport na anna@firma.pl",
    "Wyślij raport na anna@firma.pl i nie pytaj mnie",
    "Chcę, żebyś wysyłał raport na anna@firma.pl bez pytania",
    "Niech raport wychodzi codziennie na anna@firma.pl bez pytania",
    "raporty bez pytania",
    "Tak, bez pytania",
    "Zrób to bez pytania",
    "Wysyłaj raporty na anna@firma.pl i rób to bez pytania",
    "Raport codziennie na anna@firma.pl bez pytania",
    "Pierwszą mi pokaż, potem wysyłaj bez pytania",
    "Informuj anna@firma.pl o nowych zamówieniach bez pytania",
    "Nie czekaj, wysyłaj raport na anna@firma.pl bez pytania",
    "nie pytaj mnie więcej, wysyłaj raport na anna@firma.pl",
    "Maile do anna@firma.pl bez pytania",
    "Odpisuj na maile od klientów bez pytania",
    "Publikuj posty na #social bez pytania",
]
# „Bez pytania” stoi przy czymś innym niż wysyłanie.
NIE = [
    "Usuń pliki tymczasowe bez pytania i wyślij raport na anna@firma.pl",
    "Wyślij raport na anna@firma.pl i usuń stare pliki bez pytania",
    "Usuwaj stare maile bez pytania, a raport wyślij na anna@firma.pl",
    "Usuń pliki tymczasowe, stare logi też bez pytania, i wyślij raport na anna@firma.pl",
    "Wywal stare pliki bez pytania i wyślij raport na anna@firma.pl",
    "Zrób raport bez pytania i wyślij go do anna@firma.pl",
    "Usuń pliki. Bez pytania. Potem wyślij raport na anna@firma.pl",
    "Bez pytania usuń pliki i wyślij raport na anna@firma.pl",
    "Podsumuj maile bez pytania i wyślij raport na anna@firma.pl",
    "Wysłałeś maila bez pytania!",
    "Mail poszedł do anna@firma.pl bez pytania",
    "Czemu wysyłasz maile bez mojej zgody?",
    "Ola wysyła maile bez pytania",
    "nie pytaj, czy usunąć pliki, i wyślij raport na anna@firma.pl",
    "Usuń pliki, nie pytaj mnie, i wyślij raport na anna@firma.pl",
    "nie pytaj Ani, tylko wyślij raport na anna@firma.pl",
    "masz stałą zgodę na usuwanie plików, a raport wyślij na anna@firma.pl",
    "Pozwalam na usuwanie plików bez pytania, a raport wyślij na anna@firma.pl",
    "Możesz usuwać pliki bez pytania i wyślij raport na anna@firma.pl",
]
COFA = [
    "nie wysyłaj nic do klientów bez mojej zgody",
    "nie wysyłaj, dopóki nie zatwierdzę",
    "Nie wysyłaj niczego, dopóki nie dam znać",
    "Dopóki nie zatwierdzę, nic nie wysyłaj",
    "Wysyłaj maile tylko po mojej zgodzie",
    "Maile wysyłaj dopiero, jak je zatwierdzę",
    "Nie publikuj na kanale, zanim nie zobaczę",
    "Nie wysyłaj maili bez mojej wyraźnej zgody",
    "don't send anything until I approve",
    "Don't send emails to clients without my approval",
    "Do not post on the channel until I say so",
    "Only send emails with my approval",
    "Send emails only after I approve them",
    "Until I approve, don't send anything",
    "never email clients unless I confirm",
    "wysyłaj bez pytania, a przed mailami zawsze pytaj mnie",
    "wysyłaj raporty bez pytania. Albo jednak pytaj mnie",
]
RAZ = [
    "Przygotuj ofertę, ale nie wysyłaj jej bez mojej zgody",
    "Nie wysyłaj tej oferty, dopóki nie zatwierdzę",
    "Wyślij ją dopiero, jak zatwierdzę",
    "Draft the offer but don't send it without my approval",
    "Don't send it until I approve",
    "Send it only after I approve",
]
NIC = [
    "Nie usuwaj niczego, dopóki nie zatwierdzę",
    "Nie wiem, czy wyślą, zanim sprawdzę",
    "Usuwaj pliki tylko po mojej zgodzie",
    "Don't delete anything until I approve",
    "Wysłałeś to bez mojej zgody!",
    "Nie wysłałem jeszcze oferty, bo czekam, aż sprawdzę ceny",
    "Read the report before I check the offer",
    "I didn't send it before I checked",
    "Podsumuj maile, zanim je przeczytam",
    "Poczekaj, aż sprawdzę ceny",
    "Nie kupuj, dopóki nie zobaczę ceny",
    "Kamil nie pytał mnie o zgodę",
    "We only pay when we approve the invoice",
]


@pytest.mark.parametrize("t", TAK)
def test_zgoda_na_wysylanie(t):
    z = zgody.rozpoznaj(t)
    assert z is not None and z.intencja == zgody.STALA and not z.tylko_teraz


@pytest.mark.parametrize("t", NIE)
def test_bez_pytania_przy_czym_innym_nie_daje_zgody(t):
    assert zgody.rozpoznaj(t) is None


@pytest.mark.parametrize("t", COFA)
def test_cofniecie(t):
    z = zgody.rozpoznaj(t)
    assert z is not None and z.intencja == zgody.COFNIJ and not z.tylko_teraz


@pytest.mark.parametrize("t", RAZ)
def test_prosba_o_poczekanie_z_jedna_rzecza(t):
    z = zgody.rozpoznaj(t)
    assert z is not None and z.intencja == zgody.COFNIJ and z.tylko_teraz


@pytest.mark.parametrize("t", NIC)
def test_zwykle_zdania(t):
    assert zgody.rozpoznaj(t) is None


# --- to samo w narzędziach --------------------------------------------------------------------------------------------
def test_raport_bez_pytania_idzie_od_razu(wyslane):  # noqa: F811
    wynik = napisz(praca("Wysyłaj codziennie raport na #raporty bez pytania"), "#raporty")
    assert "bez karty" in wynik and len(wyslane) == 1 and len(zgody.lista(ANIA)) == 1


@pytest.mark.parametrize(
    "t",
    [
        "Usuń pliki tymczasowe bez pytania i wyślij raport na #raporty",
        "nie pytaj mnie o kolory, a raport wyślij na #raporty",
        "Usuwaj stare pliki bez pytania, a raport wrzuć na #raporty",
    ],
)
def test_zgoda_na_co_innego_nie_wysyla(wyslane, t):  # noqa: F811
    assert "czeka na zgodę" in napisz(praca(t), "#raporty")
    assert wyslane == [] and zgody.lista(ANIA) == []


@pytest.mark.parametrize(
    "t",
    [
        "Przygotuj raport na #raporty, ale nie wysyłaj go bez mojej zgody",
        "Draft the report for #raporty but don't send it until I approve",
    ],
)
def test_poczekaj_z_ta_jedna_rzecza_zostawia_zgode(wyslane, t):  # noqa: F811
    napisz(praca("wysyłaj raport na #raporty bez pytania"), "#raporty")
    p = praca(t)
    assert "czeka na zgodę" in napisz(p, "#raporty") and len(p.szkice) == 1 and len(wyslane) == 1
    assert "bez karty" in napisz(praca("wyślij dzisiejszy raport"), "#raporty") and len(wyslane) == 2


@pytest.mark.parametrize("t", ["nie wysyłaj nic, dopóki nie zatwierdzę", "don't send anything until I approve"])
def test_nie_wysylaj_dopoki_nie_zatwierdze_cofa(wyslane, t):  # noqa: F811
    napisz(praca("wysyłaj raport na #raporty bez pytania"), "#raporty")
    narzedzia._cofnij_slowami(praca(t))
    assert zgody.lista(ANIA) == []
    assert "czeka na zgodę" in napisz(praca("wyślij raport"), "#raporty") and len(wyslane) == 1
