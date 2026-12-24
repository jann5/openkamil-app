"""Zakłada wymyślone dane kodem starszej wersji OpenKamil: tak wygląda komputer człowieka tuż przed aktualizacją.

Uruchamia się z kodem tej starszej wersji, nie bieżącej. Odtworzenie zapisanego obrazu danych:

    git worktree add --detach /tmp/ok-stara b30492a
    OPENKAMIL_KATALOG_DANYCH=/tmp/ok-dane/dane PYTHONPATH=/tmp/ok-stara/src python tests/aktualizacja/zasiej.py
    python -c "import shutil; shutil.make_archive('tests/aktualizacja/dane-1797714107', 'zip', '/tmp/ok-dane/dane')"

Wszystkie osoby, firmy, adresy i hasło są zmyślone.
"""

import json
import sys
from datetime import UTC, datetime, timedelta

from openkamil import kolejka, pamiec, pamiec_firma, pamiec_md, rutyny, szkice, zgody
from openkamil.__main__ import migruj
from openkamil.config import ustawienia
from openkamil.dane_osoby import zapisz_konto
from openkamil.db import sesja
from openkamil.db.modele import (
    Meta,
    MiejsceTeams,
    ProwadzonyWatek,
    Rutyna,
    WiadomoscAplikacji,
    WiadomoscTeams,
    ZdarzenieRozmowy,
    ZlecenieWKolejce,
)
from openkamil.poczta import konta
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.rutyny.pora import CODZIENNIE, Pora, termin
from openkamil.szkice import Podglad

TERAZ = datetime.now(UTC).replace(microsecond=0)
ANIA = "slack:T1:UANIA"
G = pamiec.Gdzie("wlasciciel", "slack:T1", autor="UANIA")
WL = pamiec.Gdzie()


def rozmowy() -> None:
    with sesja() as s:
        for i, (autor, tekst, kamil) in enumerate(
            [("UANIA", "Zrób raport sprzedaży", False), ("UKAMIL", "Raport gotowy: 12 faktur.", True)]
        ):
            s.add(
                ZdarzenieRozmowy(
                    kanal="slack", zespol="T1", rozmowa="C1", watek="100.1", wiadomosc=f"100.{i + 1}",
                    rodzaj="wiadomosc", autor=autor, tekst=tekst, od_kamila=kamil, zapisano=TERAZ,
                )
            )  # fmt: skip
        s.add(
            ProwadzonyWatek(kanal="slack", zespol="T1", rozmowa="C1", watek="100.1", zlecajacy="UANIA", utworzono=TERAZ)
        )
        s.add(WiadomoscAplikacji(utworzono=TERAZ, watek="w1", tytul="Raport", tekst="Już pokazany", odebrana=True))
        s.add(WiadomoscAplikacji(utworzono=TERAZ, watek="w1", tytul="Raport", tekst="Czeka na okno", odebrana=False))
        s.add(MiejsceTeams(rozmowa="19:abc", zespol="t1", rodzaj="channel", nazwa="Biuro", ostatnio=TERAZ))
        s.add(
            WiadomoscTeams(
                zespol="t1", rozmowa="19:abc", watek="1", wiadomosc="1", autor="29:ola", imie="Ola",
                tekst="Kiedy spotkanie?", czas=TERAZ,
            )
        )  # fmt: skip


def wiedza() -> None:
    pamiec.zapisz_fakt(G, "Klient Zielony Dom płaci w 14 dni", temat="Zielony Dom")
    pamiec.zapisz_fakt(WL, "Wolę krótkie odpowiedzi", zakres="osoba", rodzaj="preferencja")
    for n in (1, 2):
        pamiec.zapisz_procedure(
            G, "Raport tygodniowy", f"Krok {n}: zbierz faktury.", opis="raport", powod=f"wersja {n}"
        )
    pamiec_firma.ustaw(WL, {"nazwa": "Zielony Dom Test", "nip": "5252344078"}, autor="Ania")
    cennik = ustawienia().katalog_danych / "cennik.csv"
    cennik.write_text("nazwa;cena;jednostka\nMalowanie;25,00;m2\nTynk;40,00;m2\n", encoding="utf-8")
    pamiec_firma.importuj_cennik(WL, cennik)
    pamiec_md.odswiez_kopie(wymus=True)


def ustawienia_osoby() -> None:
    zapisz_konto(imie="Ania", email="ania@test.local", firma="Zielony Dom Test")
    for nazwa, dane in {
        "foldery-mac.json": ["/Volumes/wymyslony/Faktury"],
        "wybor_pracy.json": {"model": "sonnet"},
        "telefon.json": {"wlaczony": False},
    }.items():
        (ustawienia().katalog_danych / nazwa).write_text(json.dumps(dane), encoding="utf-8")
    konta.dodaj(
        konta.Konto(
            id=konta.nowe_id("biuro@test.local"), adres="biuro@test.local", nazwa="Biuro", imap_host="127.0.0.1",
            imap_port=1, smtp_host="127.0.0.1", smtp_port=1, login="biuro", tls="brak",
        ),
        "wymyslone-haslo",
    )  # fmt: skip


