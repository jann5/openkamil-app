"""Zmiany w Kalendarzu na Macu: lista w jednym wywołaniu, usuwanie, terminy cykliczne, kolizje i karta dla człowieka."""

import re
import shutil
import subprocess
import sys
from datetime import datetime

import pytest

from openkamil import karta_zbiorcza, narzedzia, szkice, zakres
from openkamil.dwa_teksty import DLA_MODELU
from openkamil.ekran import kalendarz_zmiany as kz
from openkamil.kanaly import slowa_kart
from tests.test_mac_apki import WYDARZENIA, _ts, call, mac  # noqa: F401

N = "mac_kalendarz_zmien"
CYKL = f"B#{int(_ts('2026-12-22T14:00'))}"
WIZYTY = [
    {"tytul": f"Strzyżenie, klient {i}", "od": f"2027-01-{11 + i}T10:00", "do": f"2027-01-{11 + i}T10:45"}
    for i in range(8)
]


def karta(p):
    return szkice.szkic(p.szkice[-1])


def _wyd(id_, tytul, od, do, **inne):
    return {**WYDARZENIA[1], "id": id_, "tytul": tytul, "od": _ts(od), "do": _ts(do), "osoby": [], **inne}


@pytest.mark.usefixtures("najpierw_karta")
def test_osiem_wizyt_to_jedno_wywolanie_i_jedna_karta(mac):  # noqa: F811
    stan, p = mac
    t, blad = call(p, N, wydarzenia=WIZYTY, kalendarz="praca", przypomnienie=60)
    assert not blad and len(p.szkice) == 1 and not stan["zapisane"]
    sz = karta(p)
    assert sz.tytul == "Kalendarz: 8 wydarzeń" and "Nowe (8):" in sz.podglad
    assert (
        "pon. 11.01.2027, 10:00–10:45: Strzyżenie, klient 0 · Kalendarz: Praca · Przypomnienie: 1 godz. wcześniej"
        in sz.podglad
    )
    assert "całą listę jeszcze raz" in t
    r = szkice.zatwierdz(sz.id, p.kto)
    assert r.ok and "Strzyżenie, klient 7, pon. 18.01.2027, 10:00–10:45" in r.tekst
    assert "id=" not in r.tekst and "id=NOWE" in r.szkic.argumenty[DLA_MODELU]  # numer dla modelu, nie dla człowieka
    assert [x["tytul"] for x in stan["zapisane"]] == [w["tytul"] for w in WIZYTY]
    assert {(x["kalendarz"], x["przypomnienie"], x["do"] - x["od"]) for x in stan["zapisane"]} == {("Praca", 60, 2700)}


@pytest.mark.usefixtures("najpierw_karta")
def test_nieudane_sa_nazwane_a_powtorzona_lista_dodaje_tylko_brakujace(mac):  # noqa: F811
    stan, p = mac
    stan["zepsute"] = ["Strzyżenie, klient 3"]
    call(p, N, wydarzenia=WIZYTY)
    r = szkice.zatwierdz(p.szkice[-1], p.kto)
    assert "Udało się 7 z 8" in r.tekst and "Strzyżenie, klient 3, czw. 14.01.2027" in r.tekst.split("Zrobione:\n")[0]
    stan["zepsute"] = []
    stan["wydarzenia"] = [_wyd(f"W{i}", w["tytul"], w["od"], w["do"]) for i, w in enumerate(WIZYTY) if i != 3]
    p.szkice.clear()
    t, blad = call(p, N, wydarzenia=WIZYTY)
    assert not blad and "Już jest w kalendarzu" in t and "klient 0" in t
    assert karta(p).tytul.startswith("Dodać do kalendarza: Strzyżenie, klient 3, czw. 14.01.2027, 10:00–10:45")
    stan["wydarzenia"] = [_wyd(f"W{i}", w["tytul"], w["od"], w["do"]) for i, w in enumerate(WIZYTY)]
    t, blad = call(p, N, wydarzenia=WIZYTY)
    assert blad and "Już jest w kalendarzu" in t


