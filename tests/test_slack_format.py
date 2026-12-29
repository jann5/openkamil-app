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
