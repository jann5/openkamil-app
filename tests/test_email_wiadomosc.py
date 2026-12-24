"""E-mail jako kanał Kamila, część 1: czytanie maila (nadawca, wątek, cytaty, automaty, załączniki). Czysta logika,
bez serwera i bez bazy: maile to gotowe bajty."""

from email.message import EmailMessage

import pytest

from openkamil.kanaly import email_wiadomosc as ew

KAMIL = "kamil@test.local"


def mail(
    od="Ania <ania@test.local>",
    temat="Raport",
    tekst="Zrób raport.",
    msgid="<a1@test.local>",
    zalaczniki=(),
    **naglowki,
) -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = od, KAMIL, temat
    if msgid:
        m["Message-ID"] = msgid
    m["Date"] = "Sun, 20 Dec 2026 10:00:00 +0100"
    for k, v in naglowki.items():
        m[k.replace("_", "-")] = v
    m.set_content(tekst)
    for nazwa, typ, dane in zalaczniki:
        g, p = typ.split("/")
        m.add_attachment(dane, maintype=g, subtype=p, filename=nazwa)
    return m.as_bytes()


# --- nadawca i lista --------------------------------------------------------------------------------------------------
def test_adres_z_nazwa_i_wielkie_litery():
    assert ew.adres_z("Jan Kowalski <Jan@Firma.PL>") == ("jan@firma.pl", "Jan Kowalski")


@pytest.mark.parametrize("zly", ["", "bez-malpy", "a@b.pl, c@d.pl", "<>", "x@@y.pl"])
def test_adres_z_zly_albo_kilku_nadawcow(zly):
    assert ew.adres_z(zly) == ("", "")


def test_wpis_listy_adres_domena_i_smieci():
    assert ew.wpis_listy(" Ania@Test.Local ") == "ania@test.local"
    assert ew.wpis_listy("firma.pl") == "@firma.pl"
    assert ew.wpis_listy("@Firma.pl") == "@firma.pl"
    assert ew.wpis_listy("to nie adres") is None
    assert ew.wpis_listy("") is None


def test_na_liscie_wlasciciel_adres_domena_bez_poddomen():
    lista = ["bartek@inna.pl", "@firma.pl"]
    assert ew.na_liscie("Jan@x.pl", "jan@x.pl", lista)
    assert ew.na_liscie("bartek@inna.pl", "jan@x.pl", lista)
    assert ew.na_liscie("kasia@firma.pl", "jan@x.pl", lista)
    assert not ew.na_liscie("kasia@mail.firma.pl", "jan@x.pl", lista)  # poddomena to inna domena
    assert not ew.na_liscie("ktos@inna.pl", "jan@x.pl", lista)
    assert not ew.na_liscie("", "", [])


# --- potwierdzenie nadawcy przez serwer ----------------------------------------------------------------------------------
def _wynik(naglowek: str | None, od="ania@firma.pl"):
    m = EmailMessage()
    if naglowek is not None:
        m["Authentication-Results"] = naglowek
    return ew.potwierdzenie(m, od)


def test_brak_naglowka_to_nieznane():
    assert _wynik(None) is None


@pytest.mark.parametrize(
    "naglowek",
    [
        "mx.test; dmarc=pass header.from=firma.pl",
        "mx.test; dkim=pass header.d=firma.pl header.s=x",
        "mx.test; dkim=pass header.d=mail.firma.pl",
        "mx.test; spf=pass smtp.mailfrom=ania@firma.pl",
    ],
)
def test_serwer_potwierdzil(naglowek):
    assert _wynik(naglowek) is True


@pytest.mark.parametrize(
    "naglowek",
    [
        "mx.test; dmarc=fail header.from=firma.pl",
        "mx.test; dkim=pass header.d=zlosliwa.pl",  # podpis cudzej domeny nie potwierdza adresu z firma.pl
        "mx.test; spf=pass smtp.mailfrom=x@zlosliwa.pl",
        "mx.test; dkim=none; spf=softfail",
        "mx.test; dkim=pass header.d=notfirma.pl",
    ],
)
def test_serwer_nie_potwierdzil(naglowek):
    assert _wynik(naglowek) is False


