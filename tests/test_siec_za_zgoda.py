"""Sieć lokalna i inne porty dla komputera Kamila: tylko po kliknięciu właściciela, nigdy metadane chmury ani porty
samego Kamila (raport kagańców, punkt 18)."""

import socket
import sys

import pytest

from openkamil import komputer, narzedzia, szkice
from openkamil import komputer_siec as ks
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie

from .test_komputer_siec import _pobierz, serwer  # noqa: F401  (fixture)

GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA")


def _call(p, tool, **args):
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": tool, "argumenty": args})


def _na(adres):
    def rozwiaz(host, port):
        return [(socket.AF_INET, (adres, port))]

    return rozwiaz


@pytest.mark.parametrize("adres", ["127.0.0.1", "192.168.1.20", "10.0.0.5", "100.80.1.2", "::1", "8.8.8.8"])
def test_za_zgoda_siec_lokalna_tak(adres):
    assert ks.za_zgoda(adres)


@pytest.mark.parametrize(
    "adres",
    ["169.254.169.254", "100.100.100.200", "fd00:ec2::254", "fe80::1", "0.0.0.0", "224.0.0.1", "2002:a9fe::"],  # noqa: S104
)
def test_za_zgoda_metadane_nigdy(adres):
    assert not ks.za_zgoda(adres)


def test_posrednik_przepuszcza_tylko_zgodzony_adres(serwer):  # noqa: F811
    with ks.Posrednik(rozwiaz=_na("127.0.0.1"), dozwolone=frozenset({f"moj.local:{serwer}"})) as p:
        assert _pobierz(p, f"http://moj.local:{serwer}/") == (200, b"ok z serwera")
        kod, tresc = _pobierz(p, f"http://inny.local:{serwer}/")
    assert kod == 403 and f"inny.local:{serwer}" in tresc.decode()


def test_zgoda_nie_odblokuje_metadanych_ani_portu_kamila(serwer):  # noqa: F811
    with ks.Posrednik(rozwiaz=_na("169.254.169.254"), dozwolone=frozenset({"meta.example:80"})) as p:
        kod, tresc = _pobierz(p, "http://meta.example/")
    assert kod == 403 and "żadna zgoda" in tresc.decode()
    zgoda = frozenset({f"localhost:{serwer}"})
    with ks.Posrednik(rozwiaz=_na("127.0.0.1"), dozwolone=zgoda, chronione=frozenset({serwer})) as p:
        kod, tresc = _pobierz(p, f"http://localhost:{serwer}/")
    assert kod == 403 and "samego Kamila" in tresc.decode()


def test_karta_zgody_potem_polaczenie_i_cofniecie(monkeypatch):
    migruj()
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    token, praca = narzedzia.otworz(GDZIE)
    praca.kto = "slack:T1:UANIA"
    try:
        wynik, blad = _call(praca, "powloka_zezwol_adres", **{"adres": "http://LocalHost:3000/api", "po_co": "test"})
        assert not blad and "czeka na zgodę" in wynik, wynik
        sz = szkice.szkic(praca.szkice[-1])
        assert sz.tytul == "Połączyć się z programem na tym komputerze?" and "localhost:3000" in sz.podglad
        folder = komputer.katalog(GDZIE.zespol)
        assert komputer.adresy(folder) == []
        r = szkice.zatwierdz(sz.id, praca.zlecajacy)
        assert r.ok and r.tekst.startswith("Zrobione. ") and "?." not in r.tekst, r.tekst
        assert komputer.adresy(folder) == ["localhost:3000"]
        assert not (folder / komputer.ZGODY_SIECI).exists()  # zgody poza folderem, do którego pisze program
        wynik, _ = _call(praca, "powloka_adresy", **{})
        assert "localhost:3000" in wynik
        wynik, _ = _call(praca, "powloka_adresy", **{"cofnij": "localhost:3000"})
        assert wynik.startswith("Cofnięte") and komputer.adresy(folder) == []
    finally:
        narzedzia.zamknij(token)


def test_adres_napisany_przez_osobe_ale_najpierw_chce_zobaczyc(monkeypatch):
    migruj()
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    token, praca = narzedzia.otworz(GDZIE)
    praca.kto, praca.slowa = "slack:T1:UANIA", ("Połącz się z localhost:3000, ale najpierw pokaż mi zgodę",)
    dane = {"adres": "localhost:3000", "po_co": "test"}
    folder = komputer.katalog(GDZIE.zespol)
    try:
        assert narzedzia.POKAZ in narzedzia._po_nazwie("powloka_zezwol_adres").schemat()["properties"]
        wynik, blad = _call(praca, "powloka_zezwol_adres", **dane, najpierw_pokaz="najpierw pokaż mi zgodę")
        assert not blad and "czeka na zgodę" in wynik and komputer.adresy(folder) == []
        wynik, blad = _call(praca, "powloka_zezwol_adres", **dane)
        assert not blad and "bez karty" in wynik and komputer.adresy(folder) == ["localhost:3000"]
    finally:
        komputer.cofnij_adres(folder, "localhost:3000")
        narzedzia.zamknij(token)


