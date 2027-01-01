import pytest

from openkamil.kanaly.slack_format import na_slacka


def test_pogrubienie_i_link_z_markdownu():
    t = na_slacka("**Kurs EUR** wg NBP: 4,2512 zł. Źródło: [NBP](https://api.nbp.pl/api/exchangerates/rates/a/eur/)")
    assert t == "*Kurs EUR* wg NBP: 4,2512 zł. Źródło: <https://api.nbp.pl/api/exchangerates/rates/a/eur/|NBP>"


def test_naglowki_listy_i_gwiazdki_slacka():
    t = na_slacka("## Podsumowanie\n- **a**: *b*\n  - c\n* d\n1. jeden")
    assert t == "*Podsumowanie*\n• *a*: *b*\n  • c\n• d\n1. jeden"


def test_tabela_jako_blok_kodu():
    t = na_slacka("| Waluta | Kurs |\n|---|---:|\n| EUR | 4,25 |")
    assert t == "```\nWaluta  Kurs\nEUR     4,25\n```"


def test_kod_bez_zmian_w_srodku():
    assert na_slacka("kod `a**b**` i ```python\nx < y\n``` koniec") == "kod `a**b**` i ```\nx &lt; y\n``` koniec"


def test_bez_wywolania_channel_ale_ze_wzmiankami_i_linkami_slacka():
    t = na_slacka("Uwaga <!channel> & <@U0PRZYKLAD1> <#C123|ogolny> <https://x.pl|X> https://nbp.pl/kursy.")
    assert t == "Uwaga &lt;!channel&gt; &amp; <@U0PRZYKLAD1> <#C123|ogolny> <https://x.pl|X> <https://nbp.pl/kursy>."


def test_link_w_pogrubieniu_i_znaki_w_tekscie_linku():
    assert na_slacka("**[Link](https://a.pl)** tu") == "*<https://a.pl|Link>* tu"
    assert na_slacka("[a|b > c](https://a.pl/?x=1&y=2)") == "<https://a.pl/?x=1&amp;y=2|a¦b &gt; c>"


def test_link_tylko_http_i_mailto():
    assert na_slacka("[klik](javascript:alert(1))") == "[klik](javascript:alert(1))"
    assert na_slacka("[napisz](mailto:biuro@firma.pl)") == "<mailto:biuro@firma.pl|napisz>"


def test_przekreslenie_i_mnozenie_bez_kursywy():
    assert na_slacka("~~stare~~ 2*3*4 = 24") == "~stare~ 2*3*4 = 24"


def test_zwykly_tekst_bez_zmian_i_puste():
    assert na_slacka("Kurs euro to 4,25 zł.") == "Kurs euro to 4,25 zł."
    assert na_slacka("") == ""
    assert na_slacka(None) == ""
    assert na_slacka("a\n\n\n\nb\n---\nc") == "a\n\nb\nc"


def test_dlugi_goly_adres_jest_krotkim_linkiem():
    dlugi = "https://biuro-plomyk.slack.com/archives/C0123456789/p1798197912118629?thread_ts=1798197912.118629&cid=C0123456789"
    w = na_slacka(f"- Marta: 2 zupy ({dlugi})\n- Olek: 1 pizza, {dlugi}.")
    cel = dlugi.replace("&", "&amp;")
    assert (
        w == f"• Marta: 2 zupy (<{cel}|biuro-plomyk.slack.com/…>)\n• Olek: 1 pizza, <{cel}|biuro-plomyk.slack.com/…>."
    )
    assert na_slacka(f"<{dlugi}>") == na_slacka(f"[{dlugi}]({dlugi})") == f"<{cel}|biuro-plomyk.slack.com/…>"
    # krótki adres, własny tekst linku i adres w kodzie zostają, jak były
    assert na_slacka("Zajrzyj na https://sklep.example/kawa") == "Zajrzyj na <https://sklep.example/kawa>"
    assert na_slacka(f"[Marta 2]({dlugi})") == f"<{cel}|Marta 2>"
    assert na_slacka(f"`{dlugi}`") == f"`{cel}`"
    # w napisie jest prawdziwy serwis, nie to, co ktoś wpisał przed @
    assert "|zly.example/…>" in na_slacka("https://bank.example@zly.example/" + "a" * 60)


