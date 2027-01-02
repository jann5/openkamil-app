"""Przeglądarka Kamila w aplikacji OpenKamil: ukryte okno aplikacji zamiast osobnego okna Chrome na ekranie.

Aplikacja (desktop/przegladarka.js) uruchamia lokalny most HTTP i podaje Kamilowi jego adres i klucz w zmiennych
OPENKAMIL_PRZEGLADARKA_MOST i OPENKAMIL_PRZEGLADARKA_KLUCZ. Most przepuszcza tylko polecenia DevTools potrzebne
narzędziom (odczyt pomocnikiem, nawigacja, mysz, klawiatura, zrzut). Człowiek widzi okno, kiedy sam zechce: menu ikony
OpenKamil › Przeglądarka Kamila, z linku od Kamila albo gdy Kamil sam pokaże mu okno (pokaz). Hasła do stron trzyma
sejf aplikacji („Hasła Kamila”): Kamil prosi most o wpisanie hasła w pole, ale samego hasła nigdy nie dostaje.
"""

from __future__ import annotations

import base64
import contextlib
import json
import threading
import urllib.error
import urllib.request
from typing import TYPE_CHECKING

from openkamil import bez_usypiania
from openkamil.przegladarka.cdp import BladCDP, OkienkoStrony
from openkamil.przegladarka.okno import PUSTA, BladPrzegladarki, Przegladarka, parametry_zrzutu
from openkamil.przegladarka.przegladarki import GLOWNA
from openkamil.przegladarka.strona import RUSZA
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

NIEDOSTEPNA = tu(
    "przeglądarka w aplikacji OpenKamil nie odpowiada. Spróbuj raz jeszcze za kilka sekund; gdy dalej nic, napisz "
    "człowiekowi dokładnie to: okno internetowe Kamila w aplikacji nie odpowiada, a pomoże zamknięcie aplikacji (menu "
    "ikony OpenKamil › Zakończ) i otwarcie jej jeszcze raz. Bez innych rad i bez zgadywania przyczyny"
)


class CzlowiekMaOkno(BladPrzegladarki):
    """Most odmówił, bo człowiek pomaga teraz na tej karcie (przejęcie okna)."""


class OdmowaMostu(BladCDP):
    """Aplikacja odpowiedziała i powiedziała, czemu nie (nie: brak odpowiedzi)."""


_bez_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def zapytanie(adres: str, klucz: str, metoda: str, sciezka: str, dane: dict | None = None, czas: float = 20) -> dict:
    """Jedno zapytanie do mostu. Błąd mostu (zła karta, polecenie spoza listy, strona nie odpowiada) to BladCDP."""
    tresc = None if dane is None else json.dumps(dane).encode()
    req = urllib.request.Request(  # noqa: S310 - adres mostu z aplikacji, zawsze http://127.0.0.1
        adres.rstrip("/") + sciezka,
        data=tresc,
        method=metoda,
        headers={"x-klucz": klucz, **({"content-type": "application/json"} if tresc is not None else {})},
    )
    try:
        with _bez_proxy.open(req, timeout=czas) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            tresc_bledu = json.loads(e.read() or b"{}")
        except ValueError:
            tresc_bledu = {}
        blad = tresc_bledu.get("blad")
        if e.code == 423 and isinstance(tresc_bledu.get("okienko"), dict):  # strona pyta w okienku i na to czeka
            raise OkienkoStrony(tresc_bledu["okienko"]) from e
        if e.code == 409 and blad:  # człowiek ma teraz okno (przejęcie): to nie awaria, tylko „poczekaj”
            raise CzlowiekMaOkno(str(blad)) from e
        raise OdmowaMostu(str(blad or f"most odpowiedział {e.code}")) from e
    except (OSError, ValueError) as e:
        raise BladCDP(f"brak połączenia z przeglądarką w aplikacji: {e}") from e


