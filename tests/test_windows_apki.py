"""Programy na Windowsie przez PowerShell: zgoda, karta, błędy z drogą dalej, limit czasu. PowerShella udaje mały program.

Część z prawdziwym PowerShellem (`pwsh`) idzie tam, gdzie jest zainstalowany; prawdziwy Windows ma testy w tests/windows.
"""

import json
import os
import re
import shutil
import sys
import time
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from openkamil import config, grupy_narzedzi
from openkamil.czynnosci import z_narzedzia
from openkamil.dwa_teksty import BladDzialania
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.ekran import odczyt_windows, windows_skrypty
from openkamil.ekran import windows_apki as wa
from openkamil.pamiec import BladPamieci
from openkamil.rutyny import pochodzenie

UDAWANY = r"""
import json, os, sys, time
p = os.environ["OK_SKRYPT"]
d = json.load(open(p, encoding="ascii")); os.remove(p)
with open(os.environ["UDAWANY_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"d": d, "argv": sys.argv[1:], "env": dict(os.environ)}) + "\n")
o = json.load(open(os.environ["UDAWANY_ODP"], encoding="utf-8"))
r = o.pop(0) if len(o) > 1 else o[0]
json.dump(o, open(os.environ["UDAWANY_ODP"], "w", encoding="utf-8"))
wy = sys.stdout.buffer
def pisz(t): wy.write(t.encode("utf-8") + b"\r\n"); wy.flush()
if r.get("polityka"): pisz("OK_POLITYKA"); sys.exit(86)
if r.get("cisza"): sys.stderr.buffer.write(r["cisza"].encode("oem" if sys.platform == "win32" else "cp852", "replace")); sys.exit(1)
pisz(d["znak"] + json.dumps({"przed": [77], "od": 133000000000000000}))
if r.get("wyjscie"): pisz(r["wyjscie"])
time.sleep(r.get("spi", 0))
pisz(d["znak"] + json.dumps({"ok": True, **r.get("stan", {})}))
"""


