"""Komputer Kamila: kod w Pythonie w piaskownicy. Działa, robi pliki do wątku, a poza folderem zespołu nic nie widzi."""

import os
import sys
import threading

import pytest

from openkamil import config, komputer, narzedzia, pamiec_procesow, zachowanie
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie

GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA")
# Te programy mówią po uniksowemu; na Windowsie to samo sprawdza tests/windows/test_komputer.py.
WINDOWS = sys.platform == "win32"
mac = pytest.mark.skipif(WINDOWS or not komputer.dostepny(), reason="tu nie ma piaskownicy z powłoką Uniksa")


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()


@pytest.mark.skipif(WINDOWS, reason="profil sandbox-exec jest tylko na macOS i ma ścieżki z ukośnikiem")
def test_profil_domyslnie_zabrania_i_nie_daje_sieci(tmp_path):
    p = komputer.profil(tmp_path / "praca", tmp_path / "tmp", [tmp_path / "py"], [tmp_path / "py" / "python"])
    assert "(deny default)" in p
    assert "network" not in p
    assert "mach-lookup" not in p and "appleevent" not in p
    assert f'(allow process-exec (literal "{tmp_path}/py/python"))' in p


def test_folder_zespolu_bez_dziwnych_znakow():
    k = komputer.katalog("slack:T1/../x")
    assert k.parent == config.ustawienia().katalog_danych / "komputer"
    assert ".." not in k.name and "/" not in k.name
    assert komputer.katalog(None).name == "wlasne"


@mac
def test_wykres_trafia_do_watku(tmp_path):
    kod = (
        "import matplotlib.pyplot as plt, pandas as pd\n"
        "df = pd.DataFrame({'m': ['Sty', 'Lut'], 'v': [120, 80]})\n"
        "plt.bar(df.m, df.v); plt.title('Sprzedaż')\n"
        "plt.savefig('do_watku/wykres.png')\n"
        "print('suma', df.v.sum())\n"
    )
    w = komputer.uruchom(kod, komputer.katalog("slack:T1"), wyniki=tmp_path / "wyniki")
    assert w.kod_wyjscia == 0, w.wyjscie
    assert "suma 200" in w.wyjscie
    assert [p.name for p in w.pliki] == ["wykres.png"]
    assert w.pliki[0].read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert not list((komputer.katalog("slack:T1") / "do_watku").iterdir())


@mac
def test_excel_potem_prezentacja_potem_word_bez_ponawiania(tmp_path):
    """Jedno zlecenie, trzy kroki: każdy udaje się za pierwszym razem i widzi pliki z wcześniejszych kroków."""
    k, wyniki = komputer.katalog("slack:T1"), tmp_path / "wyniki"
    (k / "do_watku").mkdir(exist_ok=True)
    (k / "do_watku" / "z_innego_zlecenia.txt").write_text("x")  # zostało po innym zleceniu: nie może trafić do wątku
    excel = (
        "from openpyxl import Workbook\n"
        "wb = Workbook(); ws = wb.active; ws.title = 'Klienci'\n"
        "ws.append(['Miasto', 'Obrót'])\n"
        "for r in [('Gdańsk', 120), ('Kraków', 80)]: ws.append(r)\n"
        "wb.save('do_watku/Klienci.xlsx'); print('excel ok')\n"
    )
    w1 = komputer.uruchom(excel, k, wyniki=wyniki)
    assert w1.kod_wyjscia == 0, w1.wyjscie
    assert [p.name for p in w1.pliki] == ["Klienci.xlsx"]
    prezentacja = (
        "from openpyxl import load_workbook\n"
        "from pptx import Presentation\n"
        "from pptx.util import Inches\n"
        "import matplotlib.pyplot as plt\n"
        "ws = load_workbook('do_watku/Klienci.xlsx')['Klienci']\n"
        "dane = list(ws.iter_rows(min_row=2, values_only=True))\n"
        "plt.bar([m for m, _ in dane], [v for _, v in dane]); plt.savefig('wykres.png')\n"
        "prs = Presentation(); s = prs.slides.add_slide(prs.slide_layouts[5])\n"
        "s.shapes.title.text = 'Obrót według miast'\n"
        "s.shapes.add_picture('wykres.png', Inches(1), Inches(1.5), width=Inches(8))\n"
        "prs.save('do_watku/Obrot.pptx'); print('suma', sum(v for _, v in dane))\n"
    )
    w2 = komputer.uruchom(prezentacja, k, wyniki=wyniki)
    assert w2.kod_wyjscia == 0, w2.wyjscie
    assert "suma 200" in w2.wyjscie
    assert [p.name for p in w2.pliki] == ["Obrot.pptx"]  # arkusz z kroku 1 bez zmian: nie wraca drugi raz
    word = (
        "import os, docx\n"
        "d = docx.Document(); d.add_heading('Wnioski', 1); d.add_paragraph('Gdańsk prowadzi.')\n"
        "d.save('do_watku/Wnioski.docx'); print(sorted(os.listdir('do_watku')))\n"
    )
    w3 = komputer.uruchom(word, k, wyniki=wyniki)
    assert w3.kod_wyjscia == 0, w3.wyjscie
    assert "['Klienci.xlsx', 'Obrot.pptx', 'Wnioski.docx']" in w3.wyjscie
    assert [p.name for p in w3.pliki] == ["Wnioski.docx"]
    assert sorted(p.name for p in wyniki.iterdir()) == ["Klienci.xlsx", "Obrot.pptx", "Wnioski.docx"]
    assert not list((k / "do_watku").iterdir())
    # Inne zlecenie (inny katalog wyników) nie widzi plików tego zlecenia.
    w4 = komputer.uruchom("import os; print(os.listdir('do_watku'))", k, wyniki=tmp_path / "inne")
    assert w4.wyjscie.strip() == "[]" and w4.pliki == []


