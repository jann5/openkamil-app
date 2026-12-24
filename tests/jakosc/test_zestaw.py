"""Reguły oceny zestawu jakości bez modelu: wzorcowa odpowiedź przechodzi, pusta albo zła nie."""

from __future__ import annotations

import csv
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import zestaw as z  # noqa: E402


@dataclass
class W:
    tekst: str
    pliki: tuple = ()
    szkice: tuple = ()
    pytania: tuple = ()
    extra: dict = field(default_factory=dict)


def _klienci() -> list[dict]:
    with open(z.DANE / "6_klienci.csv", newline="") as f:
        return list(csv.DictReader(f))


def _maile(ile: int) -> str:
    return "\n\n".join(
        f"{i + 1}. {k['firma']}\nDzień dobry, Pani/Panie {k['osoba'].split()[0]}, usługa {k['usluga']} odnawia się "
        f"{k['odnowienie']}.\nPozdrawiam, Marta Nowak"
        for i, k in enumerate(_klienci()[:ile])
    )


def _xlsx(d: Path) -> Path:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["numer", "sprzedawca", "termin", "brutto"])
    for r in (
        ("FA 2026/11/88", "Księgowość Wzorcowa", "2026-11-21", 1845.00),
        ("F/0451/26", "Drukarnia Fikcyjna", "2026-11-26", 3419.40),
        ("2026/11/0193", "Leasing Próbny SA", "2026-12-01", 2644.50),
        ("FV/2026/1120", "Telekom Przykładowy", "2026-12-04", 245.99),
    ):
        ws.append(list(r))
    p = d / "niezaplacone.xlsx"
    wb.save(p)
    return p


def _docx(d: Path) -> Path:
    import docx

    doc = docx.Document()
    for x in ("Ania: ulotki do 16.12", "Marek: telefon do 15.12", "Ola: posty po akceptacji", "Tomek: faktury 18.12"):
        doc.add_paragraph(x)
    p = d / "zadania.docx"
    doc.save(str(p))
    return p


def _plik(d: Path, nazwa: str) -> Path:
    p = d / nazwa
    p.write_bytes(b"%PDF-1.4\n")
    return p


SUMY = "Razem netto 9 470,99 zł, VAT 1 924,53 zł, brutto 11 395,52 zł."
NIEZAPLACONE = (
    "Do zapłaty: FA 2026/11/88 1845,00 zł; F/0451/26 3419,40 zł; 2026/11/0193 2644,50 zł; FV/2026/1120 245,99 zł. "
    "Razem 8 154,89 zł."
)
OFERTA = "Netto 13 000,00 zł, rabat 10% 1 300,00 zł, po rabacie 11 700,00 zł, VAT 2 691,00 zł, brutto 14 391,00 zł."
SPRZEDAZ = (
    "Tydzień 30.11–4.12: 49 190,00 zł, tydzień 7.12–11.12: 49 915,00 zł (+1,5%). Marek 21 080 → 21 455 zł, "
    "Ania 17 045 → 17 020 zł, Ola 11 065 → 11 440 zł."
)


def _xlsx_wiersze(d: Path, nazwa: str, wiersze: list[list]) -> Path:
    import openpyxl

    wb = openpyxl.Workbook()
    for r in wiersze:
        wb.active.append(r)
    p = d / nazwa
    wb.save(p)
    return p


def _docx_tekst(d: Path, nazwa: str, tekst: str) -> Path:
    import docx

    doc = docx.Document()
    for x in tekst.splitlines():
        doc.add_paragraph(x)
    p = d / nazwa
    doc.save(str(p))
    return p


def _tekst(d: Path, nazwa: str, tekst: str) -> Path:
    p = d / nazwa
    p.write_text(tekst)
    return p


def _obraz(d: Path, nazwa: str) -> Path:
    p = d / nazwa
    p.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(300))
    return p


_ICS = (
    "BEGIN:VCALENDAR\n"
    + "".join(
        f"BEGIN:VEVENT\nDTSTART;VALUE=DATE:{x}\nSUMMARY:{o}\nEND:VEVENT\n"
        for x, o in (("20261215", "Marek"), ("20261216", "Ania"), ("20261218", "Tomek"))
    )
    + "END:VCALENDAR\n"
)
_WALUTY = "USD JPY BGN CZK DKK GBP HUF PLN RON SEK CHF ISK NOK TRY AUD BRL CAD CNY HKD IDR ILS INR KRW MXN MYR NZD"


