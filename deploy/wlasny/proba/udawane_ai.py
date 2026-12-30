"""Podstawione AI na próbę: zamiast prawdziwego modelu gotowy plan, zamiast internetu jedna mała strona.

Kamil łączy się z nim jak z modelem na komputerze w sieci człowieka (Ollama), a całą resztę robi naprawdę: pobiera i
uruchamia swój program do rozmowy z AI, czyta załącznik, otwiera stronę, liczy w Pythonie i oddaje plik. Plan nie zna
liczb: bierze je wyłącznie z tego, co oddały narzędzia Kamila, więc dobry wynik znaczy, że każde z nich zadziałało."""

from __future__ import annotations

import itertools
import json
import random
import re
import secrets
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "proba:1b"
OPIS_MODELU = {"capabilities": ["completion", "tools"], "model_info": {"proba.context_length": 131072}}
STRONA = "<title>Kurs na próbę</title><p id=k></p><script>k.innerText = 'Kurs: ' + (%d / 100).toFixed(2)</script>"


class Zadanie:
    """Załącznik, strona i wynik, który da się policzyć tylko z obu. Za każdym razem inne liczby."""

    def __init__(self, adres_strony: str):
        self.kwoty = [random.randint(100, 9999) for _ in range(3)]  # noqa: S311 - liczby do próby, nie sekret
        self.kurs = random.randint(101, 999)  # noqa: S311
        self.id = f"proba-{secrets.token_hex(4)}"
        self.zalacznik = f"zamowienie-{self.id}.csv"
        self.tresc = "pozycja,kwota\n" + "".join(f"towar {i},{k}\n" for i, k in enumerate(self.kwoty, 1))
        self.plik = f"wynik-{self.id}.txt"
        self.wynik = f"Razem: {sum(self.kwoty) * self.kurs / 100:.2f}"
        self.tekst = (
            f"Policz sumę z pliku {self.zalacznik} po kursie ze strony {adres_strony}/kurs/{self.kurs} "
            f"i oddaj ją w pliku {self.plik}."
        )


def _tekst(co: object) -> str:
    if isinstance(co, str):
        return co
    if isinstance(co, dict):
        co = list(co.values())
    return "\n".join(map(_tekst, co)) if isinstance(co, list) else ""


def nastepny_krok(pytanie: dict) -> tuple[str, dict] | str:
    """Następne narzędzie z planu albo odpowiedź końcowa. Czego nie umie znaleźć w wyniku narzędzia, o tym mówi wprost."""
    wpisy = pytanie.get("input") or []
    ostatni = max((i for i, w in enumerate(wpisy) if w.get("role") == "user"), default=-1)
    zlecenie = _tekst(wpisy[ostatni].get("content")) if ostatni >= 0 else ""
    plan = re.search(r"Policz sumę z pliku (\S+) po kursie ze strony (\S+) i oddaj ją w pliku (\S+\.txt)", zlecenie)
    if not plan:
        return "Gotowe."
    zalacznik, strona, plik = plan.groups()
    wyniki = [_tekst(w.get("output")) for w in wpisy[ostatni:] if w.get("type") == "function_call_output"]
    if not wyniki:
        return "plik_czytaj", {"nazwa": zalacznik}
    kwoty = re.findall(r"towar \d+\W+(\d+)", wyniki[0])
    if not kwoty:
        return f"Nie ma kwot w tym, co oddało plik_czytaj: {wyniki[0][:600]}"
    if len(wyniki) == 1:
        return "przegladarka_otworz", {"adres": strona}
    kurs = re.search(r"Kurs: (\d+\.\d\d)", wyniki[1])
    if not kurs:
        return f"Nie ma kursu w tym, co oddało przegladarka_otworz: {wyniki[1][:600]}"
    if len(wyniki) == 2:
        kod = (
            f"wynik = 'Razem: %.2f' % (sum([{', '.join(kwoty)}]) * {kurs[1]})\n"
            f"open({plik!r}, 'w').write(wynik)\nprint(wynik)"
        )
        return "kod_uruchom", {"kod": kod}
    razem = re.search(r"Razem: \d+\.\d\d", wyniki[2])
    if not razem:
        return f"Nie ma wyniku w tym, co oddało kod_uruchom: {wyniki[2][:600]}"
    if len(wyniki) == 3:
        return "plik_wyslij", {"plik": plik, "powod": "policzona suma"}
    if plik not in wyniki[3]:
        return f"plik_wyslij nie przyjęło pliku: {wyniki[3][:600]}"
    return f"{razem[0]}, w pliku {plik}."


