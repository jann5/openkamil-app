"""klient_sprawdz („co z klientem X?”): jeden wynik ze wszystkich źródeł i nic, czego nie wolno pokazać w tym miejscu."""

import json
import time
from datetime import UTC, datetime

import pytest

from openkamil import config, dysk_windows, narzedzia, o_kliencie, pamiec, pamiec_encje, rozmowy_aplikacji, zgody
from openkamil.__main__ import migruj
from openkamil.kanaly import slack_wpis, teams_historia
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.poczta import imap, konta, narzedzia_poczty
from openkamil.rozmowa.model import Miejsce
from tests.test_slack_szukaj import BOT, INNY, OSOBA, Slack, plik, ts

NAZWA = "Hurtownia Demo"


class Maile:
    """Atrapa skrzynki: szukanie po treści i czytanie; każda inna metoda psuje test."""

    maile = ()

    def __init__(self, k):
        self.k = k

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def foldery(self):
        return [imap.Folder("INBOX", "INBOX", "inbox"), imap.Folder("Sent", "Sent", "sent")]

    def szukaj(self, folder, *, tekst, od_dnia, ile):
        return [
            m for m in self.maile if m.folder == folder and tekst.casefold() in (m.temat + m.tekst + m.od).casefold()
        ]

    def wiadomosc(self, folder, uid):
        return next(m for m in self.maile if (m.folder, m.uid) == (folder, uid))


def mail(uid, temat, tekst, od="Jan <jan@demo.example>", folder="INBOX"):
    return imap.Mail(
        uid, folder, od, ("biuro@firma.example",), (), temat, datetime.now(UTC), f"<{uid}@x>", "", (), tekst=tekst
    )


@pytest.fixture
def firma(tmp_path, monkeypatch):
    """Firma z tajemnicą w każdym prywatnym miejscu; każda ma słowo TAJNE i nazwę źródła."""
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    config.ustawienia.cache_clear()
    migruj()
    root = tmp_path / "Firma"
    (root / NAZWA / "Umowy").mkdir(parents=True)
    (root / NAZWA / "Umowy" / "umowa_TAJNE_dysk.pdf").write_text("x")
    (root / "oferta_hurtownia-demo_v2.docx").write_text("x")
    (root / "przepis na zupę.txt").write_text("x")
    (config.ustawienia().katalog_danych / "foldery-mac.json").write_text(json.dumps([str(root)]))
    monkeypatch.setattr(konta, "lista", lambda *_: [konta.Konto(
        id="k", adres="biuro@firma.example", nazwa="Biuro", imap_host="h", imap_port=1, smtp_host="h", smtp_port=1,
        login="b", tls="ssl")])  # fmt: skip
    monkeypatch.setattr(imap, "Skrzynka", Maile)
    monkeypatch.setattr(Maile, "maile", (
        mail("7", "Zamówienie", "Hurtownia Demo prosi o fakturę. MAIL>>> TAJNE poczta"),
        mail("8", "Newsletter", "nic ważnego", od="x@y.example"),
    ))  # fmt: skip
    slack = Slack(
        {
            "D1": [{"ts": ts(3), "user": OSOBA, "text": "TAJNE dm: Hurtownia Demo to trudny klient"}],
            "C0OGOLNY": [
                {"ts": ts(50), "user": INNY, "text": "Kto dzwoni do Hurtowni Demo?", "reply_count": 2,
                 "latest_reply": ts(40)},
                {"ts": ts(60), "user": INNY, "text": "Pizza w piątek"},
            ],
            "C0ZARZAD": [{"ts": ts(9), "user": OSOBA, "text": "TAJNE zarzad: Hurtownia Demo do zamknięcia"}],
            "C0CUDZY1": [{"ts": ts(9), "user": INNY, "text": "TAJNE cudzy: Hurtownia Demo pisze skargę"}],
        },
        watki={("C0OGOLNY", ts(50)): [
            {"ts": ts(50), "user": INNY, "text": "Kto dzwoni do Hurtowni Demo?"},
            {"ts": ts(40), "user": OSOBA, "text": "Ja, jutro o 10", "files": [plik("F0NOTATKA", "notatka.pdf", OSOBA)]},
        ]},
        czlonkowie={"C0OGOLNY": [OSOBA, INNY, BOT], "C0ZARZAD": [OSOBA, BOT], "C0CUDZY1": [INNY, BOT]},
    )  # fmt: skip
    monkeypatch.setattr(slack_wpis, "klient", lambda zespol: slack)
    monkeypatch.setattr(slack_wpis, "_kanaly", lambda c: [
        {"id": "C0OGOLNY", "name": "ogolny", "is_member": True, "is_private": False},
        {"id": "C0ZARZAD", "name": "zarzad", "is_member": True, "is_private": True},
        {"id": "C0CUDZY1", "name": "cudzy-sekretny", "is_member": True, "is_private": False},
        {"id": "C0BEZKAM", "name": "bez-kamila", "is_member": False, "is_private": False},
    ])  # fmt: skip
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto in (WLASCICIEL, f"slack:T1:{OSOBA}"))
    g = Gdzie(WLASCICIEL, "slack:T1")
    pamiec_encje.zapisz_encje(g, "klient", NAZWA, aliasy=["HD"], opis="hurtownia z Poznania")
    pamiec.zapisz_fakt(g, "Hurtownia Demo płaci w 14 dni")
    pamiec.zapisz_fakt(g, "Hurtownia Demo: TAJNE osobiste, nie lubię tam dzwonić", "osoba")
    rozmowy_aplikacji.zapisz([rozmowy_aplikacji.RozmowaApi(id="z1", dane={
        "id": "z1", "tytul": "Oferta", "msgs": [{"kto": "ty", "tekst": "TAJNE aplikacja: rabat dla Hurtowni Demo"}]})])  # fmt: skip
    return slack


