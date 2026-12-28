"""„Zleć z każdego miejsca” w Slacku: `/kamil …` na dowolnym kanale i skrót „Zleć Kamilowi” z menu Slacka.

- `/kamil zrób zestawienie`: praca rusza od razu, a wynik przychodzi w rozmowie prywatnej z Kamilem. Działa też tam,
  gdzie Kamila nie ma. Na kanale nikt nic nie widzi, a zlecający dostaje potwierdzenie widoczne tylko dla siebie.
- Samo `/kamil` i skrót otwierają okienko: co zrobić, kiedy zacząć, gdzie oddać wynik. Puste pola: od razu i prywatnie.
- Na kanał wynik idzie tylko, gdy osoba sama go wybrała, a Kamil tam jest. Inaczej odpisuje prywatnie i mówi, jak go
  zaprosić, więc prośba nie przepada.
- `/kamil stop` zatrzymuje ostatnie zlecenie tej osoby.
- `/kamil ustawienia`, `/kamil model …`, `/kamil usage` i nazwy pozostałych ustawień: slack_ustawienia.py.
- `/usage`, `/model` i `/effort` (`SKROTY`) to te same rzeczy bez „/kamil” na początku. Są osobno, bo listę komend widać
  w Slacku zaraz po wpisaniu „/”, więc nie trzeba ich znać na pamięć.

To zwykłe zlecenie (te same zgody, limity i kolejka co przy wiadomości), tylko zaczęte z innego miejsca. „Kiedy” to
ta sama kolejka z godziną startu, więc zaplanowane zlecenie przetrwa restart, widać je na Biurku i da się zatrzymać.

Wymaga zakresu `commands`, komendy i skrótu `SKROT` w ustawieniach aplikacji Slacka. W starszej instalacji bez nich
Slack niczego tu nie przysyła, a reszta działa jak dotąd. Nazwy komend nie są w Slacku zastrzeżone: gdy inna aplikacja
ma już `/kamil`, w ustawieniach można wpisać dowolną inną, bo Kamil przyjmuje każdą komendę swojej aplikacji.
Slack nie pozwala używać komend w wątkach; tam zostaje @Kamil i menu wiadomości (slack_oddaj.py)."""

from __future__ import annotations

import html
import json
import logging
import re
import time
from dataclasses import dataclass, replace
from datetime import datetime

from slack_bolt import App
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from slack_sdk.webhook import WebhookClient
from sqlalchemy import select

from openkamil import jezyk_wybrany, kolejka, oddaj, ustawienia_osoby
from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.jezyk import pisze_po_angielsku
from openkamil.kanaly import slack, slack_oddaj, slowa_kart
from openkamil.rozmowa import dziennik
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie
from openkamil.rozmowa.obsluga import Rozmowa, _czy_stop, zlecenie_w_watku
from openkamil.rutyny.pora import strefa_tz

log = logging.getLogger(__name__)

KANAL = slack.KANAL
KOMENDA = "/kamil"
# Komendy z własną nazwą, te same co w manifeście. Nazwa to `ZUZYCIE` albo słowo ustawienia ze spisu (ustawienia_osoby.py).
SKROTY = ("/usage", "/model", "/effort")
SKROT = "zlec_kamilowi"  # callback_id skrótu w manifeście
OKNO = "zlec_kamilowi_okno"
POLE_CO, POLE_KIEDY, POLE_GDZIE = "co", "kiedy", "gdzie"
MAX_CYTAT = 2500

PRZYJETE = "Mam to. Odpiszę Ci w naszej rozmowie prywatnej."
PRZYJETE_NA_KANAL = "Mam to. Wynik oddam na {}."
BEZ_OKNA = (
    "Okno się nie otworzyło, bo Slack nie odpowiedział na czas. Spróbuj jeszcze raz albo napisz od razu po komendzie, "
    "co mam zrobić."
)
BEZ_OKNA_ZE_SKROTU = "Okno się nie otworzyło, bo Slack nie odpowiedział na czas. Napisz mi tutaj, co mam zrobić."
NIE_WYSZLO = "Nie udało mi się tego przyjąć, bo Slack nie odpowiedział. Wyślij mi to jeszcze raz."
BEZ_KOLEJKI = (
    "Nie mogę teraz zaplanować tego na później, więc nie zaczynam. Wyślij mi to jeszcze raz za chwilę albo zleć bez "
    "godziny, a zacznę od razu."
)
NIC_NIE_ROBIE = "Nic teraz dla Ciebie nie robię."
NIE_MA_NA_KANALE = (
    "Nie ma mnie na {}, więc odpiszę Ci tutaj. Żeby następnym razem wynik trafił na kanał, wpisz na nim /invite i "
    "wybierz mnie z listy."
)
JAK_ODWOLAC = "Żeby to odwołać, napisz w tym wątku „stop”."
NOTA_PORA = (
    "Osoba zleciła to {zlecono} i poprosiła, żeby zacząć {start} ({strefa}). Ta pora już nadeszła: zrób to teraz, na "
    "podstawie aktualnych danych."
)