def test_port_kamila_i_metadane_odrzucone_od_razu(monkeypatch):
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    komputer.chron_port("http://127.0.0.1:47999")
    token, praca = narzedzia.otworz(GDZIE)
    try:
        wynik, blad = _call(praca, "powloka_zezwol_adres", **{"adres": "127.0.0.1:47999", "po_co": "x"})
        assert blad and "sam Kamil" in wynik
        wynik, blad = _call(praca, "powloka_zezwol_adres", **{"adres": "169.254.169.254:80", "po_co": "x"})
        assert blad and "metadane" in wynik
        wynik, blad = _call(praca, "powloka_zezwol_adres", **{"adres": "bez-portu", "po_co": "x"})
        assert blad and "z portem" in wynik
    finally:
        narzedzia.zamknij(token)
        komputer._chronione.discard(47999)


def test_tylko_wlasciciel_i_tylko_na_jego_komputerze(monkeypatch):
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    n = narzedzia._po_nazwie("powloka_zezwol_adres")
    assert n.dostepne(narzedzia.Praca(GDZIE))
    assert not n.dostepne(narzedzia.Praca(Gdzie("UBOB", "slack:T1", autor="UBOB")))
    assert not n.dostepne(narzedzia.Praca(GDZIE, przeglad=True))
    monkeypatch.setenv("OPENKAMIL_TRYB_DOSTAWCOW", "kamil_hosted")
    from openkamil import config

    config.ustawienia.cache_clear()
    assert not n.dostepne(narzedzia.Praca(GDZIE))
    assert komputer.adresy(komputer.katalog(GDZIE.zespol)) == []


def test_odmowa_w_wyniku_mowi_jak_poprosic():
    tekst = komputer.opis_wyniku(komputer.Wynik(7, "", 1.0, odmowy=["localhost:3000: adres wewnętrzny"]))
    assert "powloka_zezwol_adres" in tekst and "localhost:3000" in tekst
    tekst = komputer.opis_wyniku(komputer.Wynik(7, "", 1.0, odmowy=[f"169.254.169.254: metadane: {ks.ZADNA_ZGODA}"]))
    assert "powloka_zezwol_adres" not in tekst


def test_zgoda_na_program_na_tym_komputerze_naprawde_laczy(serwer):  # noqa: F811
    """Zgoda bez połączenia nic nie daje: curl i Python mają dostać stronę, a bez zgody powód i co dalej."""
    if not komputer.dostepny() or not komputer.siec_lokalna():
        pytest.skip("na tym komputerze nie ma piaskownicy albo sieci lokalnej")
    migruj()
    folder, adres = komputer.katalog(GDZIE.zespol), f"http://localhost:{serwer}/"
    program = f"import urllib.request as u; print(u.urlopen({adres!r}, timeout=10).read().decode())"
    if sys.platform == "darwin":  # gdzie indziej program widzi własne serwery, więc pyta sam siebie
        w = komputer.powloka(f"curl -sS -m 10 {adres}", folder)
        assert "ok z serwera" not in w.wyjscie and w.odmowy and "powloka_zezwol_adres" in komputer.opis_wyniku(w)
    komputer.dodaj_adres(folder, f"localhost:{serwer}")
    curl = "curl.exe" if sys.platform == "win32" else "curl"
    for w in (komputer.powloka(f"{curl} -sS -m 10 {adres}", folder), komputer.uruchom(program, folder)):
        assert "ok z serwera" in w.wyjscie, (w.wyjscie, w.odmowy)


@pytest.mark.parametrize(
    ("system", "nasluch", "zgody", "wprost"),
    [
        ("darwin", (), [], []),
        ("darwin", (5000,), ["localhost:3000"], ["localhost", "127.0.0.1", "::1"]),
        ("linux", (), [], ["localhost", "127.0.0.1", "::1"]),
        ("win32", (), ["localhost:3000", "192.168.1.20:*"], ["127.0.0.1", "::1"]),
        ("win32", (), ["[::1]:3000", "127.0.0.1:*"], ["localhost"]),
    ],
)
def test_ktore_nazwy_omijaja_posrednika(monkeypatch, system, nasluch, zgody, wprost):
    monkeypatch.setattr(sys, "platform", system)
    assert komputer._wprost(nasluch, zgody) == wprost
