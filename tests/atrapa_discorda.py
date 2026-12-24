"""Lokalny Discord dla testów: REST API v10 (zapisuje polecenia bota i odpowiada jak Discord) i atrapa Gateway.
Nic nie idzie do internetu."""

import json
import queue
import re
import threading
import time
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

from websockets.exceptions import ConnectionClosed
from websockets.frames import Close

TOKEN = "MTAwMDAwMDAwMDAwMDAwNzc3.Gabcde.testowyTokenBotaDoTestowXXXXXXXXXXXXXXXX"  # noqa: S105  (zmyślony)
BOT = {"id": "777000000000000001", "username": "kamil_test", "global_name": "Kamil", "bot": True}
JANEK = {"id": "100000000000000001", "username": "janek", "global_name": "Janek"}
ANIA = {"id": "100000000000000002", "username": "ania", "global_name": "Ania"}
OBCY = {"id": "100000000000000999", "username": "obcy", "global_name": "Obcy"}
SERWER = "200000000000000001"
OGOLNY = "300000000000000001"
TAJNY = "300000000000000002"
ROLA = "400000000000000001"
KANALY = [
    {"id": OGOLNY, "type": 0, "name": "ogolny", "guild_id": SERWER},
    {
        "id": TAJNY,
        "type": 0,
        "name": "zarzad",
        "guild_id": SERWER,
        "permission_overwrites": [{"id": SERWER, "type": 0, "allow": "0", "deny": str(1 << 10)}],
    },
]


def dm(osoba: dict | str) -> str:
    """Numer rozmowy prywatnej bota z osobą (w atrapie stały)."""
    o = osoba["id"] if isinstance(osoba, dict) else osoba
    return "5" + o[1:]


def aplikacja(**inne) -> dict:
    return {
        "id": BOT["id"],
        "name": "OpenKamil test",
        "bot_public": False,
        "bot_require_code_grant": False,
        "flags": 1 << 19,
        "owner": JANEK,
        **inne,
    }


def serwer() -> dict:
    """Zdarzenie GUILD_CREATE serwera zespołu."""
    return {
        "id": SERWER,
        "name": "Biuro",
        "system_channel_id": OGOLNY,
        "channels": [dict(c) for c in KANALY],
        "threads": [],
        "roles": [{"id": SERWER, "name": "@everyone"}, {"id": ROLA, "name": "Kamil", "tags": {"bot_id": BOT["id"]}}],
    }


