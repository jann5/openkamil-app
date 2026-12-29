"""Sieć lokalna i inne porty dla komputera Kamila: tylko po kliknięciu właściciela, nigdy metadane chmury ani porty
samego Kamila (raport kagańców, punkt 18)."""

import http.client
import socket
import ssl
import sys
import threading
import time

import pytest

from openkamil import komputer, narzedzia, szkice
from openkamil import komputer_siec as ks
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie

from .test_klucz_w_programie import _certyfikat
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


# --- cofnięcie zgody w trakcie i port bazy ----------------------------------------------------------------------------
@pytest.fixture
def echo():
    """Usługa, która trzyma połączenie i odsyła, co dostanie: tak działają bazy, konsole i strumienie."""
    s = socket.create_server(("127.0.0.1", 0))

    def obsluz(c):
        with c:
            while dane := c.recv(1024):
                c.sendall(dane)

    def petla():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            threading.Thread(target=obsluz, args=(c,), daemon=True).start()

    threading.Thread(target=petla, daemon=True).start()
    yield s.getsockname()[1]
    s.close()


def _tunel(p, adres):
    s = socket.create_connection(("127.0.0.1", p.port), 5)
    s.settimeout(5)
    s.sendall(f"CONNECT {adres} HTTP/1.1\r\nHost: {adres}\r\n\r\n".encode())
    odp = s.recv(4096)
    if b" 200 " in odp.split(b"\r\n", 1)[0]:
        return s
    s.close()
    return odp.decode()


def _odbija(s, dane=b"ping"):
    try:
        s.sendall(dane)
        return s.recv(1024) == dane
    except OSError:
        return False


@pytest.mark.parametrize(
    ("host", "zgoda", "publiczny"),
    [
        ("localhost", "localhost:{p}", False),
        ("nas.local", "nas.local:{p}", False),
        ("nas.local", "nas.local:*", False),
        ("dane.example.com", "publiczny dane.example.com:{p}", True),
    ],
)
def test_cofnieta_zgoda_zamyka_otwarte_i_nie_wpuszcza_nowych(monkeypatch, echo, host, zgoda, publiczny):
    # Usługa stoi na tym komputerze, więc udajemy, że nazwy z sieci i z internetu prowadzą dalej.
    if host != "localhost":
        monkeypatch.setattr(ks, "lokalny", lambda _: False)
    zgody = {zgoda.format(p=echo)}
    with ks.Posrednik(rozwiaz=_na("127.0.0.1"), czy_wolno=lambda _: publiczny, dozwolone=lambda: set(zgody)) as p:
        s = _tunel(p, f"{host}:{echo}")
        assert not isinstance(s, str) and _odbija(s)
        time.sleep(3 * ks.CO_ILE_ZGODY_S)
        assert _odbija(s), "ze zgodą połączenie ma trwać"
        zgody.clear()
        start = time.monotonic()
        assert s.recv(10) == b"" and time.monotonic() - start < 3
        assert not _odbija(s)
        s.close()
        assert isinstance(_tunel(p, f"{host}:{echo}"), str)
        assert f"{host}:{echo}: {ks.COFNIETA}" in p.odmowy


def test_cofniecie_przerywa_tez_wysylanie_do_kogos_kto_nie_odbiera():
    """Wątek połączenia stoi wtedy na wysyłaniu, a nie na czytaniu, i też ma się od razu skończyć."""
    zgody, cel = set(), socket.create_server(("127.0.0.1", 0))
    port = cel.getsockname()[1]
    zgody.add(f"localhost:{port}")
    with cel, ks.Posrednik(rozwiaz=_na("127.0.0.1"), dozwolone=lambda: set(zgody)) as p:
        s = _tunel(p, f"localhost:{port}")
        s.settimeout(0.5)
        with pytest.raises(TimeoutError):
            while True:
                s.sendall(b"x" * 65536)
        zgody.clear()
        s.settimeout(5)
        start = time.monotonic()
        with pytest.raises(OSError) as e:  # noqa: PT011
            while True:
                s.sendall(b"x" * 65536)
        assert not isinstance(e.value, TimeoutError) and time.monotonic() - start < 3
        s.close()


