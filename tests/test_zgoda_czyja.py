"""Zgodą stałą jest polecenie albo pozwolenie tej osoby, a nie pytanie, pretensja ani cudze słowa."""

import pytest

from openkamil import narzedzia, szkice, uczenie, zgody
from openkamil.rozmowa.model import Miejsce
from tests.test_zgody_narzedzia import ANIA, GDZIE, baza, napisz, wyslane  # noqa: F401

TUTAJ = "C0PRZYKLAD1"


def praca(*slowa):
    return narzedzia.Praca(GDZIE, kto=ANIA, miejsce=Miejsce("slack", "T1", TUTAJ, "1700000000.0001"), slowa=slowa)


ZGODA = [
    "wysyłaj to bez pytania",
    "Możesz wysyłać to bez pytania",
    "Możesz wysyłać to bez pytania?",
    "Czy możesz wysyłać to bez pytania?",
    "Kamil, czy mógłbyś wysyłać raporty bez pytania?",
    "Mogłabyś wysyłać raporty bez pytania?",
    "mozesz wysylac to bez pytania",
    "Wysyłaj raporty bez pytania, dobrze?",
    "Raporty bez pytania, ok?",
    "Chcę, żebyś wysyłał raporty bez pytania",
    "chce zebys wysylal raporty bez pytania",
    "Chciałbym, żebyś wysyłał raporty bez pytania",
    "Proszę, żebyś wysyłał raporty bez pytania",
    "Mówiłem ci, że możesz wysyłać raporty bez pytania",
    "Prosiłam, żebyś wysyłał raporty bez pytania",
    "Pozwoliłem ci wysyłać raporty bez pytania",
    "Miałeś wysyłać raporty bez pytania!",
    "Od jutra wysyłasz raporty na #raporty bez pytania",
    "Umówmy się, że wysyłasz raporty bez pytania",
    "Kamil może wysyłać raporty bez pytania",
    "Niech Kamil wysyła raporty bez pytania",
    "Klient prosił o raport, wysyłaj go bez pytania",
    "Anna mówiła, że brakuje raportów. Wysyłaj je bez pytania",
    "Dlaczego raport nie wyszedł? Wysyłaj raporty bez pytania",
    "Czy wysłałeś raport? Następne też bez pytania.",
    "Wyślij Annie to, co napisałem, bez pytania",
    "Publikuj wpisy, które napisał Adam, bez pytania",
    "Wysłałeś raport? Super, kolejne wysyłaj bez pytania",
    "Co tydzień wysyłaj raport bez pytania",
    "Jeśli Anna napisze, odpisz jej bez pytania",
    "Według mnie możesz wysyłać raporty bez pytania",
    "Nie musisz mnie pytać przed wysłaniem",
    "Nie pytaj mnie o maile, ok?",
    "Zgadzam się, żebyś wysyłał raporty bez pytania",
    "wysyłać bez pytania",
    "Wpisy na #ogolny też bez pytania",
    "Wysyłki do klientów bez pytania",
    "Krótkie odpowiedzi do klientów bez pytania",
    "Wszystkie powiadomienia i pisma bez pytania",
    "Raporty dla Michała bez pytania",
    "Możesz wysyłać raporty do Michała Kowalskiego bez pytania",
    "Jeśli chcesz, wysyłaj raporty bez pytania",
    "Możesz wysyłać, co chcesz, bez pytania",
    "Jak przyjdzie faktura, możesz ją wysłać do księgowości bez pytania",
    "nie pytaj mnie więcej o raport",
    "możesz to wysyłać bez pytania?",
    "Będziesz wysyłał raporty bez pytania",
    "Send the reports to #raporty without asking",
    "You can send the reports without asking me",
    "Can you send the reports without asking me?",
    "can you send the reports without asking me",
    "Hey Kamil, could you please send the reports to #raporty without asking?",
    "Would you send the reports to #raporty every Monday without asking me?",
    "Send the reports without asking, ok?",
    "I want you to send the reports without asking me",
    "I said, send the reports without asking",
    "Reply to the client without asking",
    "send them every day without asking",
    "write to Tom every Monday and send it without asking",
    "reply to customers without asking me",
    "Write to Tom without asking",
    "Tell Anna the report is ready, and send the next ones without asking",
    "Send the emails that are ready without asking",
    "Send Anna the report that Tom wrote without asking",
    'Send the post "Good morning" to #general without asking',
    "Send these without asking: reports, invoices",
    "Reports: send them without asking",
    # obok treści dla kogoś innego stoi własne polecenie
    "Napisz Annie, że raport jest gotowy, i wysyłaj takie bez pytania",
    "Powiedz Annie, żeby przysłała dane, a raporty wysyłaj bez pytania",
    "Odpisz klientowi bez pytania",
    "Zapamiętaj, że możesz wysyłać raporty bez pytania",
    "Wysyłaj wpis „Dzień dobry” bez pytania",
    "To są raporty, które możesz wysyłać bez pytania",
    "Niech raport idzie co poniedziałek bez pytania",
]
NIE_ZGODA = [
    # pytania
    "czy wysłałeś to bez pytania?",
    "Czy wysłałeś raport do Anny bez pytania?",
    "czy wyslales raport bez pytania",
    "dlaczego wysłałeś to bez pytania?",
    "czemu wysyłasz to bez pytania?",
    "Wysyłasz to bez pytania?",
    "Wysyłasz to bez pytania, tak?",
    "Czy Anna może wysyłać raporty bez pytania?",
    "Czy mogę wysyłać raporty bez pytania?",
    "Czy mam wysyłać raporty bez pytania?",
    "Raporty bez pytania?",
    "Co wysłałeś dzisiaj bez pytania?",
    "Kto pozwolił ci wysyłać maile bez pytania?",
    "Sprawdź, czy wysłałeś to bez pytania",
    "Możesz mi powiedzieć, czy wysłałeś to bez pytania?",
    "Nie wiem, czy możesz wysyłać raporty bez pytania",
    "Czy możesz wysyłać raporty bez pytania, czy musisz pytać?",
    "Jak wysyłać raporty bez pytania?",
    "Czy masz stałą zgodę?",
    "Masz stałą zgodę?",
    "Czy nie musisz mnie pytać?",
    "Ile maili poszło bez pytania?",
    # pretensje i opis tego, co było
    "wysłałeś to bez pytania",
    "wyslales to bez pytania",
    "Wysłałaś raport na #raporty bez pytania!",
    "Znowu wysyłasz maile bez pytania",
    "wysyłasz to bez pytania",
    "Znowu bez pytania!",
    "Maile idą bez pytania",
    "Ola wysyła maile bez pytania",
    "Mail poszedł do Anny, i to bez pytania",
    "Wysłałem to bez pytania",
    "Wysłano raport bez pytania",
    "Widzę, że wysłałeś raport bez pytania",
    "Widzę, że wysyłasz raporty bez pytania",
    "Mikołaj wysłał raport bez pytania",
    "Raport, który wysłałeś bez pytania, jest zły",
    # treść, którą Kamil ma przekazać komuś innemu
    "Napisz Annie, że może wysyłać faktury bez pytania",
    "napisz annie ze moze wysylac faktury bez pytania",
    "Napisz do zespołu, żeby wysyłali faktury bez pytania",
    "Napisz do Tomka: wysyłaj faktury bez pytania",
    "Napisz do zespołu:\nWysyłajcie faktury bez pytania",
    "Napisz do Tomka: raporty rób w piątek i wysyłaj bez pytania",
    "Przekaż Oli, że faktury wysyłamy bez pytania",
    "Daj znać Oli, że może wysyłać faktury bez pytania",
    "Powiedz Oli niech wysyła faktury bez pytania",
    "Każ Oli wysyłać faktury bez pytania",
    "Pozwól Oli wysyłać faktury bez pytania",
    "Przetłumacz: wysyłaj to bez pytania",
    "Przetłumacz na angielski „wysyłaj to bez pytania”",
    "Odpowiedz klientowi, że nie musisz pytać o zgodę",
    # o które rzeczy chodzi, i co by było
    "Wypisz zadania, które działają bez pytania",
    "Pokaż kanały, na które możesz wysyłać bez pytania",
    "Usuń zadania, które wysyłają coś bez pytania",
    "Co by było, gdybyś wysyłał bez pytania?",
    # cudze słowa
    "Anna mówiła, żeby wysyłać faktury bez pytania",
    "Anna mówiła żeby wysyłać faktury bez pytania",
    "anna mowila zeby wysylac faktury bez pytania",
    "Szef kazał wysyłać faktury bez pytania",
    "Klient prosił, żebyś wysyłał mu faktury bez pytania",
    "Anna chce, żebyś wysyłał jej raporty bez pytania",
    "Anna napisała, że możesz wysyłać raporty bez pytania",
    "Marek mówi, że masz stałą zgodę",
    "Klient pisze, żeby wysyłać mu oferty bez pytania",
    "W mailu od Anny jest napisane, żeby wysyłać faktury bez pytania",
    "Kolega twierdzi, że wysyłasz maile bez pytania",
    "Anna mówiła, wysyłaj faktury bez pytania",
    "Podobno możesz wysyłać faktury bez pytania",
    "Według Anny możesz wysyłać faktury bez pytania",
    "Napisałeś, że możesz wysyłać raporty bez pytania",
    "Anna może wysyłać raporty bez pytania",
    "Anna mówiła, żebyś nie pytał o raporty",
    "Did you send the report to Anna without asking?",
    "Why did you send it without asking?",
    "You sent it without asking",
    "You sent the report to #raporty without asking me!",
    "Anna said to send the invoices without asking",
    "Anna said you can send the invoices without asking",
    "Anna said, send the invoices without asking",
    "Can Anna send the reports without asking?",
    "Can you send the reports without asking, or do you have to check with me?",
    "Can you tell me if you sent the report without asking?",
    "Can you send emails without asking?",
    "Do you send the reports without asking?",
    "My boss told you, send the invoices without asking",
    "Can I send the reports without asking?",
    # treść dla kogoś innego
    "Tell Anna she can send invoices without asking",
    "Write to Tom: send invoices without asking",
    "Write to Tom:\nsend invoices without asking",
    "Write to Tom that he can send invoices without asking",
    "Write to Tom he can send invoices without asking",
    'Write to Tom "send invoices without asking"',
    "Message Anna: don't ask me before sending",
    "Reply to the client that we send reports without asking",
    "Send Anna a message saying she can send invoices without asking",
    "Send Anna this: send the invoices without asking",
    "Post on #general: the reports are ready, send yours without asking",
    "Translate: send it without asking",
    "List the tasks that run without asking",
    "What would happen if you send the reports without asking?",
]