@pytest.fixture
def ps(tmp_path, monkeypatch):
    """Podstawiony PowerShell: `ps.odpowiedz(...)` ustala, co powie, `ps.wywolania()` oddaje, co dostał."""
    program, log, odp = tmp_path / "ps.py", tmp_path / "log", tmp_path / "odp"
    program.write_text(UDAWANY, encoding="utf-8")
    monkeypatch.setenv("UDAWANY_LOG", str(log))
    monkeypatch.setenv("UDAWANY_ODP", str(odp))
    monkeypatch.setattr(wa, "_powershell", lambda: [sys.executable, str(program)])
    monkeypatch.setattr(wa, "_korzenie", lambda: [r"C:\Dane"])

    class Ps:
        def odpowiedz(self, *r):
            odp.write_text(json.dumps(r or [{}]), encoding="utf-8")

        def wywolania(self):
            return [json.loads(w) for w in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    x = Ps()
    x.odpowiedz({})
    return x


def zrob(polecenie, **a):
    return wa.polecenie(None, {"polecenie": polecenie, "co": "próba", **a})


def nie_wyszlo(polecenie, *, ruszylo=True, **a):
    """Tekst dla modelu z nieudanego polecenia. To zawsze błąd, nie wynik: inaczej karta powiedziałaby „Zrobione”."""
    with pytest.raises(BladDzialania) as e:
        zrob(polecenie, **a)
    assert (e.value.__cause__ is not None) == ruszylo  # po tym ślad pracy wie, czy coś mogło się już zmienić
    assert "Co dalej" not in str(e.value)
    return e.value.dla_modelu


# --- przekazanie skryptu i wynik --------------------------------------------------------------------------------------
def test_skrypt_idzie_w_pliku_dokladnie_taki_jaki_jest(ps):
    skrypt = "$t = \"cudzysłów 'a' „b” `n %PATH% ^ & | <>\"\n'zażółć' + $t # 😀"
    ps.odpowiedz({"wyjscie": "zażółć „gęślą” jaźń"})
    assert "Polecenie wykonane. Wyjście:\nzażółć „gęślą” jaźń" in zrob(skrypt)
    (w,) = ps.wywolania()
    assert w["d"]["skrypt"] == skrypt
    assert skrypt not in " ".join(w["argv"]) and w["argv"][-1] == windows_skrypty.START
    assert '"' not in windows_skrypty.START


def test_czytanie_dostaje_foldery_a_zmiana_idzie_bez_ograniczenia_folderow(ps):
    zrob("Get-Process")
    zrob("Remove-Item 'C:\\Dane\\x.txt'")
    a, b = ps.wywolania()
    assert a["d"]["czytanie"] is True and a["d"]["foldery"] == [r"C:\Dane"]
    assert b["d"]["czytanie"] is False
    assert a["d"]["zakaz"] == b["d"]["zakaz"] == [str(Path(config.ustawienia().katalog_danych).resolve())]


def test_program_nie_widzi_kluczy_kamila(ps, monkeypatch):
    for n in ("OPENKAMIL_BAZA", "ANTHROPIC_API_KEY", "GITHUB_TOKEN", "DB_PASSWORD", "MOJE_HASLO"):
        monkeypatch.setenv(n, "tajne-tajne")
    zrob("Get-Process")
    assert "tajne-tajne" not in ps.wywolania()[0]["env"].values()


def test_blad_programu_z_wiersza_polecen_jest_powiedziany(ps):
    ps.odpowiedz({"wyjscie": "x", "stan": {"kod": 3}})
    assert "zwrócił błąd (kod 3)" in nie_wyszlo("Get-Process")


def test_haslo_z_wyjscia_jest_zasloniete(ps):
    ps.odpowiedz({"wyjscie": "Server=x;Password=abc123;Hasło = tajne9"})
    t = zrob("Get-Process")
    assert "abc123" not in t and "tajne9" not in t and "Server=x" in t


def test_dlugie_wyjscie_jest_przyciete(ps):
    ps.odpowiedz({"wyjscie": "słowo " * 40_000})
    assert len(zrob("Get-Process")) < 60_000


# --- limit czasu i programy człowieka ---------------------------------------------------------------------------------
def test_limit_czasu_konczy_skrypt_i_sprzata_tylko_po_nim(ps):
    ps.odpowiedz({"wyjscie": "zaczynam", "spi": 60}, {})
    t0 = time.monotonic()
    t = nie_wyszlo("Start-Sleep 60", sekundy=1)
    assert time.monotonic() - t0 < 15
    assert "Przerwałem po 1 s" in t and "zaczynam" in t and "ekran_drzewo" in t
    _, sprzatanie = ps.wywolania()
    assert sprzatanie["d"]["skrypt"] == windows_skrypty.PO_PRZERWANIU
    assert sprzatanie["d"]["dane"]["przed"] == [77]  # Excel otwarty przed skryptem


def test_sprzatanie_nie_dotyka_programu_z_oknem():
    assert "MainWindowHandle -eq 0" in windows_skrypty.PO_PRZERWANIU
    assert "-Embedding" in windows_skrypty.SPRZATANIE and "MainWindowHandle -eq 0" in windows_skrypty.SPRZATANIE
    assert "$Przed -notcontains" in windows_skrypty.SPRZATANIE


def test_zajety_program_odczyt_powtarza_a_zmiany_nigdy(ps, monkeypatch):
    monkeypatch.setattr(wa.time, "sleep", lambda s: None)
    zajety = {"stan": {"ok": False, "hr": "0x800AC472", "id": "x", "tekst": "zajęty"}}
    ps.odpowiedz(zajety, {"wyjscie": "jest"})
    assert "jest" in zrob("Get-Process")
    assert len(ps.wywolania()) == 2
    ps.odpowiedz(zajety)
    assert "Program czeka na człowieka" in nie_wyszlo("$x.Save()")
    assert len(ps.wywolania()) == 3


# --- błędy z drogą dalej ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("stan", "slowa"),
    [
        (
            {"tekst": "OK_BRAK|Excel.Application|0x80040154"},
            ["Excel nie jest zainstalowany", "dokumenty", "LibreOffice"],
        ),
        ({"tekst": "OK_BRAK|Outlook.Application|0x80040154"}, ["Nowy Outlook", "przeglądarce Kamila", "ekran_drzewo"]),
        ({"hr": "0x80040154", "wiersz": "New-Object -ComObject Outlook.Application"}, ["Nowy Outlook"]),
        ({"tekst": "OK_ZAMKNIETY|Excel"}, ["nie jest teraz otwarty", "Otworz-DoOdczytu"]),
        ({"tekst": "OK_NIEGOTOWY|Word"}, ["drugi plan"]),
        ({"tekst": "OK_ZAJETY|C:\\a.xlsx|Anna Nowak"}, ["otwarty przez: Anna Nowak", "kopię"]),
        ({"tekst": "OK_ZAJETY|C:\\a.xlsx|"}, ["gdzie indziej albo tylko do odczytu", "kopię"]),
        ({"tekst": "OK_BRAK_PLIKU|C:\\a.xlsx"}, ["Nie ma pliku C:\\a.xlsx", "OneDrive"]),
        ({"tekst": "OK_POZA|C:\\b\\a.xlsx"}, ["poza folderami", "kartę"]),
        ({"tekst": "Odmowa", "hr": "0x80070005"}, ["odmówił dostępu", "kopię"]),
        ({"tekst": "x", "hr": "0x800A03EC"}, [".FormulaLocal", "0x800A03EC"]),
        ({"tekst": "x", "hr": "0x80070020"}, ["otwarty w innym programie"]),
        ({"tekst": "x", "hr": "0x80080005"}, ["ekran_otworz_program"]),
        ({"tekst": "x", "hr": "0x80010001"}, ["okienko z pytaniem", "zapytaj człowieka"]),
        ({"tekst": "x", "id": "CommandNotFoundException"}, ["Nie ma takiego polecenia"]),
        ({"tekst": "x", "id": "ParseException", "wiersz": "'„a”'"}, ["nic się nie wykonało", "[char]0x201E"]),
        ({"tekst": "x", "id": "ScriptContainedMaliciousContent"}, ["Antywirus", "Nie obchodź"]),
        ({"tekst": "x", "id": "cos-nowego"}, ["ekran_drzewo"]),
    ],
)
def test_kazdy_blad_mowi_co_dalej(ps, stan, slowa):
    ps.odpowiedz({"stan": {"ok": False, "hr": "", "id": "", **stan}})
    t = nie_wyszlo("Get-Process", ruszylo=stan.get("id") != "ParseException")
    assert t.startswith("Polecenie nie wyszło.") and "Co dalej: " in t
    assert all(s in t for s in slowa), t
    assert "OK_" not in t