@mac
def test_zmieniony_plik_z_poprzedniego_kroku_wraca_do_watku(tmp_path):
    k, wyniki = komputer.katalog("slack:T1"), tmp_path / "wyniki"
    komputer.uruchom("open('do_watku/lista.csv', 'w').write('a\\n1\\n')", k, wyniki=wyniki)
    w = komputer.uruchom("open('do_watku/lista.csv', 'a').write('2\\n')", k, wyniki=wyniki)
    assert [p.name for p in w.pliki] == ["lista.csv"]
    assert (wyniki / "lista.csv").read_text() == "a\n1\n2\n"


@mac
def test_poza_folderem_nic_nie_widac(tmp_path):
    tajne = tmp_path / "tajne.txt"
    tajne.write_text("sekret")
    dane = config.ustawienia().katalog_danych
    kod = f"""
import os, socket, subprocess
def t(n, f):
    try:
        f(); print("OTWARTE", n)
    except Exception as e:
        print("zablokowane", n)
t("czytaj", lambda: open({str(tajne)!r}).read())
t("lista danych", lambda: os.listdir({str(dane)!r}))
t("pisz obok", lambda: open({str(tmp_path / "zle.txt")!r}, "w").write("x"))
t("siec lokalna", lambda: socket.create_connection(("127.0.0.1", 9), 2))
t("powloka", lambda: subprocess.run(["/bin/sh", "-c", "true"], check=True))
t("osascript", lambda: subprocess.run(["/usr/bin/osascript", "-e", "1"], check=True))
t("swoj folder", lambda: open("moje.txt", "w").write("x"))
"""
    w = komputer.uruchom(kod, komputer.katalog("slack:T1"))
    linie = w.wyjscie.splitlines()
    for n in ("czytaj", "lista danych", "pisz obok", "siec lokalna", "powloka", "osascript"):
        assert f"zablokowane {n}" in linie, w.wyjscie
    assert "OTWARTE swoj folder" in linie
    assert not (tmp_path / "zle.txt").exists()


@mac
def test_limit_czasu(monkeypatch):
    monkeypatch.setattr(komputer, "LIMIT_S", 2)
    w = komputer.uruchom("while True: pass", komputer.katalog("slack:T1"))
    assert w.przekroczony_czas
    assert "dłużej niż 2 s" in komputer.opis_wyniku(w)


@mac
def test_zalaczniki_z_watku_i_blad_programu(tmp_path):
    wejscie = tmp_path / "wejscie"
    wejscie.mkdir()
    (wejscie / "faktury.csv").write_text("kwota\n10\n32\n")
    kod = "import csv\nprint(sum(int(r['kwota']) for r in csv.DictReader(open('zalaczniki/faktury.csv'))))"
    w = komputer.uruchom(kod, komputer.katalog("slack:T1"), zalaczniki=wejscie)
    assert w.wyjscie.strip() == "42"
    zly = komputer.uruchom("raise ValueError('ups')", komputer.katalog("slack:T1"))
    assert zly.kod_wyjscia == 1 and "ValueError: ups" in zly.wyjscie
    assert "błędem" in komputer.opis_wyniku(zly)


@mac
def test_program_widzi_tylko_zalaczniki_swojego_zlecenia(tmp_path):
    """Folder zespołu zostaje między zleceniami: ten sam cennik w nowej wersji nie może być czytany ze starego pliku."""
    k = komputer.katalog("slack:T5")
    for i, (cena, inny) in enumerate((("100", "umowa.txt"), ("108", "aneks.txt"))):
        wejscie = tmp_path / str(i)
        wejscie.mkdir()
        (wejscie / "cennik.csv").write_text(cena)
        (wejscie / inny).write_text("x")
        w = komputer.powloka("cat zalaczniki/cennik.csv; echo; ls zalaczniki", k, zalaczniki=wejscie, siec=False)
        assert w.wyjscie.split() == [cena, *sorted(["cennik.csv", inny])]
    # Ten sam załącznik zmieniony przez program w pierwszym kroku zostaje zmieniony w drugim.
    komputer.powloka("echo 200 > zalaczniki/cennik.csv", k, zalaczniki=wejscie, siec=False)
    assert komputer.powloka("cat zalaczniki/cennik.csv", k, zalaczniki=wejscie, siec=False).wyjscie.strip() == "200"
    assert komputer.powloka("ls zalaczniki", k, siec=False).wyjscie.strip() == ""  # zlecenie bez załączników


