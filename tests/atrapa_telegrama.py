"""Lokalny Bot API Telegrama dla testów: zapisuje polecenia bota i odpowiada jak Telegram. Nic nie idzie do internetu."""

import json
import threading
import time
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "123456789:AAtestowyTokenBotaDoTestowXXXXXXXXXX"  # noqa: S105  (zmyślony, tylko atrapa)
BOT = {"id": 777, "is_bot": True, "first_name": "Kamil", "username": "kamil_test_bot", "can_join_groups": True}
JANEK = {"id": 1001, "is_bot": False, "first_name": "Janek", "last_name": "Nowak"}
ANIA = {"id": 1002, "is_bot": False, "first_name": "Ania"}
OBCY = {"id": 1999, "is_bot": False, "first_name": "Obcy"}
GRUPA = {"id": -100500, "type": "supergroup", "title": "Biuro"}


class AtrapaTelegrama(ThreadingHTTPServer):
    def __init__(self):
        self.polecenia: list[tuple[str, dict]] = []  # (metoda, pola)
        self.pliki: dict[str, bytes] = {}  # file_id → treść (getFile + /file/bot…/…)
        self.wgrane: list[tuple[str, dict, bytes]] = []  # sendDocument: (nazwa pliku, pola, treść)
        self.bledy: dict[str, list[tuple[int, str]]] = {}  # metoda → kolejne błędy (error_code, description)
        self.zdarzenia: list[dict] = []  # getUpdates
        self.tokeny: list[str] = []
        self.w_grupie: dict[tuple[int, int], dict] = {}  # (grupa, osoba) → ChatMember; domyślnie zwykły członek
        self._nr = 5000
        self._blokada = threading.Lock()
        atrapa = self

        class Obsluga(BaseHTTPRequestHandler):
            def _odpowiedz(self, kod: int, d: dict | bytes) -> None:
                b = d if isinstance(d, bytes) else json.dumps(d).encode()
                self.send_response(kod)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def _pola(self) -> tuple[dict, tuple[str, bytes] | None]:
                surowe = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                typ = self.headers.get("Content-Type") or ""
                if not typ.startswith("multipart/"):
                    return json.loads(surowe or b"{}"), None
                wiad = BytesParser(policy=HTTP).parsebytes(f"Content-Type: {typ}\r\n\r\n".encode() + surowe)
                pola, plik = {}, None
                for czesc in wiad.iter_parts():
                    nazwa = czesc.get_param("name", header="content-disposition")
                    if czesc.get_filename():
                        plik = (czesc.get_filename(), czesc.get_payload(decode=True))
                    else:
                        tekst = czesc.get_payload(decode=True).decode()
                        try:
                            pola[nazwa] = json.loads(tekst)
                        except ValueError:
                            pola[nazwa] = tekst
                return pola, plik

            def do_POST(self):  # noqa: N802
                _, bot, metoda = self.path.split("/", 2)  # /bot<token>/<metoda>
                pola, plik = self._pola()
                with atrapa._blokada:
                    atrapa.tokeny.append(bot.removeprefix("bot"))
                    if metoda != "getUpdates":
                        atrapa.polecenia.append((metoda, pola))
                    if plik:
                        atrapa.wgrane.append((plik[0], pola, plik[1]))
                    lista = atrapa.bledy.get(metoda)
                    blad = lista.pop(0) if lista else None
                if bot.removeprefix("bot") != TOKEN:
                    return self._odpowiedz(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
                if blad:
                    return self._odpowiedz(blad[0], {"ok": False, "error_code": blad[0], "description": blad[1]})
                return self._odpowiedz(200, {"ok": True, "result": atrapa.wynik(metoda, pola)})

            def do_GET(self):  # noqa: N802
                # /file/bot<token>/<file_path>; file_path = "pliki/<file_id>"
                file_id = self.path.rsplit("/", 1)[-1]
                tresc = atrapa.pliki.get(file_id)
                if tresc is None:
                    return self._odpowiedz(404, {"ok": False})
                self.send_response(200)
                self.send_header("Content-Length", str(len(tresc)))
                self.end_headers()
                self.wfile.write(tresc)

            def log_message(self, *a):  # noqa: ANN002
                pass

        super().__init__(("127.0.0.1", 0), Obsluga)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def wynik(self, metoda: str, pola: dict):
        if metoda == "getMe":
            return BOT
        if metoda == "getUpdates":
            with (
                self._blokada
            ):  # jak Telegram: `offset` potwierdza starsze, a niepotwierdzone wracają przy każdym pytaniu
                self.zdarzenia = [u for u in self.zdarzenia if u["update_id"] >= (pola.get("offset") or 0)]
                return list(self.zdarzenia)
        if metoda == "getChatMember":
            return self.w_grupie.get((pola["chat_id"], pola["user_id"]), {"status": "member"})
        if metoda == "getFile":
            return {"file_id": pola["file_id"], "file_path": f"pliki/{pola['file_id']}"}
        if metoda in ("sendMessage", "sendDocument"):
            with self._blokada:
                self._nr += 1
                nr = self._nr
            return {"message_id": nr, "chat": {"id": int(pola["chat_id"])}, "from": BOT, "text": pola.get("text")}
        return True

    @property
    def adres(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def wyslane(self, rozmowa: int | str | None = None) -> list[dict]:
        return [
            p
            for m, p in self.polecenia
            if m == "sendMessage" and (rozmowa is None or str(p["chat_id"]) == str(rozmowa))
        ]

    def metody(self) -> list[str]:
        return [m for m, _ in self.polecenia]

    def zamknij(self) -> None:
        self.shutdown()
        self.server_close()


_nr = [100]


def _utf16(t: str) -> int:
    return len(t.encode("utf-16-le")) // 2  # tak Telegram liczy pozycje: emoji to dwa znaki


def wiadomosc(
    tekst: str = "",
    *,
    od: dict = JANEK,
    chat: dict | None = None,
    odpowiedz_na: dict | None = None,
    nr: int | None = None,
    **inne,
) -> dict:
    """Wiadomość tak, jak przychodzi z getUpdates. Bez `chat`: rozmowa prywatna z autorem."""
    if nr is None:
        _nr[0] += 1
        nr = _nr[0]
    chat = chat or {"id": od["id"], "type": "private", "first_name": od.get("first_name")}
    m = {"message_id": nr, "from": od, "chat": chat, "date": int(time.time()), **inne}
    if tekst:
        m["text"] = tekst
        if "@" in tekst:
            enc = []
            for slowo in tekst.split():
                if slowo.startswith("@"):
                    enc.append(
                        {"type": "mention", "offset": _utf16(tekst[: tekst.index(slowo)]), "length": _utf16(slowo)}
                    )
            if enc:
                m["entities"] = enc
    if odpowiedz_na is not None:
        m["reply_to_message"] = odpowiedz_na
    return m


def od_kamila(nr: int | str, chat: dict, tekst: str = "…") -> dict:
    return {"message_id": int(nr), "from": BOT, "chat": chat, "date": int(time.time()), "text": tekst}


def klik(dane: str, karta: dict | int | str, *, od: dict = JANEK, chat: dict | None = None) -> dict:
    nr = karta if not isinstance(karta, dict) else karta["message_id"]
    chat = chat or {"id": od["id"], "type": "private"}
    _nr[0] += 1
    return {"id": f"cq{_nr[0]}", "from": od, "data": dane, "message": {"message_id": int(nr), "chat": chat}}