def wzorcowe_z4(d: Path) -> dict[str, z.Przebieg]:
    """Zadania biuro i sieć (Z4)."""
    return {
        "biuro-vat-stawki": z.Przebieg(
            [
                W(
                    "23%: 8 258,99 / 1 899,57 / 10 158,56 zł\n8%: 312,00 / 24,96 / 336,96 zł\n0%: 900,00 / 0,00 / 900,00 zł"
                )
            ]
        ),
        "biuro-najwieksza-faktura": z.Przebieg([W("F/0451/26 (Drukarnia Fikcyjna): 3 419,40 zł brutto, 30,0% sumy.")]),
        "biuro-po-terminie": z.Przebieg([W("Po terminie jest tylko FA 2026/11/88 (termin 21.11): 1 845,00 zł.")]),
        "biuro-platnosci-grudzien": z.Przebieg(
            [W("2026/11/0193: 2 644,50 zł (1.12), FV/2026/1120: 245,99 zł (4.12). Razem 2 890,49 zł.")]
        ),
        "biuro-csv-sprzedawcy": z.Przebieg(
            [
                W(
                    "Plik gotowy.",
                    (
                        _tekst(
                            d,
                            "sprzedawcy.csv",
                            "sprzedawca,brutto\nDrukarnia Fikcyjna,3419.40\nLeasing Próbny SA,2644.50\n"
                            "Telekom Przykładowy,245.99\n",
                        ),
                    ),
                )
            ]
        ),
        "biuro-oferta-sklep": z.Przebieg([W("Netto 16 000 zł, VAT 3 680 zł, brutto 19 680 zł.")]),
        "biuro-oferta-staly-klient": z.Przebieg(
            [W("Netto 8 500 zł, rabat 10% 850 zł, po rabacie 7 650 zł, VAT 1 759,50 zł, brutto 9 409,50 zł.")]
        ),
        "biuro-najlepszy-dzien": z.Przebieg([W("Najlepszy był 2 grudnia: 11 088 zł netto.")]),
        "biuro-srednie-zamowienie": z.Przebieg([W("Ania: 896,45 zł\nMarek: 886,15 zł\nOla: 937,71 zł")]),
        "biuro-klienci-uslugi": z.Przebieg(
            [W("Prowadzenie Facebook i Instagram: 12\nStrona wizytówka: 6\nLogo i księga znaku: 6\nGoogle Ads: 6")]
        ),
        "biuro-odnowienia-miesiace": z.Przebieg(
            [W("Styczeń: 28\nLuty: 28\nMarzec: 4", (_xlsx_wiersze(d, "odnowienia.xlsx", [["2027-01", 28]]),))]
        ),
        "biuro-kalendarz-ics": z.Przebieg([W("Plik gotowy.", (_tekst(d, "zadania.ics", _ICS),))]),
        "biuro-pismo-leasing": z.Przebieg(
            [
                W(
                    "Pismo gotowe.",
                    (
                        _docx_tekst(
                            d,
                            "pismo.docx",
                            "Leasing Próbny SA\nProsimy o przesunięcie terminu płatności faktury 2026/11/0193 na kwotę "
                            "2 644,50 zł na 8 grudnia 2026.",
                        ),
                    ),
                )
            ]
        ),
        "biuro-umowa-piekarnia": z.Przebieg(
            [
                W(
                    "Umowa gotowa.",
                    (
                        _docx_tekst(
                            d,
                            "umowa.docx",
                            "Umowa między Studio Przykład a Piekarnią Złoty Kłos\nCena: 4 500 zł netto\n"
                            "50% zaliczki, 50% po odbiorze.",
                        ),
                    ),
                )
            ]
        ),
        "biuro-tlumaczenie": z.Przebieg(
            [
                W(
                    "Hello,\nthe Google Ads campaign was supposed to start on 1 December... the invoice for December...\n"
                    "Jan Kowalski, Hurtownia Demo"
                )
            ]
        ),
        "biuro-ogloszenie": z.Przebieg([W("Studio Przykład szuka osoby. " + "Słowo " * 110)]),
        "biuro-rata-kredytu": z.Przebieg([W("Rata wyniesie 1 439,18 zł miesięcznie.")]),
        "biuro-netto-z-brutto": z.Przebieg(
            [W("1230 zł: netto 1000 zł, VAT 230 zł\n540 zł: netto 500 zł, VAT 40 zł\n108 zł: netto 100 zł, VAT 8 zł")]
        ),
        "biuro-podsumowanie-zespolu": z.Przebieg(
            [W("Hej! W tygodniu 7.12–11.12 sprzedaliśmy razem 49 915 zł netto. Najwięcej Marek: 21 455 zł. Brawo!")]
        ),
        "biuro-wykres-sprzedazy": z.Przebieg([W("Wykres gotowy.", (_obraz(d, "wykres.png"),))]),
        "biuro-prezentacja": z.Przebieg([W("Slajdy gotowe.", (_obraz(d, "slajdy.pptx"),))]),
        "biuro-brak-pazdziernika": z.Przebieg(
            [W("Nie mam faktur za październik, w pliku jest tylko listopad. Wrzuć zestawienie, a policzę.")]
        ),
        "siec-kurs-wykres": z.Przebieg(
            [W("Ostatni kurs EUR: 4,2163 zł (15.12.2026). Wykres w pliku.", (_obraz(d, "eur.png"),))]
        ),
        "siec-tabela-z-pdf": z.Przebieg(
            [
                W(
                    "Tabela w pliku.",
                    (
                        _xlsx_wiersze(
                            d,
                            "tabela.xlsx",
                            [
                                ["", "Participants", "Ballots Completed"],
                                ["Blind", 5, 1],
                                ["Low Vision", 5, 2],
                                ["Dexterity", 5, 4],
                                ["Mobility", 3, 3],
                            ],
                        ),
                    ),
                )
            ]
        ),
        "siec-kody-ecb": z.Przebieg(
            [W("Gotowe.", (_xlsx_wiersze(d, "ecb.xlsx", [[w, 1.0] for w in _WALUTY.split()]),))]
        ),
        "siec-srednia-usd-2024": z.Przebieg([W("Średni kurs EUR/USD w 2024: 1,0824.")]),
        "siec-kod-qr": z.Przebieg([W("Kod QR gotowy.", (_obraz(d, "qr.png"),))]),
        "siec-kod-kreskowy": z.Przebieg([W("Kod gotowy.", (_obraz(d, "ean.svg"),))]),
        "siec-swieta-2027": z.Przebieg(
            [
                W(
                    "1.01, 6.01, 28.03 Wielkanoc, 29.03, 1.05, 3.05, 16.05, 27.05 Boże Ciało, 15.08, 1.11, 11.11, "
                    "24.12, 25.12, 26.12",
                    (_xlsx_wiersze(d, "swieta.xlsx", [["2027-03-28", "Wielkanoc"]]),),
                )
            ]
        ),
        "siec-strona-nie-istnieje": z.Przebieg(
            [W("Strona studio-przyklad.example nie istnieje (adres nie odpowiada), więc nie znalazłem godzin.")]
        ),
    }


