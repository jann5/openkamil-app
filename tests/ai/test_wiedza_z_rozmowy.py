"""Wiedza z wątku po zleceniu: model proponuje, kod pilnuje zakresu i zapisuje ze źródłem."""

import json
import threading
from dataclasses import replace

from test_wykonawca import srodowisko, zaloguj  # noqa: F401

from openkamil import pamiec
from openkamil import wykonawca as w
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce, Wpis, Zlecenie

ODPOWIEDZ_MODELU = json.dumps(
    {
        "wiedza": [
            {
                "nie_zapamietywac": False,
                "rodzaj": "fakt",
                "tekst": "Klient Kowalski płaci przelewem w 21 dni",
                "temat": "płatności Kowalski",
                "encje": ["Kowalski"],
                "cytat": "Kowalski płaci przelewem w 21 dni",
            }
        ]
    }
)


def _poczekaj_na_tlo():
    for t in threading.enumerate():
        if t.name == "kamil-przeglad":
            t.join(30)


def _zlecenie(rozmowa, *, zamknieta, prywatna=False):
    return Zlecenie(
        miejsce=Miejsce("slack", "T1", rozmowa, "1.0"),
        zlecajacy="UANIA",
        tekst="@Kamil zrób szkic maila, Kowalski płaci przelewem w 21 dni",
        historia=[
            Wpis("1.0", "UTOMEK", "klient pyta o warunki płatności"),
            Wpis("2.0", "UANIA", "@Kamil zrób szkic maila, Kowalski płaci przelewem w 21 dni"),
        ],
        prywatna=prywatna,
        zamknieta=zamknieta,
    )


def test_wiedza_z_zamknietej_rozmowy_tylko_dla_jej_uczestnikow(srodowisko, monkeypatch):  # noqa: F811
    migruj()
    pytania = []
    monkeypatch.setattr(w, "_krotko", lambda *a: pytania.append(a[-2]) or ODPOWIEDZ_MODELU)
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    monkeypatch.setattr(w, "domyslna_usluga", lambda: u)
    assert w.wykonawca(d)(_zlecenie("G1", zamknieta=True)) == "odpowiedź claude"
    _poczekaj_na_tlo()
    assert len(pytania) == 1 and "Kowalski płaci przelewem" in pytania[0]
    assert (
        "<odpowiedz_kamila>\nodpowiedź claude\n</odpowiedz_kamila>" in pytania[0]
    )  # wpis ma mówić, jak jest po pracy Kamila
    ania = Gdzie("slack:T1:UANIA", "slack:T1", prywatna=True)
    tomek = Gdzie("slack:T1:UTOMEK", "slack:T1", prywatna=True)
    ola = Gdzie("slack:T1:UOLA", "slack:T1", prywatna=True)
    kanal = Gdzie("slack:T1:UANIA", "slack:T1")
    [f] = [f for f in pamiec.fakty(ania) if "Kowalski" in f.tekst]
    assert f.zakres == "ograniczony"
    assert any("Kowalski" in x.tekst for x in pamiec.fakty(tomek))
    assert not any("Kowalski" in x.tekst for x in pamiec.fakty(ola))
    assert not any("Kowalski" in x.tekst for x in pamiec.fakty(kanal))
    zrodla = pamiec.historia_faktu(ania, f.id)["zrodla"]
    assert zrodla[0]["kanal"] == "slack" and zrodla[0]["miejsce"] == "G1/1.0"


def test_wiedza_z_otwartego_kanalu_dla_zespolu(srodowisko, monkeypatch):  # noqa: F811
    migruj()
    monkeypatch.setattr(w, "_krotko", lambda *a: ODPOWIEDZ_MODELU)
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    monkeypatch.setattr(w, "domyslna_usluga", lambda: u)
    w.wykonawca(d)(_zlecenie("C1", zamknieta=False))
    _poczekaj_na_tlo()
    ola = Gdzie("slack:T1:UOLA", "slack:T1", prywatna=True)
    assert [f.zakres for f in pamiec.fakty(ola) if "Kowalski" in f.tekst] == ["zespol"]


def test_zwykla_prosba_nie_uruchamia_wyciagania(srodowisko, monkeypatch):  # noqa: F811
    migruj()
    pytania = []
    monkeypatch.setattr(w, "_krotko", lambda *a: pytania.append(a) or ODPOWIEDZ_MODELU)
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    monkeypatch.setattr(w, "domyslna_usluga", lambda: u)
    zl = Zlecenie(Miejsce("slack", "T1", "C1", "1.0"), "UANIA", "hej", [Wpis("1.0", "UANIA", "hej")], False)
    w.wykonawca(d)(zl)
    _poczekaj_na_tlo()
    assert pytania == []


def test_po_przegladzie_wiedza_z_watku_tez_trafia_do_pamieci(srodowisko, monkeypatch):  # noqa: F811
    from openkamil import narzedzia

    migruj()
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47615")
    kolejnosc = []
    monkeypatch.setattr(w, "_przeglad", lambda *a, **k: kolejnosc.append("przegląd"))
    monkeypatch.setattr(w, "_krotko", lambda *a: kolejnosc.append("wiedza") or ODPOWIEDZ_MODELU)
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    monkeypatch.setattr(w, "domyslna_usluga", lambda: u)
    tekst = "Zapamiętaj: Kowalski płaci przelewem w 21 dni"
    zl = replace(_zlecenie("C1", zamknieta=False), tekst=tekst, historia=[Wpis("2.0", "UANIA", tekst)])
    w.wykonawca(d)(zl)
    _poczekaj_na_tlo()
    assert kolejnosc == ["przegląd", "wiedza"]
    assert any("Kowalski" in f.tekst for f in pamiec.fakty(Gdzie("slack:T1:UOLA", "slack:T1", prywatna=True)))


def test_prosba_wiadomosc_pozniej_bez_znanych_slow_uruchamia_przebieg(srodowisko, monkeypatch):  # noqa: F811
    """O tym, czy osoba prosi, żeby czegoś nie zapamiętywać, decyduje model, więc po świeżym wpisie każda następna
    wiadomość w tym wątku idzie do sprawdzenia, choćby krótka i w obcym języku."""
    migruj()
    odpowiedzi = [ODPOWIEDZ_MODELU]
    pytania = []
    monkeypatch.setattr(w, "_krotko", lambda *a: pytania.append(a[-2]) or odpowiedzi[-1])
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    monkeypatch.setattr(w, "domyslna_usluga", lambda: u)
    pierwsze = _zlecenie("C1", zamknieta=False)
    w.wykonawca(d)(pierwsze)
    _poczekaj_na_tlo()
    ola = Gdzie("slack:T1:UOLA", "slack:T1", prywatna=True)
    (f,) = [f for f in pamiec.fakty(ola) if "Kowalski" in f.tekst]
    nie = "off the record please"
    odpowiedzi.append(
        json.dumps(
            {
                "zastrzezenia": [{"prosba": nie, "czego": "", "odwolana": False}],
                "z_tej_rozmowy": [{"id": f.id, "nie_zapamietywac": True}],
                "wiedza": [],
            }
        )
    )
    historia = [*pierwsze.historia, Wpis("3.0", "UKAMIL", "Gotowe.", od_kamila=True), Wpis("4.0", "UANIA", nie)]
    w.wykonawca(d)(replace(pierwsze, tekst=nie, historia=historia))
    _poczekaj_na_tlo()
    assert len(pytania) == 2 and f"[{f.id}]" in pytania[1]
    assert not any("Kowalski" in x.tekst for x in pamiec.fakty(ola))