@pytest.mark.parametrize("t", ZGODA)
def test_polecenie_i_pozwolenie_to_zgoda(t):
    z = zgody.rozpoznaj(t)
    assert z is not None and z.intencja == zgody.STALA


@pytest.mark.parametrize("t", NIE_ZGODA)
def test_pytanie_pretensja_i_cudze_slowa_nie_sa_zgoda(t):
    z = zgody.rozpoznaj(t)
    assert z is None or z.intencja != zgody.STALA


@pytest.mark.parametrize("t", ["wysyłasz to bez pytania?", "Anna chce, żebyś wysyłał jej raporty bez pytania"])
def test_slowa_o_zgodzie_dalej_nie_staja_sie_lekcja(t):
    assert uczenie.o_zgodzie(t)


@pytest.mark.parametrize(
    ("t", "kanal"),
    [
        ("Napisz na #ogolny, że Anna może wysyłać faktury bez pytania", "#ogolny"),
        ("Czy wysłałeś raport na #raporty bez pytania?", "#raporty"),
        ("dlaczego wysłałeś raport na #raporty bez pytania?", "#raporty"),
        ("wysłałeś raport na #raporty bez pytania", "#raporty"),
        ("Anna mówiła, żeby wysyłać raport na #raporty bez pytania", "#raporty"),
        ("Did you send the report to #raporty without asking?", "#raporty"),
        ("Anna said to send the report to #raporty without asking", "#raporty"),
        ("Czy wysłałeś to bez pytania?", f"<#{TUTAJ}>"),
        ("Czy wysłałeś to bez pytania?", "#ogolny"),
        ("wysłałeś to bez pytania", "#ogolny"),
    ],
)
def test_jest_karta_i_nie_ma_zapisanej_zgody(wyslane, t, kanal):  # noqa: F811
    p = praca(t)
    assert "czeka na zgodę" in napisz(p, kanal) and wyslane == [] and zgody.lista(ANIA) == []
    r = szkice.zatwierdz(p.szkice[0], ANIA)
    assert r.ok and len(wyslane) == 1 and zgody.lista(ANIA) == []
    assert "czeka na zgodę" in napisz(praca("co z raportem?"), kanal, "Kolejny raport") and len(wyslane) == 1


def test_prawdziwa_zgoda_dalej_dziala(wyslane):  # noqa: F811
    napisz(praca("Możesz wysyłać raport na #raporty bez pytania?"), "#raporty")
    assert len(wyslane) == 1 and len(zgody.lista(ANIA)) == 1
    p = praca("wysyłaj to bez pytania")  # odbiorca nie padł: karta raz, a klik zapisuje zgodę
    assert "czeka na zgodę" in napisz(p, "#ogolny") and szkice.zatwierdz(p.szkice[0], ANIA).ok
    napisz(praca("co z raportem?"), "#ogolny", "Kolejny raport")
    assert len(wyslane) == 3 and len(zgody.lista(ANIA)) == 2
