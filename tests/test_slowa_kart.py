"""Wspólne słowa kart: najpierw wynik, jeden wyraźny przycisk, żadnych zmyślonych miejsc ani przycisków."""

from types import SimpleNamespace

import pytest

from openkamil import dwa_teksty, karta_zbiorcza, po_zgodzie, szkice, uwaga, zgoda
from openkamil.kanaly import slack, slowa_kart, teams
from openkamil.rozmowa.postep import Stan, Widok


def szkic(**pola):
    from dataclasses import fields

    baza = {f.name: None for f in fields(szkice.WidokSzkicu)}
    baza |= {
        "id": 12,
        "tytul": "Wysłać mail: Oferta",
        "podglad": "Dzień dobry,\nw załączniku oferta.",
        "narzedzie": "poczta_wyslij",
        "argumenty": {"do": "ola@example.com"},
        "kanal": "slack",
        "stan": szkice.CZEKA,
        "en": False,
    }
    return szkice.WidokSzkicu(**(baza | pola))


def rysunki(sz, kto="slack:T1:U1", uw=None):
    return str(slack.bloki_rozstrzygniete(sz, kto, uw)), str(teams.karta_rozstrzygnieta(sz, kto, uw))


@pytest.mark.parametrize("kanal", ["slack", "teams", None])
def test_rozmowa_z_prosba_nie_udaje_miejsca_dzialania(kanal):
    assert zgoda.opis(szkic(kanal=kanal)).gdzie is None
    assert zgoda.opis(szkic(kanal=kanal, plik="raport.xlsx")).gdzie == "plik raport.xlsx"
    assert "komputerze" in zgoda.opis(szkic(kanal=kanal, narzedzie="przegladarka_zatwierdz_klik")).gdzie


def test_narzedzie_samo_mowi_komu_i_gdzie_a_do_wykonania_to_nie_wraca():
    from openkamil.__main__ import migruj
    from openkamil.pamiec import Gdzie

    migruj()
    p = szkice.Podglad("Dopisać kontakt", "Ola", komu="Ola Lis", dokad="CRM Firmy")
    sz = szkice.zapisz(Gdzie("wlasciciel"), "wlasciciel", "dowolne", {"kanal": "tutaj", "_id": 7}, p)
    assert sz.argumenty == {"kanal": "tutaj", "_id": 7}
    assert zgoda.opis(sz) == zgoda.Opis("Dopisać kontakt", "Ola Lis", "CRM Firmy")
    bez = szkice.zapisz(Gdzie("wlasciciel"), "wlasciciel", "dowolne", {}, szkice.Podglad("Zrobić", "x"))
    assert zgoda.opis(bez) == zgoda.Opis("Zrobić", None, None)


def test_karta_pokazuje_wszystkich_odbiorcow():
    adresy = ", ".join(f"osoba{i}@firma-klienta.example" for i in range(20))
    sz = szkic(argumenty={"do": adresy})
    for karta in (str(slack.bloki_karty(sz)), str(teams.karta_zgody(sz))):
        assert "osoba0@" in karta and "osoba19@" in karta


def test_podglad_to_zwykly_tekst_bez_pulapek_i_bez_pustego_bloku():
    b = slack.bloki_karty(szkic(podglad="<!channel> <https://zly.example|bank>"))
    (cytat,) = [x for x in b if "rich_text_quote" in str(x)]
    assert cytat["elements"][0]["elements"] == [{"type": "text", "text": "<!channel> <https://zly.example|bank>"}]
    assert "rich_text_quote" not in str(slack.bloki_karty(szkic(podglad="  ")))
    assert "bez podglądu" not in str(teams.karta_zgody(szkic(podglad="")))


def test_po_decyzji_wynik_jest_pierwszy_a_blad_mowi_co_dalej():
    for r in rysunki(szkic(stan=szkice.WYKONANY, wynik="Mail wysłany do ola@example.com.")):
        assert r.index("Zrobione") < r.index("Mail wysłany") < r.index("decyzja") and "(a)" not in r
    for r in rysunki(szkic(stan=szkice.WYKONANY, wynik="gotowe")):
        assert "gotowe" not in r
    for r in rysunki(szkic(stan=szkice.BLAD, wynik="Nie udało się: skrzynka nie odpowiada.")):
        assert r.count("Nie udało się") == 1 and "skrzynka nie odpowiada" in r and "spróbuj jeszcze raz" in r


@pytest.mark.parametrize("wraca", [True, False])
@pytest.mark.parametrize("zadanie", ["wyślij ofertę do Oli", "send the offer to Ola"])
def test_po_nieznanym_bledzie_karta_najpierw_sprawdza_a_nie_kaze_robic_drugi_raz(wraca, zadanie, monkeypatch):
    monkeypatch.setattr(po_zgodzie, "wroci", lambda _sz: wraca)
    en = zadanie.startswith("send")
    sz = szkic(argumenty={po_zgodzie.KLUCZ: {"zadanie": zadanie}}, en=en)
    wynik = dwa_teksty.porazka(sz, f"{dwa_teksty.nieznany_blad(sz)} {dwa_teksty.co_dalej(sz, True)}")
    for r in rysunki(szkic(stan=szkice.BLAD, wynik=wynik, en=en)):
        assert dwa_teksty.co_dalej(sz, True) in r and ("I couldn’t finish this." if en else "Nie udało się.") in r
        assert "spróbuj jeszcze raz" not in r and "try again" not in r
    glowa, reszta = dwa_teksty.porazka_na_karcie(dwa_teksty.porazka(sz, "x."))
    assert ("try again" in reszta) == en and ("spróbuj jeszcze raz" in reszta) != en and glowa not in reszta
    assert dwa_teksty.porazka_na_karcie("Nie udało się.")[1].count("Nie udało się") == 0


