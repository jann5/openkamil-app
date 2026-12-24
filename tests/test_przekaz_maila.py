"""Przekazanie maila dalej i cytat pod odpowiedzią: oryginał dołącza program, a wychodzi to, co było na karcie."""

import email
import email.policy
from email.message import EmailMessage
from pathlib import Path

import pytest

from openkamil import narzedzia, szkice, zgody
from openkamil.pamiec import BladPamieci
from openkamil.poczta import imap, konta, narzedzia_poczty, oryginal, porzadek, smtp
from tests.test_poczta_wysylka import JA, KLIENT, baza, konto, praca  # noqa: F401

ANNA = "Anna Kowalska <anna@firma.test>"
KSIEGOWA = "ksiegowa@biuro.test"
OBRAZEK = b"\x89PNG logo"


def mail(tekst="Dzień dobry,\nw załączniku faktura.\n\nAnna", *, html="", pliki=(), **naglowki) -> EmailMessage:
    m = EmailMessage()
    pola = {
        "From": ANNA,
        "To": "biuro@test.local",
        "Subject": "Faktura za grudzień",
        "Date": "Fri, 12 Dec 2025 09:14:00 +0100",
        "Message-ID": "<f1@firma.test>",
        **{k.replace("_", "-"): v for k, v in naglowki.items()},
    }
    for k, v in pola.items():
        m[k] = v
    m.set_content(tekst)
    if html:
        m.add_alternative(html, subtype="html")
        if "cid:logo" in html:
            m.get_payload()[-1].add_related(OBRAZEK, "image", "png", cid="<logo>", filename="logo.png")
    for nazwa, dane in pliki:
        m.add_attachment(dane, maintype="application", subtype="pdf", filename=nazwa)
    return m


@pytest.fixture
def poczta(monkeypatch):
    """Skrzynka z mailami pod kolejnymi uid i lista tego, co wyszło."""

    class Ruch:
        maile: dict[str, EmailMessage] = {}
        wyslane: list[EmailMessage] = []

        def nowy(self, m: EmailMessage) -> str:
            uid = str(len(self.maile) + 1)
            self.maile[uid] = m
            return uid

        @property
        def ostatni(self) -> EmailMessage:
            return email.message_from_bytes(self.wyslane[-1].as_bytes(), policy=email.policy.default)

    ruch = Ruch()
    ruch.maile, ruch.wyslane = {}, []

    class Skrzynka:
        def __init__(self, k, **_):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def surowa(self, _folder, uid):
            if uid not in ruch.maile:
                raise BladPamieci(f"Nie ma wiadomości {uid}")
            return ruch.maile[uid].as_bytes()

    def wyslij(_k, m):
        ruch.wyslane.append(m)
        return tuple(str(m["To"]).split(", "))

    monkeypatch.setattr(narzedzia_poczty, "Skrzynka", Skrzynka)
    monkeypatch.setattr(smtp, "wyslij", wyslij)
    konta.dodaj(konto(podpis="Jan Nowak\nBiuro"), "tajne")
    return ruch


def wyslij(p, **a) -> str:
    return narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_wyslij", p=p), a)


def karta(p):
    return szkice.szkic(p.szkice[-1])


def tekst(m: EmailMessage) -> str:
    return m.get_body(("plain",)).get_content()


def html(m: EmailMessage) -> str:
    return m.get_body(("html",)).get_content()