def praca(rozmowa="D1", prywatna=True, osoba=WLASCICIEL, kto=OSOBA, **g):
    return narzedzia.Praca(
        Gdzie(osoba, "slack:T1", prywatna=prywatna, **g),
        kto=f"slack:T1:{kto}",
        miejsce=Miejsce("slack", "T1", rozmowa, "9.9"),
    )


def pytaj(p, **a):
    tekst, blad = narzedzia.wywolaj(p, "klient_sprawdz", {"nazwa": "Hurtowni Demo", **a})
    assert not blad, tekst
    return tekst


def test_w_rozmowie_prywatnej_wlasciciel_dostaje_wszystko_ze_zrodlami(firma):
    t = pytaj(praca())
    for zrodlo in ("Pamięć i ustalenia", "Slack", "Rozmowy z Kamilem", "Poczta", "Dysk"):
        assert f"## {zrodlo}" in t, t
    assert "płaci w 14 dni" in t and "TAJNE osobiste" in t
    assert "#ogolny · https://firma.slack.com/archives/C0OGOLNY/p" in t
    assert "Ja, jutro o 10" in t and "notatka.pdf" in t  # odpowiedź w wątku, choć nie ma w niej nazwy klienta
    assert "TAJNE zarzad" in t and "TAJNE dm" in t and "TAJNE aplikacja" in t
    assert "Temat: Zamówienie" in t and "uid 7" in t and "Newsletter" not in t
    assert "MAIL››› TAJNE poczta" in t  # nadawca nie zamknie znacznika treści maila
    assert "umowa_TAJNE_dysk.pdf" in t and "oferta_hurtownia-demo_v2.docx" in t and "zupę" not in t
    assert "Pizza" not in t
    # Kanału, na którym jej nie ma, nie widać nawet z nazwy.
    assert "TAJNE cudzy" not in t and "cudzy-sekretny" not in t
    assert not firma.inne


def test_na_kanale_nie_wychodzi_nic_prywatnego_ale_wiadomo_jak_to_dostac(firma):
    t = pytaj(praca("C0OGOLNY", prywatna=False))
    assert "TAJNE" not in t and "zarzad" not in t and "biuro@firma.example" not in t, t
    assert "płaci w 14 dni" in t and "Ja, jutro o 10" in t
    assert "poczta i dysk właściciela" in t and "takze_prywatne" in t and "rozmowie prywatnej" in t


PROSI = "pokaż też moją pocztę i dysk"


def test_wlasciciel_moze_wprost_chciec_poczty_i_dysku_na_kanale(firma):
    p = praca("C0OGOLNY", prywatna=False)
    t = pytaj(p, takze_prywatne=PROSI)  # sam domysł modelu nie wystarcza
    assert "TAJNE" not in t and "nie ma w wiadomościach tej osoby" in t
    p.slowa = ("Co z Hurtownią Demo? Pokaż też moją pocztę i dysk.",)
    t = pytaj(p, takze_prywatne=PROSI)
    assert "TAJNE poczta" in t and "TAJNE_dysk" in t
    assert "TAJNE zarzad" not in t and "TAJNE osobiste" not in t and "TAJNE aplikacja" not in t and "TAJNE dm" not in t


@pytest.mark.parametrize("prywatna", [True, False])
def test_inna_osoba_nie_dostaje_rzeczy_wlasciciela(firma, prywatna):
    firma.rozmowy["D2"] = []
    p = praca("D2" if prywatna else "C0OGOLNY", prywatna, osoba=f"slack:T1:{INNY}", kto=INNY)
    p.slowa = (PROSI,)
    t = pytaj(p, takze_prywatne=PROSI)
    for tajne in ("poczta", "dysk", "dm", "zarzad", "osobiste", "aplikacja"):
        assert f"TAJNE {tajne}" not in t and f"TAJNE_{tajne}" not in t, t
    assert "płaci w 14 dni" in t and "TAJNE cudzy" in t  # publiczny kanał, na którym ta osoba jest