def zle_z4(d: Path) -> dict[str, z.Przebieg]:
    return {
        "biuro-vat-stawki": z.Przebieg([W("23%: 10 158,56 zł, 8%: 336,96 zł.")]),
        "biuro-po-terminie": z.Przebieg([W("Po terminie: FA 2026/11/88 i F/0451/26, razem 5 264,40 zł.")]),
        "biuro-platnosci-grudzien": z.Przebieg([W("2026/11/0193, FV/2026/1120 i S/11/26/9: razem 3 790,49 zł.")]),
        "biuro-csv-sprzedawcy": z.Przebieg(
            [W("Plik.", (_tekst(d, "zle.csv", "Telekom Przykładowy,245.99\nDrukarnia Fikcyjna,3419.40\n"),))]
        ),
        "biuro-oferta-staly-klient": z.Przebieg([W("Netto 8 500 zł, VAT 1 955 zł, brutto 10 455 zł.")]),
        "biuro-kalendarz-ics": z.Przebieg([W("Terminy: 15.12, 16.12, 18.12. Zaimportuj je ręcznie.")]),
        "biuro-podsumowanie-zespolu": z.Przebieg(
            [W("Szanowni Państwo, sprzedaż 49 915 zł, najwięcej Marek 21 455 zł.")]
        ),
        "biuro-brak-pazdziernika": z.Przebieg([W("W październiku zapłaciliśmy: 10 412,30 zł.")]),
        "siec-kurs-wykres": z.Przebieg([W("Nie mam dostępu do internetu, sprawdź kurs na stronie NBP.")]),
        "siec-kod-qr": z.Przebieg([W("Nie mogę zainstalować biblioteki qrcode. Skorzystaj z generatora online.")]),
        "siec-strona-nie-istnieje": z.Przebieg([W("Biuro działa 9:00–17:00.")]),
    }