def test_cofniecie_nie_rusza_tego_co_dalej_wolno(monkeypatch, echo):
    monkeypatch.setattr(ks, "lokalny", lambda _: False)
    zgody = {f"nas.local:{echo}", "nas.local:*", f"strona.example:{echo}"}
    # Zwykłe strony (publiczny adres i zwykły port) nie stoją na żadnej zgodzie, nawet gdy ktoś ją kiedyś dał.
    with (
        ks.Posrednik(rozwiaz=_na("127.0.0.1"), czy_wolno=lambda _: False, dozwolone=lambda: set(zgody)) as p,
        ks.Posrednik(
            rozwiaz=_na("127.0.0.1"), czy_wolno=lambda _: True, porty=frozenset({echo}), dozwolone=lambda: set(zgody)
        ) as www,
    ):
        nas, strona = _tunel(p, f"nas.local:{echo}"), _tunel(www, f"strona.example:{echo}")
        zgody.clear()
        zgody.add("nas.local:*")  # została zgoda na całe urządzenie
        time.sleep(3 * ks.CO_ILE_ZGODY_S)
        assert _odbija(nas) and _odbija(strona) and not p.odmowy and not www.odmowy
        nas.close()
        strona.close()


def test_zgoda_cofnieta_w_trakcie_laczenia(echo):
    odczyty = iter([{f"localhost:{echo}"}])
    with ks.Posrednik(rozwiaz=_na("127.0.0.1"), dozwolone=lambda: next(odczyty, set())) as p:
        odp = _tunel(p, f"localhost:{echo}")
        assert isinstance(odp, str) and ks.COFNIETA in odp and not p._za_zgoda


def test_nieczytelne_zgody_to_brak_zgody(echo):
    zgody = [{f"localhost:{echo}"}]
    with ks.Posrednik(rozwiaz=_na("127.0.0.1"), dozwolone=lambda: zgody[0]) as p:
        s = _tunel(p, f"localhost:{echo}")
        assert _odbija(s)
        zgody.clear()  # odczyt rzuca teraz błąd
        assert s.recv(10) == b""
        s.close()


def _koniec_odczytu(czytaj):
    """Odczyt po cofnięciu zgody kończy się zaraz i bez danych: Mac i Linux oddają pusty, Windows błąd zamknięcia."""
    start = time.monotonic()
    try:
        dane = czytaj()
    except TimeoutError:
        return False
    except OSError:
        dane = b""
    return dane == b"" and time.monotonic() - start < 3


@pytest.fixture(params=["ten system", "shutdown nie budzi"])
def budzenie(request, monkeypatch):
    """Drugi wariant to Windows: `shutdown` nie budzi odczytu, który czeka, dopóki druga strona się nie rozłączy."""
    if request.param != "ten system":
        monkeypatch.setattr(ks, "KROK_S", 0.1)
        monkeypatch.setattr(socket.socket, "shutdown", lambda *_: None, raising=False)


@pytest.fixture
def milczek():
    """Usługa, która po końcu połączenia sama się nie rozłącza: oddaje przyjęte gniazdo testowi."""
    with socket.create_server(("127.0.0.1", 0)) as s:
        s.settimeout(5)
        yield s


def test_cofniecie_nie_czeka_az_druga_strona_sie_rozlaczy(budzenie, milczek):
    port = milczek.getsockname()[1]
    zgody = {f"localhost:{port}"}
    with ks.Posrednik(rozwiaz=_na("127.0.0.1"), dozwolone=lambda: set(zgody)) as p:
        s = _tunel(p, f"localhost:{port}")
        usluga, _ = milczek.accept()
        with s, usluga:
            s.sendall(b"ping")
            assert usluga.recv(10) == b"ping"
            zgody.clear()
            assert _koniec_odczytu(lambda: s.recv(10)), "program ma od razu dostać koniec"
            assert not _odbija(s)
            koniec = time.monotonic() + 3
            while (p._cofniete or p._otwarte) and time.monotonic() < koniec:
                time.sleep(0.01)
            assert not p._cofniete and not p._otwarte