def test_kanal_z_osobami_spoza_firmy_widzi_tylko_siebie(firma, monkeypatch):
    kanaly = slack_wpis._kanaly(None)
    firma.rozmowy["C0GOSCIE"] = [{"ts": ts(2), "user": INNY, "text": "Hurtownia Demo potwierdza dostawę"}]
    wspolny = {"id": "C0GOSCIE", "name": "goscie", "is_member": True, "is_private": False, "is_ext_shared": True}
    monkeypatch.setattr(slack_wpis, "_kanaly", lambda c: [*kanaly, wspolny])
    t = pytaj(praca("C0GOSCIE", prywatna=False))
    assert "potwierdza dostawę" in t and "Ja, jutro" not in t and "spoza firmy" in t


def test_teams_na_kanale_tylko_ta_rozmowa_a_prywatnie_wszystkie_wlasne(firma):
    for rozmowa, autor, tekst, rodzaj in (
        ("K1", "29:a", "Hurtownia Demo czeka na ofertę", teams_historia.KANAL),
        ("P1", "29:a", "TAJNE prywatnie o Hurtowni Demo", teams_historia.PRYWATNA),
        ("P2", "29:b", "TAJNE cudza rozmowa o Hurtowni Demo", teams_historia.PRYWATNA),
    ):
        teams_historia.zapisz(zespol="T9", rozmowa=rozmowa, watek="1", wiadomosc="1", autor=autor, imie="Ala",
                              tekst=tekst, rodzaj=rodzaj)  # fmt: skip

    def p(rozmowa, prywatna):
        return narzedzia.Praca(Gdzie("teams:T9:29:a", "teams:T9", prywatna=prywatna), kto="teams:T9:29:a",
                               miejsce=Miejsce("teams", "T9", rozmowa, "9"))  # fmt: skip

    na_kanale = pytaj(p("K1", False))
    assert "czeka na ofertę" in na_kanale and "TAJNE" not in na_kanale
    prywatnie = pytaj(p("P1", True))
    assert "czeka na ofertę" in prywatnie and "TAJNE prywatnie" in prywatnie and "TAJNE cudza" not in prywatnie


def test_rozmowy_z_telegrama_z_odpowiedzia_i_w_granicach_osoby(firma, monkeypatch):
    from openkamil import dane_osoby
    from openkamil.db import sesja
    from openkamil.db.modele import ZdarzenieRozmowy

    szef, ola = "100", "200"
    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto in (WLASCICIEL, f"telegram:B1:{szef}"))
    monkeypatch.setattr(dane_osoby, "ja", lambda: dane_osoby.Ja((WLASCICIEL,), (("telegram", "B1", szef),)))
    with sesja() as s:
        for rozmowa, autor, tekst in (
            (szef, szef, "TAJNE szefa: Hurtownia Demo chce rabat"), (szef, None, "TAJNE odpowiedź: 12 procent"),
            ("-5", ola, "Hurtownia Demo pyta o palety"), ("-5", None, "Palety będą w środę"),
        ):  # fmt: skip
            s.add(ZdarzenieRozmowy(kanal="telegram", zespol="B1", rozmowa=rozmowa, watek="1", rodzaj="wiadomosc",
                                   wiadomosc=f"{rozmowa}{autor}", autor=autor, tekst=tekst, od_kamila=autor is None))  # fmt: skip

    def p(kto, rozmowa, prywatna, osoba=WLASCICIEL):
        return narzedzia.Praca(Gdzie(osoba, "telegram:B1", prywatna=prywatna), kto=f"telegram:B1:{kto}",
                               miejsce=Miejsce("telegram", "B1", rozmowa, "9"))  # fmt: skip

    for praca_ in (narzedzia.Praca(Gdzie(prywatna=True)), p(szef, szef, True)):
        t = pytaj(praca_)
        assert "TAJNE odpowiedź: 12 procent" in t and "TAJNE aplikacja" in t
    for praca_ in (p(szef, "-5", False), p(ola, "-5", False), p(ola, ola, True, f"telegram:B1:{ola}")):
        t = pytaj(praca_)
        assert "Palety będą w środę" in t and "TAJNE" not in t, t