def _strumien(krok: tuple[str, dict] | str, nr: int, przestrzen: str) -> bytes:
    if isinstance(krok, str):
        tresc = [{"type": "output_text", "text": krok}]
        wpis = {"type": "message", "id": f"m{nr}", "role": "assistant", "content": tresc}
    else:
        wpis = {"type": "function_call", "id": f"f{nr}", "call_id": f"c{nr}", "name": krok[0]}
        wpis |= {"namespace": przestrzen, "arguments": json.dumps(krok[1], ensure_ascii=False)}
    zuzycie = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    zdarzenia = (
        {"type": "response.created", "response": {"id": f"r{nr}"}},
        {"type": "response.output_item.done", "output_index": 0, "item": wpis},
        {"type": "response.completed", "response": {"id": f"r{nr}", "usage": zuzycie}},
    )
    return "".join(f"event: {z['type']}\ndata: {json.dumps(z)}\n\n" for z in zdarzenia).encode()


class UdawaneAI:
    """Serwer w tle. `adres` to adres, pod którym widzi go Kamil, zawsze z sieci prywatnej."""

    def __init__(self, adres: str, port: int, slucha: str = "0.0.0.0", mow: Callable[[str], None] = print):  # noqa: S104
        self.adres, self.strona, self.kroki = f"{adres}:{port}", f"http://{adres}:{port}", []
        self._nr, ai = itertools.count(1), self

        class Obsluga(BaseHTTPRequestHandler):
            def log_message(self, *a: object) -> None:
                pass

            def _oddaj(self, typ: str, tresc: bytes) -> None:
                self.send_response(200)
                self.send_header("content-type", typ)
                self.send_header("content-length", str(len(tresc)))
                self.end_headers()
                self.wfile.write(tresc)

            def _json(self, d: dict) -> None:
                self._oddaj("application/json", json.dumps(d).encode())

            def do_GET(self) -> None:
                opis = {"name": MODEL, "model": MODEL, "size": 1 << 30}
                stale = {
                    "/api/version": {"version": "0.13.5"},
                    "/api/ps": {"models": []},
                    "/api/tags": {"models": [opis]},
                }
                if self.path in stale:
                    self._json(stale[self.path])
                elif re.fullmatch(r"/kurs/\d{3}", self.path):
                    self._oddaj("text/html; charset=utf-8", (STRONA % int(self.path[-3:])).encode())
                else:
                    self.send_error(404)

            def do_POST(self) -> None:
                pytanie = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                if self.path == "/api/show":
                    return self._json(OPIS_MODELU)
                if self.path != "/v1/responses":
                    return self._json({"status": "success", "done": True})
                nr = next(ai._nr)
                grupy = [t["name"] for t in pytanie.get("tools", []) if t.get("type") == "namespace"]
                przestrzen = next((g for g in grupy if "kamil" in g), None)
                if not przestrzen:  # Kamil pyta jeszcze raz sam dla siebie, na przykład co zapamiętać z tej rozmowy
                    return self._oddaj("text/event-stream", _strumien("Gotowe.", nr, ""))
                krok = nastepny_krok(pytanie)
                ai.kroki.append(krok if isinstance(krok, str) else krok[0])
                mow(f"  AI: {ai.kroki[-1]}")
                self._oddaj("text/event-stream", _strumien(krok, nr, przestrzen))

            def do_DELETE(self) -> None:
                self._json({"status": "success"})

        self._serwer = ThreadingHTTPServer((slucha, port), Obsluga)
        threading.Thread(target=self._serwer.serve_forever, daemon=True).start()

    def zamknij(self) -> None:
        self._serwer.shutdown()
        self._serwer.server_close()
