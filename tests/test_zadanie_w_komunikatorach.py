"""„Zmień” i „Zatrzymaj” pod zgodą na całe zadanie w Telegramie i Discordzie: te same przyciski co w Slacku i Teams."""

from openkamil import narzedzia, zakres, zakres_przyciski
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa import Miejsce
from openkamil.rutyny import narzedzia_rutyn

from . import atrapa_discorda as ad
from . import atrapa_telegrama as at
from .test_discord import ZESPOL, dc, dc_wpis  # noqa: F401
from .test_telegram import tg, tg_wpis  # noqa: F401

ZMIANA = "od jutra tylko do piątku"


def zgoda(kanal: str, zespol: str, osoba: str, rozmowa: str, narzedzie: str, gdzie: str) -> tuple[narzedzia.Praca, int]:
    slowa = f"wysyłaj codziennie krótki raport na {gdzie}"
    p = narzedzia.Praca(
        Gdzie(WLASCICIEL, f"{kanal}:{zespol}", autor=osoba),
        kto=f"{kanal}:{zespol}:{osoba}",
        miejsce=Miejsce(kanal, zespol, rozmowa, "1"),
        slowa=(slowa,),
    )
    n = narzedzia._po_nazwie("zadanie_zgoda", p=p)
    t = narzedzia._uruchom(p, n, {"cytat": slowa, "dzialania": [narzedzie], "komu": [gdzie]})
    assert "Nie powtarzaj jej i zacznij pracę" in t, t
    return p, zakres.lista(p)[0].id


def test_telegram(tg_wpis, monkeypatch):  # noqa: F811
    t, ja = tg_wpis, at.JANEK["id"]
    monkeypatch.setattr(narzedzia_rutyn, "_kanal", lambda _nazwa: t.m.kanal())
    p, id_ = zgoda("telegram", str(at.BOT["id"]), str(ja), str(ja), "telegram_napisz", "#biuro")
    karta = t.atrapa.wyslane(ja)[-1]
    guziki = {g["text"]: g["callback_data"] for r in karta["reply_markup"]["inline_keyboard"] for g in r}
    assert karta["text"].startswith("Od teraz sam będę") and guziki == {"Zmień": f"n:{id_}", "Zatrzymaj": f"w:{id_}"}
    (nr,) = {n for (_, n), w in t.m.kanal()._czesci.items() if w == "1"}

    assert t.kliknij(at.klik(guziki["Zatrzymaj"], nr, od=at.ANIA, chat=at.GRUPA)) == zakres_przyciski.NIE_TWOJE
    t.kliknij(at.klik(guziki["Zmień"], nr))
    pytanie = t.atrapa.wyslane(ja)[-1]
    assert pytanie["reply_markup"]["force_reply"] and "Co zmienić?" in pytanie["text"] and "biuro" in pytanie["text"]
    ((_, prosba),) = t.m.kanal()._zmiany
    t.wyslij(at.wiadomosc(ZMIANA, odpowiedz_na=at.od_kamila(int(prosba), {"id": ja})))
    z = t.zlecenia[-1]
    assert ZMIANA in z.tekst and z.wlasne == ZMIANA and z.miejsce.watek == "1" and zakres.lista(p)

    t.kliknij(at.klik(guziki["Zatrzymaj"], nr))
    n, zmiana = t.atrapa.polecenia[-2] if t.atrapa.polecenia[-1][0] == "answerCallbackQuery" else t.atrapa.polecenia[-1]
    assert n == "editMessageText" and "Zatrzymane" in zmiana["text"] and not zakres.lista(p)
    assert not (zmiana.get("reply_markup") or {}).get("inline_keyboard")
    assert t.kliknij(at.klik(guziki["Zmień"], nr)) == zakres_przyciski.STOI


def test_discord(dc_wpis, monkeypatch):  # noqa: F811
    d, ja = dc_wpis, ad.JANEK["id"]
    dm = ad.dm(ad.JANEK)
    monkeypatch.setattr(narzedzia_rutyn, "_kanal", lambda _nazwa: d.m.kanal())
    p, id_ = zgoda("discord", ZESPOL, ja, "dm:" + dm, "discord_napisz", "#ogolny")
    karta = d.atrapa.wyslane(dm)[-1]
    guziki = {g["label"]: g["custom_id"] for r in karta["components"] for g in r["components"]}
    assert guziki == {"Zmień": f"n:{id_}", "Zatrzymaj": f"w:{id_}"}
    (nr,) = {n for (_, n), w in d.m.kanal()._moje.items() if w == "1"}

    d.kliknij(ad.klik(guziki["Zatrzymaj"], nr, od=ad.ANIA, kanal=ad.OGOLNY))
    assert zakres.lista(p)
    assert d.kliknij(ad.klik(guziki["Zmień"], nr)) == "zmien"
    okno = d.atrapa.zapytania("POST", r"/interactions/\d+/tok\d+/callback")[-1][1]
    assert okno["type"] == 9 and okno["data"]["custom_id"] == f"n:{id_}" and "ogolny" in str(okno["data"])
    assert d.kliknij(ad.okienko(f"n:{id_}", ZMIANA, karta=nr)) == "zmiana"
    z = d.zlecenia[-1]
    assert ZMIANA in z.tekst and z.wlasne == ZMIANA and (z.miejsce.rozmowa, z.miejsce.watek) == ("dm:" + dm, "1")

    d.kliknij(ad.klik(guziki["Zatrzymaj"], nr))
    assert not zakres.lista(p)
    zmiana = d.atrapa.zapytania("PATCH", r"/channels/\d+/messages/\d+")[-1][1]
    assert "Zatrzymane" in zmiana["content"] and not zmiana["components"]
    assert d.kliknij(ad.klik(guziki["Zmień"], nr)) == "klik"  # tylko powód, bez okienka


def test_angielska_karta_ma_angielskie_przyciski():
    guziki = [g.etykieta for r in zakres_przyciski.karta_tekstowa(5, "From now on…", True).rzedy for g in r]
    assert guziki == ["Change", "Stop"]