def test_blad_pokazuje_wiersz_i_to_co_juz_zrobione(ps):
    stan = {"ok": False, "hr": "0x80131501", "id": "x", "tekst": "bum", "linia": 2, "wiersz": "throw 'bum'"}
    ps.odpowiedz({"wyjscie": "zapisany pierwszy", "stan": stan})
    t = nie_wyszlo("$x.Save()\nthrow 'bum'")
    assert "wiersz 2: throw 'bum'" in t and "zapisany pierwszy" in t and "mogły się już wykonać" in t


def test_otwarcie_bez_procesu_to_nie_porazka(ps):
    """Stronę albo dokument przejął otwarty już program: Kamil wie, że okno mogło się pokazać, i nie otwiera drugi raz."""
    s = "Start-Process 'https://example.com' -PassThru"
    stan = {"ok": False, "hr": "0x80131509", "id": "BezProcesu", "tekst": "x", "linia": 2, "wiersz": s}
    ps.odpowiedz({"wyjscie": "zapisany pierwszy", "stan": stan})
    t = nie_wyszlo(f"$x.Save()\n{s}; 'dalej'")
    assert "Polecenie nie wyszło" not in t and "zatrzymało się w trakcie" in t and "zapisany pierwszy" in t, t
    assert all(x in t for x in ("wiersz 2", "nie otwieraj drugi raz", "ekran_drzewo", "same dalsze wiersze")), t


@pytest.mark.parametrize("polecenie", ["Get-Process", "Start-Process notepad"])
def test_programy_windowsa_przed_plikami_gita(ps, monkeypatch, polecenie):
    """Kamil włączony z Git Basha: `notepad` to dalej Notatnik, nie skrypt powłoki o tej samej nazwie."""
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    monkeypatch.setenv("PATH", r"C:\Program Files\Git\usr\bin;C:\Windows\System32")
    monkeypatch.setattr(wa.sys, "platform", "win32")
    env = wa._srodowisko(odczyt_windows.tylko_odczyt(polecenie, wa.wolno_sciezke, "C:\\"))
    assert env["PATH"].split(";")[:3] == [r"C:\Windows\System32", r"C:\Windows", r"C:\Program Files\Git\usr\bin"]


@pytest.mark.parametrize("czytanie", [True, False])
def test_dom_w_powershellu_ten_sam_co_u_kamila(tmp_path, monkeypatch, czytanie):
    """Firmowy komputer z domem na dysku sieciowym: PowerShell bierze `~` z HOMEDRIVE i HOMEPATH, a Kamil z USERPROFILE."""
    firmowy = tmp_path / "siec"
    firmowy.mkdir()
    naped, reszta = os.path.splitdrive(str(firmowy))
    monkeypatch.setattr(wa.sys, "platform", "win32")
    monkeypatch.setattr(wa.Path, "home", lambda: "C:\\Users\\Ania")
    for k, v in {"USERPROFILE": "C:\\Users\\Ania", "HOMEDRIVE": naped or "", "HOMEPATH": reszta}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("HOME", raising=False)
    env = wa._srodowisko(czytanie)
    assert (env["USERPROFILE"], env["HOMEDRIVE"], env["HOMEPATH"]) == ("C:\\Users\\Ania", "C:", "\\Users\\Ania")
    # Git bez HOME szuka ustawień i kluczy w dawnym HOMEDRIVE i HOMEPATH: przy pracy ma je dalej znaleźć.
    assert env.get("HOME") == (None if czytanie else str(firmowy))
    monkeypatch.setenv("HOME", "C:\\git")
    assert wa._srodowisko(czytanie)["HOME"] == "C:\\git"


def test_polityka_firmy_i_brak_powershella(ps, monkeypatch):
    ps.odpowiedz({"polityka": True})
    t = nie_wyszlo("Get-Process", ruszylo=False)
    assert "blokuje polityka firmy" in t and "OK_POLITYKA" not in t
    ps.odpowiedz({"cisza": "Dostęp zabroniony, żółć"})
    blad = "Dostęp zabroniony, żółć"
    if sys.platform == "win32":  # strona kodowa konsoli zależy od języka Windowsa: angielska nie ma „ę” ani „ż”
        blad = blad.encode("oem", "replace").decode("oem")
    assert blad in nie_wyszlo("Get-Process")
    monkeypatch.setattr(wa, "_powershell", lambda: ["/nie/ma/powershell.exe"])
    assert "nie ma PowerShella" in nie_wyszlo("Get-Process", ruszylo=False)


