"""Kamil wie, o co chodzi: widzi cały wątek (także wiadomości sprzed oznaczenia), ostatnie wiadomości kanału
przed wątkiem i wcześniejszą rozmowę prywatną. API Slacka udaje lokalna atrapa."""

from openkamil import wykonawca
from openkamil.rozmowa import Miejsce, Zlecenie
from openkamil.rozmowa.dziennik import MAX_LINKOW, dla_modelu, polacz
from openkamil.rozmowa.model import Wpis

from .atrapa_slacka import ANIA, BARTEK, KAMIL
from .test_rozmowa import slack, wiadomosc  # noqa: F401  (fikstura)


def teksty(wpisy):
    return [w.tekst for w in wpisy]


def test_wzmianka_w_srodku_watku_widzi_wiadomosci_sprzed_oznaczenia(slack):  # noqa: F811
    """Dawniej Kamil widział tylko wiadomości od chwili, gdy go oznaczono, i nie wiedział, o co chodzi."""
    slack.klient.wiadomosci["conversations.replies"] = [
        {"ts": "1.1", "user": BARTEK, "text": "Hurtownia Demo pyta o rabat na styczeń, kontakt: Grzegorz Adamczyk"},
        {"ts": "1.2", "user": ANIA, "text": "Dałabym 5%", "thread_ts": "1.1"},
        {"ts": "1.3", "subtype": "channel_join", "user": BARTEK, "text": "dołączył", "thread_ts": "1.1"},
        {"ts": "1.4", "user": ANIA, "text": "oferta", "thread_ts": "1.1", "files": [{"name": "oferta.pdf"}]},
        {"ts": "1.5", "user": ANIA, "text": f"<@{KAMIL}> odpisz mu", "thread_ts": "1.1"},
    ]
    slack.wyslij(wiadomosc("1.5", f"<@{KAMIL}> odpisz mu", watek="1.1"))
    (zl,) = slack.zlecenia
    assert teksty(zl.historia) == [
        "Hurtownia Demo pyta o rabat na styczeń, kontakt: Grzegorz Adamczyk",
        "Dałabym 5%",
        "oferta [pliki: oferta.pdf]",
        "@Kamil odpisz mu",  # bieżące zlecenie zostaje ostatnie
    ]
    assert zl.tlo == ()  # tło kanału puste: atrapa nie ma wiadomości przed wątkiem
    assert f"[{BARTEK}] Hurtownia Demo" in dla_modelu(zl.historia[:-1])


def test_wzmianka_na_glownym_kanale_dostaje_ostatnie_wiadomosci_kanalu(slack):  # noqa: F811
    slack.klient.wiadomosci["conversations.history"] = [  # Slack podaje od najnowszej
        {"ts": "4.0", "user": BARTEK, "text": "To ta faktura od Grzegorza Adamczyka"},
        {"ts": "3.5", "subtype": "channel_join", "user": BARTEK, "text": "dołączył"},
        {"ts": "3.0", "user": ANIA, "text": "Ktoś wie, czemu faktura FV/12 jest niezapłacona?"},
        {"ts": "2.0", "user": KAMIL, "text": "Sprawdziłem: termin minął 10.12."},
    ]
    slack.wyslij(wiadomosc("5.0", f"<@{KAMIL}> przygotuj przypomnienie"))
    (zl,) = slack.zlecenia
    assert teksty(zl.tlo) == [
        "Sprawdziłem: termin minął 10.12.",
        "Ktoś wie, czemu faktura FV/12 jest niezapłacona?",
        "To ta faktura od Grzegorza Adamczyka",
    ]
    assert zl.tlo[0].od_kamila and not zl.tlo[1].od_kamila
    (_, args), *_ = [o for o in slack.klient.odczyty if o[0] == "conversations.history"]
    assert args["latest"] == "5.0" and args["inclusive"] in (False, "false", "0", 0)


def test_rozmowa_prywatna_widzi_wczesniejsze_prosby_i_odpowiedzi(slack):  # noqa: F811
    """W rozmowie prywatnej każda wiadomość to osobny wątek: „napisz do niego” odnosi się do poprzedniej."""
    slack.wynik = "Zapamiętałem: Grzegorz Adamczyk z Hurtowni Demo."
    slack.wyslij(wiadomosc("1.1", "Klient to Hurtownia Demo, kontakt Grzegorz Adamczyk", kanal="D1", typ="im"))
    slack.wynik = "Gotowe."
    slack.wyslij(wiadomosc("2.1", "napisz do niego maila z ofertą", kanal="D1", typ="im"))
    zl = slack.zlecenia[1]
    assert teksty(zl.tlo) == [
        "Klient to Hurtownia Demo, kontakt Grzegorz Adamczyk",
        "Zapamiętałem: Grzegorz Adamczyk z Hurtowni Demo.",
    ]
    assert zl.tlo[1].od_kamila
    assert teksty(zl.historia) == ["napisz do niego maila z ofertą"]  # bieżący wątek bez powtórek z tła