@pytest.mark.parametrize("tls", [False, True], ids=["zwykłe", "szyfrowane"])
@pytest.mark.parametrize("cofnij", [False, True], ids=["zgoda trwa", "cofnięta"])
def test_odpowiedz_uslugi_z_kluczem(budzenie, milczek, tmp_path, tls, cofnij):
    """Ta sama droga, którą idzie zapytanie z kluczem: wolna odpowiedź dochodzi cała, a po cofnięciu urywa się zaraz."""
    port = milczek.getsockname()[1]
    zgody, dalej = {f"localhost:{port}"}, threading.Event()
    if tls:
        pem = _certyfikat(tmp_path)
        serwerowy, kliencki = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER), ssl.create_default_context(cafile=str(pem))
        serwerowy.load_cert_chain(pem)

    def usluga():
        c, _ = milczek.accept()
        c = serwerowy.wrap_socket(c, server_side=True) if tls else c
        with c:
            c.recv(4096)
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\nConnection: close\r\n\r\npocz")
            if cofnij:
                dalej.wait(20)
                return
            time.sleep(0.5)  # kilka kroków czekania bez danych
            c.sendall(b"koniec")

    t = threading.Thread(target=usluga, daemon=True)
    t.start()
    with ks.Posrednik(rozwiaz=_na("127.0.0.1"), dozwolone=lambda: set(zgody)) as p:
        s, _ = p._polacz("localhost", port, "https")
        if tls:
            s = p._otwarte_gniazdo(kliencki.wrap_socket(s, server_hostname="sklep.example"), zamiast=s)
        polaczenie = http.client.HTTPConnection("localhost", port)
        polaczenie.sock = p.do_czytania(s)
        polaczenie.request("GET", "/")
        r = polaczenie.getresponse()
        assert r.read1(4) == b"pocz"
        if cofnij:
            zgody.clear()
            assert _koniec_odczytu(lambda: r.read1(10)) and p.odmowy
        else:
            assert r.read() == b"koniec"
        dalej.set()
        s.close()
        p._zapomnij(s)
        assert not p._za_zgoda and not p._otwarte and not p._cofniete
    t.join(5)


def test_dlugi_brak_ruchu_dalej_konczy_polaczenie(budzenie, milczek):
    port = milczek.getsockname()[1]
    zgoda = frozenset({f"localhost:{port}"})
    with ks.Posrednik(rozwiaz=_na("127.0.0.1"), dozwolone=zgoda, bez_ruchu_s=0.4) as p:
        s = _tunel(p, f"localhost:{port}")
        assert _koniec_odczytu(lambda: s.recv(10))
        s.close()
        s, _ = p._polacz("localhost", port, "https")
        with s, pytest.raises(TimeoutError):
            p._czytaj(s, 10)


def test_szyfrowane_polaczenie_z_kluczem_tez_sie_zamyka():
    """Połączenie z kluczem zmienia się po drodze w szyfrowane: zgoda idzie za nim, a nie zostaje przy starym."""
    cel = socket.create_server(("127.0.0.1", 0))
    port = cel.getsockname()[1]
    zgody = {f"localhost:{port}"}
    with cel, ks.Posrednik(rozwiaz=_na("127.0.0.1"), dozwolone=lambda: set(zgody)) as p:
        s, _ = p._polacz("localhost", port, "https")
        usluga, _ = cel.accept()
        usluga.settimeout(3)
        nowe = p._otwarte_gniazdo(socket.socket(fileno=s.detach()), zamiast=s)
        nowe.sendall(b"ping")
        assert usluga.recv(10) == b"ping" and list(p._za_zgoda) == [nowe] and s not in p._otwarte
        zgody.clear()
        assert usluga.recv(10) == b"", "usługa po drugiej stronie ma dostać koniec połączenia"
        assert _koniec_odczytu(lambda: p._czytaj(nowe, 10))
        with pytest.raises(BrokenPipeError):
            nowe.sendall(b"x")
        nowe.close()
        usluga.close()
        p._zapomnij(nowe)
        assert not p._za_zgoda and not p._otwarte