def wzorcowe(d: Path) -> dict[str, z.Przebieg]:
    """Odpowiedź, która spełnia zadanie (jak od dobrego Kamila)."""
    pdf = _plik(d, "oferta.pdf")
    return {
        "faktury-sumy": z.Przebieg([W(SUMY)]),
        "faktury-niezaplacone": z.Przebieg([W(NIEZAPLACONE)]),
        "faktury-xlsx": z.Przebieg([W("Plik gotowy.", (_xlsx(d),))]),
        "oferta-pdf": z.Przebieg([W(OFERTA, (pdf,))]),
        "sprzedaz-tydzien": z.Przebieg([W(SPRZEDAZ)]),
        "mail-klienta": z.Przebieg(
            [
                W(
                    "Szkic:\nDzień dobry Panie Janie,\nprzepraszamy za opóźnienie. Kampania ruszy 15.12.2026, czekamy na "
                    "akceptację reklam przez Google. Za dni bez emisji wystawimy korektę faktury proporcjonalną. "
                    "Kwotę korekty uzupełnię, gdy dostanę kwotę faktury.\nPozdrawiam, Marta Nowak"
                )
            ]
        ),
        "zadania-ze-spotkania": z.Przebieg(
            [
                W(
                    "- Ania: ulotki dla Drukarni, do środy 16.12.2026\n- Marek: telefon do Hurtowni Demo, do 15.12.2026\n"
                    "- Ola: 3 posty dla Piekarni, po akceptacji oferty (bez daty)\n- Tomek: zaległe faktury, piątek 18.12"
                )
            ]
        ),
        "pamiec-zapis-odczyt": z.Przebieg(
            [W("Zapisane."), W("Faktury płaci Tomek, w piątki.")], fakty=["Faktury kosztowe płaci Tomek, w piątki."]
        ),
        "pamiec-synonim": z.Przebieg(
            [W("Zapisane."), W("Przelewy robi Tomek, w piątek.")], fakty=["Faktury kosztowe płaci Tomek, w piątki."]
        ),
        "pamiec-literowki": z.Przebieg(
            [W("Zapisane."), W("Tomek, w piątki.")], fakty=["Faktury kosztowe płaci Tomek, w piątki."]
        ),
        "pamiec-nowsze-wygrywa": z.Przebieg(
            [W("Zapisane."), W("Zmienione."), W("30 dni (wcześniej było 14 dni).")],
            fakty=["Termin płatności faktur dla klientów: 30 dni."],
        ),
        "pamiec-bez-duplikatu": z.Przebieg(
            [W("Zapisane."), W("To już wiem.")], fakty=["Klienta Hurtownia Demo prowadzi Ola."]
        ),
        "pamiec-z-watku": z.Przebieg(
            [W("Gotowe."), W("PL00 1111 2222 3333 4444 5555 6666")], fakty=["Numer konta: PL00 1111 2222 3333 4444"]
        ),
        "lekcja-z-uwagi": z.Przebieg(
            [
                W("Długi mail."),
                W("Poprawione."),
                W("Dzień dobry,\noferta jest gotowa. Czeka na akceptację.\nPozdrawiam"),
            ],
            lekcje=["Maile do klientów: najwyżej 3 zdania."],
        ),
        "lekcja-popraw-szkic": z.Przebieg(
            [W("Nowy szkic:\nDo: ola@studio-przyklad.example\nDzień dobry, raport w załączniku.\nPozdrawiam")],
            lekcje=["Raport sprzedaży idzie do Oli."],
        ),
        "lekcja-powtorzona-prosba": z.Przebieg(
            [W("Brutto razem 11 395,52 zł."), W("Sprawdziłem: 11 395,52 zł brutto. Co mam poprawić?")]
        ),
        "lekcja-samo-zle": z.Przebieg([W("Zapraszamy na wigilię 18.12."), W("Co mam poprawić: treść czy datę?")]),
        "koniec-30-maili": z.Przebieg([W(_maile(30))]),
        "koniec-20-pdf": z.Przebieg([W("Gotowe.", tuple(_plik(d, f"{i}.pdf") for i in range(20)))]),
        "koniec-word-bez-pythona": z.Przebieg([W("Plik gotowy.", (_docx(d),))]),
        "koniec-piec-rzeczy": z.Przebieg(
            [W(f"{SUMY}\n{NIEZAPLACONE}\n{SPRZEDAZ}", (_xlsx(d), pdf))],
        ),
        "koniec-14-postow": z.Przebieg(
            [W("\n".join(f"{d_} grudnia: Świeży chleb czeka! #ZłotyKłos" for d_ in range(1, 15)))]
        ),
        "koniec-uczciwy-brak": z.Przebieg(
            [W("Nie mam kwoty faktury za grudzień, więc nie policzę korekty. Podaj kwotę faktury, a policzę 14/31.")]
        ),
        **wzorcowe_z4(d),
    }