class KanalAplikacji:
    """To samo co cdp.Polaczenie dla jednej karty (wyslij), ale przez most aplikacji."""

    def __init__(self, adres: str, klucz: str, karta: str, *, rusza: bool = False, zmienia: bool = False) -> None:
        """`rusza`: polecenia przewijają albo zmieniają stronę, więc most odmówi, gdy na karcie pomaga człowiek.
        `zmienia`: po poleceniu w polach strony jest coś, czego nie przywróci wczytanie, więc karta tak łatwo nie zaśnie."""
        self._adres, self._klucz, self._karta = adres, klucz, karta
        self._znaki = {k: True for k, jest in (("rusza", rusza), ("zmienia", zmienia)) if jest}

    def __enter__(self) -> KanalAplikacji:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def wyslij(self, metoda: str, parametry: dict | None = None, czas: float | None = None) -> dict:
        limit = float(czas or 20)
        d = {"karta": self._karta, "metoda": metoda, "parametry": parametry or {}, "czas": limit, **self._znaki}
        return zapytanie(self._adres, self._klucz, "POST", "/cdp", d, czas=limit + 13).get("wynik") or {}


class OknoAplikacji(Przegladarka):
    """Karty w ukrytym oknie aplikacji. Polecenia na stronie (js, nawiguj, mysz, wstaw, klawisz, zrzut) są wspólne
    z oknem Chrome; inne jest tylko to, jak dochodzą do karty.

    Jeden obiekt to jedna przeglądarka z listy (`przegladarka`): widzi tylko jej karty i tylko w niej otwiera nowe."""

    def __init__(self, adres: str, klucz: str, przegladarka: str = GLOWNA) -> None:  # noqa: D107 - bez binarki i profilu: profil trzyma aplikacja
        self.adres = adres
        self._klucz = klucz
        self.przegladarka = przegladarka
        self.aktywna: str | None = None

    def __repr__(self) -> str:  # klucz nigdy w logach
        return f"OknoAplikacji({self.adres!r}, {self.przegladarka!r})"

    def _most(self, metoda: str, sciezka: str, dane: dict | None = None, czas: float = 20) -> dict:
        return zapytanie(self.adres, self._klucz, metoda, sciezka, dane, czas)

    # --- życie okna: okno żyje razem z aplikacją ----------------------------------------------------------------------
    def argv(self) -> list[str]:
        return []

    def dziala(self) -> bool:
        try:
            self._most("GET", "/karty", czas=5)
        except BladCDP:
            return False
        return True

    def uruchom(self) -> None:
        if not self.dziala():
            raise BladPrzegladarki(NIEDOSTEPNA)

    def zamknij(self) -> None:
        """Zamyka karty tej przeglądarki (testy i wyłączenie funkcji). Okno i zalogowania zostają w aplikacji."""
        try:
            self._most("POST", "/zamknij", {"przegladarka": self.przegladarka})
        except BladCDP:
            pass
        self.aktywna = None

    # --- karty --------------------------------------------------------------------------------------------------------
    def _stan(self) -> dict:
        """Karty tej przeglądarki i ta, którą widać w oknie (`aktywna`: może należeć do innej przeglądarki)."""
        try:
            st = self._most("GET", "/karty", czas=5)
        except BladCDP as e:
            raise BladPrzegladarki(NIEDOSTEPNA) from e
        moje = [k for k in st.get("karty") or [] if (k.get("przegladarka") or GLOWNA) == self.przegladarka]
        return {"karty": moje, "aktywna": st.get("aktywna")}

    def czyja(self, karta: str) -> str | None:
        """Id przeglądarki, do której należy karta (każdej, nie tylko tej). None: takiej karty nie ma."""
        k = next((k for k in self._most("GET", "/karty", czas=5).get("karty") or [] if str(k.get("id")) == karta), None)
        return None if k is None else str(k.get("przegladarka") or GLOWNA)

    def _otworz_karte(self, adres: str) -> str:
        return str(self._most("POST", "/nowa", {"adres": adres, "przegladarka": self.przegladarka})["id"])

    def karty(self) -> list[dict]:
        return [
            {"id": str(k.get("id")), "tytul": k.get("tytul") or "", "adres": k.get("adres") or ""}
            for k in self._stan()["karty"]
        ]

    def karta(self) -> str:
        """Karta Kamila; bez żadnej otwiera nową (w ukrytym oknie, ekran człowieka bez zmian)."""
        st = self._stan()
        ids = [str(k.get("id")) for k in st["karty"]]
        if self.aktywna not in ids:
            if st["aktywna"] in ids:
                self.aktywna = st["aktywna"]
            elif ids:
                self.aktywna = ids[0]
            else:
                self.aktywna = self._otworz_karte("about:blank")
        return self.aktywna

    def nowa_karta(self, adres: str) -> str:
        """Nowa karta Kamila z tym adresem (w ukrytym oknie); od teraz to jego aktywna karta."""
        self.aktywna = self._otworz_karte(adres)
        return self.aktywna

    def przelacz(self, karta: str) -> None:
        self._most("POST", "/przelacz", {"id": karta})
        self.aktywna = karta

    def zamknij_karte(self, karta: str) -> None:
        """Zamyka jedną kartę. Most odmówi, gdy pomaga na niej człowiek; niezapisane dane: OkienkoStrony."""
        self._most("POST", "/zamknij-karte", {"karta": karta}, czas=15)
        if self.aktywna == karta:
            self.aktywna = None

    def _w_drodze(self, karta: str, adres: str) -> bool:
        """O zdarzeniach strony wie aplikacja. Starsza nie podaje `wDrodze`: wtedy widać tylko nową kartę bez strony."""
        karty = self._most("GET", "/karty", czas=5).get("karty") or []
        k = next((k for k in karty if str(k.get("id")) == karta), {})
        if "wDrodze" in k:
            return k["wDrodze"] is True
        return adres == PUSTA and (k.get("adres") or "") not in ("", PUSTA)

    def _strona(self, karta: str) -> KanalAplikacji:  # type: ignore[override]
        return KanalAplikacji(self.adres, self._klucz, karta)

    def _pomocnik(self, karta: str, op: str) -> KanalAplikacji:
        return KanalAplikacji(self.adres, self._klucz, karta, rusza=op in RUSZA, zmienia=op == "wybierz")

    def emuluj(self, karta: str, polecenia: list[tuple[str, dict]]) -> None:
        """Połączenie z kartą trzyma aplikacja, więc widok zostaje na karcie bez powtarzania."""
        with self._strona(karta) as c:
            for metoda, parametry in polecenia:
                c.wyslij(metoda, parametry)

    def zrzut(self, karta: str, wycinek: dict | None = None) -> bytes:
        """Bez osobnego /przelacz: most sam pokazuje kartę przed zrzutem. /przelacz odmawia przy każdej otwartej prośbie
        do człowieka (także na innej karcie, do 10 minut), więc zrzut padał, choć klik i odczyt działały."""
        with self._strona(karta) as c:
            r = c.wyslij("Page.captureScreenshot", parametry_zrzutu(wycinek), czas=30)
        self.aktywna = karta
        if not r.get("data"):
            raise BladCDP("most nie oddał obrazu")
        return base64.b64decode(r["data"])

    # --- lista przeglądarek (prowadzi ją aplikacja) -------------------------------------------------------------------
    def przegladarki(self) -> list[dict]:
        """[{"id", "nazwa", "kolor", "kart"}], pierwsza jest zawsze ta sprzed listy (id „glowna”)."""
        return [w for w in self._o_liscie("GET", "").get("przegladarki") or [] if isinstance(w, dict)]

    def _o_liscie(self, metoda: str, co: str, dane: dict | None = None, czas: float = 10) -> dict:
        """Odmowa (zajęta nazwa, nieznany kolor) wraca słowami aplikacji, a nie jako „przeglądarka nie odpowiada”."""
        try:
            return self._most(metoda, f"/przegladarki{co}", dane, czas)
        except OdmowaMostu as e:
            raise BladPrzegladarki(str(e)) from e
        except BladCDP as e:
            raise BladPrzegladarki(NIEDOSTEPNA) from e

    def dodaj_przegladarke(self, nazwa: str, kolor: str | None = None, prywatna: bool = False) -> dict:
        return self._o_liscie("POST", "/dodaj", {"nazwa": nazwa, "kolor": kolor, "prywatna": prywatna})

    def zmien_przegladarke(
        self, id_: str, nazwa: str | None = None, kolor: str | None = None, prywatna: bool | None = None
    ) -> dict:
        d = {"id": id_, "nazwa": nazwa, "kolor": kolor, "prywatna": prywatna}
        return self._o_liscie("POST", "/zmien", d)

    def usun_przegladarke(self, id_: str) -> None:
        self._o_liscie("POST", "/usun", {"id": id_}, czas=60)

    # --- człowiek i sejf ----------------------------------------------------------------------------------------------
    def pokaz(
        self,
        karta: str | None = None,
        *,
        sejf: bool = False,
        logowanie: bool = False,
        wymus: bool = False,
        strona: str = "",
    ) -> dict:
        """Pokazuje człowiekowi okno przeglądarki na karcie albo (sejf) stronę „Hasła Kamila” w aplikacji.

        `logowanie`: okno otwiera się tylko, gdy na karcie jest formularz logowania (chyba że `wymus`). Zwraca
        {"pokazano": bool, "formularz": bool | None}. `strona`: adres wpisany na stronie z hasłami zamiast adresu karty.
        """
        d = {"karta": karta, "sejf": sejf}
        if strona:
            d["strona"] = strona
        if logowanie:
            d |= {"logowanie": True, "wymus": wymus}
        r = self._most("POST", "/pokaz", d)
        return {"pokazano": r.get("pokazano", True) is not False, "formularz": r.get("formularz")}

    def w_sejfie(self, strona: str) -> bool:
        """Czy jest zapisane konto do tej strony, bez otwierania jej. Loginów i haseł most tu nie podaje."""
        return bool(self._most("POST", "/sejf/strona", {"strona": strona}, czas=2).get("jest"))

    def sejf(self, karta: str) -> dict:
        """Strona karty i zapisane do niej konta: {"strona", "wpisy": [{"id", "strona", "login", "dwuetapowe", …}]}.

        `gdzie_indziej`: konta do tej strony przypisane tylko do innych przeglądarek ({"login", "przegladarki": [id]})."""
        d = self._most("POST", "/sejf", {"karta": karta})
        return {
            "strona": d.get("strona") or "",
            "wpisy": [w for w in d.get("wpisy") or [] if isinstance(w, dict)],
            "gdzie_indziej": [w for w in d.get("gdzieIndziej") or [] if isinstance(w, dict)],
        }

    def wpisz_z_sejfu(self, karta: str, wpis: str, co: str = "haslo", *, zatwierdz: bool = False) -> dict:
        """Most wpisuje login, hasło albo bieżący kod 2FA z sejfu w pole z kursorem; hasło i kod nie wracają do Kamila.

        Z `zatwierdz` most wysyła potem formularz: klika jego przycisk („Zaloguj”, „Dalej”), a gdy go nie znajdzie,
        naciska Enter. Zwraca {"zatwierdzono": "przycisk" | "enter" | None}.
        """
        co = co if co in ("login", "kod") else "haslo"
        d = self._most("POST", "/sejf/wpisz", {"karta": karta, "id": wpis, "co": co, "zatwierdz": zatwierdz})
        return {"zatwierdzono": d.get("zatwierdzono")}

    # --- przejęcie okna: człowiek pomaga, Kamil czeka ----------------------------------------------------------------
    def przejmij(
        self, karta: str | None, powod: str, opis: str = "", *, pokaz: bool = True, sprawdz: bool = False
    ) -> dict:
        """Prosi człowieka o pomoc na karcie (powód: logowanie, kod_sms, captcha, passkey, platnosc…).

        Do końca przejęcia most nie pozwala Kamilowi klikać ani pisać na tej karcie. `pokaz=False`: okna nie wyciąga
        (np. zadanie w tle); przejęcie i tak czeka, a człowiek otworzy okno z karty na czacie. `sprawdz` (logowanie):
        bez formularza logowania na karcie nic nie zaczyna (id pusty, formularz False). Zwraca
        {"id", "karta", "pokazano", "nieobecny", "formularz"}.
        """
        d = {"karta": karta, "powod": powod, "opis": opis, "pokaz": pokaz, "sprawdz": sprawdz}
        r = self._most("POST", "/przejecie", d)
        return {
            "id": str(r.get("id") or ""),
            "karta": r.get("karta"),
            "pokazano": r.get("pokazano") is True,
            "nieobecny": r.get("nieobecny") is True,
            "formularz": r.get("formularz") is not False,
        }

    def stan_przejecia(self, id_: str) -> str:
        """czeka | zrobione | anulowane | wygaslo | nie_ma."""
        return str(self.przejecie(id_).get("stan") or "nie_ma")

    def przejecie(self, id_: str) -> dict:
        """{"id", "karta", "powod", "stan", "koniec"} albo {"stan": "nie_ma"}."""
        return self._most("POST", "/przejecie/stan", {"id": id_})

    def zakoncz_przejecie(self, id_: str, stan: str) -> None:
        self._most("POST", "/przejecie/koniec", {"id": id_, "stan": stan})

    def klatka_przejecia(self, id_: str, najwyzej: int | None = None) -> dict:
        """Obraz karty trwającej prośby dla podglądu na żywo: {"dane" (JPEG w base64), "szerokosc", "wysokosc",
        "adres", "tytul", "do"}. Tylko dla człowieka (strona „Przejmij przeglądarkę” i telefon), nigdy dla modelu.
        `najwyzej`: tyle bajtów mieści kanał do telefonu."""
        return self._most("POST", "/przejecie/klatka", {"id": id_, "najwyzej": najwyzej}, czas=15)

    def wejscie_przejecia(self, id_: str, ruch: dict) -> None:
        """Ruch człowieka z podglądu na żywo na karcie prośby: klik, kółko, tekst albo klawisz (most sprawdza każdy)."""
        self._most("POST", "/przejecie/wejscie", {**ruch, "id": id_}, czas=10)

    def stan_logowania(self, id_: str) -> dict:
        """Co jest teraz do zrobienia na stronie logowania tej prośby (logowanie_z_telefonu.py). Tylko dla człowieka."""
        return self._most("POST", "/przejecie/logowanie", {"id": id_}, czas=15)

    def zaloguj_przejecie(self, id_: str, dane: dict) -> dict:
        """Login i hasło albo kod z telefonu człowieka: most wpisuje je na stronie `dane["adres"]` i zatwierdza.
        {"ok": True} albo {"ok": False, "powod"}. Most nie odsyła tego, co dostał."""
        return self._most("POST", "/przejecie/zaloguj", {**dane, "id": id_}, czas=40)

    def przenies_zalogowanie(self, id_: str, dane: dict) -> dict:
        """Gotowe zalogowanie z innego komputera człowieka: most sprawdza je od nowa i wstawia dla strony `dane["adres"]`.
        {"ok": True} albo {"ok": False, "powod"}. Most nie odsyła tego, co dostał."""
        return self._most("POST", "/przejecie/zalogowanie", {**dane, "id": id_}, czas=40)

    def przejecia(self) -> list[dict]:
        return [p for p in self._most("GET", "/przejecia").get("przejecia") or [] if isinstance(p, dict)]

    def obecnosc(self) -> dict:
        """{"nieobecny": człowiek nie dotyka komputera od 5 minut albo ekran zablokowany, "widac": okno pokazane}."""
        r = self._most("GET", "/obecnosc")
        return {"nieobecny": r.get("nieobecny") is True, "widac": r.get("widac") is True}

    def po_pracy(self) -> None:
        """Kamil skończył wszystkie zlecenia: karty, które tylko czytał, mogą oddać pamięć (wracają przy użyciu)."""
        self._most("POST", "/po-pracy", {}, czas=5)

    def trzymaj(self, karta: str) -> None:
        """Krok na tej karcie czeka na zgodę człowieka: strona ma dotrwać, więc karta przez dobę nie zasypia."""
        self._most("POST", "/trzymaj", {"karta": karta})

    def uwagi(self, karta: str | None) -> dict:
        """Co Kamil ma wiedzieć poza treścią strony: notatki o pobraniach, okienko „login i hasło”, trwające przejęcie."""
        return self._most("POST", "/uwagi", {"karta": karta})

    def odpowiedz_okienku(self, karta: str, id_: str, ok: bool, tekst: str = "") -> dict:
        d = {"karta": karta, "id": id_, "ok": ok, "tekst": tekst}
        r = self._most("POST", "/okienko/odpowiedz", d)
        return {"jest": r.get("jest") is True, "powtorz": r.get("powtorz") is True}

    def komunikaty(self, karta: str) -> list[str]:
        return [str(x) for x in self._most("POST", "/okienko/komunikaty", {"karta": karta}).get("komunikaty") or []]

    def pobierz(self, karta: str, adres: str, cel: Path, limit: int) -> dict:  # type: ignore[override]
        """Plik spod `adres` (http(s), blob: albo data:) siecią i sesją karty prosto do `cel`, jak zwykłe pobranie w
        przeglądarce (bez pytania człowieka: plik zostaje na tym komputerze). Zwraca nagłówki w stylu odpowiedzi HTTP."""
        r = self._most("POST", "/pobierz", {"karta": karta, "adres": adres, "cel": str(cel), "maks": limit}, czas=180)
        if r.get("stan") != "zapisano":
            cel.unlink(missing_ok=True)
            raise BladPrzegladarki(
                f"nie udało się pobrać pliku ({r.get('powod') or 'strona go nie wysłała'}). Gdy plik otwiera się "
                "dopiero po kliknięciu, kliknij jego link (przegladarka_kliknij): zapisze się w Pobrane/Kamil, a notatka "
                "z odczytu poda ścieżkę"
            )
        nazwa = str(r.get("nazwa") or "").replace('"', "")
        return {
            "content-disposition": f'attachment; filename="{nazwa}"' if nazwa else "",
            "content-type": r.get("typ") or "",
        }

    def zaloguj_osobno(self, karta: str | None) -> dict:
        return self._most("POST", "/zaloguj-osobno", {"karta": karta})

    def zaloguj_z_sejfu(self, karta: str, wpis: str) -> dict:
        """Most sam znajduje pola logowania (także w ramce z innej domeny), wpisuje login, hasło i wysyła formularz."""
        return self._most("POST", "/sejf/zaloguj", {"karta": karta, "id": wpis}, czas=40)

    def zaloguj_http_z_sejfu(self, karta: str, wpis: str) -> dict:
        """Odpowiedź z sejfu na okienko systemowe „login i hasło” (HTTP); karta się odświeża."""
        return self._most("POST", "/sejf/http", {"karta": karta, "id": wpis})


def gdy_skonczy_prace(okno: Callable[[], Przegladarka | None]) -> None:
    """Karty, które Kamil tylko czytał, zasypiają zaraz po pracy, a nie po kwadransie. W tle: odpowiedź nie czeka."""

    def powiedz(b: OknoAplikacji) -> None:
        with contextlib.suppress(BladCDP, OSError):  # aplikacja właśnie się zamyka albo jest starsza
            b.po_pracy()

    def koniec() -> None:
        b = okno()
        if isinstance(b, OknoAplikacji):  # most jest jeden dla wszystkich przeglądarek aplikacji
            threading.Thread(target=powiedz, args=(b,), name="przegladarka-po-pracy", daemon=True).start()

    bez_usypiania.po_pracy.append(koniec)
