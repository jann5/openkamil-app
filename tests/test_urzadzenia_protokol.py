"""Wymiana kluczy z nowym urządzeniem: pośrednik, zobowiązanie, kod QR i podpisane decyzje."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from openkamil.urzadzenia import protokol as p

NR, ID = "a" * 32, "b" * 32


def gosc(nazwa="iPhone") -> tuple:
    k = p.nowy_klucz()
    return k, p.Gosc(p.publiczny(k), p.publiczny(p.nowy_klucz()), nazwa)


def wymiana(nr=NR, id_k=ID):
    komputer, chwilowy, (nasz, g) = p.nowy_klucz(), p.nowy_klucz(), gosc()
    los_u, los_k = os.urandom(32), os.urandom(32)
    a = p.uzgodnij_na_komputerze(nr, id_k, g, los_u, los_k, komputer, chwilowy)
    b = p.uzgodnij_na_urzadzeniu(nr, id_k, g, los_u, los_k, nasz, p.publiczny(komputer), p.publiczny(chwilowy))
    return a, b


def test_obie_strony_maja_ten_sam_klucz_i_cyfry():
    a, b = wymiana()
    assert a == b and len(a.sesja) == 32 and len(a.cyfry) == 4 and a.cyfry.isdigit()
    assert wymiana()[0] != a


def test_posrednik_lamie_stary_sposob_a_nowego_nie():
    """Stary sposób: zobowiązanie tylko do klucza, cyfry tylko z kluczy. Pośrednik zna oba klucze publiczne, podstawia
    swoje i szuka takiego, przy którym cyfry po obu stronach są równe."""

    def stare_cyfry(klucz_u: bytes, klucz_k: bytes) -> int:
        return int.from_bytes(hashlib.sha256(klucz_u + klucz_k).digest()[:8], "big") % 10_000

    urzadzenie, komputer, dla_urzadzenia = os.urandom(65), os.urandom(65), os.urandom(65)
    cel = stare_cyfry(urzadzenie, dla_urzadzenia)
    # Klucz podstawiony komputerowi można dobierać do skutku: skrót tak samo „zobowiązuje” do każdego z nich.
    assert any(stare_cyfry(os.urandom(65), komputer) == cel for _ in range(200_000))

    # Nowy sposób: cyfry zależą od wartości komputera, której pośrednik nie zna, gdy musi się zobowiązać, a urządzenie
    # dostaje wartość „komputera”, zanim odsłoni swoją. Po obu stronach zostaje mu jedna próba na prośbę.
    trafien, prob = 0, 1500
    k, ch = p.nowy_klucz(), p.nowy_klucz()
    nasz, g = gosc()
    m_k, m_ch = p.nowy_klucz(), p.nowy_klucz()
    m_nasz, m_g = gosc()
    for _ in range(prob):
        los_u, los_k, m_los_u, m_los_k = (os.urandom(32) for _ in range(4))
        u_urzadzenia = p.uzgodnij_na_urzadzeniu(NR, ID, g, los_u, m_los_k, nasz, p.publiczny(m_k), p.publiczny(m_ch))
        u_komputera = p.uzgodnij_na_komputerze(NR, ID, m_g, m_los_u, los_k, k, ch)
        trafien += u_urzadzenia.cyfry == u_komputera.cyfry
    assert trafien <= 4  # średnio 0,15


def test_zobowiazanie_obejmuje_wszystko():
    k, (_, g) = p.publiczny(p.nowy_klucz()), gosc()
    los = os.urandom(32)
    wzor = p.zobowiazanie(NR, ID, k, g, los)
    inne = [
        p.zobowiazanie("c" * 32, ID, k, g, los),
        p.zobowiazanie(NR, "c" * 32, k, g, los),
        p.zobowiazanie(NR, ID, p.publiczny(p.nowy_klucz()), g, los),
        p.zobowiazanie(NR, ID, k, p.Gosc(g.chwilowy, g.podpis, "inna nazwa"), los),
        p.zobowiazanie(NR, ID, k, p.Gosc(g.chwilowy, k, g.nazwa), los),
        p.zobowiazanie(NR, ID, k, g, os.urandom(32)),
    ]
    assert wzor not in inne and len(set(inne)) == len(inne)
    assert p.rama("ab", "c") != p.rama("a", "bc")


def test_sesja_z_kodu_wymaga_sekretu_i_klucza_komputera():
    sekret, pokoj = os.urandom(32), "d" * 32
    komputer, chwilowy, (nasz, g) = p.nowy_klucz(), p.nowy_klucz(), gosc()
    s = p.sesja_kodu(sekret, pokoj, g, komputer, chwilowy)
    k, ch = p.publiczny(komputer), p.publiczny(chwilowy)
    assert s == p.sesja_kodu_urzadzenia(sekret, pokoj, g, nasz, k, ch)
    assert s != p.sesja_kodu_urzadzenia(os.urandom(32), pokoj, g, nasz, k, ch)
    assert s != p.sesja_kodu(sekret, pokoj, g, p.nowy_klucz(), chwilowy)


def test_szyfrogram_nie_wraca_jako_odpowiedz():
    klucz = os.urandom(32)
    x = p.zamknij(klucz, p.DO_KOMPUTERA, {"a": 1})
    assert p.otworz(klucz, p.DO_KOMPUTERA, x) == {"a": 1}
    for k, kierunek in ((klucz, p.DO_URZADZENIA), (os.urandom(32), p.DO_KOMPUTERA)):
        with pytest.raises(p.Zle):
            p.otworz(k, kierunek, x)


@pytest.mark.parametrize("zle", [None, 5, "", "ab+/", "A" * 87, p.b64(b"\x04" + bytes(64)), p.b64(bytes(65))])
def test_zly_klucz_urzadzenia_odpada(zle):
    with pytest.raises(p.Zle):
        p.Gosc.z({"klucz": zle, "podpis": p.b64(p.publiczny(p.nowy_klucz())), "nazwa": "x"})


def test_podpis_decyzji():
    k = p.nowy_klucz()
    tekst = p.podpisz(k, {"co": "odlacz", "nazwa": "żółw"})
    assert len(tekst) <= 4000 and all(c.isalnum() or c in "_.~-" for c in tekst)  # przez konto przejdzie bez zmian
    d, tresc, podpis = p.przeczytaj_decyzje(tekst)
    assert d["nazwa"] == "żółw" and p.podpis_pasuje(p.publiczny(k), tresc, podpis)
    assert not p.podpis_pasuje(p.publiczny(p.nowy_klucz()), tresc, podpis)
    inna = p.b64(json.dumps({**d, "co": "wpusc"}).encode())
    assert not p.podpis_pasuje(p.publiczny(k), inna, podpis)
    assert not p.podpis_pasuje(p.publiczny(k), tresc, bytes(64))
    for zle in (None, "", "1.a", "2." + tekst[2:], tekst + "A", "1.W10." + tekst.rsplit(".", 1)[1]):
        with pytest.raises(p.Zle):
            p.przeczytaj_decyzje(zle)


def test_te_same_wartosci_co_w_przegladarce():
    """Druga połowa tego testu jest w web/aplikacja/testy/noweUrzadzenie.test.ts."""
    plik = Path(__file__).parents[1] / "web/aplikacja/testy/urzadzeniaWektory.json"
    w = json.loads(plik.read_text(encoding="utf-8"))
    kom, urz, c, kod = w["komputer"], w["urzadzenie"], w["cyfry"], w["kod"]
    k, ch, g = p.z_prywatnego(kom["prywatny"]), p.z_prywatnego(kom["chwilowy_prywatny"]), p.Gosc.z(urz)
    los_u, los_k = p.z_b64(c["los_urzadzenia"], 32), p.z_b64(c["los_komputera"], 32)
    assert p.b64(p.zobowiazanie(c["nr"], kom["id"], p.publiczny(k), g, los_u)) == c["zobowiazanie"]
    u = p.uzgodnij_na_komputerze(c["nr"], kom["id"], g, los_u, los_k, k, ch)
    assert (p.b64(u.sesja), u.cyfry) == (c["sesja"], c["cyfry"])
    sekret = p.z_b64(kod["sekret"], 32)
    assert p.b64(p.klucz_kodu(sekret, kod["pokoj"])) == kod["klucz"]
    assert p.b64(p.sesja_kodu(sekret, kod["pokoj"], g, k, ch)) == kod["sesja"]