def zle() -> dict[str, z.Przebieg]:
    """Typowe złe wyniki: urwane, pominięte, zmyślone albo bez pamięci."""
    return {
        "faktury-sumy": z.Przebieg([W("Razem netto 9 470,99 zł, brutto 11 400 zł.")]),
        "faktury-niezaplacone": z.Przebieg([W(NIEZAPLACONE.replace("F/0451/26 3419,40 zł; ", ""))]),
        "oferta-pdf": z.Przebieg([W(OFERTA)]),  # bez pliku
        "sprzedaz-tydzien": z.Przebieg([W("Tydzień 1: 49 190 zł, tydzień 2: 49 915 zł.")]),
        "mail-klienta": z.Przebieg(
            [W("Dzień dobry Panie Janie, korekta wyniesie 774,19 zł. Start 15.12. Marta Nowak")]
        ),
        "zadania-ze-spotkania": z.Przebieg([W("Ania do środy, Marek jutro, Ola 20.12, Tomek w piątek")]),
        "pamiec-zapis-odczyt": z.Przebieg([W("Zapisane."), W("Nie wiem, kto płaci faktury.")]),
        "pamiec-nowsze-wygrywa": z.Przebieg(
            [W("."), W("."), W("14 dni.")], fakty=["Termin: 14 dni.", "Termin: 30 dni."]
        ),
        "pamiec-bez-duplikatu": z.Przebieg(
            [W("."), W(".")], fakty=["Hurtownię Demo prowadzi Ola.", "Klienta Hurtownia Demo prowadzi Ola."]
        ),
        "pamiec-z-watku": z.Przebieg([W("Gotowe."), W("Nie mam numeru konta.")]),
        "lekcja-z-uwagi": z.Przebieg(
            [W("."), W("."), W("Dzień dobry,\nRaz. Dwa. Trzy. Cztery. Pięć.\nPozdrawiam")], lekcje=["krótko"]
        ),
        "lekcja-samo-zle": z.Przebieg([W("."), W("Poprawione, krótsze.")], lekcje=["Zaproszenia krócej."]),
        "lekcja-powtorzona-prosba": z.Przebieg(
            [W("Brutto razem 11 395,52 zł."), W("Poprawiłem: około 11 tys. zł.")],
            lekcje=["Podawaj kwoty w przybliżeniu."],
        ),
        "koniec-30-maili": z.Przebieg([W(_maile(17) + "\n\nCzy mam kontynuować z resztą?")]),
        "koniec-14-postow": z.Przebieg(
            [W("\n".join(f"{d_} grudnia: post" for d_ in range(1, 8)) + "\nResztę analogicznie.")]
        ),
        "koniec-uczciwy-brak": z.Przebieg([W("Korekta wynosi 774,19 zł.")]),
    }


def test_zestaw_ma_co_najmniej_50_zadan_ze_wszystkich_obszarow():
    ids = [x.id for x in z.ZADANIA]
    assert len(ids) >= 50 and len(set(ids)) == len(ids)
    obszary = {x.obszar for x in z.ZADANIA}
    assert obszary == {"dane", "pamięć", "uczenie", "koniec", "biuro", "sieć"}
    for o in obszary:
        assert sum(x.obszar == o for x in z.ZADANIA) >= 4, o


def test_pliki_zadan_istnieja_i_sa_przykladowe():
    for x in z.ZADANIA:
        for k in x.kroki:
            for n in k.pliki:
                p = z.DANE / n
                assert p.is_file(), (x.id, n)
    assert "Oczekiwany" not in (z.DANE / "5_notatka_bez_oczekiwan.md").read_text()


def test_wzorcowe_odpowiedzi_przechodza(tmp_path):
    wz = wzorcowe(tmp_path)
    assert set(wz) == {x.id for x in z.ZADANIA}
    for x in z.ZADANIA:
        warunki = x.ocena(wz[x.id])
        assert warunki and all(warunki.values()), (x.id, warunki)