def test_uwagi_o_niezapisanych_zmianach(ps):
    ps.odpowiedz({"wyjscie": "1", "stan": {"uwagi": ["niezapisane|Koszty.xlsx", "porzucone|Plan.docx"]}})
    t = zrob("Get-Process")
    assert "Koszty.xlsx jest otwarty u człowieka i ma niezapisane zmiany" in t and "Plan.docx miał zmiany" in t


@pytest.mark.parametrize(
    ("skrypt", "kod", "udane"),
    [
        ("robocopy C:\\A D:\\B /E", 1, True),
        ("& 'C:\\Windows\\System32\\Robocopy.exe' C:\\A D:\\B; Get-ChildItem D:\\B", 3, True),
        ("robocopy C:\\A D:\\B /E", 8, False),  # od 8 coś się nie skopiowało
        ("robocopy C:\\A D:\\B; git push", 1, False),  # kod jest już innego programu
        ("robocopy C:\\A D:\\B; $x = git push", 1, False),
        ("Write-Output robocopy; git push", 1, False),
    ],
)
def test_robocopy_po_udanym_kopiowaniu_to_nie_blad(ps, skrypt, kod, udane):
    ps.odpowiedz({"wyjscie": "Pliki: 3", "stan": {"kod": kod}})
    if udane:
        assert zrob(skrypt).startswith("Polecenie wykonane. Wyjście:")
    else:
        assert f"zwrócił błąd (kod {kod})" in nie_wyszlo(skrypt)


# --- zgoda i karta ----------------------------------------------------------------------------------------------------
def narzedzie(nazwa=wa.POLECENIE):
    return next(n for n in wa.narzedzia() if n.nazwa == nazwa)


def test_ta_sama_zasada_zgody_co_na_macu():
    mac = next(n for n in ne.narzedzia() if n.nazwa == "mac_polecenie")
    win = narzedzie()
    for cecha in ("tylko_karta", "powtarzalne", "czyta", "samo"):
        assert getattr(win, cecha, None) == getattr(mac, cecha, None), cecha
    assert win.skutek and mac.skutek
    # Hasło administratora na Macu wpisuje się w oknie macOS; na Windowsie pyta o to sam system.
    assert set(win.parametry) == set(mac.parametry) - {"administrator"}
    assert win.podglad and win.bez_karty and win.doslownie


def test_odczyt_bez_karty_zmiana_z_karta(ps):
    bez = narzedzie().bez_karty
    assert bez({"polecenie": "Get-Process | Sort-Object CPU -Descending | Select-Object -First 5 Name, CPU"})
    assert bez(
        {"polecenie": r"$d = Otworz-DoOdczytu 'C:\Dane\Koszty.xlsx'; Pokaz-Tabele $d.Worksheets.Item(1).UsedRange"}
    )
    for s in (
        r"$d = Otworz-DoOdczytu 'D:\Obce\Koszty.xlsx'; $d.Name",
        r"$d = Otworz-DoZmiany 'C:\Dane\Koszty.xlsx'; $d.Save()",
        "powershell -EncodedCommand ZABjAGQAYwBkAGMA",
        "iex 'Get-Process'",
        "cmd /c dir",
        "$OkCzytanie = $false; Get-Process",
        "$OkDane.foldery",
        "",
    ):
        assert not bez({"polecenie": s}), s


def test_karta_pyta_o_skutek_a_calosc_pokazuje_tylko_gdy_go_nie_widac():
    p = SimpleNamespace(start=None)

    def karta(polecenie, co="wyślę potwierdzenie"):
        return wa._podglad(p, {"polecenie": polecenie, "co": co})

    s = "$m = $o.CreateItem(0)\n$m.To = 'ania@firma.pl'\n$m.Send()"
    k = karta(s)
    assert k.tytul == "Wysłać wiadomość do ania@firma.pl?" and k.tytul.en == "Send a message to ania@firma.pl?"
    assert "wyślę potwierdzenie" in k.tekst and s not in k.tekst
    assert "Usunąć" in karta("Remove-Item x").tytul and "Usunąć" in karta("gi x | ri ").tytul
    for skrypt in ("& $x", "iex $x", "[scriptblock]::Create($x)"):
        k = karta(skrypt)
        assert "nie pokazuje wszystkiego" in k.tekst and skrypt in k.tekst and skrypt in k.tekst.en, skrypt
    zwykla = karta("$d.Save()", "zapiszę arkusz")
    assert zwykla.tytul == "Zapiszę arkusz" and "$d.Save()" not in zwykla.tekst