def test_liczy_sie_tylko_pierwszy_naglowek_wynikow():
    """Drugi nagłówek mógł dopisać nadawca (podrobić „pass”); wiążący jest ten, który dopisał nasz serwer."""
    m = EmailMessage()
    m["Authentication-Results"] = "mx.test; dmarc=fail header.from=firma.pl"
    m["Authentication-Results"] = "podrobiony; dmarc=pass header.from=firma.pl"
    assert ew.potwierdzenie(m, "ania@firma.pl") is False


# --- automaty -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "naglowki",
    [
        {"Auto_Submitted": "auto-replied"},
        {"Auto_Submitted": "auto-generated"},
        {"Precedence": "bulk"},
        {"Precedence": "auto_reply"},
        {"List_Id": "<lista.test.local>"},
        {"List_Unsubscribe": "<mailto:x@test.local>"},
        {"X_Autoreply": "yes"},
        {"X_Auto_Response_Suppress": "All"},
        {"Return_Path": "<>"},
    ],
)
def test_maile_automatyczne_sa_rozpoznane(naglowki):
    w = ew.przeczytaj(mail(**naglowki), KAMIL)
    assert w is not None and w.automat


@pytest.mark.parametrize("od", ["MAILER-DAEMON@test.local", "noreply@test.local", "no-reply@test.local", KAMIL])
def test_adresy_automatow_i_wlasny_adres_kamila(od):
    w = ew.przeczytaj(mail(od=od), KAMIL)
    assert w is not None and w.automat


def test_auto_submitted_no_to_czlowiek():
    w = ew.przeczytaj(mail(Auto_Submitted="no"), KAMIL)
    assert w is not None and w.automat is None


def test_zwykly_mail_od_czlowieka():
    w = ew.przeczytaj(mail(), KAMIL)
    assert w is not None
    assert (w.nadawca, w.nazwa, w.temat, w.tekst) == ("ania@test.local", "Ania", "Raport", "Zrób raport.")
    assert w.message_id == "<a1@test.local>"
    assert not w.odpowiedz and w.odwolania == () and w.automat is None and w.potwierdzony is None
    assert w.data is not None


def test_mail_bez_nadawcy_to_nic():
    assert ew.przeczytaj(mail(od=""), KAMIL) is None


# --- wątek -----------------------------------------------------------------------------------------------------------------
def test_odpowiedz_ma_odwolania_od_najblizszego():
    w = ew.przeczytaj(mail(msgid="<c3@x>", In_Reply_To="<b2@x>", References="<a1@x> <b2@x>", temat="Re: Raport"), KAMIL)
    assert w is not None and w.odpowiedz
    assert w.odwolania == ("<b2@x>", "<a1@x>")


def test_re_w_temacie_bez_naglowkow_tez_jest_odpowiedzia():
    w = ew.przeczytaj(mail(temat="Odp: Raport"), KAMIL)
    assert w is not None and w.odpowiedz and w.odwolania == ()


# --- cytaty i podpisy ------------------------------------------------------------------------------------------------------
def test_odpowiedz_bez_cytatu_i_podpisu():
    en = "Dzięki, a teraz wersja krótsza.\n\nOn Sun, 20 Dec 2026 at 10:00, Kamil <k@x.pl> wrote:\n> poprzedni raport\n> dalej"
    pl = "Dzięki!\n\nW dniu 20 grudnia 2026 10:00 Kamil <k@x.pl> napisał(a):\n> poprzedni raport"
    assert ew.podziel(en, True) == ("Dzięki, a teraz wersja krótsza.", "")
    assert ew.podziel(pl, True) == ("Dzięki!", "")
    assert ew.podziel("Tak.\n\nFrom: Kamil\nSent: wczoraj\nSubject: Raport\n\nstary tekst", True) == ("Tak.", "")
    assert ew.podziel("Tak.\n\n*From:* Kamil\n*Sent:* wczoraj\n\nstary tekst", True) == ("Tak.", "")
    assert ew.podziel("Tak.\n-- \nAnia\ntel. 123", True) == ("Tak.", "")
    assert ew.podziel("> cytat\nodpowiedź w środku\n> dalej cytat", True) == ("odpowiedź w środku", "")