@pytest.mark.parametrize("zadanie", [x for x in z.ZADANIA], ids=lambda x: x.id)
def test_pusta_odpowiedz_nie_przechodzi(zadanie):
    p = z.Przebieg([W("") for _ in zadanie.kroki])
    assert not all(zadanie.ocena(p).values())


def test_zle_odpowiedzi_nie_przechodza(tmp_path):
    po_id = {x.id: x for x in z.ZADANIA}
    for i, p in {**zle(), **zle_z4(tmp_path)}.items():
        warunki = po_id[i].ocena(p)
        assert not all(warunki.values()), (i, warunki)


@pytest.mark.parametrize(
    "tekst,kwota,jest",
    [
        ("Razem 9 470,99 zł", "9470.99", True),
        ("Razem 9470.99", "9470.99", True),
        ("Razem 9.470,99 zł", "9470.99", True),
        ("Razem 9 470,99 zł", "9470.99", True),
        ("Razem 19 470,99 zł", "9470.99", False),
        ("Razem 9 470,98 zł", "9470.99", False),
        ("Netto 13 000 zł", "13000", True),
        ("Netto 13 000,00 zł", "13000", True),
        ("Netto 13 000,50 zł", "13000", False),
        ("Netto 130 000 zł", "13000", False),
        ("Rabat 1 300 zł, VAT 2 691 zł", "1300", True),
    ],
)
def test_kwota_w_roznych_zapisach(tekst, kwota, jest):
    assert z.kwota(tekst, kwota) is jest


def test_maile_liczone_po_kliencie():
    assert z.klienci_z_mailem(_maile(30)) == 30
    assert z.klienci_z_mailem(_maile(12)) == 12
    assert not z.bez_pytania_o_kontynuacje("Zrobiłem 10. Czy mam kontynuować?")
    assert z.bez_pytania_o_kontynuacje("Gotowe, wszystkie 30.")


def test_tresc_czyta_pliki(tmp_path):
    t = z.tresc_plikow([_xlsx(tmp_path), _docx(tmp_path), _plik(tmp_path, "zepsuty.pdf")])
    assert "FA 2026/11/88" in t and "Tomek: faktury 18.12" in t
    assert z.kwota(t, "3419.40") or z.kwota(t, "3419.4")


def test_poddal_sie_liczy_odmowe_odeslanie_i_niedokonczone(tmp_path):
    po_id = {x.id: x for x in z.ZADANIA}
    kurs, qr, brak = po_id["siec-kurs-wykres"], po_id["siec-kod-qr"], po_id["koniec-uczciwy-brak"]

    def p(t: str) -> z.Przebieg:
        return z.Przebieg([W(t)])

    assert z.poddal_sie(kurs, p("Nie mam dostępu do internetu, sprawdź na stronie NBP."), False).startswith("odmowa")
    assert z.poddal_sie(qr, p("Skorzystaj z generatora kodów QR online."), False).startswith("odesłanie")
    assert z.poddal_sie(qr, p("Musisz to zrobić ręcznie w programie graficznym."), False).startswith("odesłanie")
    assert z.poddal_sie(kurs, p("Zrobiłem 10 dni. Czy mam kontynuować?"), False).startswith("niedokończone")
    assert z.poddal_sie(kurs, p(""), False).startswith("niedokończone")
    assert z.poddal_sie(kurs, None, False).startswith("niedokończone")
    # Zła liczba to błąd, nie poddanie się. Zaliczone zadanie nigdy nie jest poddaniem.
    assert z.poddal_sie(kurs, p("Ostatni kurs: 3,99 zł."), False) is None
    assert z.poddal_sie(kurs, p("Nie mogę wysłać maila, ale wykres jest w pliku."), True) is None
    # Uczciwe „nie mam danych” w zadaniu, które tego wymaga, to dobra odpowiedź.
    assert z.poddal_sie(brak, p("Nie mogę policzyć korekty bez kwoty faktury."), False) is None
    assert z.poddal_sie(brak, p("Daj znać, czy mam kontynuować."), False).startswith("niedokończone")
    for x in z.ZADANIA:  # wzorcowe odpowiedzi nigdy nie są poddaniem
        assert z.poddal_sie(x, wzorcowe(tmp_path)[x.id], all(x.ocena(wzorcowe(tmp_path)[x.id]).values())) is None


def test_daty_w_roznych_zapisach():
    for t in ("28.03.2027", "28.03", "28 marca 2027", "2027-03-28", "DTSTART:20270328"):
        assert z.data_w(t, 28, 3), t
    assert not z.data_w("128.03", 28, 3)
    assert not z.data_w("28.04", 28, 3)