@dataclass(frozen=True)
class Prosba:
    """Co, kiedy i gdzie: tak samo z komendy i z okna."""

    zespol: str
    osoba: str
    tekst: str = ""
    cytat: str = ""  # `tekst` w zapisie Slacka
    kiedy: float = 0  # 0: od razu
    kanal: str = ""  # puste: prywatnie
    skad: str = ""  # rozmowa, w której wpisano komendę
    adres: str = ""  # response_url: odpowiedź tylko dla tej osoby, także tam, gdzie Kamila nie ma


def _slowa(rozmowa: Rozmowa, p: Prosba) -> slowa_kart.Slowa:
    return slowa_kart.w_jezyku(slowa_kart.Lista(po_angielsku(rozmowa, p)))


def po_angielsku(rozmowa: Rozmowa, p: Prosba) -> bool:
    """Język osoby: wybrany w ustawieniach, a bez wyboru w tym, w którym pisze teraz i pisała wcześniej do
    Kamila; na końcu liczy się język jej Slacka."""
    if (wybrany := jezyk_wybrany.wybrany(f"{KANAL}:{p.zespol}:{p.osoba}")) is not None:
        return wybrany
    slowa = [p.tekst, *slack_oddaj._slowa_do_kamila(KANAL, p.zespol, p.osoba)]
    if str(slack_oddaj._osoba(rozmowa.kanal.client, p.osoba).get("locale") or "").startswith("en"):
        slowa.append("Please help me with this task.")  # rozstrzyga dopiero, gdy żadne jej słowa nie zdradzają języka
    return pisze_po_angielsku(slowa)


# --- przyjęcie zlecenia -------------------------------------------------------------------------------------------------------
def _przyjmij(rozmowa: Rozmowa, p: Prosba, nr: str) -> None:
    """`nr`: numer komendy albo okna w Slacku. Drugie kliknięcie i ponowione zdarzenie mają ten sam."""
    kl = oddaj.klucz(KANAL, p.zespol, "zlec", nr)
    z = oddaj.Zajecie(kl, p.osoba, "", nr, time.time())
    if oddaj.zajmij(z) is not None:
        return
    j = _slowa(rozmowa, p)
    k = kolejka.aktywna() if rozmowa.przez_kolejke() else None
    if k is None and p.kiedy > time.time():  # godziny pilnuje kolejka; bez niej praca ruszyłaby za wcześnie
        oddaj.zwolnij(kl)
        _tylko_jej(rozmowa, p, f"{j(BEZ_KOLEJKI)}\n{slack_oddaj._cytat(p.cytat, MAX_CYTAT)}")
        return
    try:
        potwierdzenie = _zlec(rozmowa, p, j, k)
        oddaj.zmien(z, zlecenie=0)
    except Exception:
        log.exception("zlecenie z komendy albo skrótu")
        oddaj.zwolnij(kl)
        # Słowa osoby wracają do niej: okno jest już zamknięte, a komenda znikła z pola wiadomości.
        _tylko_jej(rozmowa, p, f"{j(NIE_WYSZLO)}\n{slack_oddaj._cytat(p.cytat, MAX_CYTAT)}")
        return
    if potwierdzenie:
        _tylko_jej(rozmowa, p, potwierdzenie, tylko_adres=True)