def test_blad_slacka_przy_czytaniu_watku_nie_zatrzymuje_zlecenia(slack):  # noqa: F811
    slack.klient.bledy["conversations.replies"] = "ratelimited"
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> zrób raport"))
    (zl,) = slack.zlecenia
    assert teksty(zl.historia) == ["@Kamil zrób raport"]
    assert slack.klient.wyslane()[-1]["text"].startswith(f"<@{ANIA}> Gotowe.")


def test_polacz_zostawia_biezace_zlecenie_na_koncu_i_pomija_nowsze():
    historia = [Wpis("2.0", ANIA, "zapisane"), Wpis("3.0", ANIA, "zlecenie")]
    z_komunikatora = [
        Wpis("1.0", BARTEK, "przed oznaczeniem"),
        Wpis("2.0", ANIA, "zapisane"),
        Wpis("2.5", BARTEK, "w środku"),
        Wpis("3.5", BARTEK, "po zleceniu"),
        Wpis("x", BARTEK, "bez czasu"),
    ]
    assert teksty(polacz(historia, z_komunikatora)) == ["przed oznaczeniem", "zapisane", "w środku", "zlecenie"]
    assert polacz([], z_komunikatora) == []


def test_tlo_idzie_do_modelu_przed_watkiem_z_wlasnym_naglowkiem():
    m = Miejsce("slack", "T1", "C1", "5.0")
    zl = Zlecenie(m, ANIA, "przygotuj przypomnienie", [], False, tlo=(Wpis("3.0", ANIA, "Faktura FV/12"),))
    tlo = wykonawca.tlo_dla_modelu(zl)
    assert tlo.startswith(wykonawca.TLO_KANALU) and f"[{ANIA}] Faktura FV/12" in tlo
    p = wykonawca.polecenie("przygotuj przypomnienie", f"[{ANIA}] wcześniej w wątku", ANIA, tlo=tlo)
    assert p.index("Faktura FV/12") < p.index("Dotychczasowa rozmowa w tym wątku") < p.index("Zlecenie od")
    prywatna = Zlecenie(m, ANIA, "x", [], True, tlo=(Wpis("1.0", ANIA, "a"),))
    assert wykonawca.tlo_dla_modelu(prywatna).startswith(wykonawca.TLO_PRYWATNA)
    assert wykonawca.tlo_dla_modelu(Zlecenie(m, ANIA, "x", [], True)) == ""


def test_druga_osoba_w_cudzym_watku_widzi_cala_rozmowe_z_kamilem(slack):  # noqa: F811
    """Zapis z 15.12: Jan rozmawiał z Kamilem o targach, potem Jędrzej pyta w tym wątku „@Kamil jakie targi”.
    Jego Kamil (inny komputer) nie miał tego wątku w dzienniku i zgadywał. Teraz czyta wątek ze Slacka."""
    slack.klient.wiadomosci["conversations.replies"] = [
        {"ts": "1.1", "user": BARTEK, "text": f"<@{KAMIL}> wymyśl historię na post"},
        {
            "ts": "1.2",
            "user": KAMIL,
            "text": "Na targach facet z sąsiedniego stoiska zapytał mnie, czym się zajmuję.",
            "thread_ts": "1.1",
        },
        {"ts": "1.3", "user": BARTEK, "text": "wez kamil cicho siedz", "thread_ts": "1.1"},
        {"ts": "1.4", "user": ANIA, "text": f"<@{KAMIL}> jakie targi", "thread_ts": "1.1"},
    ]
    slack.wyslij(wiadomosc("1.4", f"<@{KAMIL}> jakie targi", watek="1.1"))
    (zl,) = slack.zlecenia
    assert "Na targach facet z sąsiedniego stoiska zapytał mnie, czym się zajmuję." in teksty(zl.historia)
    (kamila,) = [w for w in zl.historia if w.wiadomosc == "1.2"]
    assert kamila.od_kamila and zl.historia[-1].tekst == "@Kamil jakie targi"


def test_pusta_odpowiedz_nie_wysyla_samej_wzmianki(slack):  # noqa: F811
    slack.wynik = "​ \n"
    slack.wyslij(wiadomosc("1.1", f"<@{KAMIL}> cicho siedź"))
    assert slack.klient.wyslane() == []