class AtrapaDiscorda(ThreadingHTTPServer):
    def __init__(self):
        self.polecenia: list[tuple[str, str, dict]] = []  # (metoda, ścieżka, pola)
        self.pliki: dict[str, bytes] = {}  # załączniki „na CDN”: /cdn/<id>
        self.wgrane: list[tuple[str, dict, bytes]] = []  # (nazwa pliku, payload_json, treść)
        self.bledy: dict[str, list[tuple[int, int | None]]] = {}  # „METODA ścieżka” → kolejne (HTTP, kod Discorda)
        self.app = aplikacja()
        self.kanaly: dict[str, dict] = {c["id"]: dict(c) for c in KANALY}
        self.wyszli: set[tuple[str, str]] = set()  # (serwer, osoba), których na serwerze już nie ma
        self.historia: dict[str, list[dict]] = {}  # kanał → wiadomości osób (GET /channels/<kanał>/messages)
        self._blokada = threading.Lock()
        atrapa = self

        class Obsluga(BaseHTTPRequestHandler):
            def _odpowiedz(self, kod: int, d) -> None:  # noqa: ANN001
                b = b"" if d is None else d if isinstance(d, bytes) else json.dumps(d).encode()
                self.send_response(kod)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def _pola(self) -> dict:
                surowe = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                typ = self.headers.get("Content-Type") or ""
                if not typ.startswith("multipart/"):
                    return json.loads(surowe) if surowe else {}
                wiad = BytesParser(policy=HTTP).parsebytes(f"Content-Type: {typ}\r\n\r\n".encode() + surowe)
                pola, plik = {}, None
                for czesc in wiad.iter_parts():
                    if czesc.get_filename():
                        plik = (czesc.get_filename(), czesc.get_payload(decode=True))
                    else:
                        pola = json.loads(czesc.get_payload(decode=True))
                if plik:
                    with atrapa._blokada:  # noqa: SLF001
                        atrapa.wgrane.append((plik[0], pola, plik[1]))
                return pola

            def _obsluz(self, metoda: str) -> None:
                sciezka = self.path.split("?", 1)[0]
                if sciezka.startswith("/cdn/"):
                    tresc = atrapa.pliki.get(sciezka.rsplit("/", 1)[-1])
                    return (
                        self._odpowiedz(404, {"message": "Not Found"}) if tresc is None else self._odpowiedz(200, tresc)
                    )
                pola = self._pola() if metoda in ("POST", "PATCH", "PUT") else {}
                with atrapa._blokada:  # noqa: SLF001
                    atrapa.polecenia.append((metoda, sciezka, pola))
                    lista = atrapa.bledy.get(f"{metoda} {sciezka}")
                    blad = lista.pop(0) if lista else None
                # Interakcje i odpowiedzi do klikającego Discord autoryzuje tokenem interakcji, nie bota.
                if not sciezka.startswith(("/interactions/", "/webhooks/")):
                    if self.headers.get("Authorization") != f"Bot {TOKEN}":
                        return self._odpowiedz(401, {"message": "401: Unauthorized", "code": 0})
                if metoda == "GET":
                    pola = dict(parse_qsl(urlsplit(self.path).query))
                if blad:
                    return self._odpowiedz(blad[0], {"message": f"blad {blad[0]}", "code": blad[1] or 0})
                kod, wynik = atrapa.wynik(metoda, sciezka, pola)
                return self._odpowiedz(kod, wynik)

            def do_GET(self):  # noqa: N802
                self._obsluz("GET")

            def do_POST(self):  # noqa: N802
                self._obsluz("POST")

            def do_PATCH(self):  # noqa: N802
                self._obsluz("PATCH")

            def do_PUT(self):  # noqa: N802
                self._obsluz("PUT")

            def do_DELETE(self):  # noqa: N802
                self._obsluz("DELETE")

            def log_message(self, *a):  # noqa: ANN002
                pass

        super().__init__(("127.0.0.1", 0), Obsluga)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def nowy_nr(self) -> str:
        return kolejny_numer()

    def wynik(self, metoda: str, sciezka: str, pola: dict):  # noqa: ANN201, PLR0911
        if sciezka == "/applications/@me":
            return 200, self.app
        if sciezka == "/users/@me":
            return 200, BOT
        if sciezka == "/gateway/bot":
            return 200, {"url": "wss://gateway.example", "shards": 1}
        if sciezka == "/users/@me/channels":
            r = dm(str(pola["recipient_id"]))
            return 200, {"id": r, "type": 1, "last_message_id": self.ostatnia(r)}
        if m := re.fullmatch(r"/guilds/(\d+)/channels", sciezka):
            return 200, [c for c in self.kanaly.values() if c.get("guild_id") == m[1]]
        if m := re.fullmatch(r"/guilds/(\d+)/members/(\d+)", sciezka):
            if (m[1], m[2]) in self.wyszli:
                return 404, {"message": "Unknown Member", "code": 10007}
            return 200, {"user": {"id": m[2]}, "roles": []}
        if m := re.fullmatch(r"/channels/(\d+)/messages/(\d+)/threads", sciezka):
            w = {"id": m[2], "type": 11, "parent_id": m[1], "guild_id": SERWER, "name": pola.get("name")}
            with self._blokada:
                self.kanaly[m[2]] = w
            return 201, w
        if metoda == "GET" and (m := re.fullmatch(r"/channels/(\d+)/messages", sciezka)):
            po = [w for w in self.historia.get(m[1], []) if int(w["id"]) > int(pola["after"])]
            strona = sorted(po, key=lambda w: int(w["id"]))[: int(pola["limit"])]  # najbliższe po `after`…
            return 200, [{k: v for k, v in w.items() if k not in ("guild_id", "member")} for w in reversed(strona)]
        if m := re.fullmatch(r"/channels/(\d+)/messages", sciezka):
            pola["_id"] = nr = self.nowy_nr()  # ten sam słownik co w `polecenia`: test zna numer wiadomości
            return 200, {"id": nr, "channel_id": m[1], "author": BOT, "content": pola.get("content")}
        if m := re.fullmatch(r"/channels/(\d+)", sciezka):
            c = self.kanaly.get(m[1])
            return (200, c) if c else (404, {"message": "Unknown Channel", "code": 10003})
        if re.fullmatch(r"/webhooks/\d+/[^/]+", sciezka):
            return 200, {"id": self.nowy_nr()}
        if metoda == "PATCH":
            return 200, {"id": sciezka.rsplit("/", 1)[-1]}
        return 204, None

    def ostatnia(self, kanal: str) -> str | None:
        return max((w["id"] for w in self.historia.get(kanal, [])), key=int, default=None)

    @property
    def adres(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def wyslane(self, kanal: str | None = None) -> list[dict]:
        """Wiadomości wysłane przez bota (POST /channels/<kanal>/messages), z kanałem w polu „_kanal”."""
        wynik = []
        for metoda, sciezka, p in self.polecenia:
            if metoda == "POST" and (m := re.fullmatch(r"/channels/(\d+)/messages", sciezka)):
                if kanal is None or m[1] == kanal:
                    wynik.append({**p, "_kanal": m[1]})
        return wynik

    def zapytania(self, metoda: str, wzor: str) -> list[tuple[str, dict]]:
        return [(s, p) for m, s, p in self.polecenia if m == metoda and re.fullmatch(wzor, s)]

    def zamknij(self) -> None:
        self.shutdown()
        self.server_close()


_nr = [0]
_numery = threading.Lock()


def numer(temu: float = 0) -> int:
    """Numer wiadomości napisanej `temu` sekund temu (numery Discorda niosą czas)."""
    return (int((time.time() - temu) * 1000) - 1420070400000) << 22


def kolejny_numer() -> str:
    """Jeden licznik dla osób i dla Kamila: Discord nigdy nie daje dwóm wiadomościom tego samego numeru."""
    with _numery:
        _nr[0] = max(_nr[0] + 1, numer())
        return str(_nr[0])


def wiadomosc(
    tekst: str = "",
    *,
    od: dict = JANEK,
    kanal: str | None = None,
    oznacz: bool = False,
    odpowiedz_na: dict | None = None,
    nr: str | None = None,
    **inne,
) -> dict:
    """MESSAGE_CREATE tak, jak przychodzi z Gateway. Bez `kanal`: rozmowa prywatna autora z botem."""
    if nr is None:
        nr = kolejny_numer()
    m = {
        "id": nr,
        "type": 0,
        "channel_id": kanal or dm(od),
        "author": od,
        "content": (f"<@{BOT['id']}> " if oznacz else "") + tekst,
        "mentions": [BOT] if oznacz else [],
        "mention_roles": [],
        "attachments": [],
        **inne,
    }
    if kanal:
        m["guild_id"] = SERWER
        m["member"] = {"nick": None, "roles": []}
    if odpowiedz_na is not None:
        m["type"] = 19
        m["message_reference"] = {"message_id": odpowiedz_na["id"], "channel_id": m["channel_id"], "type": 0}
        m["referenced_message"] = odpowiedz_na
        if str((odpowiedz_na.get("author") or {}).get("id")) == BOT["id"]:
            m["mentions"] = [BOT]
    return m


def od_kamila(nr: str, kanal: str, tekst: str = "…") -> dict:
    return {"id": str(nr), "channel_id": kanal, "author": BOT, "content": tekst, "type": 0}


def klik(custom_id: str, karta: dict | str, *, od: dict = JANEK, kanal: str | None = None) -> dict:
    """INTERACTION_CREATE: kliknięcie przycisku na wiadomości `karta`."""
    nowy = kolejny_numer()
    nr = karta if isinstance(karta, str) else karta["id"]
    i = {
        "id": nowy,
        "token": f"tok{nowy}",
        "type": 3,
        "application_id": BOT["id"],
        "channel_id": kanal or dm(od),
        "data": {"custom_id": custom_id, "component_type": 2},
        "message": {"id": str(nr), "channel_id": kanal or dm(od)},
    }
    if kanal:
        i["guild_id"] = SERWER
        i["member"] = {"user": od, "nick": None}
    else:
        i["user"] = od
    return i


def okienko(custom_id: str, uwaga: str, *, od: dict = JANEK, kanal: str | None = None, karta: str = "") -> dict:
    """INTERACTION_CREATE: wysłane okienko (MODAL_SUBMIT) z polem „uwaga”."""
    i = klik(custom_id, karta or "0", od=od, kanal=kanal)
    i["type"] = 5
    i["data"] = {
        "custom_id": custom_id,
        "components": [{"type": 18, "component": {"type": 4, "custom_id": "uwaga", "value": uwaga}}],
    }
    if not karta:
        i.pop("message")
    return i


# --- Gateway ---------------------------------------------------------------------------------------------------------
class AtrapaBramy:
    """Jedno połączenie WebSocket: test podaje ramki od Discorda (`dodaj`) albo zamknięcie z kodem (`zamknij_z`)."""

    def __init__(self, ramki: list[dict] | None = None, kod: int | None = None):
        self.wyslane: list[dict] = []
        self.adres: str | None = None
        self._ramki: queue.Queue = queue.Queue()
        self.zamknieta = False
        for r in ramki or []:
            self.dodaj(r)
        if kod is not None:
            self.zamknij_z(kod)

    def dodaj(self, ramka: dict) -> None:
        self._ramki.put(ramka)

    def zamknij_z(self, kod: int, powod: str = "") -> None:
        self._ramki.put(Close(kod, powod))

    def recv(self, timeout: float | None = None) -> str:
        if self.zamknieta:
            raise ConnectionClosed(None, None)
        try:
            r = self._ramki.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError from None
        if isinstance(r, Close):
            self.zamknieta = True
            raise ConnectionClosed(r, None)
        return json.dumps(r)

    def send(self, tekst: str) -> None:
        self.wyslane.append(json.loads(tekst))

    def close(self) -> None:
        if not self.zamknieta:
            self.zamknieta = True
            self._ramki.put(Close(1000, ""))

    def op(self, nr: int) -> list[dict]:
        return [r for r in self.wyslane if r.get("op") == nr]


def hello(ms: int = 40000) -> dict:
    return {"op": 10, "d": {"heartbeat_interval": ms}}


def ready(sesja: str = "sesja1") -> dict:
    return {
        "op": 0,
        "s": 1,
        "t": "READY",
        "d": {"session_id": sesja, "resume_gateway_url": "wss://wznow.example", "user": BOT, "guilds": []},
    }