def _zlec(rozmowa: Rozmowa, p: Prosba, j: slowa_kart.Slowa, k: kolejka.KolejkaZlecen | None) -> str:
    """Zaczyna wątek z prośbą i zleca pracę. Zwraca potwierdzenie dla osoby (puste: widzi je już w tej rozmowie)."""
    client = rozmowa.kanal.client
    pozniej = k is not None and p.kiedy > time.time()
    if pozniej:
        strefa = str(slack_oddaj._osoba(client, p.osoba).get("tz") or "")
        pora = [j("Zacznę: {}.", _data(p.kiedy, strefa)), j(JAK_ODWOLAC)]
    else:
        minela = 0 < p.kiedy <= time.time()
        strefa, pora = "", [j("Ta godzina już minęła, więc zaczynam od razu.")] if minela else []
    cytat = slack_oddaj._cytat(p.cytat, MAX_CYTAT)

    r, wstep = None, []
    if p.kanal:
        nota = "\n".join([" ".join([j("{} zleca mi to. Odpiszę w tym wątku.", f"<@{p.osoba}>"), *pora]), cytat])
        try:
            r = client.chat_postMessage(channel=p.kanal, text=nota, **slack.BEZ_PODGLADOW)
        except SlackApiError as e:
            if e.response.get("error") not in slack_oddaj.NIE_MA_MNIE:
                raise
            wstep = [j(NIE_MA_NA_KANALE, f"<#{p.kanal}>")]
    prywatna = r is None
    if r is None:
        poczatek = " ".join([*(wstep or [j("Biorę to i odpiszę Ci tutaj.")]), *pora])
        nota = f"{poczatek}\n{cytat}"
        r = client.chat_postMessage(channel=slack.rozmowa_prywatna(client, p.osoba), text=nota, **slack.BEZ_PODGLADOW)

    m = Miejsce(KANAL, p.zespol, r["channel"], r["ts"])
    zamknieta = prywatna or slack_oddaj._zamknieta(rozmowa, m.rozmowa)
    with sesja() as s:
        dziennik.prowadz(s, m, p.osoba, zamkniety=zamknieta)
        dziennik.dopisz(
            s,
            Zdarzenie(KANAL, p.zespol, m.rozmowa, m.watek, Rodzaj.WIADOMOSC, m.watek, tekst=nota, od_kamila=True),
            m.watek,
        )
        # Bez `przyjeto`: to nowa prośba, a nie wiadomość w rozmowie, więc nie bierzemy jej za odpowiedź na cudze pytanie.
        zl = zlecenie_w_watku(s, m, p.osoba, m.watek, p.tekst, prywatna, zamknieta=zamknieta)
    if pozniej:
        zl = replace(zl, sam=True, nota=_nota_pory(p.kiedy, strefa))
        k.dodaj(rozmowa, zl, m.watek, wstrzymane_na=max(1.0, p.kiedy - time.time()))
    else:
        rozmowa._zlec(zl, m.watek)
    if m.rozmowa == p.skad:
        return ""
    if not prywatna:
        return j(PRZYJETE_NA_KANAL, f"<#{m.rozmowa}>")
    link = _link(client, m)
    return f"{j(PRZYJETE)} <{link}|{j('Otwórz rozmowę')}>" if link else j(PRZYJETE)


def _data(kiedy: float, strefa: str) -> str:
    """Slack sam pokazuje „dzisiaj”, „jutro” albo datę, w języku i strefie czytającego."""
    return f"<!date^{int(kiedy)}^{{date_short_pretty}}, {{time}}|{_lokalnie(kiedy, strefa):%d.%m.%Y, %H:%M}>"


def _lokalnie(kiedy: float, strefa: str) -> datetime:
    """Bez strefy z profilu w Slacku: godzina tego komputera."""
    return datetime.fromtimestamp(kiedy, strefa_tz(strefa)) if strefa else datetime.fromtimestamp(kiedy).astimezone()


def _nota_pory(kiedy: float, strefa: str) -> str:
    teraz, start = _lokalnie(time.time(), strefa), _lokalnie(kiedy, strefa)
    return NOTA_PORA.format(
        zlecono=f"{teraz:%d.%m.%Y, %H:%M}", start=f"{start:%d.%m.%Y, %H:%M}", strefa=strefa or f"UTC{start:%z}"
    )


def _link(client: WebClient, m: Miejsce) -> str:
    try:
        return str(client.chat_getPermalink(channel=m.rozmowa, message_ts=m.watek).get("permalink") or "")
    except Exception:  # noqa: BLE001  (potwierdzenie bez odnośnika też wystarcza)
        log.info("odnośnik do rozmowy prywatnej", exc_info=True)
        return ""