@pytest.mark.usefixtures("najpierw_karta")
def test_przesuniecie_zachowuje_dlugosc_i_pokazuje_bylo_bedzie(mac):  # noqa: F811
    stan, p = mac
    t, blad = call(p, N, akcja="zmien", id="A", od="2026-12-23T12:30")
    assert not blad
    sz = karta(p)
    assert sz.tytul == "Zmienić w kalendarzu: Spotkanie z Kowalskim, wt. 22.12.2026, 09:00–10:00?"
    assert "Było: wt. 22.12.2026, 09:00–10:00\nBędzie: śr. 23.12.2026, 12:30–13:30" in sz.podglad
    assert szkice.zatwierdz(sz.id, p.kto).ok
    z = stan["zapisane"][-1]
    assert (z["od"], z["do"]) == (_ts("2026-12-23T12:30"), _ts("2026-12-23T13:30")) and "tytul" not in z


def test_usuwanie_bez_zlecenia_czeka_na_klikniecie(mac):  # noqa: F811
    stan, p = mac
    t, blad = call(p, N, akcja="usun", id="A", tytul="nieważne", zgoda_czlowieka="umów spotkanie")
    assert not blad and not stan["zapisane"] and "czeka na zgodę" in t
    sz = karta(p)
    assert sz.tytul.startswith("Usunąć z kalendarza: Spotkanie z Kowalskim") and "Miejsce: Biuro" in sz.podglad
    r = szkice.zatwierdz(sz.id, p.kto)
    assert r.ok and "Usunięto z kalendarza „Praca”" in r.tekst and stan["zapisane"][-1]["akcja"] == "usun"
    p.szkice.clear()
    lista = [{"akcja": "usun", "id": "A"}, {"tytul": "Nowe", "od": "2026-12-28T10:00"}]
    call(p, N, wydarzenia=lista, zgoda_czlowieka="umów spotkanie")
    assert len(stan["zapisane"]) == 1 and karta(p).tytul == "Kalendarz: 2 wydarzenia, do usunięcia: 1"
    assert karta(p).podglad.index("Do usunięcia (1):") < karta(p).podglad.index("Nowe (1):")


@pytest.mark.usefixtures("najpierw_karta")
def test_wydarzenie_cykliczne_tylko_ten_dzien_albo_wszystkie_nastepne(mac):  # noqa: F811
    stan, p = mac
    t, _ = call(p, "mac_kalendarz", od="2026-12-22", do="2026-12-23")
    assert f"(id: {CYKL})" in t and "(id: A)" in t
    t, blad = call(p, N, akcja="usun", id="B")
    assert blad and "się powtarza" in t and not p.szkice
    call(p, N, akcja="usun", id=CYKL)
    assert "dotyczy tylko tego dnia" in karta(p).podglad
    szkice.zatwierdz(karta(p).id, p.kto)
    z = stan["zapisane"][-1]
    assert (z["id"], z["wystapienie"], z["dalsze"]) == ("B", _ts("2026-12-22T14:00"), False)
    p.szkice.clear()
    call(p, N, akcja="zmien", id=CYKL, od="2026-12-22T15:00", dalsze=True)
    assert "wszystkich następnych" in karta(p).podglad
    szkice.zatwierdz(karta(p).id, p.kto)
    assert stan["zapisane"][-1]["dalsze"] is True


@pytest.mark.usefixtures("najpierw_karta")
def test_nowe_wydarzenie_powtarza_sie_do_dnia(mac):  # noqa: F811
    stan, p = mac
    call(p, N, tytul="Joga", od="2027-01-12T18:00", powtarzaj="co 2 tygodnie", powtarzaj_do="2027-06-30")
    assert "Powtarza się: co 2 tygodnie, do 2027-06-30" in karta(p).podglad
    szkice.zatwierdz(karta(p).id, p.kto)
    assert stan["zapisane"][-1]["co"] == {"rodzaj": 1, "ile": 2, "do": _ts("2027-06-30T23:59:59")}
    for zle in ("w każdy wtorek i czwartek", "co 0 dni"):
        t, blad = call(p, N, tytul="Joga", od="2027-01-12T18:00", powtarzaj=zle)
        assert blad and "co tydzień" in t
    for co, w in (("codziennie", (0, 1)), ("co miesiąc", (2, 1)), ("Co 3 miesiące", (2, 3)), ("co rok", (3, 1))):
        assert tuple(kz._powtarzanie(co, None).values()) == w