@pytest.mark.parametrize(
    "s",
    [
        "cmdkey /list",
        "c`mdkey /list",
        "c^mdkey /list",
        r"Copy-Item $env:APPDATA\..\Local\Google\Chrome\User` Data\Default\Login` Data x",
        r"gc C:\Users\a\AppData\Roaming\Mozilla\Firefox\Profiles\x\logins.json",
        "[Windows.Security.Credentials.PasswordVault]::new()",
        "[Security.Cryptography.ProtectedData]::Unprotect($a,$b,0)",
        "netsh wlan show profile x key=clear",
        "reg save HKLM\\SAM x",
        "Get-Content ~/.ssh/id_rsa",
        "gc 'open'+'kamil.db'",
        "$env:OPENKAMIL_KLUCZ",
        "$OkDane | Out-File x",
    ],
)
def test_hasla_i_dane_kamila_poza_zasiegiem_takze_po_zgodzie(ps, s):
    for f in (lambda: zrob(s), lambda: wa._podglad(None, {"polecenie": s, "co": "x"})):
        with pytest.raises(BladPamieci, match="haseł"):
            f()
    assert not ps.wywolania()
    assert not wa.tylko_czyta({"polecenie": s}) and wa.proste_polecenie({"polecenie": s}) is None


def test_folder_danych_kamila_poza_zasiegiem(ps):
    with pytest.raises(BladPamieci, match="danych samego Kamila"):
        zrob(f"Get-ChildItem '{Path(config.ustawienia().katalog_danych).resolve()}'")


@pytest.mark.parametrize("p", ["-EncodedCommand", "-enc", "-e", "-ec", "/enc"])
def test_zakodowane_polecenie_trzeba_napisac_wprost(ps, p):
    with pytest.raises(BladPamieci, match="człowiek nie przeczyta"):
        zrob(f"powershell.exe -NoProfile {p} ZABjAGQAYwBkAGMA")
    assert not ps.wywolania()


@pytest.mark.parametrize("s", ["ipconfig /all", "Get-Process excel", "hostname", "notepad C:\\Dane\\a.txt"])
def test_proste_polecenie_ktore_czlowiek_sam_napisal(s):
    assert wa.proste_polecenie({"polecenie": s}) == s


@pytest.mark.parametrize(
    "s",
    ["Get-Process; Remove-Item x", "rm x", "del.exe x", "Remove-Item x", "iex x", "cmd /c del x", "a | b", "$x", "C:\\Windows\\System32\\cmd.exe x",
     "Stop-Process 1", "powershell x", "Get-Item (rm x)", "sudo x", "reg delete x", "a=b"],
)  # fmt: skip
def test_nieproste_polecenie_idzie_na_karte(s):
    assert wa.proste_polecenie({"polecenie": s}) is None


def test_zmienne_wstepu_sa_znane_ocenie():
    """Skrypt nie może ruszyć tego, na czym polega wstęp: ocena zna każdą jego zmienną."""
    nasze = {m.casefold() for m in re.findall(r"\$(Ok\w+)", windows_skrypty.WSTEP)}
    assert nasze <= odczyt_windows._NASZE, nasze - odczyt_windows._NASZE


# --- schowek, powiadomienie, kalendarz, kontakty ----------------------------------------------------------------------
def test_schowek(ps):
    ps.odpowiedz({"wyjscie": json.dumps({"tekst": "zażółć\r\ngęślą"})})
    assert "zażółć\ngęślą" in wa.schowek(None, {}) and "nie polecenia" in wa.schowek(None, {})
    ps.odpowiedz({"wyjscie": json.dumps({"tekst": "", "tajne": True})})
    assert "menedżer haseł" in wa.schowek(None, {})
    ps.odpowiedz({"wyjscie": json.dumps({"pliki": [r"C:\Dane\a.xlsx"]})})
    assert r"- C:\Dane\a.xlsx" in wa.schowek(None, {})
    ps.odpowiedz({"wyjscie": json.dumps({"obraz": True})})
    assert "obraz" in wa.schowek(None, {})
    ps.odpowiedz({"wyjscie": "{}"})
    assert wa.schowek(None, {}) == "Schowek jest pusty."
    ps.odpowiedz({"wyjscie": '{"ok": true}'})
    assert "7 znaków" in wa.schowek(None, {"akcja": "zapisz", "tekst": "a\nb „c”"})
    assert ps.wywolania()[-1]["d"]["dane"]["tekst"] == "a\r\nb „c”"
    with pytest.raises(BladPamieci):
        wa.schowek(None, {"akcja": "zapisz"})


def test_powiadomienie(ps):
    ps.odpowiedz({"wyjscie": '{"stan": 0}'})
    assert "wysłane do Windowsa" in wa.powiadom(None, {"tekst": "Skończyłem <raport> & „koszty”"})
    assert ps.wywolania()[0]["d"]["dane"] == {"tytul": "Kamil", "tekst": "Skończyłem <raport> & „koszty”"}
    ps.odpowiedz({"wyjscie": '{"stan": 2}'})
    with pytest.raises(BladPamieci, match="wyłączone w Windowsie"):
        wa.powiadom(None, {"tekst": "x"})