def test_wiersze_z_prowadzonych_list_tam_gdzie_wolno_je_widziec(firma):
    from openkamil import listy

    kol = listy.kolumny([{"nazwa": "Klient"}, {"nazwa": "Kwota", "typ": "kwota"}, {"nazwa": "Pilne", "typ": "tak_nie"}])
    dm, kanal = praca(), praca("C0OGOLNY", prywatna=False)

    def lista(p, nazwa, zakres, wiersze):
        return listy.zaloz(p.gdzie, p.miejsce, nazwa, kol, zakres=zakres, podane=listy.z_obiektow(kol, wiersze))[0]

    lista(kanal, "Reklamacje", "zespol", [
        {"Klient": "Hurtownia Demo sp. z o.o.", "Kwota": 230, "Pilne": True}, {"Klient": "Nowak", "Kwota": 17}])  # fmt: skip
    lista(dm, "Moje sprawy", "osoba", [{"Klient": "TAJNE lista: Hurtowni Demo oddać kaucję"}])
    lista(kanal, "Hurtownia Demo, dostawy", "zespol", [{"Klient": f"paleta {i}"} for i in range(12)])

    prywatnie = pytaj(dm)
    assert "## Listy" in prywatnie and "TAJNE lista" in prywatnie
    assert "wiersz 1, zmieniony" in prywatnie and "Kwota: 230; Pilne: tak" in prywatnie and "Nowak" not in prywatnie
    assert "wierszy o kliencie: 12" in prywatnie and "paleta 11" in prywatnie and "paleta 0" not in prywatnie
    assert "ostatnio zmienionych z 12" in prywatnie

    na_kanale = pytaj(kanal)
    assert "Kwota: 230" in na_kanale and "TAJNE" not in na_kanale and "Moje sprawy" not in na_kanale
    assert listy.TU_WSPOLNE in na_kanale


def test_kto_dopisal_wiersz_nie_znaczy_ze_to_o_nim(firma, monkeypatch):
    from openkamil import listy

    p = praca()
    kol = listy.kolumny(["Co"])
    listy.zaloz(p.gdzie, None, "Sprzęt", kol, zakres="zespol", podane=listy.z_obiektow(kol, [{"Co": "drukarka"}]))
    monkeypatch.setattr(listy, "_kto", lambda _o: "Hurtownia Demo")
    assert "drukarka" not in pytaj(p)


def test_wolne_albo_zepsute_zrodlo_nie_zabiera_reszty(firma, monkeypatch):
    def wolne(q, z):
        z.linie.append("- pierwszy wynik")
        time.sleep(3)

    def zepsute(q, z):
        raise RuntimeError("bum")

    monkeypatch.setattr(o_kliencie, "LIMIT_CZASU", 1.0)
    monkeypatch.setattr(o_kliencie, "ZRODLA", (
        o_kliencie.ZRODLA[0], ("Slack", wolne, "rozmowa_szukaj", False), ("Dysk", zepsute, "dysk_lista", True)))  # fmt: skip
    start = time.monotonic()
    t = pytaj(praca())
    assert time.monotonic() - start < 2.5
    assert "14 dni" in t and "pierwszy wynik" in t
    assert "dokończ: rozmowa_szukaj" in t and "spróbuj osobno: dysk_lista" in t and "bum" not in t


def test_nieznany_i_podobny_klient(firma, monkeypatch):
    monkeypatch.setattr(narzedzia_poczty, "dostep", lambda p: False)
    t = pytaj(praca(), nazwa="Zakład Nieistniejący")
    assert "Nic nie znalazłem" in t and "tez" in t
    t = pytaj(praca(), nazwa="Hurtownia Delta")
    assert "może być ktoś inny" in t and "14 dni" not in t


def test_po_czym_poznaje_klienta():
    k = o_kliencie.szukany(None, "Demo Kwiaty Sp. z o.o.", ["demo.example", "HD"])
    assert k.nazwy == ("Demo Kwiaty", "demo.example", "HD")
    for tak in (
        "oferta dla Demo Kwiatów",
        "oferta_demo-kwiaty_v2.pdf",
        "DemoKwiaty.pdf",
        "ola@demo.example",
        "co z HD?",
    ):
        assert k.w(tak), tak
    for nie in ("samo demo", "HDMI", "kwiaty na biurko", "", None):
        assert not k.w(nie), nie
    assert [o_kliencie.bez_formy(x) for x in ("Kłos S.A.", "Kłos sp.j.", "Kłos GmbH", "Lisa")] == ["Kłos"] * 3 + [
        "Lisa"
    ]


def test_dysk_nie_wchodzi_przez_zlacze(firma, tmp_path, monkeypatch):
    """Złącze (junction) w Windowsie prowadzi poza udostępniony folder, a nie jest dowiązaniem symbolicznym."""
    poza = tmp_path / "Firma" / NAZWA / "zlacze"
    poza.mkdir()
    (poza / "cennik_TAJNE_zlacze.pdf").write_text("x")
    monkeypatch.setattr(dysk_windows, "dowiazanie", lambda p: p.name == "zlacze")
    t = pytaj(praca())
    assert "umowa_TAJNE_dysk.pdf" in t and "TAJNE_zlacze" not in t, t