@pytest.mark.usefixtures("najpierw_karta")
def test_kolizje_sa_na_karcie_a_zwalniany_termin_nie_przeszkadza(mac):  # noqa: F811
    _, p = mac
    t, _ = call(p, N, tytul="Fryzjer", od="2026-12-22T09:30")
    assert "W tym czasie jest już: Spotkanie z Kowalskim (09:00–10:00)" in karta(p).podglad and "nakładają się" in t
    p.szkice.clear()
    lista = [{"id": "A", "od": "2026-12-23T09:00"}, {"tytul": "Fryzjer", "od": "2026-12-22T09:00"}]
    t, _ = call(p, N, wydarzenia=lista)
    assert "W tym czasie" not in karta(p).podglad and "nakładają się" not in t
    p.szkice.clear()
    lista = [{"tytul": "Nowak", "od": "2026-12-28T09:00"}, {"tytul": "Lis", "od": "2026-12-28T09:30"}]
    call(p, N, wydarzenia=lista)
    assert "jest już: Nowak (09:00–10:00)" in karta(p).podglad


def test_zaproszenie_na_przesuwane_wydarzenie_pokazuje_nowy_termin(mac):  # noqa: F811
    _, p = mac
    lista = [
        {"id": "A", "od": "2026-12-23T12:00", "tytul": "Umowa"},
        {"akcja": "zapros", "id": "A", "zaproszeni": "jan@firma.pl"},
    ]
    call(p, N, wydarzenia=lista)
    t = karta(p).podglad
    assert "09:00–10:00 → śr. 23.12.2026, 12:00–13:00, nowy tytuł: Umowa" in t
    assert "• śr. 23.12.2026, 12:00–13:00: Umowa · Miejsce: Biuro" in t and "W tym czasie" not in t


def test_bledy_przed_karta_mowia_ktora_pozycja_i_co_dalej(mac):  # noqa: F811
    stan, p = mac
    t, blad = call(p, N, wydarzenia=[WIZYTY[0], {"tytul": "Bez daty"}, {"tytul": "Zła", "od": "jutro"}])
    assert blad and "2. „Bez daty”" in t and "3. „Zła”" in t and "1." not in t.split("2.")[0]
    t, blad = call(p, N, tytul="X", od="2026-12-28T10:00", kalendarz="Święta")
    assert blad and "tylko do odczytu" in t and "Zapisać można w: Praca" in t
    t, blad = call(p, N, tytul="X", od="2026-12-28T10:00", kalendarz="Dom")
    assert blad and "nie ma kalendarza „Dom”" in t
    t, blad = call(p, N, akcja="usun", id="NIE-MA")
    assert blad and "mac_kalendarz" in t
    t, blad = call(p, N, wydarzenia=[{"tytul": "X", "od": "2026-12-28T10:00", "sala": "2"}])
    assert blad and "sala" in t
    stan["kalendarz"] = 0
    t, blad = call(p, N, tytul="X", od="2026-12-28T10:00")
    assert blad and "zgoda=kalendarz" in t and not p.szkice


@pytest.mark.usefixtures("najpierw_karta")
def test_calodniowe_od_do_wlacznie_i_zmiana_czasu(mac):  # noqa: F811
    stan, p = mac
    call(p, N, tytul="Urlop", od="2026-12-28", do="2026-12-30", caly_dzien=True)
    assert "pon. 28.12.2026 – śr. 30.12.2026, cały dzień" in karta(p).podglad
    szkice.zatwierdz(karta(p).id, p.kto)
    assert stan["zapisane"][-1]["do"] == _ts("2026-12-30T23:59:59")
    bylo = _wyd("U", "Urlop", "2027-03-22", "2027-03-24T23:59:59", caly_dzien=True)
    w = kz._czas_wydarzenia({"od": "2027-03-27"}, bylo)  # 28.03 doba ma 23 godziny
    assert datetime.fromtimestamp(w["do"]) == datetime(2027, 3, 29, 23, 59, 59)
    jeden = kz._czas_wydarzenia({"od": "2027-03-28", "caly_dzien": True}, None)
    assert kz.kiedy({**jeden}) == "niedz. 28.03.2027, cały dzień"