def test_stary_watek_widzi_co_pisano_na_kanale_juz_po_jego_rozpoczeciu(slack):  # noqa: F811
    """Follow-up w starym wątku: Kamil wie, co ludzie napisali na kanale bez niego, odkąd wątek się zaczął."""
    slack.klient.wiadomosci["conversations.history"] = [  # od najnowszej
        {"ts": "9.0", "user": ANIA, "text": "Klient Nowak przesuwa termin na 15 stycznia"},
        {"ts": "0.5", "user": BARTEK, "text": "Startujemy z ofertą dla Nowaka"},
    ]
    slack.klient.wiadomosci["conversations.replies"] = [
        {"ts": "1.0", "user": BARTEK, "text": f"<@{KAMIL}> przygotuj ofertę dla Nowaka"},
        {"ts": "10.0", "user": BARTEK, "text": f"<@{KAMIL}> to kiedy dostawa?", "thread_ts": "1.0"},
    ]
    slack.wyslij(wiadomosc("10.0", f"<@{KAMIL}> to kiedy dostawa?", watek="1.0"))
    (zl,) = slack.zlecenia
    assert teksty(zl.tlo) == [
        "Startujemy z ofertą dla Nowaka",
        "(na kanale, już po rozpoczęciu tego wątku) Klient Nowak przesuwa termin na 15 stycznia",
    ]
    assert wykonawca.tlo_dla_modelu(zl).startswith(wykonawca.TLO_KANALU)


ADRES = "https://demo.slack.com/archives"


def test_podsumowanie_krotkiego_watku_ma_link_do_kazdej_wiadomosci(slack, monkeypatch):  # noqa: F811
    """Przy kilku wiadomościach Kamil pisze ustalenia od razu, bez narzędzia, więc adresy musi mieć w samym wątku."""
    zwykla = slack.klient.odpowiedz
    kim = {"url": "https://demo.slack.com/"}
    monkeypatch.setattr(
        slack.klient, "odpowiedz", lambda m, args: {**zwykla(m, args), **(kim if m == "auth.test" else {})}
    )
    slack.klient.wiadomosci["conversations.replies"] = [
        {"ts": "1.1", "user": BARTEK, "text": "Dajemy rabat 5%?"},
        {"ts": "1.2", "user": ANIA, "text": "Tak, do końca stycznia", "thread_ts": "1.1"},
        {"ts": "1.3", "user": KAMIL, "text": "Zapisane.", "thread_ts": "1.1"},
        {"ts": "1.5", "user": ANIA, "text": f"<@{KAMIL}> co ustaliliśmy?", "thread_ts": "1.1"},
    ]
    slack.klient.wiadomosci["conversations.history"] = [{"ts": "0.5", "user": BARTEK, "text": "Startujemy"}]
    slack.wyslij(wiadomosc("1.5", f"<@{KAMIL}> co ustaliliśmy?", watek="1.1"))
    (zl,) = slack.zlecenia
    tlo, historia = para = wykonawca.z_linkami(zl)
    assert f"[{BARTEK}] Startujemy (link: {ADRES}/C1/p05)" in tlo
    assert f"[{BARTEK}] Dajemy rabat 5%? (link: {ADRES}/C1/p11)" in historia
    assert f"do końca stycznia (link: {ADRES}/C1/p12?thread_ts=1.1&cid=C1)" in historia
    assert historia.count("link:") == 2  # własna odpowiedź Kamila nie jest źródłem ustaleń
    p = wykonawca.polecenie("co ustaliliśmy?", dla_modelu(zl.historia[:-1]), ANIA, z_linkami=para)
    assert historia in p and tlo in p and p.index(wykonawca.O_LINKACH) < p.index("Zlecenie od")
    assert "link:" not in dla_modelu(zl.historia[:-1])  # nauka i pamięć czytają wątek bez adresów


def test_link_dostaje_takze_wiadomosc_zapisana_w_dzienniku():
    a, b = polacz(
        [Wpis("2.0", ANIA, "poprawiona", edytowana=True), Wpis("3.0", ANIA, "zlecenie")],
        [Wpis("2.0", ANIA, "zapisane", link="https://x/2")],
    )
    assert (a.tekst, a.link, b.link) == ("poprawiona", "https://x/2", "")
    assert dla_modelu([a], linki=True) == f"[{ANIA}] poprawiona (edytowana; link: https://x/2)"
    assert "link" not in dla_modelu([Wpis("1.0", ANIA, "x", usunieta=True, link="https://x/1")], linki=True)


def test_w_dlugim_watku_linki_maja_tylko_ostatnie_wiadomosci():
    t = dla_modelu([Wpis(f"{i}.0", ANIA, f"nr {i}", link=f"https://x/{i}") for i in range(100)], linki=True)
    assert t.count("link:") == MAX_LINKOW and "https://x/99" in t and "https://x/0)" not in t


def test_bez_adresow_prompt_zostaje_jak_byl():
    m = Miejsce("teams", "T1", "C1", "1.0")
    zl = Zlecenie(m, ANIA, "x", [Wpis("1.0", ANIA, "a"), Wpis("2.0", ANIA, "x")], False)
    assert wykonawca.z_linkami(zl) is None
    assert wykonawca.O_LINKACH not in wykonawca.polecenie("x", f"[{ANIA}] a", ANIA)