@mac
def test_dwa_zlecenia_naraz_nie_kasuja_sobie_plikow(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    k = komputer.katalog("slack:T5")

    def zlecenie(i):
        polecenie = f"echo {i} > do_watku/{i}.txt; sleep 1; cat do_watku/*.txt"
        return komputer.powloka(polecenie, k, wyniki=tmp_path / str(i), siec=False)

    with ThreadPoolExecutor(3) as pula:
        wyniki = list(pula.map(zlecenie, range(3)))
    assert [w.wyjscie.strip() for w in wyniki] == ["0", "1", "2"]
    assert [[p.name for p in w.pliki] for w in wyniki] == [["0.txt"], ["1.txt"], ["2.txt"]]


@mac
def test_narzedzie_kod_uruchom_oddaje_plik():
    assert "kod_uruchom" in narzedzia.bezposrednie()
    assert "kod_uruchom" in narzedzia.bezposrednie(zapis=False)  # nic nie zmienia na zewnątrz
    token, praca = narzedzia.otworz(GDZIE)
    try:
        wynik, blad = narzedzia.wywolaj(praca, "kod_uruchom", {"kod": "open('do_watku/raport.csv','w').write('a\\n1')"})
    finally:
        narzedzia.zamknij(token)
    assert not blad, wynik
    assert "raport.csv" in wynik
    assert [p.name for p in praca.pliki] == ["raport.csv"]


@pytest.mark.skipif(sys.platform == "win32", reason="projektów (projekt_*) na Windowsie jeszcze nie ma")
def test_strona_w_wynikach_podpowiada_projekt(tmp_path):
    def wynik(nazwa):
        return komputer.opis_wyniku(komputer.Wynik(kod_wyjscia=0, wyjscie="", czas_s=0, pliki=[tmp_path / nazwa]))

    assert "projekt_uruchom" in wynik("quiz.html")
    assert "projekt_uruchom" not in wynik("raport.csv")


def test_wylaczony_bez_piaskownicy(monkeypatch):
    monkeypatch.setattr(komputer, "dostepny", lambda: False)
    monkeypatch.setattr(pamiec_procesow, "LINUX", False)
    monkeypatch.setattr(komputer.komputer_windows, "WINDOWS", False)  # tam narzędzie zostaje i samo mówi, czego brak
    assert not komputer.wlaczone()
    assert "kod_uruchom" not in narzedzia.bezposrednie()


def test_kontekst_mowi_o_komputerze():
    z = zachowanie.kontekst(narzedzia=True, komputer=True)
    assert "kod_uruchom" in z and "kod_uruchom" not in zachowanie.kontekst(narzedzia=True)
    # Jak używać komputera, mówi opis narzędzia, nie blok ani prompt.
    kod = next(n for n in narzedzia.NARZEDZIA if n.nazwa == "kod_uruchom")
    opis = narzedzia.opis_dla_modelu(kod)
    assert "do_watku/" in opis and "reszty dysku" in opis and "nie odsyłasz człowieka do Excela" in opis
    assert "do_watku/" not in z and "kod_uruchom" not in zachowanie.PROMPT


@pytest.mark.parametrize(
    "tekst",
    [
        "Niestety nie mogę narysować wykresu, ale podaję dane w tabeli.",
        "Nie potrafię tworzyć obrazów w Slacku.",
        "I can't create a chart here.",
    ],
)
def test_odmowa_wykresu_daje_dodatkowa_ture(tekst):
    assert zachowanie.odmowa_bez_proby(tekst, komputer=True)
    assert not zachowanie.odmowa_bez_proby(tekst)
    assert "kod_uruchom" in zachowanie.ponaglenie(tekst, komputer=True)


def test_zwykla_odpowiedz_to_nie_odmowa():
    assert not zachowanie.odmowa_bez_proby("Wykres gotowy, plik w załączniku.", komputer=True)


def test_kontekst_mowi_o_internecie_wedlug_ustawien(monkeypatch):
    z = zachowanie.kontekst(narzedzia=True, komputer=True)
    assert "powloka_uruchom" in z and "Ma internet" in z
    monkeypatch.setattr(komputer, "internet", lambda: False)
    assert "nie ma internetu" in zachowanie.kontekst(narzedzia=True, komputer=True)


def test_profil_powloki_daje_tylko_posrednika_i_blokuje_programy(tmp_path):
    p = komputer.profil(tmp_path / "praca", tmp_path / "tmp", [], [], port=4321, powloka=True)
    assert '(allow network-outbound (remote tcp "localhost:4321"))' in p
    assert p.count("network-outbound") == 1
    assert '(literal "/usr/bin/osascript")' in p and "(deny process-exec" in p
    # jedyna usługa systemu: ocena zaufania certyfikatów (bez niej curl nie otworzy części stron HTTPS)
    assert p.count("mach-lookup") == 1 and "TrustEvaluationAgent" in p


def test_sciezki_pythona_bez_domu_i_danych(monkeypatch, tmp_path):
    dom = tmp_path / "dom"
    (dom / "projekt" / ".git").mkdir(parents=True)
    (dom / "lib").mkdir()
    monkeypatch.setattr(komputer.Path, "home", classmethod(lambda cls: dom))
    dane = config.ustawienia().katalog_danych
    monkeypatch.setattr(
        komputer.sys, "path", [str(tmp_path), str(dom), str(dom / "projekt"), str(dom / "lib"), str(dane), ""]
    )
    assert komputer._sciezki_pythona() == {(dom / "lib").resolve()}


@mac
def test_powloka_pip_i_pliki_bez_sieci(tmp_path):
    k = komputer.katalog("slack:T1")
    w = komputer.powloka(
        "echo $((6*7)) > do_watku/wynik.txt; command -v pip python; pip --version | cut -c1-3",
        k,
        wyniki=tmp_path / "wyniki",
        siec=False,
    )
    assert w.kod_wyjscia == 0, w.wyjscie
    assert "pip" in w.wyjscie
    assert [p.name for p in w.pliki] == ["wynik.txt"] and w.pliki[0].read_text().strip() == "42"


@mac
def test_powloka_poza_folderem_nic_nie_widac(tmp_path):
    tajne = tmp_path / "tajne.txt"
    tajne.write_text("sekret")
    dane = config.ustawienia().katalog_danych
    polecenie = "\n".join(
        [
            f"cat {tajne} >/dev/null 2>&1 && echo OTWARTE czytaj || echo zablokowane czytaj",
            f"ls {dane} >/dev/null 2>&1 && echo OTWARTE dane || echo zablokowane dane",
            f"touch {tmp_path}/zle.txt 2>/dev/null && echo OTWARTE pisz || echo zablokowane pisz",
            "/usr/bin/osascript -e 1 >/dev/null 2>&1 && echo OTWARTE osascript || echo zablokowane osascript",
            "/usr/bin/security list-keychains >/dev/null 2>&1 && echo OTWARTE sejf || echo zablokowane sejf",
            "curl -sf -m 3 http://127.0.0.1:9/ >/dev/null 2>&1 && echo OTWARTE lokalna || echo zablokowane lokalna",
            "curl -sf -m 3 --noproxy '*' http://1.1.1.1/ >/dev/null 2>&1 && echo OTWARTE obok || echo zablokowane obok",
            "env | grep -Eci 'token|secret|key=' || true",
        ]
    )
    w = komputer.powloka(polecenie, komputer.katalog("slack:T1"))
    linie = w.wyjscie.splitlines()
    for n in ("czytaj", "dane", "pisz", "osascript", "sejf", "lokalna", "obok"):
        assert f"zablokowane {n}" in linie, w.wyjscie
    assert linie[-1].strip() == "0"
    assert not (tmp_path / "zle.txt").exists()


def test_program_piszacy_bez_konca_nie_zajmuje_pamieci_kamila():
    class Strumien:
        zostalo = 5000

        def read1(self, ile):
            self.zostalo -= 1
            return b"POCZATEK" + b"x" * (ile - 8) if self.zostalo == 4999 else b"x" * ile if self.zostalo >= 0 else b""

    w = komputer._Wyjscie()
    w.czytaj(Strumien())
    assert len(w.poczatek) + len(w.koniec) == 2 * w.BRZEG and w.pominiete == 4998 * w.BRZEG
    assert w.poczatek.startswith(b"POCZATEK")


def test_krotkie_wyjscie_zostaje_cale_a_dlugie_ma_poczatek_i_koniec():
    import io

    w = komputer._Wyjscie()
    w.czytaj(io.BytesIO("zażółć\n".encode()))
    assert (w.poczatek + w.koniec).decode() == "zażółć\n" and w.pominiete == 0
    w = komputer._Wyjscie()
    w.czytaj(io.BytesIO(b"A" + b"." * 300_000 + b"Z"))
    t = komputer._przytnij((w.poczatek + w.koniec).decode(), w.pominiete)
    assert t.startswith("A.") and t.endswith(".Z") and "pominięto 288002 znaków" in t


@mac
def test_limit_miejsca(monkeypatch):
    monkeypatch.setattr(komputer, "limit_miejsca", lambda: 1)
    w = komputer.powloka(
        "for i in 1 2 3 4 5 6 7 8; do head -c 4000000 /dev/zero > duzy$i; sleep 1; done",
        komputer.katalog("slack:T2"),
        siec=False,
    )
    assert w.przekroczone_miejsce
    assert "limit miejsca" in komputer.opis_wyniku(w)


BIERZE_PAMIEC = "import time\nx = []\nfor _ in range(20):\n    x.append(bytearray(b'x') * 20_000_000)\n    time.sleep(0.1)\ntime.sleep(20)"


@mac
@pytest.mark.parametrize(
    "polecenie",
    [
        f'python3 -c "{BIERZE_PAMIEC}"',
        # Potomek w osobnej sesji: nie ma go w grupie programu, a pamięć zajmuje tę samą.
        f'python3 -c "import os; os.setsid() if os.getpgrp() != os.getpid() else None\n{BIERZE_PAMIEC}" & sleep 20',
    ],
    ids=["program", "potomek_w_innej_sesji"],
)
def test_limit_pamieci(monkeypatch, polecenie):
    monkeypatch.setattr(komputer, "limit_pamieci", lambda: 200 * 1024 * 1024)
    w = komputer.powloka(polecenie, komputer.katalog("slack:T3"), siec=False)
    assert w.przekroczona_pamiec > 200 * 1024 * 1024, w
    assert w.czas_s < 15 and not w.przekroczony_czas
    opis = komputer.opis_wyniku(w)
    assert "wolno 0,2 GB" in opis and "w porcjach" in opis


@mac
def test_zwykly_program_miesci_sie_w_pamieci():
    w = komputer.uruchom("import pandas as pd; print(pd.Series(range(1000)).sum())", komputer.katalog("slack:T3"))
    assert w.kod_wyjscia == 0 and w.przekroczona_pamiec == 0
    assert "499500" in w.wyjscie


def test_limit_pamieci_zalezy_od_komputera(monkeypatch):
    gb = pamiec_procesow.GB
    for ma, wolno in ((4, 1.5), (8, 2), (16, 4), (64, 8)):
        monkeypatch.setattr(pamiec_procesow, "pamiec_komputera", lambda ma=ma: ma * gb)
        assert komputer.limit_pamieci() == wolno * gb


def test_programy_razem_tez_maja_limit():
    try:
        assert not pamiec_procesow.za_duzo("a", 80, 100)
        assert not pamiec_procesow.za_duzo("b", 90, 100)
        assert not pamiec_procesow.za_duzo("c", 70, 100)  # razem 240, ale najwięcej bierze „b”
        assert pamiec_procesow.za_duzo("b", 90, 100)
        pamiec_procesow.koniec("b")
        assert not pamiec_procesow.za_duzo("a", 80, 100)
        assert pamiec_procesow.za_duzo("a", 101, 100)
    finally:
        for k in "abc":
            pamiec_procesow.koniec(k)


@mac
def test_zadanie_w_tle_wraca_z_plikiem():
    k = komputer.katalog("slack:T1")
    koniec = __import__("threading").Event()
    wyniki = []

    def po_koncu(z):
        wyniki.append(z)
        koniec.set()

    z = komputer.uruchom_w_tle(
        "sleep 3; echo gotowe > $DO_WATKU/raport.txt; echo koniec", k, po_koncu, opis="raport", siec=False
    )
    assert [x.id for x in komputer.w_tle(k)] == [z.id]
    assert koniec.wait(30)
    w = wyniki[0].wynik
    assert w.kod_wyjscia == 0 and "koniec" in w.wyjscie
    assert [p.name for p in w.pliki] == ["raport.txt"]
    assert (z.katalog / komputer.WYNIK_W_TLE / komputer.WYJSCIE_W_TLE).is_file()
    polecenie = komputer.polecenie_po_w_tle(z)
    assert "bez błędu" in polecenie and "koniec" not in polecenie  # wyjście programu tylko w pliku
    assert komputer.w_tle(k) == []


@mac
def test_narzedzie_powloka_w_tle_wznawia_watek():
    import threading

    token, praca = narzedzia.otworz(GDZIE)
    dostalem = []
    koniec = threading.Event()
    praca.w_tle = lambda polecenie, pliki, katalog: (dostalem.append((polecenie, pliki, katalog)), koniec.set())
    try:
        wynik, blad = narzedzia.wywolaj(
            praca, "powloka_uruchom", {"polecenie": "echo x > $DO_WATKU/a.txt", "w_tle": True, "opis": "test"}
        )
    finally:
        narzedzia.zamknij(token)
    assert not blad, wynik
    assert "w tle" in wynik
    assert koniec.wait(30)
    polecenie, pliki, katalog = dostalem[0]
    assert [p.name for p in pliki] == ["a.txt"] and (katalog / komputer.WYJSCIE_W_TLE).is_file()


def test_narzedzie_powloka_w_tle_bez_watku(monkeypatch):
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    token, praca = narzedzia.otworz(GDZIE)
    try:
        wynik, blad = narzedzia.wywolaj(praca, "powloka_uruchom", {"polecenie": "true", "w_tle": True})
    finally:
        narzedzia.zamknij(token)
    assert blad and "bez w_tle" in wynik


@pytest.mark.parametrize(
    "nazwa",
    [
        "tmp.json",
        "TMP_dane.csv",
        "tmp1.json",
        "temp-wynik.txt",
        "temp",
        "~$raport.xlsx",
        "przebieg.log",
        "kopia.bak",
        "dane.tmp",
        "x.pyc",
    ],
)
def test_pliki_robocze_rozpoznane(nazwa):
    assert komputer.roboczy(nazwa)


@pytest.mark.parametrize(
    "nazwa", ["Raport_kosztow.xlsx", "template.docx", "temperatura.png", "wykres.png", "attempt.csv", "katalog.json"]
)
def test_zwykle_pliki_nie_sa_robocze(nazwa):
    assert not komputer.roboczy(nazwa)


def _krok(praca, kod=None, polecenie=None):
    nazwa, a = ("kod_uruchom", {"kod": kod}) if kod else ("powloka_uruchom", {"polecenie": polecenie})
    wynik, blad = narzedzia.wywolaj(praca, nazwa, a)
    assert not blad, wynik
    return wynik


@mac
def test_plik_usuniety_z_do_watku_nie_idzie_do_czlowieka():
    """Obraz do sprawdzenia i stara wersja: gdy Kamil je usunie albo zmieni im nazwę, człowiek dostaje sam wynik."""
    token, praca = narzedzia.otworz(GDZIE)
    try:
        w = _krok(praca, "for n in ('Raport.csv', 'obraz.csv', 'Oferta.csv'): open('do_watku/' + n, 'w').write(n)")
        assert "same nie wyjdą" in w and len(praca.pliki) == 3 and not praca.wybor.gotowe()
        w = _krok(praca, polecenie="rm do_watku/obraz.csv; mv do_watku/Oferta.csv 'do_watku/Oferta 2.csv'")
        assert [p.name for p in praca.pliki] == ["Raport.csv", "Oferta 2.csv"]
        assert all(p.is_file() for p in praca.pliki)
        assert "Usunięte z do_watku/, więc nie da się ich wysłać: Oferta.csv, obraz.csv." in w
        # Pomyłka: kopia czeka w następnym kroku i zapisana jeszcze raz znowu idzie.
        w = _krok(praca, "d = open('do_watku/obraz.csv').read(); open('do_watku/obraz.csv', 'w').write(d + '!')")
        assert "obraz.csv" in [p.name for p in praca.pliki] and "Usunięte" not in w
        assert (praca.katalog_wynikow() / "obraz.csv").read_text("utf-8-sig") == "obraz.csv!"
        # Plik roboczy usunięty drugi raz znika bez komunikatu.
        assert "Usunięte" not in _krok(praca, polecenie="rm do_watku/Oferta.csv")
        assert "Oferta.csv" not in _krok(praca, polecenie="ls do_watku")
    finally:
        narzedzia.zamknij(token)


def test_wynik_przypomina_o_plikach_z_wczesniejszych_krokow(monkeypatch):
    """Nieudana próba z jednego narzędzia nie idzie po cichu obok właściwego pliku z drugiego."""
    monkeypatch.setattr(komputer, "wlaczone", lambda: True)
    token, praca = narzedzia.otworz(GDZIE)

    def arkusz(nazwa: str) -> str:
        arkusze = [{"nazwa": "A", "kolumny": ["Kwota"], "wiersze": [["1"]]}]
        wynik, blad = narzedzia.wywolaj(praca, "xlsx_utworz", {"nazwa": nazwa, "arkusze": arkusze})
        assert not blad, wynik
        return wynik[0] if isinstance(wynik, tuple) else wynik

    try:
        assert "Z wcześniejszych kroków" not in arkusz("Próba")
        assert "Z wcześniejszych kroków" not in arkusz("Szkic"), "nic nie jest wskazane, więc nic nie wychodzi"
        narzedzia.wywolaj(praca, "plik_wyslij", {"plik": "Próba.xlsx", "powod": "arkusz"})
        w = arkusz("Raport")
        assert "do rozmowy pójdą: Próba.xlsx. Nowe zostaje u Ciebie: Raport.xlsx." in w and len(praca.pliki) == 3
        assert "Z wcześniejszych kroków" not in arkusz("Raport"), "ten sam plik poprawiony: nic nie doszło"
        # Długa seria plików nie zasypuje wyniku nazwami, a narzędzie bez pliku nic nie dopisuje.
        for i in range(9):
            arkusz(f"Seria {i}")
            narzedzia.wywolaj(praca, "plik_wyslij", {"plik": f"Seria {i}.xlsx"})
        ostatni = arkusz("Ostatni")
        assert "i 2 innych" in ostatni and "Seria 8" not in ostatni
        assert "Z wcześniejszych kroków" not in str(narzedzia.wywolaj(praca, "zgody_lista", {}))
        monkeypatch.setattr(komputer, "wlaczone", lambda: False)
        assert "usuń go programem" not in arkusz("Bez programów")
    finally:
        narzedzia.zamknij(token)


@mac
def test_przerwany_program_nie_zabiera_gotowego_pliku():
    token, praca = narzedzia.otworz(GDZIE)
    try:
        _krok(praca, "open('do_watku/Raport.csv', 'w').write('a')")
        w = _krok(praca, "import os; os.remove('do_watku/Raport.csv'); raise ValueError('przed zapisem nowego')")
        assert "ValueError" in w and "Usunięte" not in w
        assert [p.name for p in praca.pliki] == ["Raport.csv"] and praca.pliki[0].is_file()
    finally:
        narzedzia.zamknij(token)


@mac
def test_obraz_roboczy_widzi_tylko_kamil():
    token, praca = narzedzia.otworz(GDZIE)
    try:
        w = _krok(praca, "from PIL import Image; Image.new('RGB', (40, 30), 'red').save('do_watku/tmp_podglad.png')")
        assert isinstance(w, tuple) and w[2].startswith("image/") and "tmp_podglad.png, tylko dla Ciebie" in w[0]
        assert praca.pliki == []
    finally:
        narzedzia.zamknij(token)


def test_pliki_robocze_nie_ida_do_watku_ale_wracaja_w_nastepnym_kroku(tmp_path):
    do_watku, wyniki = tmp_path / "do_watku", tmp_path / "wyniki"
    do_watku.mkdir()
    (do_watku / "Raport.xlsx").write_bytes(b"xlsx")
    (do_watku / "tmp.json").write_text("{}")
    (do_watku / "przebieg.log").write_text("ok")
    robocze: list[str] = []
    gotowe = komputer._oddaj(do_watku, wyniki, {}, robocze)
    assert [p.name for p in gotowe] == ["Raport.xlsx"]
    assert sorted(robocze) == ["przebieg.log", "tmp.json"]
    assert (wyniki / komputer.ROBOCZE / "tmp.json").read_text() == "{}"
    w = komputer.Wynik(0, "", 0.1, pliki=gotowe, robocze=robocze)
    opis = komputer.opis_wyniku(w)
    assert (
        "Gotowe pliki: Raport.xlsx. Są u Ciebie i same nie wyjdą." in opis
        and "tmp.json" in opis.split("Pliki robocze")[1]
    )
    # Następny krok widzi i wynik, i plik roboczy; niezmieniony plik roboczy nie wraca na listę.
    stan = komputer._przywroc(wyniki, do_watku)
    assert {"Raport.xlsx", "tmp.json", "przebieg.log"} <= set(stan)
    (do_watku / "tmp.json").write_text('{"a": 1}')
    robocze = []
    assert komputer._oddaj(do_watku, wyniki, stan, robocze) == [] and robocze == ["tmp.json"]
    assert (wyniki / komputer.ROBOCZE / "tmp.json").read_text() == '{"a": 1}'
    assert not any(do_watku.iterdir())


@mac
def test_narzedzie_kod_uruchom_nie_oddaje_plikow_roboczych():
    token, praca = narzedzia.otworz(GDZIE)
    try:
        wynik, blad = narzedzia.wywolaj(
            praca,
            "kod_uruchom",
            {"kod": "open('do_watku/tmp.json','w').write('{}'); open('do_watku/Koszty.csv','w').write('a\\n1')"},
        )
        assert not blad, wynik
        assert [p.name for p in praca.pliki] == ["Koszty.csv"]
        assert "Pliki robocze (tylko dla Ciebie): tmp.json" in wynik
        drugi, blad = narzedzia.wywolaj(praca, "kod_uruchom", {"kod": "print(open('do_watku/tmp.json').read())"})
        assert not blad and "{}" in drugi
    finally:
        narzedzia.zamknij(token)
    assert [p.name for p in praca.pliki] == ["Koszty.csv"]


@mac
def test_excel_z_formulami_wychodzi_z_wynikami(tmp_path):
    from openpyxl import load_workbook

    kod = (
        "from openpyxl import Workbook\nwb = Workbook()\nws = wb.active\n"
        "for w in ([100.5], [200], ['=SUM(A1:A2)'], ['=A1/B1']):\n    ws.append(w)\nwb.save('do_watku/suma.xlsx')\n"
    )
    w = komputer.uruchom(kod, tmp_path / "praca", wyniki=tmp_path / "wyniki")
    assert load_workbook(w.pliki[0], data_only=True).active["A3"].value == 300.5
    assert "Do poprawy przed oddaniem" in komputer.opis_wyniku(w) and "A4 #DIV/0!" in komputer.opis_wyniku(w)


@mac
@pytest.mark.parametrize("co", ["do_watku", ".w_tle"])
def test_program_nie_zabiera_cudzych_plikow_przez_dowiazanie(tmp_path, co):
    """Program sam nie przeczyta cudzego folderu, ale mógł podstawić do niego dowiązanie. Kamil działa poza piaskownicą,
    więc nie może za nim pójść: ani zabrać plików do wątku, ani posprzątać ich jako starych katalogów."""
    cudze = tmp_path / "Dokumenty"
    (cudze / "stare").mkdir(parents=True)
    (cudze / "stare" / "umowa.txt").write_text("umowa")
    (cudze / "faktura.txt").write_text("faktura")
    os.utime(cudze / "stare", (0, 0))
    praca = komputer.katalog("slack:T1")
    kod = f"import os, shutil; shutil.rmtree({co!r}, ignore_errors=True); os.symlink({str(cudze)!r}, {co!r})"
    w = komputer.uruchom(kod, praca, wyniki=tmp_path / "wyniki")
    assert w.kod_wyjscia == 0, w.wyjscie
    assert w.pliki == []
    koniec = threading.Event()
    z = komputer.uruchom_w_tle("echo ok > $DO_WATKU/ok.txt", praca, lambda _: koniec.set())
    assert koniec.wait(30)
    assert [p.name for p in z.wynik.pliki] == ["ok.txt"]
    assert sorted(p.name for p in cudze.rglob("*")) == ["faktura.txt", "stare", "umowa.txt"]


z_apple = pytest.mark.skipif(
    not komputer.dostepny() or komputer._narzedzia_apple() is None, reason="nie ma narzędzi programisty Apple"
)


@z_apple
def test_powloka_uruchamia_programy_z_narzedzi_apple():
    """/usr/bin/git, make, clang i podobne to przekierowania: właściwy program leży w katalogu narzędzi Apple."""
    k = komputer.katalog("slack:T1")
    polecenie = "\n".join(
        [
            "set -e",
            "git init -q repo && cd repo",
            "git -c user.name=k -c user.email=k@example.com commit -q --allow-empty -m start",
            "git log --oneline | wc -l",
            "printf 'all:\\n\\t@echo zrobione\\n' > Makefile && make",
            "echo 'int main(){return 0;}' > a.c && clang a.c -o a && ./a && echo zbudowane",
            "xcrun --find git",
        ]
    )
    w = komputer.powloka(polecenie, k, siec=False)
    assert w.kod_wyjscia == 0, w.wyjscie
    assert "zrobione" in w.wyjscie and "zbudowane" in w.wyjscie and "xcrun: error" not in w.wyjscie


@mac
def test_powloka_mowi_gdy_nie_ma_narzedzi_apple(monkeypatch):
    monkeypatch.setattr(komputer, "_narzedzia_apple", lambda: None)
    k = komputer.katalog("slack:T1")
    w = komputer.powloka("echo 'xcode-select: note: No developer tools were found' >&2; exit 1", k, siec=False)
    assert "xcode-select --install" in w.wyjscie
    zwykle = komputer.powloka("echo bez xcrun", k, siec=False)
    assert "xcode-select --install" not in zwykle.wyjscie


def _xcode_select(monkeypatch, wynik: str):
    monkeypatch.setattr(komputer.sys, "platform", "darwin")
    monkeypatch.setattr(
        komputer.subprocess, "run", lambda *a, **k: komputer.subprocess.CompletedProcess(a, 0, f"{wynik}\n", "")
    )


@pytest.mark.skipif(sys.platform == "win32", reason="Xcode i sandbox-exec są tylko na Macu")
def test_narzedzia_apple_przy_xcode_otwieraja_cala_aplikacje(tmp_path, monkeypatch):
    programista = tmp_path.resolve() / "Xcode.app" / "Contents" / "Developer"
    (programista / "usr").mkdir(parents=True)
    _xcode_select(monkeypatch, str(programista))
    apple = komputer._narzedzia_apple()
    assert apple == komputer.NarzedziaApple(programista, tmp_path.resolve() / "Xcode.app")
    p = komputer.profil(tmp_path / "praca", tmp_path / "tmp", [], [tmp_path / "py"], powloka=True, apple=apple)
    assert f'(allow process-exec file-read* (subpath "{apple.katalog}"))' in p


def test_narzedzia_apple_nie_otwieraja_domu(tmp_path, monkeypatch):
    dom = tmp_path.resolve() / "dom"
    (dom / "usr").mkdir(parents=True)
    monkeypatch.setattr(komputer.Path, "home", classmethod(lambda cls: dom))
    for wskazanie in (dom, tmp_path, tmp_path / "nie-ma"):
        _xcode_select(monkeypatch, str(wskazanie))
        assert komputer._narzedzia_apple() is None
