"""Lokalny Bot Connector dla testów Teams: zapisuje wysłane i zmienione aktywności. Nic nie idzie do internetu."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote

TENANT = "tenant-1"
KAMIL, ANIA, BARTEK = "28:kamil", "29:ania", "29:bartek"
DM_ANI = "a:dm-ania"
KANAL = "19:ogolny@thread.tacv2"


class AtrapaTeams(ThreadingHTTPServer):
    def __init__(self):
        self.wyslane: list[tuple[str, dict]] = []  # (rozmowa, aktywność)
        self.zmienione: list[tuple[str, str, dict]] = []  # (rozmowa, id, aktywność)
        self.usuniete: list[tuple[str, str]] = []  # (rozmowa, id usuniętej wiadomości)
        self.naglowki: list[dict] = []
        self.pliki: dict[str, bytes] = {}  # GET /pliki/<nazwa>: „OneDrive” z plikiem od osoby
        self.wgrane: list[tuple[str, bytes, str]] = []  # PUT /wgraj/<nazwa>: (nazwa, treść, Content-Range)
        self._nr = 0
        self._blokada = threading.Lock()
        atrapa = self

        class Obsluga(BaseHTTPRequestHandler):
            def _tresc(self) -> dict:
                return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")

            def _odpowiedz(self, d: dict) -> None:
                b = json.dumps(d).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_POST(self):  # noqa: N802
                czesci = self.path.split("/")  # /v3/conversations/<id>/activities
                a = self._tresc()
                with atrapa._blokada:
                    atrapa.naglowki.append(dict(self.headers))
                    atrapa._nr += 1
                    nr = f"170000000{atrapa._nr:04d}"
                    atrapa.wyslane.append((unquote(czesci[3]), a))
                self._odpowiedz({"id": nr})

            def do_GET(self):  # noqa: N802
                tresc = atrapa.pliki.get(unquote(self.path.removeprefix("/pliki/")))
                if tresc is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(tresc)))
                self.end_headers()
                self.wfile.write(tresc)

            def do_DELETE(self):  # noqa: N802
                czesci = self.path.split("/")  # /v3/conversations/<id>/activities/<nr>
                with atrapa._blokada:
                    atrapa.usuniete.append((unquote(czesci[3]), unquote(czesci[5])))
                self._odpowiedz({})

            def do_PUT(self):  # noqa: N802
                if self.path.startswith("/wgraj/"):
                    b = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                    with atrapa._blokada:
                        atrapa.wgrane.append((unquote(self.path[7:]), b, self.headers.get("Content-Range") or ""))
                    self._odpowiedz({"id": "plik-1"})
                    return
                czesci = self.path.split("/")  # /v3/conversations/<id>/activities/<nr>
                a = self._tresc()
                with atrapa._blokada:
                    atrapa.zmienione.append((unquote(czesci[3]), unquote(czesci[5]), a))
                self._odpowiedz({"id": unquote(czesci[5])})

            def log_message(self, *a):  # noqa: ANN002
                pass

        super().__init__(("127.0.0.1", 0), Obsluga)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def adres(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def wiadomosci(self) -> list[tuple[str, dict]]:
        return [(r, a) for r, a in self.wyslane if a.get("type") == "message"]

    def karty(self) -> list[tuple[str, str, dict]]:
        """(id wiadomości, rozmowa, treść Adaptive Card) dla wysłanych kart, w kolejności."""
        wynik = []
        for i, (r, a) in enumerate(self.wyslane):
            for z in a.get("attachments") or []:
                if z.get("contentType") == "application/vnd.microsoft.card.adaptive":
                    wynik.append((f"170000000{i + 1:04d}", r, z["content"]))
        return wynik


def aktywnosc(
    atrapa: AtrapaTeams,
    id_: str,
    tekst: str,
    *,
    autor: str = ANIA,
    imie: str = "Ania Nowak",
    rodzaj: str = "personal",
    rozmowa: str | None = None,
    wzmianka: bool = False,
    typ: str = "message",
    **reszta,
) -> dict:
    """Aktywność, jaką Teams wysyła botowi. Na kanale `rozmowa` to `19:…;messageid=<post>` (odpowiedź w wątku)."""
    rozmowa = rozmowa or (DM_ANI if rodzaj == "personal" else KANAL)
    a = {
        "type": typ,
        "id": id_,
        "channelId": "msteams",
        "serviceUrl": atrapa.adres,
        "from": {"id": autor, "name": imie, "aadObjectId": f"aad-{autor}"},
        "recipient": {"id": KAMIL, "name": "Kamil"},
        "conversation": {"id": rozmowa, "conversationType": rodzaj, "tenantId": TENANT},
        "channelData": {"tenant": {"id": TENANT}},
        "text": tekst,
        "textFormat": "plain",
    }
    if wzmianka:
        a["text"] = f"<at>Kamil</at> {tekst}"
        a["entities"] = [{"type": "mention", "text": "<at>Kamil</at>", "mentioned": {"id": KAMIL, "name": "Kamil"}}]
    return {**a, **reszta}


def klik(
    atrapa: AtrapaTeams,
    czasownik: str,
    dane: dict,
    *,
    karta: str,
    autor: str = ANIA,
    imie: str = "Ania Nowak",
    rodzaj: str = "personal",
    rozmowa: str | None = None,
) -> dict:
    """Kliknięcie Action.Execute w karcie: Teams wysyła `invoke` z czasownikiem i danymi (z polami formularza)."""
    a = aktywnosc(atrapa, f"klik-{karta}", "", autor=autor, imie=imie, rodzaj=rodzaj, rozmowa=rozmowa, typ="invoke")
    return {
        **a,
        "name": "adaptiveCard/action",
        "replyToId": karta,
        "value": {"action": {"type": "Action.Execute", "verb": czasownik, "data": dane}, "trigger": "manual"},
    }


def plik_od(atrapa: AtrapaTeams, nazwa: str, tresc: bytes) -> dict:
    """Załącznik pliku z rozmowy prywatnej, jak go daje Teams (link do pobrania bez tokenu)."""
    atrapa.pliki[nazwa] = tresc
    return {
        "contentType": "application/vnd.microsoft.teams.file.download.info",
        "contentUrl": f"https://contoso.sharepoint.com/personal/ania/Documents/{nazwa}",
        "name": nazwa,
        "content": {
            "downloadUrl": f"{atrapa.adres}/pliki/{nazwa}",
            "uniqueId": "u-1",
            "fileType": nazwa.rsplit(".")[-1],
        },
    }


def zgoda_na_plik(atrapa: AtrapaTeams, kontekst: dict, *, zezwol: bool = True, nazwa: str = "plik.txt") -> dict:
    """Kliknięcie „Zezwól”/„Odrzuć” na karcie pliku: Teams daje adres wysyłki do OneDrive osoby."""
    a = aktywnosc(atrapa, "zgoda-plik", "", typ="invoke")
    v: dict = {"type": "fileUpload", "action": "accept" if zezwol else "decline", "context": kontekst}
    if zezwol:
        v["uploadInfo"] = {
            "name": nazwa,
            "uploadUrl": f"{atrapa.adres}/wgraj/{quote(nazwa)}",  # Microsoft daje adres zakodowany
            "contentUrl": f"https://contoso.sharepoint.com/personal/ania/Documents/Applications/Kamil/{nazwa}",
            "uniqueId": "u-9",
            "fileType": nazwa.rsplit(".")[-1],
        }
    return {**a, "name": "fileConsent/invoke", "value": v}