def test_szeroka_tabela_to_lista_zeby_kolumny_nie_spadaly_w_watku():
    t = na_slacka(
        "| Palarnia | Miasto | Od kiedy | Sklep internetowy | Najtańsze 250 g |\n|---|---|---|---|---|\n"
        "| **Czarny Deszcz** | Gdańsk | 2012 | tak, [sklep](https://example.com/sklep) | 45 zł |\n"
        "| Ziarno | Łódź |  | brak | 39 zł |"
    )
    assert "```" not in t
    assert t.splitlines() == [
        "• *Czarny Deszcz* · Miasto: Gdańsk · Od kiedy: 2012 · Sklep internetowy: tak, <https://example.com/sklep|sklep> · "
        "Najtańsze 250 g: 45 zł",
        "• *Ziarno* · Miasto: Łódź · Sklep internetowy: brak · Najtańsze 250 g: 39 zł",
    ]


def test_szeroka_tabela_wyrownana_w_bloku_kodu_tez_idzie_jako_lista():
    tabela = (
        "Nazwa               Miejscowość  Cena/noc     Śniadanie    Rowery       Strona\n"
        "Tour De Tur         Mikaszówka   70 zł        płatne       nie podano   noclegi-online.pl\n"
        "Bartlowizna         Goniądz      350 zł       w cenie      tak          biebrza.com.pl"
    )
    assert na_slacka(f"Noclegi:\n\n```\n{tabela}\n```").splitlines()[2:] == [
        "• *Tour De Tur* · Miejscowość: Mikaszówka · Cena/noc: 70 zł · Śniadanie: płatne · Rowery: nie podano · "
        "Strona: noclegi-online.pl",
        "• *Bartlowizna* · Miejscowość: Goniądz · Cena/noc: 350 zł · Śniadanie: w cenie · Rowery: tak · "
        "Strona: biebrza.com.pl",
    ]


def test_za_dluga_komorka_nie_zostawia_szerokiej_tabeli_w_bloku_kodu():
    # z próby na żywo 31.12: komórka wyjechała na następną kolumnę i została od niej o jedną spację
    tabela = (
        "Nazwa    Darmowy  Napisy na żywo        Szyfr. E2E  Telefon  Po polsku\n"
        "Zoom     tak      tak, też w darmowym   opcja       tak      tak\n"
        "Teams    tak      darm. brak; płatny ang. częściowo    tak      tak\n"
        "Webex    tak      tylko płatny          tak         tak      tak"
    )
    wynik = na_slacka(f"```\n{tabela}\n```").splitlines()
    assert "```" not in wynik[0]
    assert wynik[0].startswith("• *Zoom* · Darmowy: tak · Napisy na żywo: tak, też w darmowym · Szyfr. E2E: opcja")
    assert wynik[1] == "• *Teams* · Darmowy: tak · darm. brak; płatny ang. częściowo · tak · tak"
    assert wynik[2].endswith("Szyfr. E2E: tak · Telefon: tak · Po polsku: tak")


@pytest.mark.parametrize(
    "blok",
    [
        "```python\nnazwa     = wczytaj(plik_z_wydatkami_wszystkich)   # ścieżka z polecenia   # ok\n```",
        "```\nsuma = 0\nfor wiersz in czytaj(plik_z_wydatkami_wszystkich_osob):  # po kolei    # każdy\n```",
        "```\nOsoba    Ma oddać    Komu\nAla      12 zł       Ola\n```",
    ],
)
def test_program_i_waska_tabela_zostaja_blokiem_kodu(blok):
    assert na_slacka(blok).startswith("```\n") and "•" not in na_slacka(blok)


@pytest.mark.parametrize("komorka", ["<https://adres.pl/a|sklep>", "a\\|b", "<#C1|social>"])
def test_kreska_w_komorce_nie_przesuwa_kolumn(komorka):
    wynik = na_slacka(
        "| Model | Gdzie kupić i na jakich warunkach dostawy | Cena w złotych | Czas dostawy w dniach |\n"
        "|---|---|---|---|\n"
        f"| Alfa | {komorka} | 1200 | 3 |"
    )
    assert "Cena w złotych: 1200 · Czas dostawy w dniach: 3" in wynik


def test_komorka_ponad_naglowki_nie_znika():
    wynik = na_slacka(
        "| Model | Gdzie kupić i na jakich warunkach dostawy | Cena w złotych | Czas dostawy w dniach |\n"
        "|---|---|---|---|\n"
        "| Alfa | sklep | 1200 | 3 | ostatnia sztuka |"
    )
    assert wynik.endswith("Czas dostawy w dniach: 3 · ostatnia sztuka")