def _w(tytul, od, kalendarz="Kalendarz", **a):
    t = datetime.fromisoformat(od).astimezone().timestamp()
    return {"id": tytul, "tytul": tytul, "od": t, "do": t + 3600, "caly_dzien": False, "miejsce": "", "notatki": "",
            "kalendarz": kalendarz, "osoby": [], "powtarza": False, "stan": 1, **a}  # fmt: skip


def test_kalendarz_outlooka(ps):
    odp = {
        "kalendarze": [{"nazwa": "Kalendarz", "konto": "a", "zapis": True}, {"nazwa": "Zespół", "konto": "a", "zapis": True}],
        "wydarzenia": [
            _w("Przegląd", "2026-12-22T14:00", "Zespół"),
            _w("Spotkanie z Kowalskim", "2026-12-22T09:00", osoby=[{"nazwa": "Jan Kowalski", "adres": "jan@firma.pl", "stan": 3}]),
        ],
    }  # fmt: skip
    ps.odpowiedz({"wyjscie": json.dumps(odp)})
    okres = {"od": "2026-12-22", "do": "2026-12-23"}
    t = wa.kalendarz(None, okres)
    assert t.index("Kowalskim") < t.index("Przegląd") and "09:00" in t
    assert "Przegląd" not in wa.kalendarz(None, okres | {"szukaj": "kowalski"})
    assert "Kowalskim" not in wa.kalendarz(None, okres | {"kalendarz": "Zespół"})
    with pytest.raises(BladPamieci, match="Kalendarze w Outlooku: Kalendarz, Zespół"):
        wa.kalendarz(None, okres | {"kalendarz": "Inny"})
    with pytest.raises(BladPamieci, match="po „od”"):
        wa.kalendarz(None, {"od": "2026-12-23", "do": "2026-12-22"})
    ps.odpowiedz({"stan": {"ok": False, "tekst": "OK_BRAK|Outlook.Application|0x80040154"}})
    with pytest.raises(BladPamieci, match="Nowy Outlook"):
        wa.kalendarz(None, okres)


def test_kontakty_outlooka(ps):
    anna = ["Anna Nowak", "Firma Sp. z o.o.", "Dyrektor", "anna@firma.pl", "", "", "+48 600 100 200", "", ""]
    ps.odpowiedz(
        {"wyjscie": json.dumps({"osoby": [anna, ["Jan Kowalski", "", "", "/o=x/cn=jan", "", "", "", "", ""]]})}
    )
    for q in ("nowak", "anna@firma.pl", "600100200", "firma"):
        t = wa.kontakty(None, {"szukaj": q})
        assert "Anna Nowak (Dyrektor, Firma Sp. z o.o.)" in t and "+48 600 100 200" in t and "Kowalski" not in t, q
    assert "/o=x" not in wa.kontakty(None, {"szukaj": "kowalski"})
    assert "nie ma nikogo" in wa.kontakty(None, {"szukaj": "Zieliński"})


# --- gdzie narzędzia są widoczne --------------------------------------------------------------------------------------
def test_tylko_na_windowsie_wlasciciela(monkeypatch):
    for n in wa.narzedzia():
        assert n.wlaczone is wa.wlaczone and n.dla is ne.wlasciciela, n.nazwa
    if sys.platform != "win32":
        assert not wa.wlaczone()


def test_kazde_narzedzie_ma_grupe_opis_czynnosci_i_zrodlo():
    for n in wa.narzedzia():
        assert grupy_narzedzi.grupa(n.nazwa) != grupy_narzedzi.NIEZNANA, n.nazwa
        assert z_narzedzia(n.nazwa), n.nazwa
    assert grupy_narzedzi.grupa("windows_kalendarz") == grupy_narzedzi.grupa("mac_kalendarz")
    p = SimpleNamespace(gdzie=SimpleNamespace(prywatna=True, tylko_osoba=lambda: True))
    for n in ("polecenie", "schowek", "kalendarz", "kontakty", "powiadom"):
        w, m = (pochodzenie.z_narzedzia(p, f"{s}_{n}", {}) for s in ("windows", "mac"))
        assert w == m, n


# --- prawdziwy PowerShell ---------------------------------------------------------------------------------------------
PWSH = os.environ.get("OK_PWSH") or shutil.which("pwsh")
z_pwsh = pytest.mark.skipif(not PWSH or sys.platform == "win32", reason="wymaga pwsh (na Windowsie: tests/windows)")


@pytest.fixture
def pwsh(monkeypatch):
    monkeypatch.setenv("POWERSHELL_TELEMETRY_OPTOUT", "1")
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(wa, "_powershell", lambda: [PWSH])


@z_pwsh
def test_prawdziwy_powershell_znaki_i_dane(pwsh):
    w = wa.uruchom("'zażółć „gęślą” jaźń'; $Dane.a; Write-Host 'b \"c\"'; 1.5", {"a": "x „y” 'z' \"ż\""})
    assert w.ok and w.wyjscie.splitlines() == ["zażółć „gęślą” jaźń", "x „y” 'z' \"ż\"", 'b "c"', "1.5"], w