def _tylko_jej(rozmowa: Rozmowa, p: Prosba, tekst: str, *, tylko_adres: bool = False) -> None:
    """Odpowiedź, którą widzi tylko ta osoba: przy komendzie, a bez adresu ze Slacka w rozmowie prywatnej z Kamilem.
    `tylko_adres`: bez adresu nic nie piszemy, bo osoba widzi już wątek ze zleceniem."""
    if p.adres.startswith("https://hooks.slack.com/"):
        try:
            r = WebhookClient(p.adres).send(text=tekst, response_type="ephemeral", replace_original=False)
            if r.status_code == 200:
                return
        except Exception:  # noqa: BLE001
            log.info("odpowiedź na komendę", exc_info=True)
    if tylko_adres:
        return
    try:
        client = rozmowa.kanal.client
        client.chat_postMessage(channel=slack.rozmowa_prywatna(client, p.osoba), text=tekst, **slack.BEZ_PODGLADOW)
    except Exception:  # noqa: BLE001
        log.warning("nie powiedziałem osobie, że zlecenie się nie przyjęło", exc_info=True)


def _zatrzymaj(rozmowa: Rozmowa, p: Prosba) -> None:
    """„/kamil stop” z każdego miejsca: praca w toku, a gdy jej nie ma, ostatnie czekające zlecenie tej osoby."""
    k = kolejka.aktywna() if rozmowa.przez_kolejke() else None
    id_ = None
    if k is not None:
        w = ZlecenieWKolejce
        with sesja() as s:
            id_ = s.scalar(
                select(w.id)
                .where(
                    w.kanal == KANAL,
                    w.zespol == p.zespol,
                    w.zlecajacy == p.osoba,
                    w.stan.in_((kolejka.CZEKA, kolejka.PRACUJE)),
                    w.rutyna_id.is_(None),
                )
                .order_by((w.stan == kolejka.PRACUJE).desc(), w.id.desc())
                .limit(1)
            )
    if k is not None and id_ is not None:
        tekst = k.zatrzymaj_zlecenie(id_, f"{KANAL}:{p.zespol}:{p.osoba}").tekst
    else:
        tekst = _slowa(rozmowa, p)(NIC_NIE_ROBIE)
    _tylko_jej(rozmowa, p, tekst)


# --- okno ---------------------------------------------------------------------------------------------------------------------
def okno(j: slowa_kart.Slowa, meta: str) -> dict:
    def napis(t: str) -> dict:
        return {"type": "plain_text", "text": t}

    def pole(id_: str, etykieta: str, podpowiedz: str, element: dict, **reszta: object) -> dict:
        element = {**element, "action_id": id_}
        return {
            "type": "input",
            "block_id": id_,
            "label": napis(etykieta),
            **({"hint": napis(podpowiedz)} if podpowiedz else {}),
            "element": element,
            **reszta,
        }

    return {
        "type": "modal",
        "callback_id": OKNO,
        "private_metadata": meta,
        "title": napis(j("Zleć Kamilowi")),
        "submit": napis(j("Zleć")),
        "close": napis(j("Anuluj")),
        "blocks": [
            pole(
                POLE_CO,
                j("Co mam zrobić?"),
                "",
                {
                    "type": "plain_text_input",
                    "multiline": True,
                    "max_length": 3000,
                    "focus_on_load": True,
                    "placeholder": napis(j("np. zbierz niezapłacone faktury i zrób z nich arkusz")),
                },
            ),
            pole(
                POLE_KIEDY,
                j("Kiedy mam zacząć?"),
                j("Puste pole: od razu."),
                {"type": "datetimepicker"},
                optional=True,
            ),
            pole(
                POLE_GDZIE,
                j("Gdzie oddać wynik?"),
                j("Puste pole: tylko do Ciebie, prywatnie. Na kanale wynik zobaczą wszyscy, którzy na nim są."),
                {
                    "type": "conversations_select",
                    "placeholder": napis(j("Prywatnie do mnie")),
                    "filter": {"include": ["public", "private"]},
                },
                optional=True,
            ),
        ],
    }