# --- przekazanie ------------------------------------------------------------------------------------------------------
def test_przekazany_mail_wychodzi_caly_z_wygladem_i_zalacznikami(poczta):
    strona = (
        "<html><head><style>.k{color:red}</style></head><body><p class=k>Kwota <b>120 zł</b></p>"
        '<img src="cid:logo"><script>alert(1)</script></body></html>'
    )
    uid = poczta.nowy(mail(html=strona, pliki=[("faktura.pdf", b"%PDF 1"), ("umowa.pdf", b"%PDF 2")]))
    p = praca("prześlij to księgowej")
    wynik = wyslij(p, do=KSIEGOWA, tresc="Proszę o zaksięgowanie.", przekaz_uid=uid)
    assert "czeka na zgodę" in wynik and not poczta.wyslane
    sz = karta(p)
    assert sz.tytul == f"Wysłać maila do {KSIEGOWA}: Fwd: Faktura za grudzień"
    assert "Załączniki: faktura.pdf (1 KB), umowa.pdf (1 KB)" in sz.podglad and "logo.png" not in sz.podglad
    assert "Proszę o zaksięgowanie." in sz.podglad and "w załączniku faktura." in sz.podglad

    poczta.maile.clear()  # ktoś zarchiwizował mail, zanim padło „Zatwierdź”
    r = szkice.zatwierdz(sz.id, JA)
    assert r.ok and "z załącznikami: faktura.pdf, umowa.pdf" in r.tekst
    m = poczta.ostatni
    assert tekst(m).split("\n")[:12] == [
        "Proszę o zaksięgowanie.",
        "",
        "Jan Nowak",
        "Biuro",
        "",
        "---------- Wiadomość przekazana dalej ----------",
        f"Od: {ANNA}",
        *[x for x in tekst(m).split("\n") if x.startswith("Data: 12.12.2025 o ")],
        "Temat: Faktura za grudzień",
        "Do: biuro@test.local",
        "",
        "Dzień dobry,",
    ]
    assert "<b>120 zł</b>" in html(m) and ".k{color:red}" in html(m) and "script" not in html(m)
    assert "Proszę o zaksięgowanie." in html(m)
    assert [(n, imap.bajty(c)) for n, c in zip(("f", "u"), imap.czesci_zalacznikow(m), strict=True)] == [
        ("f", b"%PDF 1"),
        ("u", b"%PDF 2"),
    ]
    logo = [c for c in imap.liscie(m) if imap.cid(c) == "logo"]
    assert len(logo) == 1 and imap.bajty(logo[0]) == OBRAZEK
    assert m["In-Reply-To"] is None  # przekazanie to nie odpowiedź: rozmowa z Anną dalej czeka


def test_przekazanie_bez_slow_i_bez_zalacznikow(poczta):
    uid = poczta.nowy(mail(pliki=[("faktura.pdf", b"%PDF")]))
    p = praca("prześlij to księgowej bez plików")
    wyslij(p, do=KSIEGOWA, tresc="", przekaz_uid=uid, bez_zalacznikow=True)
    assert "Załączniki" not in karta(p).podglad
    assert szkice.zatwierdz(karta(p).id, JA).ok
    m = poczta.ostatni
    assert tekst(m).startswith("Jan Nowak\nBiuro\n\n---------- Wiadomość przekazana dalej")
    assert not imap.czesci_zalacznikow(m) and m.get_content_type() == "text/plain"


def test_poprawiona_karta_przekazuje_ten_sam_mail(poczta):
    uid = poczta.nowy(mail())
    a = {"do": KSIEGOWA, "tresc": "Raz", "przekaz_uid": uid}
    narzedzia_poczty._podglad_maila(praca(), a)
    poczta.maile.clear()
    kopia = a[oryginal.KLUCZ]["plik"]
    a["tresc"] = "Dwa"
    assert "w załączniku faktura." in narzedzia_poczty._podglad_maila(praca(), a).tekst
    assert a[oryginal.KLUCZ]["plik"] == kopia
    a["przekaz_uid"] = "99"  # inny mail: stara kopia nie udaje nowego
    with pytest.raises(BladPamieci, match="Nie ma wiadomości 99"):
        narzedzia_poczty._podglad_maila(praca(), a)


def test_kopia_tylko_z_katalogu_wychodzacych(poczta, tmp_path):
    obcy = tmp_path / "x" / oryginal.PLIK
    obcy.parent.mkdir()
    obcy.write_bytes(mail().as_bytes())
    a = {"do": KSIEGOWA, "tresc": "X", "temat": "X", oryginal.KLUCZ: {"plik": str(obcy), "jak": "przekaz"}}
    with pytest.raises(BladPamieci, match="nie mam już kopii"):
        narzedzia_poczty.wyslij(praca(), a)
    assert not poczta.wyslane


def test_za_duzy_mail_mowi_jak_go_przekazac(poczta, monkeypatch):
    monkeypatch.setattr(smtp, "MAX_ZALACZNIKI", 10)
    uid = poczta.nowy(mail(pliki=[("film.pdf", b"x" * 20)]))
    a = {"do": KSIEGOWA, "tresc": "X", "przekaz_uid": uid}
    with pytest.raises(BladPamieci, match="bez_zalacznikow=true"):
        narzedzia_poczty._podglad_maila(praca(), dict(a))
    narzedzia_poczty._podglad_maila(praca(), {**a, "bez_zalacznikow": True})


def test_odpowiedz_i_przekazanie_naraz_to_pomylka(poczta):
    uid = poczta.nowy(mail())
    with pytest.raises(BladPamieci, match="nie oba naraz"):
        narzedzia_poczty._podglad_maila(
            praca(), {"do": KSIEGOWA, "tresc": "X", "przekaz_uid": uid, "odpowiedz_na_uid": uid}
        )