def test_czesciowe_i_przerwane_wykonanie_nie_udaje_ani_sukcesu_ani_porazki():
    arg = {"do": "ola@example.com", karta_zbiorcza.CZESC: True}
    for r in rysunki(szkic(stan=szkice.WYKONANY, argumenty=arg, wynik="Udało się 1 z 2. Nie wyszło:\n- B: brak")):
        assert "Zrobione częściowo." in r and "Udało się 1 z 2" in r and "white_check_mark" not in r and "✅" not in r
    przerwana = szkic(stan=szkice.BLAD, wynik=karta_zbiorcza.po_awarii(szkic(argumenty={"_dziennik": {"teraz": 0}}))[0])
    for r in rysunki(przerwana, kto=""):
        assert "Przerwane." in r and "Nie udało się" not in r and "„dokończ”" in r and "decyzja" not in r


def test_karta_pomocy_mowi_tylko_o_przyciskach_ktore_ma(monkeypatch):
    p = uwaga.Prosba("j9", "logowanie", "", "sklep.example", "slack:T1:U1", "", 0.0)
    monkeypatch.setattr("openkamil.przegladarka.na_zywo.adres", lambda _id: None)
    for karta in (str(slack.bloki_prosby(p)), str(teams.karta_prosby(p))):
        assert "Przejmij" not in karta and "Gotowe" in karta
    monkeypatch.setattr("openkamil.przegladarka.na_zywo.adres", lambda _id: "http://127.0.0.1:1/x")
    for karta in (str(slack.bloki_prosby(p)), str(teams.karta_prosby(p))):
        assert karta.count("Przejmij przeglądarkę") == 2


def test_nazwa_narzedzia_nie_trafia_do_tytulu_prosby():
    p = SimpleNamespace(z_przegladarki=False, strona="notatki_czytaj")
    assert uwaga.Prosba.tytul.fget(p) == "Kamil potrzebuje Twojej pomocy"
    p.strona = "dostęp do skrzynki"
    assert uwaga.Prosba.tytul.fget(p) == "Kamil potrzebuje: dostęp do skrzynki"


def test_po_pracy_zostaja_ostatnie_kroki():
    linie = tuple(f"Krok {i}." for i in range(1, 10))
    b = slack.bloki_postepu(Widok(Stan.GOTOWE, 4, linie))
    assert all(x["type"] == "context" for x in b)  # drobnym drukiem: wynik jest pod spodem
    assert "wcześniejsze kroki: 4" in str(b) and "Krok 4." not in str(b) and "Krok 9." in str(b)
    assert "Krok 1." in str(slack.bloki_postepu(Widok(Stan.PRACUJE, 4, linie)))  # w trakcie widać wszystko
    assert slowa_kart.kroki_po_pracy(linie[:6]) == list(linie[:6])


def test_wiele_zmian_na_karcie_wyglada_jak_jedna_sprawa():
    poz = [
        karta_zbiorcza.pozycja({"do": f"osoba{i % 20}@firma-klienta.example"}, f"Mail {i}", f"Treść {i}")
        for i in range(21)
    ]
    wspolny = karta_zbiorcza.lista(poz)
    sz = szkic(tytul=wspolny.tytul, podglad=wspolny.tekst, argumenty={karta_zbiorcza.KLUCZ: poz})
    for karta in (str(slack.bloki_karty(sz)), str(teams.karta_zgody(sz))):
        assert "21 działań na jednej karcie" in karta and "Mail 20" in karta
        assert karta.count("osoba0@") == 1 and "osoba19@" in karta  # każdy odbiorca raz, nikt nie znika
        assert "_pozycje" not in karta


def test_znaki_z_tresci_nie_formatuja_karty_w_slacku():
    """Nazwa pliku z `_` i `*` albo „~” z maila to zwykłe znaki, a link do kanału dalej działa."""
    sz = szkic(tytul="Zmienić plan_*nowy*_~v2~.md", stan=szkice.WYKONANY, wynik="Zapisane: `plan_*nowy*_`\n<!channel>")
    for b in (slack.bloki_karty(sz), slack.bloki_rozstrzygniete(sz, None)):
        mrkdwn = [e["text"] for x in b for e in [x.get("text"), *x.get("elements", [])] if e and e["type"] == "mrkdwn"]
        assert b[0]["type"] == "rich_text" and not any("nowy" in m or "channel" in m for m in mrkdwn)
    assert "\nZapisane: `plan_*nowy*_`\n<!channel>" in b[0]["elements"][0]["elements"][-1]["text"]
    wpis = szkic(
        narzedzie="slack_napisz", argumenty={"kanal": "C0123456789"}, tytul="Wpis na C0123456789 <@U012345678>"
    )
    naglowek = slack.bloki_karty(wpis)[0]["elements"][0]["elements"]
    assert {"type": "channel", "channel_id": "C0123456789"} in naglowek
    assert "user" not in {x["type"] for x in naglowek}  # wzmianka z tytułu nikogo nie woła


def test_gdy_odbiorcy_sie_nie_mieszcza_karta_mowi_ilu():
    komu = zgoda.opis(szkic(argumenty={"do": [f"osoba{i:03}@firma-klienta.example" for i in range(100)]})).komu
    widac = komu.count("@")
    assert 10 < widac < 100 and komu.endswith(f" i jeszcze {100 - widac}")
    assert zgoda.opis(szkic(argumenty={"do": "Kowalski, Jan"})).komu == "Kowalski, Jan"
