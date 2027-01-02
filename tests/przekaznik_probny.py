"""Przekaźnik do prób na żywo: ten sam protokół co deploy/przekaznik, tylko w pamięci i z psuciem łącza na życzenie.

Widzi dokładnie to, co prawdziwy (szyfrogramy), i wszystko zapamiętuje, żeby próba mogła to przeszukać.
"""

import contextlib
import json
import queue
import threading
import time
from urllib.parse import parse_qs, urlsplit

from websockets.sync.server import serve

MAX_WIADOMOSC = 256 * 1024


class Przekaznik:
    def __init__(self, tls):
        self.widziane: list[str] = []
        self.duze: list[int] = []  # rozmiary części zalogowania
        self.opoznienie = 0.0
        self.zerwij_duze: dict[int, bool] = {}  # która duża wiadomość zrywa łącze -> czy wcześniej doszła
        self._komputer, self._okna, self._lock = None, {}, threading.Lock()
        self._kolejka: queue.Queue = queue.Queue()
        self._serwery = [
            serve(self._obsluz, "127.0.0.1", 0, max_size=2**20, **({"ssl": tls} if s else {})) for s in (0, 1)
        ]
        self.port, self.port_tls = (s.socket.getsockname()[1] for s in self._serwery)
        for f in (*(s.serve_forever for s in self._serwery), self._rozwoz):
            threading.Thread(target=f, daemon=True).start()

    def zamknij(self) -> None:
        for s in self._serwery:
            s.shutdown()
        self._kolejka.put(None)

    def _rozwoz(self) -> None:
        """Jedna kolejka, więc opóźnienie nie zmienia kolejności."""
        while (w := self._kolejka.get()) is not None:
            kiedy, dokad, tekst = w
            time.sleep(max(0.0, kiedy - time.monotonic()))
            ws = self._komputer if dokad is None else self._okna.get(dokad)
            with contextlib.suppress(Exception):
                ws.send(tekst)

    def _daj(self, dokad, tresc: dict) -> None:
        self._kolejka.put((time.monotonic() + self.opoznienie, dokad, json.dumps(tresc)))

    def _stan(self) -> str:
        return json.dumps({"typ": "stan", "komputer": "online" if self._komputer else "offline", "czeka": 0})

    def _obsluz(self, ws) -> None:
        q = {k: v[0] for k, v in parse_qs(urlsplit(ws.request.path).query).items()}
        okno = q.get("urzadzenie") if q["rola"] == "telefon" else None
        if okno is None:
            self._komputer = ws
        else:
            self._okna[okno] = ws
            ws.send(self._stan())
        for tekst in ws:
            if tekst == "ping":
                ws.send("pong")
                continue
            self.widziane.append(tekst)
            m = json.loads(tekst)
            if len(tekst) > MAX_WIADOMOSC:
                ws.send(json.dumps({"typ": "odrzucone", "powod": "za_duza", "max": MAX_WIADOMOSC}))
            elif okno is None and "do" in m:
                self._daj(m["do"], {"typ": "wiadomosc", "od": "komputer", "dane": m["dane"]})
            elif okno is not None and m.get("typ") == "stan":
                ws.send(self._stan())
            elif okno is not None and "dane" in m:
                doszla = True
                if len(tekst) > 100_000:
                    self.duze.append(len(tekst))
                    doszla = self.zerwij_duze.get(len(self.duze), None)
                if doszla is not False:
                    self._daj(None, {"typ": "wiadomosc", "od": okno, "dane": m["dane"]})
                if doszla is not None and len(tekst) > 100_000:
                    return  # koniec funkcji zamyka połączenie: okno musi połączyć się od nowa