def test_tresc_przekazanego_maila_liczy_sie_do_zgody(poczta):
    """Zgoda na maile do kogoś nie obejmuje cudzej umowy tylko dlatego, że Kamil dopisał nad nią dwa słowa."""
    umowa = "W załączeniu umowa zlecenia do podpisu. PESEL 44051401359."
    uid = poczta.nowy(mail(umowa, pliki=[("umowa.pdf", b"%PDF")]))
    a = {"do": KSIEGOWA, "tresc": "Do wglądu.", "przekaz_uid": uid}
    narzedzia_poczty._podglad_maila(praca(), a)
    d = narzedzia_poczty._dzialanie_maila(praca(), a)
    assert zgody.klasy_tresci(d.tresc) & zgody.RYZYKOWNE and d.zalaczniki == ("umowa.pdf",)

    b = {"do": "anna@firma.test", "tresc": "Dziękuję.", "odpowiedz_na_uid": uid}
    narzedzia_poczty._podglad_maila(praca(), b)  # Anna sama to napisała: nic nowego nie wychodzi
    assert not zgody.klasy_tresci(narzedzia_poczty._dzialanie_maila(praca(), b).tresc) & zgody.RYZYKOWNE


# --- cytat pod odpowiedzią --------------------------------------------------------------------------------------------
def odpowiedz(poczta, m: EmailMessage, **a) -> EmailMessage:
    p = praca("odpisz")
    wynik = wyslij(
        p, **{"do": "anna@firma.test", "tresc": "Dziękuję, jest w porządku.", **a}, odpowiedz_na_uid=poczta.nowy(m)
    )
    if p.szkice:
        assert szkice.zatwierdz(p.szkice[-1], JA).ok, wynik
    return poczta.ostatni


def test_odpowiedz_ma_pod_spodem_mail_na_ktory_odpowiada(poczta):
    m = odpowiedz(poczta, mail("Czy faktura jest dobra?\n\n> starszy cytat", pliki=[("f.pdf", b"%PDF")]))
    t = tekst(m)
    assert t.startswith("Dziękuję, jest w porządku.\n\nJan Nowak\nBiuro\n\nW dniu 12.12.2025 o ")
    assert f", {ANNA} pisze:\n> Czy faktura jest dobra?\n>\n>> starszy cytat" in t
    assert m["In-Reply-To"] == "<f1@firma.test>" and not imap.czesci_zalacznikow(m)
    assert porzadek.bez_cytatu(t) == "Dziękuję, jest w porządku.\n\nJan Nowak\nBiuro"  # do nauki stylu tylko własne


def test_cytat_html_i_po_angielsku(poczta):
    m = odpowiedz(
        poczta,
        mail("Is the invoice fine?", html="<body><i>Is the invoice fine?</i></body>", Subject="Invoice"),
        tresc="Yes, it is. Details: https://x.test/a?b=1&c=2.",
    )
    assert "On 12 Dec 2025 at " in tekst(m) and f"{ANNA} wrote:" in tekst(m)
    assert "<blockquote" in html(m) and "<i>Is the invoice fine?</i>" in html(m)
    assert '<a href="https://x.test/a?b=1&amp;c=2">' in html(m)


def test_nowa_osoba_nie_dostaje_cytatu_bez_prosby(poczta):
    p = praca("odpisz")
    a = {"do": "anna@firma.test", "dw": KLIENT, "tresc": "Tak.", "odpowiedz_na_uid": poczta.nowy(mail("Tajne warunki"))}
    assert "Pod spodem" not in narzedzia_poczty._podglad_maila(p, dict(a)).tekst
    b = {**a, "cytat": True}
    assert "Pod spodem: ten mail w cytacie" in narzedzia_poczty._podglad_maila(p, b).tekst
    assert "Tajne warunki" in narzedzia_poczty._dzialanie_maila(p, b).tresc
    c = {**a, "dw": "", "cytat": False}
    assert "Pod spodem" not in narzedzia_poczty._podglad_maila(p, c).tekst
    assert m_tekst(p, c) == "Tak.\n\n-- \nJan Nowak\nBiuro"


def m_tekst(p, a) -> str:
    k = konta.konto(None)
    o = oryginal.z_kopii(a, narzedzia_poczty._wychodzace())
    m = smtp.zbuduj(k, do=(a["do"],), temat="X", tresc=a["tresc"], watek=narzedzia_poczty._watek(k, a, o), oryginal=o)
    return tekst(m).strip()


def test_kopia_do_odpowiedzi_nie_trzyma_zalacznikow(poczta):
    a = {
        "do": "anna@firma.test",
        "tresc": "Tak.",
        "odpowiedz_na_uid": poczta.nowy(mail(pliki=[("f.pdf", b"x" * 9000)])),
    }
    narzedzia_poczty._podglad_maila(praca(), a)
    assert Path(a[oryginal.KLUCZ]["plik"]).stat().st_size < 5000