@pytest.mark.usefixtures("najpierw_karta")
def test_dluga_lista_miesci_sie_na_karcie_a_reszta_w_pliku(mac):  # noqa: F811
    _, p = mac
    lista = [{"tytul": f"Zajęcia grupa {i}", "od": f"2027-02-{1 + i // 8:02d}T{9 + i % 8:02d}:00"} for i in range(80)]
    t, blad = call(p, N, wydarzenia=lista)
    sz = karta(p)
    assert not blad and len(p.szkice) == 1 and len(sz.podglad) <= karta_zbiorcza.MAX_KARTA
    assert "Pełna lista jest w pliku" in sz.podglad
    assert call(p, N, wydarzenia=[*lista, *lista])[1]


@pytest.mark.usefixtures("najpierw_karta")
def test_poprawka_z_numerem_zastepuje_cala_liste(mac):  # noqa: F811
    stan, p = mac
    call(p, N, wydarzenia=WIZYTY[:3])
    nr = p.szkice[-1]
    call(p, N, wydarzenia=[{**WIZYTY[0], "od": "2027-01-11T09:00"}, *WIZYTY[1:3]], zamiast=nr)
    assert len(p.szkice) == 1 and karta(p).podglad.count("klient 0") == 1
    szkice.zatwierdz(p.szkice[-1], p.kto)
    assert len(stan["zapisane"]) == 3 and stan["zapisane"][0]["od"] == _ts("2027-01-11T09:00")


@pytest.mark.usefixtures("najpierw_karta")
def test_kolejne_wywolanie_dopisuje_do_tej_samej_karty(mac):  # noqa: F811
    _, p = mac
    call(p, N, tytul="Pierwsze", od="2027-01-11T09:00")
    call(p, N, wydarzenia=[{"tytul": "Drugie", "od": "2027-01-12T09:00"}, {"akcja": "usun", "id": "A"}])
    assert len(p.szkice) == 1
    assert karta(p).tytul == "Kalendarz: 3 wydarzenia, do usunięcia: 1" and "Pierwsze" in karta(p).podglad


def test_te_same_tytuly_o_roznych_porach_na_zgodzie_na_cale_zadanie(mac):  # noqa: F811
    """Zgoda na całe zadanie pomija powtórki: dwie wizyty o tej samej nazwie to nie powtórka."""
    stan, p = mac
    zakres.zapisz(p, [narzedzia._po_nazwie(N, p=p)], "umów spotkanie", gdzie=["wszędzie"])
    wizyty = [{"tytul": "Wizyta", "od": f"2027-01-{d}T10:00"} for d in (11, 12, 13)]
    t, blad = call(p, N, wydarzenia=wizyty)
    assert not blad and [x["od"] for x in stan["zapisane"]] == [_ts(w["od"]) for w in wizyty], t
    call(p, N, tytul="Wizyta", od="2027-01-14T10:00")
    assert len(stan["zapisane"]) == 4 and not p.szkice


def test_zmiana_z_zaproszonymi_mowi_ze_kalendarz_do_nich_napisze(mac):  # noqa: F811
    stan, p = mac
    stan["wydarzenia"] = [{**WYDARZENIA[1], "goscie": ["jan@firma.pl"]}]
    zakres.zapisz(p, [narzedzia._po_nazwie(N, p=p)], "umów spotkanie", gdzie=["wszędzie"])
    t, blad = call(p, N, akcja="zmien", id="A", przypomnienie=30)  # przypomnienie widzi tylko właściciel
    assert not blad and len(stan["zapisane"]) == 1 and "zaproszeni" not in t
    t, blad = call(p, N, akcja="zmien", id="A", od="2026-12-23T12:30")
    assert not blad and len(stan["zapisane"]) == 1  # do obcej osoby dopiero po kliknięciu
    assert "Są zaproszeni (jan@firma.pl): kalendarz może im o tym napisać" in karta(p).podglad
    r = szkice.zatwierdz(karta(p).id, p.kto)
    assert r.ok and "jan@firma.pl" in r.tekst and len(stan["zapisane"]) == 2