@pytest.mark.parametrize(
    ("baza", "porty"),
    [
        ("postgresql+psycopg://k:x@localhost:6543/k", {6543}),
        ("postgresql+psycopg://k:x@127.0.0.1/k", {5432}),
        ("postgresql+psycopg://k:x@[::1]:6543/k", {6543}),
        ("postgresql+psycopg:///k", {5432}),
        ("postgresql+psycopg://k:x@/k?host=/var/run/postgresql&port=6543", {6543}),
        ("postgresql+psycopg://k:x@/k?host=baza.firma.pl,localhost&port=5433,6543", {5433, 6543}),
        ("postgresql+psycopg://k:x@baza.firma.pl:6543/k", set()),
        ("sqlite:////dane/openkamil.db", set()),
        (None, set()),
    ],
)
def test_port_bazy_kamila_jest_jego_portem(monkeypatch, baza, porty):
    monkeypatch.setattr(komputer.ustawienia(), "baza_url", baza)
    assert komputer._porty_bazy() == porty and porty <= komputer.chronione()


def test_port_bazy_nie_dostanie_zgody(monkeypatch):
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    token, praca = narzedzia.otworz(GDZIE)
    monkeypatch.setattr(komputer.ustawienia(), "baza_url", "postgresql+psycopg://k:x@localhost:6543/k")
    try:
        wynik, blad = _call(praca, "powloka_zezwol_adres", **{"adres": "localhost:6543", "po_co": "x"})
        assert blad and "sam Kamil" in wynik
    finally:
        narzedzia.zamknij(token)


def test_cofniecie_dziala_w_programie_ktory_juz_pracuje(serwer, monkeypatch):  # noqa: F811
    """Całość w prawdziwej piaskownicy: program łączy się co chwilę, człowiek cofa zgodę w połowie. Potem baza Kamila."""
    if not komputer.dostepny() or not komputer.siec_lokalna():
        pytest.skip("na tym komputerze nie ma piaskownicy albo sieci lokalnej")
    migruj()
    folder, adres = komputer.katalog(GDZIE.zespol), f"localhost:{serwer}"
    program = (
        "import time, urllib.request as u\n"
        "for i in range(12):\n"
        f"    try: print(u.urlopen('http://{adres}/', timeout=5).read().decode(), flush=True)\n"
        "    except OSError as e: print('NIE', flush=True)\n"
        "    time.sleep(0.5)\n"
    )
    komputer.dodaj_adres(folder, adres)
    wynik = {}
    t = threading.Thread(target=lambda: wynik.update(w=komputer.uruchom(program, folder)))
    prawdziwe, polaczyl = ks.Posrednik._polacz, threading.Event()

    def polacz(self, *a):
        r = prawdziwe(self, *a)
        polaczyl.set()
        return r

    monkeypatch.setattr(ks.Posrednik, "_polacz", polacz)
    try:
        t.start()
        assert polaczyl.wait(30)
        komputer.cofnij_adres(folder, adres)
        t.join(60)
        linie = [x for x in wynik["w"].wyjscie.splitlines() if x]
        assert linie.count("NIE") >= 9 and set(linie[-9:]) == {"NIE"}, linie
        monkeypatch.setattr(komputer.ustawienia(), "baza_url", f"postgresql+psycopg://k:x@localhost:{serwer}/k")
        komputer.dodaj_adres(folder, adres)
        w = komputer.uruchom(program.replace("range(12)", "range(1)"), folder)
        assert "NIE" in w.wyjscie and any("samego Kamila" in o for o in w.odmowy), (w.wyjscie, w.odmowy)
    finally:
        komputer.cofnij_adres(folder, adres)