# --- załączniki głębiej w mailu ---------------------------------------------------------------------------------------
def test_zalaczniki_z_poczty_na_macu_i_z_podpisanego_maila():
    srodek = EmailMessage()
    srodek.set_content("<p>Hej</p>", subtype="html")
    srodek.add_attachment(b"%PDF", maintype="application", subtype="pdf", filename="mac.pdf")
    apple = EmailMessage()
    apple.set_content("Hej")
    apple.make_alternative()
    apple.attach(srodek)
    assert [z.nazwa for z in imap.mail_z_bajtow(apple.as_bytes()).zalaczniki] == ["mac.pdf"]

    koperta = EmailMessage()
    koperta["Content-Type"] = 'multipart/signed; protocol="application/pkcs7-signature"; boundary="b"'
    podpis = EmailMessage()
    podpis.set_content(b"znak", maintype="application", subtype="pkcs7-signature", filename="smime.p7s")
    koperta.set_payload([mail(pliki=[("umowa.pdf", b"%PDF")]), podpis])
    m = imap.mail_z_bajtow(koperta.as_bytes())
    assert sorted(z.nazwa for z in m.zalaczniki) == ["smime.p7s", "umowa.pdf"]


def test_dolaczony_mail_to_plik_z_trescia_i_idzie_dalej(poczta):
    m = mail()
    m.add_attachment(mail("W środku", Subject="Reklamacja"))
    (z,) = imap.mail_z_bajtow(m.as_bytes()).zalaczniki
    assert z.nazwa == "zalacznik-1.eml" and z.rozmiar > 100
    a = {"do": KSIEGOWA, "tresc": "Do sprawdzenia.", "przekaz_uid": poczta.nowy(m)}
    narzedzia_poczty._podglad_maila(praca(), a)
    narzedzia_poczty.wyslij(praca(), a)
    (c,) = imap.czesci_zalacznikow(poczta.ostatni)
    assert c.get_filename() == "Reklamacja.eml" and "W środku" in imap.parsuj(imap.bajty(c)).get_content()


def test_obrazek_z_podpisu_nie_jest_zalacznikiem():
    m = mail(html='<p>Hej</p><img src="cid:logo">', pliki=[("f.pdf", b"%PDF")])
    assert [z.nazwa for z in imap.mail_z_bajtow(m.as_bytes()).zalaczniki] == ["f.pdf"]


def surowy(naglowki: bytes, czesc: bytes) -> bytes:
    return (
        naglowki
        + b"Subject: Faktura\r\nContent-Type: multipart/mixed; boundary=q\r\n\r\n--q\r\nContent-Type: text/plain"
        b"\r\n\r\nabc\r\n--q\r\n" + czesc + b"\r\n\r\nPDF\r\n--q--\r\n"
    )


@pytest.mark.parametrize("pole", ["To", "Cc", "From"])
@pytest.mark.parametrize("adresy", [b"undisclosed-recipients:; <a@b.test>", b"Lista osob:;@a.test"])
def test_nieczytelny_naglowek_nie_zatrzymuje_czytania(pole, adresy):
    m = imap.mail_z_bajtow(pole.encode() + b": " + adresy + b"\r\nSubject: Oferta\r\n\r\nabc\r\n")
    assert (m.temat, m.tekst) == ("Oferta", "abc")


@pytest.mark.parametrize("klucz", ["przekaz_uid", "odpowiedz_na_uid"])
def test_kopia_maila_ktorego_nie_da_sie_zlozyc_od_nowa(klucz, tmp_path, monkeypatch):
    """Kopia to dokładnie to, co przyszło, więc nagłówek, którego Python nie umie zapisać, jej nie zatrzymuje."""

    def nie_umie(self, *_a, **_k):
        raise UnicodeEncodeError("ascii", "ą", 0, 1, "ordinal not in range")

    surowe = surowy(
        b"From: anna@firma.test\r\n",
        b'Content-Type: application/pdf\r\nContent-Disposition: attachment; filename="a.pdf"\r\n'
        b"Content-Transfer-Encoding: base\xb164",
    )
    a = {klucz: "1", "do": "nowy@b.test"}
    monkeypatch.setattr(EmailMessage, "as_bytes", nie_umie)
    o = oryginal.przygotuj(a, tmp_path, "ja@test.local", lambda _f, _u: surowe, ["ja@test.local"])
    assert o.tekst == "abc" and oryginal.z_kopii(a, tmp_path).tekst == "abc"
    assert [k.read_bytes() for k in tmp_path.rglob(oryginal.PLIK)] == [surowe]