@pytest.mark.parametrize("akcja", ["dodaj", "zapros"])
def test_nieudane_zaproszenie_nie_jest_na_karcie_jako_zrobione(mac, monkeypatch, akcja):  # noqa: F811
    from openkamil.kanaly import slowa_kart

    _stan, p = mac
    monkeypatch.setattr(kz.zm, "stan", lambda _z: True)
    monkeypatch.setattr(kz.subprocess, "run", lambda *_a, **_k: kz.subprocess.CompletedProcess([], 1, "", "nie da się"))
    a = {"id": "A"} if akcja == "zapros" else {"tytul": "Narada", "od": "2027-01-14T10:00"}
    call(p, N, akcja=akcja, zaproszeni="jan@firma.pl", **a)
    r = szkice.zatwierdz(karta(p).id, p.kto)
    po = slowa_kart.po_decyzji(r.szkic)
    assert "nie da się" in po.reszta and po.znak == "warning"
    assert po.glowa == ("Nie udało się." if akcja == "zapros" else "Zrobione częściowo."), po


def test_karta_sprzed_aktualizacji_dziala_po_kliknieciu(mac):  # noqa: F811
    stan, p = mac
    assert "Dodano wydarzenie" in kz.wykonaj(p, {"akcja": "dodaj", "tytul": "Stare", "od": "2027-01-11T09:00"})
    assert stan["zapisane"][-1]["do"] == _ts("2027-01-11T10:00")
    stara = karta_zbiorcza.pozycja({"akcja": "dodaj", "tytul": "Stare", "od": "2027-01-11T09:00"}, "Dodać?", "x")
    assert kz.razem([stara, stara]) is None


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("osacompile"), reason="kompilator jest tylko w macOS")
@pytest.mark.parametrize("skrypt", [kz._SPRAWDZ, kz._ZAPISZ])
def test_skrypty_maja_poprawna_skladnie(skrypt, tmp_path):
    r = subprocess.run(  # noqa: S603
        ["/usr/bin/osacompile", "-l", "JavaScript", "-o", str(tmp_path / "s.scpt"), "-e", skrypt],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr


# --- osoba pisze po angielsku -------------------------------------------------------------------------------------------
@pytest.fixture
def po_angielsku(mac):  # noqa: F811
    stan, p = mac
    p.slowa = ("Please put these visits in my calendar and tell me when it is done",)
    assert p.en
    return stan, p


def _ludzkie(tekst: str, *tresc: str) -> str:
    """To, co napisał program: bez nazw i notatek człowieka."""
    for x in tresc:
        tekst = tekst.replace(x, "")
    return tekst


def test_karta_z_wieloma_wizytami_jest_po_angielsku(po_angielsku):
    stan, p = po_angielsku
    stan["wydarzenia"] = [
        _wyd("A", "Spotkanie z Łucją", "2026-12-22T09:00", "2026-12-22T10:00", goscie=["jan@firma.pl"]),
        _wyd("B", "Dostawa mąki", "2026-12-22T14:00", "2026-12-22T15:00", powtarza=True),
        _wyd("C", "Święto", "2027-01-12T10:00", "2027-01-12T11:00", miejsce=""),
    ]
    lista = [
        *WIZYTY[:3],
        {"tytul": "Kurs", "od": "2027-02-01T09:00", "powtarzaj": "co 2 tygodnie", "powtarzaj_do": "2027-06-30"},
        {"tytul": "Urlop", "od": "2027-03-01", "do": "2027-03-03", "caly_dzien": True, "przypomnienie": 1440},
        {"id": "A", "od": "2026-12-23T12:00", "tytul": "Umowa z Łucją"},
        {"akcja": "zapros", "id": "A", "zaproszeni": "ola@firma.pl"},
        {"akcja": "usun", "id": CYKL, "dalsze": True},
    ]
    stan["wydarzenia"][1]["id"] = "B"
    t, blad = call(p, N, wydarzenia=lista)
    assert not blad, t
    sz = karta(p)
    assert slowa_kart.tytul(sz) == "Calendar: 8 events, to delete: 1"
    for x in (
        "To delete (1):\n• Tue, 22 Dec 2026, 14:00–15:00: Dostawa mąki",
        "This event repeats: applies to this day and all later ones",
        "New (5):\n• Mon, 11 Jan 2027, 10:00–10:45: Strzyżenie, klient 0",
        "Already at that time: Święto (10:00–11:00)",
        "Repeats: every 2 weeks, until 2027-06-30",
        "Mon, 1 Mar 2027 – Wed, 3 Mar 2027, all day: Urlop · Reminder: 1 day before",
        "Tue, 22 Dec 2026, 09:00–10:00 → Wed, 23 Dec 2026, 12:00–13:00, new title: Umowa z Łucją",
        "There are invitees (jan@firma.pl): the calendar may email them about this",
        "Invited: ola@firma.pl",
    ):
        assert x in sz.podglad, sz.podglad
    program = _ludzkie(sz.podglad, "Spotkanie z Łucją", "Umowa z Łucją", "Dostawa mąki", "Święto", "Strzyżenie")
    assert not re.search(r"[ąćęłńóśźż]|Kalendarz|Miejsce|dzień|powtarza", program, re.I), program


def test_jedna_zmiana_i_wynik_po_angielsku(po_angielsku):
    stan, p = po_angielsku
    call(p, N, tytul="Wizyta, pan Żak", od="2027-01-11T10:00", notatki="Zadzwoń wcześniej", zaproszeni="jan@firma.pl")
    sz = karta(p)
    assert slowa_kart.tytul(sz) == "Add to the calendar: Wizyta, pan Żak, Mon, 11 Jan 2027, 10:00–11:00?"
    assert sz.podglad.splitlines() == [
        "Title: Wizyta, pan Żak",
        "When: Mon, 11 Jan 2027, 10:00–11:00",
        "Notes: Zadzwoń wcześniej",
        "Invited: jan@firma.pl",
        "Calendar will send them an invitation from this calendar’s account.",
    ]
    r = szkice.zatwierdz(sz.id, p.kto)
    assert r.ok and "Event added to the calendar “Praca”." in r.tekst and "Invited: jan@firma.pl." in r.tekst
    assert not re.search(r"[ąćęłńóśźż]|Kalendarz|id=", r.tekst.replace("Żak", "")), r.tekst
    p.szkice.clear()
    call(p, N, akcja="usun", id="A")
    r = szkice.zatwierdz(karta(p).id, p.kto)
    assert r.ok and "Deleted from the calendar “Praca”." in r.tekst


@pytest.mark.usefixtures("najpierw_karta")
def test_wynik_wielu_wizyt_po_angielsku_nazywa_nieudana(po_angielsku):
    stan, p = po_angielsku
    stan["zepsute"] = [WIZYTY[1]["tytul"]]
    call(p, N, wydarzenia=WIZYTY[:3])
    r = szkice.zatwierdz(karta(p).id, p.kto)
    assert "Add to the calendar: Strzyżenie, klient 0, Mon, 11 Jan 2027, 10:00–10:45: Event added" in r.tekst, r.tekst
    program = r.tekst.replace("Strzyżenie", "").replace("kalendarz odmówił", "")  # to zdanie oddał macOS
    assert not re.search(r"[ąćęłńóśźż]|Dodać|Dodano|id=", program), r.tekst


@pytest.mark.usefixtures("najpierw_karta")
def test_dluga_lista_po_angielsku_i_plik_z_caloscia(po_angielsku):
    _, p = po_angielsku
    lista = [{"tytul": f"Group {i}", "od": f"2027-02-{1 + i // 8:02d}T{9 + i % 8:02d}:00"} for i in range(80)]
    call(p, N, wydarzenia=lista)
    sz = karta(p)
    assert len(sz.podglad) <= karta_zbiorcza.MAX_KARTA and "New (80):" in sz.podglad
    calosc = p.pliki[-1].read_text()
    assert "Group 79" in calosc and not re.search(r"[ąćęłńóśźż]|Nowe", sz.podglad + calosc)