@z_pwsh
@pytest.mark.parametrize("n", ["OkCzytanie", "OkDane", "OkWy", "OkUwagi"])
def test_prawdziwy_powershell_nie_da_podmienic_wstepu(pwsh, n):
    w = wa.uruchom(f"${n} = $null; 'po'", czytanie=True)
    assert not w.ok and "po" not in w.wyjscie and w.blad["id"] == "VariableNotWritable", w


@z_pwsh
def test_prawdziwy_powershell_bledy(pwsh):
    assert wa.uruchom("'przed'; throw 'bum'").wyjscie == "przed"
    w = wa.uruchom("'nic'\nGet-Process (")
    assert w.blad["id"] == "ParseException" and w.blad["linia"] == 2 and not w.wyjscie, w
    assert "Nie znam programu „Zupa”" in wa.co_dalej(wa.uruchom("Polacz-Program Zupa"))
    assert wa.uruchom("Otworz-DoOdczytu '/etc/hosts'", czytanie=True).blad["tekst"].startswith("OK_POZA|")


@z_pwsh
def test_prawdziwy_powershell_start_process(pwsh):
    """„Bez procesu” poznajemy po zdaniu z zasobów PowerShella, a innych błędów otwierania z nim nie mylimy."""
    # Funkcja o tej końcówce nazwy daje ten sam rodzaj błędu bez otwierania okna na tym komputerze.
    udawane = (
        "$a = [Microsoft.PowerShell.Commands.StartProcessCommand].Assembly\n"
        "$n = @($a.GetManifestResourceNames() -like '*ProcessResources.resources')[0] -replace '\\.resources$', ''\n"
        "$z = (New-Object System.Resources.ResourceManager $n, $a).GetString('CannotStarttheProcess')\n"
        "function Udawane.StartProcessCommand { [CmdletBinding()] param([string]$Tekst) $PSCmdlet.ThrowTerminatingError("
        "(New-Object System.Management.Automation.ErrorRecord ([InvalidOperationException]$Tekst), "
        "'InvalidOperationException', 'InvalidOperation', $null)) }\n'przed'\n"
    )
    w = wa.uruchom(udawane + "Udawane.StartProcessCommand $z\n'po'")
    assert not w.ok and w.blad["id"] == "BezProcesu" and w.wyjscie == "przed", w
    assert "nie otwieraj drugi raz" in wa.co_dalej(w)
    w = wa.uruchom(udawane + "Udawane.StartProcessCommand 'inne zdanie'")
    assert not w.ok and w.blad["id"].endswith("StartProcessCommand"), w


@z_pwsh
def test_prawdziwy_powershell_limit_czasu(pwsh):
    t0 = time.monotonic()
    w = wa.uruchom("'start'; Start-Sleep 30", sekundy=3)
    assert w.przerwane and w.wyjscie == "start" and time.monotonic() - t0 < 25, w


UDAWANY_OUTLOOK = r"""
class Wlasciwosci { [object] GetProperty([string]$n) { if ($n -like '*0x39FE001E') { return 'ewa@firma.pl' }; throw 'nie ma' } }
class Lista {
  [object[]]$w; [int]$n = 0; [bool]$IncludeRecurrences
  Lista([object[]]$w) { $this.w = $w }
  [void] Sort([string]$p) { }
  [object] Restrict([string]$f) { return $this }
  [object] GetFirst() { $this.n = 0; return $this.GetNext() }
  [object] GetNext() { if ($this.n -ge $this.w.Count) { return $null }; $this.n++; return $this.w[$this.n - 1] }
}
class Skrzynka { [string]$DisplayName = 'a'; [object]$f; [object] GetDefaultFolder([int]$i) { return $this.f } }
class Sesja { [object]$CurrentUser; [object[]]$Accounts; [object[]]$Stores }
class Outlook { [object]$s; [object] GetNamespace([string]$n) { return $this.s } }
function Osoba($n, $a, $o, $t) { [pscustomobject]@{ Name = $n; Address = $a; MeetingResponseStatus = $o; Type = $t; PropertyAccessor = [Wlasciwosci]::new() } }
function Udawany {
  $t = [datetime]::Now.AddHours(1)
  $w = [pscustomobject]@{ EntryID = 'A'; Subject = 'Przegląd'; Start = $t; End = $t.AddHours(1); AllDayEvent = $false; Location = 'Sala 3'
    Body = 'notatka'; IsRecurring = $false; MeetingStatus = 3; ResponseStatus = 3; BusyStatus = 0
    Recipients = @((Osoba 'Ja' 'ja@firma.pl' 0 1), (Osoba 'Ewa' '/o=x/cn=ewa' 4 2), (Osoba 'Sala 3' 'sala@firma.pl' 3 3)) }
  $s = [Skrzynka]::new(); $s.f = [pscustomobject]@{ Name = 'Kalendarz'; Items = [Lista]::new(@($w)); Folders = @() }
  $n = [Sesja]::new(); $n.CurrentUser = [pscustomobject]@{ Address = '/o=x/cn=ja' }; $n.Accounts = @([pscustomobject]@{ SmtpAddress = 'ja@firma.pl' }); $n.Stores = @($s)
  $o = [Outlook]::new(); $o.s = $n; $o
}
"""


