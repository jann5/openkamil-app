"""Przekaźnik w pamięci: te same wiadomości co prawdziwy (deploy/przekaznik), bez sieci."""

from __future__ import annotations

import json
import queue
import re
import threading
from contextlib import contextmanager


class _Ws:
    def __init__(self, przekaznik: Przekaznik, rola: str, urz: str):
        self.p, self.rola, self.urz = przekaznik, rola, urz
        self.do_mnie: queue.Queue = queue.Queue()

    def send(self, tekst: str) -> None:
        if tekst == "ping":
            self.do_mnie.put("pong")
        else:
            assert len(tekst) <= 256 * 1024, "prawdziwy przekaźnik odrzuciłby za dużą wiadomość"
            self.p.przekaz(self, json.loads(tekst))

    def close(self) -> None:
        self.do_mnie.put(None)

    def __iter__(self):
        while (w := self.do_mnie.get()) is not None:
            yield w


class Przekaznik:
    """`podmien(rola, dane) -> dane | None` pozwala testowi stanąć pośrodku."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.dom: _Ws | None = None
        self.laptopy: dict[str, _Ws] = {}
        self.skrzynka: dict[str, list[str]] = {}
        self.wszystko: list[tuple[str, str]] = []
        self.dom_spi = False
        self.podmien = lambda _rola, dane: dane

    @contextmanager
    def polacz(self, adres: str, **_):
        rola = re.search(r"rola=(\w+)", adres).group(1)
        urz = m.group(1) if (m := re.search(r"urzadzenie=(\w+)", adres)) else ""
        ws = _Ws(self, rola, urz)
        with self.lock:
            if rola == "komputer":
                if self.dom_spi:
                    raise OSError("śpi")
                self.dom = ws
                klucz = "komputer"
            else:
                self.laptopy[urz] = ws
                klucz = urz
                ws.do_mnie.put(self.stan())
            for w in self.skrzynka.pop(klucz, []):
                ws.do_mnie.put(w)
            if rola == "komputer":
                self.rozeslij()
        try:
            yield ws
        finally:
            with self.lock:
                if self.dom is ws:
                    self.dom = None
                    self.rozeslij()
                if self.laptopy.get(urz) is ws:
                    del self.laptopy[urz]

    def stan(self) -> str:
        return json.dumps({"typ": "stan", "komputer": "online" if self.dom else "offline", "czeka": 0})

    def rozeslij(self) -> None:
        for x in self.laptopy.values():
            x.do_mnie.put(self.stan())

    def uspij_dom(self) -> None:
        with self.lock:
            self.dom_spi = True
            if self.dom:
                self.dom.close()

    def obudz_dom(self) -> None:
        self.dom_spi = False

    def przekaz(self, ws: _Ws, m: dict) -> None:
        with self.lock:
            if m.get("typ") == "stan":
                ws.do_mnie.put(self.stan())
                return
            dane = self.podmien(ws.rola, m["dane"])
            if dane is None:
                return
            self.wszystko.append((ws.rola, dane))
            if ws.rola == "komputer":
                w = json.dumps({"typ": "wiadomosc", "od": "komputer", "dane": dane})
                if (cel := self.laptopy.get(m["do"])) is not None:
                    cel.do_mnie.put(w)
                elif not m.get("tylko_teraz"):
                    self.skrzynka.setdefault(m["do"], []).append(w)
                return
            w = json.dumps({"typ": "wiadomosc", "od": ws.urz, "dane": dane})
            if self.dom is not None:
                self.dom.do_mnie.put(w)
            else:
                self.skrzynka.setdefault("komputer", []).append(w)
