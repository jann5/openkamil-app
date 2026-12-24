"""Lokalne API Slacka dla testów: zapisuje wywołania i odpowiada jak Slack. Nic nie idzie do internetu."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl

KAMIL, ANIA, BARTEK, INNY_BOT = "UKAMIL", "UANIA", "UBARTEK", "UBOT"
ZESPOL = "T1"


class AtrapaSlacka(ThreadingHTTPServer):
    """Lokalne API Slacka: zapisuje wywołania metod i odpowiada jak Slack."""

    request_queue_size = 64  # domyślne 5 przy obciążonym komputerze odrzuca połączenia, a Slack ich nie odrzuca

    def __init__(self):
        self.wywolania: list[tuple[str, dict]] = []
        self.odczyty: list[tuple[str, dict]] = []  # conversations.replies / history (czytanie wątku, bez zapisu)
        self.wiadomosci: dict[str, list[dict]] = {}  # metoda odczytu -> wiadomości, które zwraca
        self.przeslane: list[bytes] = []  # treści plików wysłanych na adres z files.getUploadURLExternal
        self.brakuje = ""  # czego Slack chce przy missing_scope, np. "mpim:read"
        self.ma = ""  # zakresy, które Kamil już ma, w tej samej odpowiedzi
        self.bledy: dict[str, str] = {}  # metoda -> błąd Slacka, np. {"files.getUploadURLExternal": "missing_scope"}
        self.zle_tokeny = False
        # Kanały dla conversations.list/info; None: jak dziś bez channels:read (Slack odpowiada missing_scope).
        self.kanaly: list[dict] | None = None
        self.osoby: dict[str, dict] = {}  # users.info: id -> użytkownik
        self.zakresy: str | None = None  # nagłówek x-oauth-scopes; None: Slack go nie podał
        self.odmowa_nadawcy: str | None = None  # błąd Slacka tylko dla wywołań z własnym nadawcą (username)
        self._token = ""
        self._nr = 0
        self._blokada = threading.Lock()
        atrapa = self

        class Obsluga(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                metoda = self.path.rsplit("/", 1)[-1]
                if metoda == "przeslij":
                    atrapa.przeslane.append(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                    self.send_response(200)
                    self.send_header("Content-Length", "2")
                    self.end_headers()
                    self.wfile.write(b"OK")
                    return
                surowe = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                if "json" in (self.headers.get("Content-Type") or ""):
                    args = json.loads(surowe or "{}")
                else:
                    args = dict(parse_qsl(surowe))
                atrapa._token = (self.headers.get("Authorization") or "").removeprefix("Bearer ").split("-", 1)[-1]
                dane = atrapa.odpowiedz(metoda, args)
                tresc = json.dumps(dane).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(tresc)))
                if atrapa.zakresy is not None:
                    self.send_header("x-oauth-scopes", atrapa.zakresy)
                self.end_headers()
                self.wfile.write(tresc)

            def log_message(self, *a):  # noqa: ANN002
                pass

        super().__init__(("127.0.0.1", 0), Obsluga)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def adres(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/api/"

    def odpowiedz(self, metoda: str, args: dict) -> dict:
        if metoda == "auth.test":
            if self.zle_tokeny and self._token == "zly":  # noqa: S105  (atrapa)
                return {"ok": False, "error": "invalid_auth"}
            return {
                "ok": True,
                "user_id": KAMIL,
                "bot_id": "BKAMIL",
                "team_id": ZESPOL,
                "team": "Lipa Studio",
                "user": "kamil",
            }
        if metoda == "bots.info":
            return {"ok": True, "bot": {"id": args.get("bot"), "app_id": "AKAMIL", "user_id": KAMIL}}
        if metoda == "conversations.open" and metoda not in self.bledy:
            return {"ok": True, "channel": {"id": "D" + str(args.get("users", ""))}}
        if metoda == "apps.connections.open":
            return {"ok": True, "url": "wss://atrapa.invalid/link"}
        if self.odmowa_nadawcy and args.get("username"):
            with self._blokada:
                self.wywolania.append((metoda, args))
            return {"ok": False, "error": self.odmowa_nadawcy}
        if metoda in self.bledy:
            with self._blokada:
                self.wywolania.append((metoda, args))
            return {"ok": False, "error": self.bledy[metoda], "needed": self.brakuje, "provided": self.ma}
        if metoda in ("conversations.list", "conversations.info"):
            with self._blokada:
                self.odczyty.append((metoda, args))
            if self.kanaly is None:
                return {"ok": False, "error": "missing_scope"}
            if metoda == "conversations.info":
                k = next((k for k in self.kanaly if k["id"] == args.get("channel")), None)
                return {"ok": True, "channel": k} if k else {"ok": False, "error": "channel_not_found"}
            return {"ok": True, "channels": self.kanaly, "response_metadata": {"next_cursor": ""}}
        if metoda == "users.conversations":
            with self._blokada:
                self.odczyty.append((metoda, args))
            wspolne = [k for k in self.kanaly or [] if k.get("is_member") and args.get("user") in k.get("osoby", ())]
            return {"ok": True, "channels": wspolne, "response_metadata": {"next_cursor": ""}}
        if metoda == "users.list" and self.osoby:
            return {"ok": True, "members": [{"id": k, **o} for k, o in self.osoby.items()]}
        if metoda == "users.info" and args.get("user") in self.osoby:
            return {"ok": True, "user": self.osoby[args["user"]]}
        if metoda in ("conversations.replies", "conversations.history"):
            with self._blokada:
                self.odczyty.append((metoda, args))
            wiad = self.wiadomosci.get(metoda, [])
            if metoda == "conversations.history":  # jak Slack: tylko między oldest a latest (bez granic)
                od, do = float(args.get("oldest") or 0), float(args.get("latest") or "inf")
                wiad = [m for m in wiad if od < float(m["ts"]) < do]
            return {"ok": True, "messages": wiad, "has_more": False}
        if metoda == "files.getUploadURLExternal":
            with self._blokada:
                self.wywolania.append((metoda, args))
                self._nr += 1
                return {"ok": True, "upload_url": f"{self.adres}przeslij", "file_id": f"F{self._nr}"}
        if metoda == "files.completeUploadExternal":
            with self._blokada:
                self.wywolania.append((metoda, args))
            return {"ok": True, "files": [{"id": f["id"]} for f in json.loads(args.get("files") or "[]")]}
        with self._blokada:
            self.wywolania.append((metoda, args))
            self._nr += 1
            return {"ok": True, "ts": f"9000.{self._nr:04d}"}

    def metody(self) -> list[str]:
        return [m for m, _ in self.wywolania]

    def wyslane(self) -> list[dict]:
        return [a for m, a in self.wywolania if m == "chat.postMessage"]