@z_pwsh
def test_prawdziwy_powershell_kalendarz_z_otwartego_outlooka(pwsh, monkeypatch):
    udawany = UDAWANY_OUTLOOK + "function OkOtwarty($Id) { Udawany }\n"
    monkeypatch.setattr(windows_skrypty, "KALENDARZ", udawany + windows_skrypty.KALENDARZ)
    teraz = datetime.now().astimezone()
    [w] = wa.wydarzenia(teraz, teraz + timedelta(days=1), [])
    assert (w["tytul"], w["wolny"], w["odrzucone"], w["notatki"]) == ("Przegląd", True, False, "notatka")
    assert [(o["nazwa"], o["adres"], o["stan"], o["typ"], o["ja"]) for o in w["osoby"]] == [
        ("Ja", "ja@firma.pl", 2, 1, True),
        ("Ewa", "ewa@firma.pl", 3, 1, False),
        ("Sala 3", "sala@firma.pl", 2, 3, False),
    ]
    [w] = wa.wydarzenia(teraz, teraz + timedelta(days=1), [], krotko=True)
    assert w["osoby"] == [] and not w["notatki"]


@z_pwsh
@pytest.mark.parametrize("dziala", [False, True])
def test_prawdziwy_powershell_kalendarz_nie_otwiera_outlooka(pwsh, monkeypatch, dziala):
    """Outlooka nie ma na liście otwartych: podłączamy się tylko do działającego procesu, a zamkniętego nie ruszamy."""
    proces = "[pscustomobject]@{ SessionId = (Microsoft.PowerShell.Management\\Get-Process -Id $PID).SessionId }"
    udawany = (
        UDAWANY_OUTLOOK
        + "function OkOtwarty($Id) { $null }\nfunction Polacz-Program($Program) { Udawany }\n"
        + f"function Get-Process($Name, $Id) {{ if ($Id -or ${str(dziala).lower()}) {{ {proces} }} }}\n"
    )
    skrypt = windows_skrypty.KALENDARZ.replace("[Type]::GetTypeFromProgID('Outlook.Application')", "$true")
    monkeypatch.setattr(windows_skrypty, "KALENDARZ", udawany + skrypt)
    teraz = datetime.now().astimezone()
    okres = (teraz, teraz + timedelta(days=1), [])
    assert len(wa.wydarzenia(*okres)) == 1
    if dziala:
        assert len(wa.wydarzenia(*okres, otworz=False)) == 1
    else:
        with pytest.raises(wa.OutlookZamkniety):
            wa.wydarzenia(*okres, otworz=False)


@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("en", [False, True])
@pytest.mark.parametrize(
    ("odpowiedz", "pl", "ang"),
    [
        ({"wyjscie": "zle", "stan": {"kod": 3}}, "program zwrócił błąd (kod 3)", "returned an error (code 3)"),
        ({"stan": {"ok": False, "id": "x", "tekst": "bum"}}, "Błąd: bum", "Error: bum"),
        (
            {"stan": {"ok": False, "id": "x", "tekst": "OK_BRAK|Excel.Application|0x80040154"}},
            "Program Excel nie jest zainstalowany",
            "The app Excel isn’t installed",
        ),
        ({"polityka": True}, "blokuje polityka firmy", "Company policy"),
    ],
)
def test_karta_z_nieudanym_poleceniem_nie_mowi_zrobione(ps, monkeypatch, odpowiedz, pl, ang, en):
    """To samo co na Macu (test_ekran_wlasciciela.py): po nieudanym kroku człowiek nie czyta „Zrobione”."""
    from openkamil import narzedzia, szkice
    from openkamil.__main__ import migruj
    from openkamil.kanaly import slowa_kart
    from openkamil.pamiec import Gdzie
    from openkamil.rozmowa.model import Miejsce

    migruj()
    n = replace(narzedzie(), wlaczone=lambda: True, dla=lambda _p: True)
    monkeypatch.setattr(narzedzia, "NARZEDZIA", [*(x for x in narzedzia.NARZEDZIA if x.nazwa != n.nazwa), n])
    ps.odpowiedz(odpowiedz)
    ania = "slack:T1:UANIA"
    p = narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T1", autor="UANIA"), kto=ania, miejsce=Miejsce("slack", "T1", "C1", "1.1")
    )
    p.jezyk_karty = en
    wynik, _ = narzedzia.wywolaj(p, n.nazwa, {"polecenie": "New-Item C:\\Dane\\x.txt", "co": "robię plik"})
    assert len(p.szkice) == 1, wynik
    r = szkice.zatwierdz(p.szkice[-1], ania)
    po = slowa_kart.po_decyzji(szkice.szkic(r.szkic.id))
    assert not r.ok and po.znak == "warning" and (ang if en else pl) in po.reszta, po
    assert not any(x in f"{r.tekst} {po.glowa} {po.reszta}" for x in ("Zrobione", "Done", "Co dalej"))