def stale_zadania() -> dict[str, int]:
    dm = rutyny.Gdzie("slack", "T1", "D1", True)
    pora = Pora(CODZIENNIE, 9)

    def zaloz(nazwa: str, gdzie: rutyny.Gdzie, tresc: str, pora: Pora = pora, **kw) -> int:
        return rutyny.zaloz(
            wlasciciel="wlasciciel" if gdzie.kanal == "aplikacja" else "UANIA",
            gdzie=gdzie, tresc=tresc, nazwa=nazwa, pora=pora, strefa="Europe/Warsaw", **kw,
        )  # fmt: skip

    ids = {
        "dm": zaloz("raport", dm, "przygotuj raport z faktur"),
        "kanal": zaloz("kanał bez zgody", rutyny.Gdzie("slack", "T1", "C1", False), "podsumuj dzień"),
        "kanal_zgoda": zaloz("kanał ze zgodą", rutyny.Gdzie("slack", "T1", "C2", False), "napisz plan dnia"),
        "aplikacja": zaloz(
            "dopisek", rutyny.Gdzie("aplikacja", "", "w1", True), "Dopisz linię „dzień” do pliku. Rób to bez pytania."
        ),
        "wstrzymane": zaloz("wstrzymane", dm, "nie ruszaj"),
        "zalegle": zaloz("zadzwoń", dm, "zadzwoń do Zielonego Domu", przypomnienie=True, pora=raz(2)),
        "przyszle": zaloz("faktura", dm, "wyślij fakturę", przypomnienie=True, pora=raz(3)),
    }
    z = zgody.dla_rutyny(
        ids["kanal_zgoda"], zgody.Slowa(ANIA, "wysyłaj plan dnia na kanał C2 codziennie", "C2"), zgody.SLACK_WPIS,
        ("slack:T1:C2",), opis="plan dnia na kanał", wazna_do=TERAZ + timedelta(days=300),
    )  # fmt: skip
    with sesja() as s:
        s.get(Rutyna, ids["kanal_zgoda"]).zgoda_id = z.id
        s.get(Rutyna, ids["wstrzymane"]).aktywna = False
        # Komputer był wyłączony, gdy przypadał termin: przypomnienie jest zaległe, reszta przed terminem.
        s.get(Rutyna, ids["zalegle"]).nastepna = TERAZ - timedelta(hours=1)
    return ids


def raz(godzin: int) -> Pora:
    p = termin(f"za {godzin} godziny", TERAZ, "Europe/Warsaw")
    assert p is not None
    return p


def karty_i_zgody() -> dict[str, int]:
    def karta(linia: str) -> int:
        a = {"plik": "proba.txt", "linia": linia}
        m = Miejsce("slack", "T1", "C1", "100.1")
        return szkice.zapisz(G, ANIA, "plik_dopisz", a, Podglad("Dopisać linię do pliku proba.txt", linia), m).id

    zgody.dodaj_wlasny_adres(ANIA, "ania@test.local", "konto")
    zgody.udziel(
        zgody.Dzialanie(ANIA, zgody.MAIL, ("mail:ola@test.local",), "raport"), zgody.Przycisk(ANIA, wlasciciel=True)
    )
    return {"pierwsza": karta("pierwsza"), "druga": karta("druga"), "odrzucona": karta("odrzucona")}


def zlecenia() -> dict[str, int]:
    """Aplikację zamknięto w trakcie pracy: dwa zlecenia przerwane, jedno czekające i jedno skończone."""
    ids = {}
    for nazwa, tekst in (
        ("pracuje", "policz faktury"),
        ("po_wysylce", "wyślij ofertę"),
        ("czeka", "sprawdź cennik"),
        ("gotowe", "stare zlecenie"),
    ):
        m = Miejsce("slack", "T1", "C9" if nazwa == "po_wysylce" else "D1", f"200.{len(ids)}")
        zl = Zlecenie(m, "UANIA", tekst, [], True)
        with sesja() as s:
            w = ZlecenieWKolejce(
                stan="czeka", zrodlo="rozmowa", kanal="slack", zespol="T1", rozmowa=m.rozmowa, watek=m.watek,
                wiadomosc=m.watek, zlecajacy="UANIA", dane=kolejka.zapisz(zl, m.watek), proby=0, utworzono=TERAZ,
            )  # fmt: skip
            s.add(w)
            s.flush()
            ids[nazwa] = w.id
    with sesja() as s:
        for nazwa, id_ in ids.items():
            w = s.get(ZlecenieWKolejce, id_)
            if nazwa in ("pracuje", "po_wysylce"):
                w.stan, w.proby, w.zaczeto, w.sygnal_zycia = "pracuje", 1, TERAZ, TERAZ
            elif nazwa == "gotowe":
                w.stan, w.proby, w.zaczeto, w.zakonczono = "gotowe", 1, TERAZ, TERAZ
    # Zlecenie zdążyło pokazać kartę, zanim padł komputer: powtórka od nowa mogłaby zrobić to samo drugi raz.
    a = {"plik": "proba.txt", "linia": "z przerwanego"}
    m = Miejsce("slack", "T1", "C9", "200.1")
    szkice.zapisz(G, ANIA, "plik_dopisz", a, Podglad("Dopisać linię do pliku proba.txt", "z przerwanego"), m)
    return ids


def main() -> None:
    migruj()
    rozmowy()
    wiedza()
    ustawienia_osoby()
    ids = {"rutyny": stale_zadania(), "karty": karty_i_zgody(), "zlecenia": zlecenia()}
    szkice.odrzuc(ids["karty"]["odrzucona"], ANIA)
    with sesja() as s:
        s.add(Meta(klucz="proba_aktualizacji", wartosc=json.dumps(ids | {"kiedy": TERAZ.isoformat()})))
    print(json.dumps(ids), file=sys.stderr)


if __name__ == "__main__":
    main()