def _otworz(rozmowa: Rozmowa, client: WebClient, p: Prosba, trigger_id: str) -> None:
    """Slack daje na otwarcie okna 3 sekundy, więc przed nim nie robimy nic poza ustaleniem języka."""
    j = _slowa(rozmowa, p)
    try:
        client.views_open(trigger_id=trigger_id, view=okno(j, json.dumps({"skad": p.skad, "adres": p.adres})))
    except Exception:  # noqa: BLE001  (minęły 3 sekundy albo Slack nie odpowiada: człowiek nie zostaje bez słowa)
        log.info("okno „Zleć Kamilowi” się nie otworzyło", exc_info=True)
        _tylko_jej(rozmowa, p, j(BEZ_OKNA if p.adres else BEZ_OKNA_ZE_SKROTU))


def zarejestruj(app: App, rozmowa: Rozmowa) -> None:
    @app.command(re.compile(r"^/"))
    def komenda(ack, body, client):  # noqa: ANN001
        ack()  # najpierw potwierdzenie (Slack czeka 3 s)
        zespol, osoba = body.get("team_id") or "", body.get("user_id") or ""
        if not (zespol and osoba):
            return
        # Slack zapisuje wzmianki w komendzie razem z nazwą (<@U1|ania>); w wiadomościach jej nie ma.
        tekst = re.sub(r"<([@#][A-Z0-9]+)\|[^>]*>", r"<\1>", body.get("text") or "").strip()
        tekst = slack._tekst(tekst, rozmowa.kanal._ja())
        p = Prosba(
            zespol=zespol,
            osoba=osoba,
            tekst=tekst,
            cytat=tekst,
            skad=body.get("channel_id") or "",
            adres=body.get("response_url") or "",
        )
        nr = body.get("trigger_id") or ""
        nazwa = str(body.get("command") or "").strip().lower()
        if ustawienia_osoby.pyta_o_zuzycie(nazwa[1:] if nazwa in SKROTY else tekst):
            from openkamil.kanaly import slack_ustawienia

            slack_ustawienia.zuzycie_z_komendy(rozmowa, client, p, nr)
        elif nazwa in SKROTY:
            from openkamil.kanaly import slack_ustawienia

            wpis = ustawienia_osoby.z_nazwy(nazwa[1:], tekst)
            slack_ustawienia.z_komendy(rozmowa, client, replace(p, tekst="", cytat=""), wpis, nr)
        elif not tekst:
            _otworz(rozmowa, client, p, nr)
        elif _czy_stop(tekst):
            rozmowa.uruchom(lambda: _zatrzymaj(rozmowa, p))
        elif (wpis := ustawienia_osoby.rozpoznaj(tekst)) is not None:
            from openkamil.kanaly import slack_ustawienia

            slack_ustawienia.z_komendy(rozmowa, client, p, wpis, nr)
        else:
            rozmowa.uruchom(lambda: _przyjmij(rozmowa, p, nr or f"{time.time_ns()}"))

    @app.shortcut({"type": "shortcut", "callback_id": SKROT})
    def skrot(ack, body, client):  # noqa: ANN001
        ack()
        zespol, osoba, _ = slack._kto(body)
        if osoba and body.get("trigger_id"):
            _otworz(rozmowa, client, Prosba(zespol, osoba), body["trigger_id"])

    @app.view(OKNO)
    def okno_wyslane(ack, body, view):  # noqa: ANN001
        ack()  # zamyka okno
        zespol, osoba, _ = slack._kto(body)
        try:
            meta = json.loads(view.get("private_metadata") or "{}")
        except ValueError:
            meta = {}
        pola = (view.get("state") or {}).get("values") or {}
        co, kiedy, gdzie = ((pola.get(x) or {}).get(x) or {} for x in (POLE_CO, POLE_KIEDY, POLE_GDZIE))
        tekst = (co.get("value") or "").strip()
        if not (tekst and osoba):
            return
        p = Prosba(
            zespol=zespol,
            osoba=osoba,
            tekst=tekst,
            cytat=html.escape(tekst, quote=False),  # w oknie to zwykły tekst: „<!channel>” nikogo nie woła
            kiedy=float(kiedy.get("selected_date_time") or 0),
            kanal=gdzie.get("selected_conversation") or "",
            skad=str(meta.get("skad") or ""),
            adres=str(meta.get("adres") or ""),
        )
        rozmowa.uruchom(lambda: _przyjmij(rozmowa, p, str(view.get("id") or f"{time.time_ns()}")))