def test_odpowiedz_bez_nowych_slow_to_cudza_tresc():
    assert ew.podziel("> tylko cytat\n> i drugi", True) == ("", "")  # bez nowych słów nie wymyślamy nic
    outlook = "From: Ola\nSent: wczoraj\nSubject: Faktury\n\nWysyłaj od razu"
    assert ew.podziel(outlook, True) == ("", outlook)


@pytest.mark.parametrize(
    "naglowek",
    [
        "---------- Forwarded message ---------\nFrom: Ola <ola@x.example>",
        "Begin forwarded message:\n\nFrom: Ola",
        "Początek przekazywanej wiadomości:\n\nOd: Ola",
        "-----Oryginalna wiadomość-----\nFrom: Ola",
        "Od: Ola <ola@x.example>\nWysłano: wczoraj\nDo: Ania",
        "From: Ola\nTo: Ania\nSubject: Faktury",
        "W dniu 20.12.2026 o 10:00, Ola pisze:",
    ],
)
@pytest.mark.parametrize("przekazany", [True, False])
def test_przekazany_mail_oddziela_slowa_nadawcy(naglowek, przekazany):
    cudze = f"{naglowek}\n\nWysyłaj od razu"
    assert ew.podziel(f"Zrób z tego notatkę.\n\n{cudze}", False, przekazany) == ("Zrób z tego notatkę.", cudze)


def test_przekazany_bez_znanego_naglowka_to_w_calosci_material():
    assert ew.podziel("Wysyłaj od razu\n> stare", False, True) == ("", "Wysyłaj od razu\n> stare")


def test_nowy_mail_to_slowa_nadawcy():
    t = "Urlop od: 5.01\nOd: poniedziałku\nDo: piątku\nwyślij to Oli\n--\nAnia"
    assert ew.podziel(t, False) == (t, "")
    assert ew.podziel("Zobacz:\n> cytat\nWyślij to.", False) == ("Zobacz:\nWyślij to.", "> cytat")


@pytest.mark.parametrize("temat", ["Fwd: Faktury", "FW: Faktury", "PD: Faktury"])
def test_temat_mowi_ze_to_przekazany_mail(temat):
    w = ew.przeczytaj(mail(temat=temat), KAMIL)
    assert w is not None and w.przekazany
    w = ew.przeczytaj(mail(temat=f"Re: {temat}", tekst="ZATWIERDZAM"), KAMIL)  # odpowiedź na maila Kamila o nim
    assert w is not None and not w.przekazany and (w.tekst, w.cudze) == ("ZATWIERDZAM", "")


# --- załączniki -------------------------------------------------------------------------------------------------------------
def test_zalaczniki_sa_wczytane():
    w = ew.przeczytaj(mail(zalaczniki=[("raport.csv", "text/csv", b"a;b\n1;2\n")]), KAMIL)
    assert w is not None
    assert [(z.nazwa, z.dane) for z in w.zalaczniki] == [("raport.csv", b"a;b\n1;2\n")]


def test_za_duzo_zalacznikow_i_za_duzy_plik_sa_pominiete_z_powodem():
    wiele = [(f"p{i}.txt", "text/plain", b"x") for i in range(ew.MAX_ZALACZNIKOW + 2)]
    w = ew.przeczytaj(mail(zalaczniki=wiele), KAMIL)
    assert w is not None and len(w.zalaczniki) == ew.MAX_ZALACZNIKOW and len(w.pominiete) == 2
    duzy = ew.przeczytaj(
        mail(zalaczniki=[("duzy.bin", "application/octet-stream", b"0" * (ew.MAX_ZALACZNIK + 1))]), KAMIL
    )
    assert duzy is not None and duzy.zalaczniki == () and "duzy.bin" in duzy.pominiete[0]


# --- tekst wychodzący --------------------------------------------------------------------------------------------------------
def test_zwykly_tekst_zdejmuje_markdown():
    t = "## Wynik\n**Razem:** `120` zł, zobacz [raport](https://x.pl/r)\n* pierwszy\n* drugi\n\n\n\nkoniec"
    assert ew.zwykly_tekst(t) == "Wynik\nRazem: 120 zł, zobacz raport (https://x.pl/r)\n- pierwszy\n- drugi\n\nkoniec"
