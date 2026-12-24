"""Zespół w aplikacji na komputer: czyje konto AI pracuje i kto jeszcze pisze do Kamila w komunikatorze.

Zasada dostawców: jedno konto AI, jedna osoba (providers/policy.py). Kamil na tym komputerze pracuje na koncie AI
osoby, która go podłączyła, więc zlecenie ze Slacka od kogoś innego nie idzie na to konto. Ta osoba dostaje
odpowiedź z przyciskiem „Połącz swoje AI”: otwiera aplikację OpenKamil (albo jej pobranie), człowiek klika „Zezwól”
u dostawcy AI i w Slacku, bez kodów i bez wklejania. Od tej chwili jego zlecenia trafiają do jego Kamila.

Właściciela zna Slack (kto kliknął „Zezwól” przy „Dodaj do Slacka”). Gdy go nie zna (ścieżka z tokenami, starsza
instalacja), Kamil przyjmuje za właściciela jedyną osobę w zespole: jedynego człowieka w workspace (gdy Slack pozwala
to sprawdzić) albo pierwszą i jedyną osobę, która do niego napisała. Gdy osób jest więcej, właściciel wskazuje się sam
w aplikacji przyciskiem „To ja” przy swoim imieniu, bez kodów. Okno aplikacji widzi tylko osoba przy tym komputerze.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from openkamil.config import ustawienia
from openkamil.jezyk_okna import dwa, polacz, wersja, z_przekladem
from openkamil.rozmowa.model import Odpowiedz, Przycisk, Zlecenie
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)
PLIK = "zespol.json"
MAX_OSOB = 200  # na zespół; najstarsze odpadają
PRZYCISK = "Połącz swoje AI"
PROSBY_WAZNE_S = 30 * 24 * 3600.0  # tyle prośba czeka, aż osoba połączy swoje AI (jak wiadomość w przekaźniku)
PROSBY_NA_OSOBE = 5  # tyle ostatnich próśb osoby bez konta AI pamiętamy; starsze odpadają
ZAPROSZENIE_WAZNE_S = 24 * 3600.0  # w tym czasie druga wiadomość z zaproszeniem do tej samej osoby nie idzie

Wykonaj = Callable[[Zlecenie], str | Odpowiedz]


class Zespol:
    def __init__(
        self,
        katalog_danych: Path,
        strona_zaproszenia: str,
        wlasciciel_ze_slacka: Callable[[str], str | None] = lambda zespol: None,
        nazwa_zespolu: Callable[[], str | None] = lambda: None,
        nazwa_osoby: Callable[[str, str], str | None] = lambda zespol, osoba: None,
        ludzie_w_zespole: Callable[[str], list[str] | None] = lambda zespol: None,
        wlasciciel_z_teams: Callable[[str], str | None] = lambda zespol: None,
        wlasciciel_z_email: Callable[[str], str | None] = lambda zespol: None,
        wlasciciel_kanalu: Callable[[str, str], str | None] = lambda kanal, zespol: None,
        prosba_do_wlasciciela: Callable[..., Any] | None = None,
        dla_innych: Callable[[str], tuple[str, str | None] | None] = lambda kanal: None,
    ):
        self.plik = Path(katalog_danych) / PLIK
        self.strona = strona_zaproszenia
        self._ze_slacka = wlasciciel_ze_slacka
        self._nazwa_zespolu = nazwa_zespolu
        self._nazwa_osoby = nazwa_osoby
        self._ludzie = ludzie_w_zespole
        self._z_teams = wlasciciel_z_teams
        self._z_email = wlasciciel_z_email
        self._z_kanalu = wlasciciel_kanalu
        self._inne_konto = dla_innych  # konto_czeka.dla_innych: czy wybrane konto AI wolno użyć dla kogoś innego
        self._prosba = prosba_do_wlasciciela  # karta zgody do właściciela (zespol_prosby.przekaz); None: bez karty
        self._lock = threading.Lock()

    # --- zapis --------------------------------------------------------------------------------------
    def _wczytaj(self) -> dict:
        try:
            d = json.loads(self.plik.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def _zapisz(self, d: dict) -> None:
        self.plik.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.plik.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, self.plik)

    @staticmethod
    def _miejsce(d: dict, kanal: str, zespol: str) -> dict:
        return d.setdefault(kanal, {}).setdefault(zespol, {"wlasciciel": None, "osoby": {}})

    # --- właściciel i osoby -------------------------------------------------------------------------
    def _ze_slacka_bez_bledu(self, zespol: str) -> str | None:
        try:
            return self._ze_slacka(zespol)
        except Exception:  # noqa: BLE001  (bez Slacka zostaje wskazanie z aplikacji)
            log.debug("zespół: właściciel ze Slacka niedostępny", exc_info=True)
            return None

    def _z_teams_bez_bledu(self, zespol: str) -> str | None:
        try:
            return self._z_teams(zespol)
        except Exception:  # noqa: BLE001  (bez centrali Teams zostaje wskazanie z aplikacji)
            log.debug("zespół: właściciel z Teams niedostępny", exc_info=True)
            return None

    def _z_email_bez_bledu(self, zespol: str) -> str | None:
        try:
            return self._z_email(zespol)
        except Exception:  # noqa: BLE001
            log.debug("zespół: właściciel z ustawień e-mail niedostępny", exc_info=True)
            return None

    def _z_kanalu_bez_bledu(self, kanal: str, zespol: str) -> str | None:
        try:
            return self._z_kanalu(kanal, zespol)
        except Exception:  # noqa: BLE001  (bez połączenia z kanałem zostaje wskazanie z aplikacji)
            log.debug("zespół: właściciel z %s niedostępny", kanal, exc_info=True)
            return None

    def wlasciciel(self, kanal: str, zespol: str) -> str | None:
        """Kto podłączył Kamila w tym zespole: najpierw to, co wie kanał (Slack i Teams: kto wysłał „Połącz KOD”,
        Telegram: kto kliknął „Start” w linku z aplikacji, Discord: właściciel aplikacji bota), potem wskazanie
        „To ja” w aplikacji."""
        if kanal == "slack" and (z := self._ze_slacka_bez_bledu(zespol)):
            return z
        if kanal == "teams" and (z := self._z_teams_bez_bledu(zespol)):
            return z
        if kanal == "email":  # właściciel to adres wpisany w ustawieniach e-mail w aplikacji
            return self._z_email_bez_bledu(zespol)
        if kanal not in ("slack", "teams") and (z := self._z_kanalu_bez_bledu(kanal, zespol)):
            return z
        with self._lock:
            return (self._wczytaj().get(kanal, {}).get(zespol) or {}).get("wlasciciel") or None

    def zapamietaj(self, kanal: str, zespol: str, osoba: str) -> None:
        if not osoba or not zespol:
            return
        with self._lock:
            d = self._wczytaj()
            osoby = self._miejsce(d, kanal, zespol)["osoby"]
            o = osoby.setdefault(osoba, {"pierwszy": time.time()})
            o["ostatni"] = time.time()
            if not o.get("nazwa") and (n := (self._miejsce(d, kanal, zespol).get("nazwy") or {}).get(osoba)):
                o["nazwa"] = n
            if len(osoby) > MAX_OSOB:
                for stara in sorted(osoby, key=lambda k: osoby[k].get("ostatni", 0))[: len(osoby) - MAX_OSOB]:
                    osoby.pop(stara, None)
            self._zapisz(d)

    def zapamietaj_nazwe(self, kanal: str, zespol: str, osoba: str, nazwa: str | None) -> None:
        """Imię z samego zdarzenia Slacka (profil autora wiadomości). Działa bez uprawnienia do listy osób."""
        nazwa = (nazwa or "").strip()[:80]
        if not (osoba and zespol and nazwa):
            return
        with self._lock:
            d = self._wczytaj()
            m = self._miejsce(d, kanal, zespol)
            nazwy = m.setdefault("nazwy", {})
            o = m["osoby"].get(osoba)
            if nazwy.get(osoba) == nazwa and (o is None or o.get("nazwa") == nazwa):
                return
            nazwy[osoba] = nazwa
            if len(nazwy) > MAX_OSOB:
                for stara in list(nazwy)[: len(nazwy) - MAX_OSOB]:
                    nazwy.pop(stara, None)
            if o is not None:
                o["nazwa"] = nazwa
            self._zapisz(d)

    def _jedyna_osoba(self, kanal: str, zespol: str, osoba: str) -> bool:
        """Czy `osoba` to jedyny człowiek w tym zespole. Najpierw lista osób ze Slacka (gdy jest uprawnienie), potem
        to, co wie Kamil: nikt inny jeszcze do niego nie pisał. Przy błędzie odczytu instalacji: nie.
        E-mail: nigdy; właściciela wpisuje się w ustawieniach, a nie zgaduje z pierwszego maila."""
        if kanal == "email":
            return False
        if kanal == "slack":
            try:
                if self._ze_slacka(zespol) is not None:
                    return False
            except Exception:  # noqa: BLE001  (nie wiemy, co wie Slack: bez zgadywania właściciela)
                return False
            try:
                ludzie = self._ludzie(zespol)
            except Exception:  # noqa: BLE001  (bez listy osób zostaje to, co wie Kamil)
                log.debug("zespół: lista osób ze Slacka niedostępna", exc_info=True)
                ludzie = None
            if ludzie is not None:
                return ludzie == [osoba]
        with self._lock:
            m = self._wczytaj().get(kanal, {}).get(zespol) or {}
        return set(m.get("osoby") or {}) == {osoba}

    def pracuje_dla(self, kanal: str, zespol: str, osoba: str) -> bool:
        """Czy zlecenia tej osoby ruszają od razu: to właściciel konta AI albo jedyny człowiek w zespole."""
        wl = self.wlasciciel(kanal, zespol)
        return osoba == wl or (wl is None and self._jedyna_osoba(kanal, zespol, osoba))

    def nazwa(self, kanal: str, zespol: str, osoba: str) -> str | None:
        with self._lock:
            m = self._wczytaj().get(kanal, {}).get(zespol) or {}
        return ((m.get("osoby") or {}).get(osoba) or {}).get("nazwa") or (m.get("nazwy") or {}).get(osoba)

    def uzupelnij_nazwy(self) -> None:
        """Imiona osób ze Slacka (raz na osobę), żeby w aplikacji nie było samych identyfikatorów."""
        with self._lock:
            d = self._wczytaj()
        braki = [
            (kanal, zespol, osoba)
            for kanal, zespoly in d.items()
            if kanal == "slack" and isinstance(zespoly, dict)
            for zespol, m in zespoly.items()
            for osoba, o in (m.get("osoby") or {}).items()
            if not o.get("nazwa") and not (m.get("nazwy") or {}).get(osoba)
        ]
        nowe = {}
        for kanal, zespol, osoba in braki[:50]:
            try:
                if n := self._nazwa_osoby(zespol, osoba):
                    nowe[(kanal, zespol, osoba)] = n[:80]
            except Exception:  # noqa: BLE001  (bez imienia aplikacja pokaże identyfikator)
                log.debug("zespół: brak imienia %s", osoba, exc_info=True)
        if not nowe:
            return
        with self._lock:
            d = self._wczytaj()
            for (kanal, zespol, osoba), n in nowe.items():
                m = self._miejsce(d, kanal, zespol)
                m.setdefault("nazwy", {})[osoba] = n
                if (o := m["osoby"].get(osoba)) is not None:
                    o["nazwa"] = n
            self._zapisz(d)

    def ustaw_wlasciciela(self, kanal: str, zespol: str, osoba: str) -> None:
        """„To ja” w aplikacji. Tylko osoba, która już pisała do Kamila, i tylko gdy Slack nie zna właściciela."""
        if kanal == "slack" and self._ze_slacka_bez_bledu(zespol):
            raise ValueError("Slack już wie, kto podłączył Kamila.")
        if kanal == "teams" and self._z_teams_bez_bledu(zespol):
            raise ValueError("Teams już wie, kto podłączył Kamila.")
        if kanal == "email":
            raise ValueError("Swój adres e-mail ustawiasz w Ustawieniach, w sekcji E-mail.")
        if kanal not in ("slack", "teams") and self._z_kanalu_bez_bledu(kanal, zespol):
            raise ValueError("Ten komunikator już wie, kto podłączył Kamila.")
        with self._lock:
            d = self._wczytaj()
            m = self._miejsce(d, kanal, zespol)
            if osoba not in m["osoby"]:
                raise ValueError("Ta osoba jeszcze nie pisała do Kamila.")
            m["wlasciciel"] = osoba
            self._zapisz(d)

    def osoby(self) -> list[dict]:
        """Wszyscy, którzy pisali do Kamila, z rolą: właściciel (pracuje na jego koncie AI) albo bez konta."""
        with self._lock:
            d = self._wczytaj()
        wynik = []
        for kanal, zespoly in d.items():
            if not isinstance(zespoly, dict):
                continue
            for zespol, m in zespoly.items():
                wl = self.wlasciciel(kanal, zespol)
                nazwy = m.get("nazwy") or {}
                for osoba, o in (m.get("osoby") or {}).items():
                    wynik.append(
                        {
                            "id": osoba,
                            "kanal": kanal,
                            "zespol": zespol,
                            "nazwa": o.get("nazwa") or nazwy.get(osoba),
                            "rola": "wlasciciel" if osoba == wl else "bez_konta",
                            "ostatnio": o.get("ostatni"),
                        }
                    )
        wynik.sort(key=lambda o: (o["rola"] != "wlasciciel", -(o["ostatnio"] or 0)))
        return wynik

    def _przyjmij_wlasciciela(self, kanal: str, zespol: str, osoba: str) -> str | None:
        """Jedyna osoba w zespole zostaje właścicielem bez klikania „To ja”. Gdy w międzyczasie ktoś już został
        właścicielem (dwa zlecenia naraz), zostaje tamten."""
        with self._lock:
            d = self._wczytaj()
            m = self._miejsce(d, kanal, zespol)
            if m.get("wlasciciel"):
                return m["wlasciciel"]
            m["wlasciciel"] = osoba
            self._zapisz(d)
        log.info("zespół: jedyna osoba w zespole %s/%s została właścicielem Kamila", kanal, zespol)
        return osoba

    # --- zaproszenie --------------------------------------------------------------------------------
    def adres_zaproszenia(self, zespol: str | None = None, nazwa: str | None = None) -> str:
        """Link dla kolegi: strona startowa prowadzi przez konto AI i „Dodaj do Slacka” w trybie osoby. Bez sekretu:
        o dostępie decyduje zgoda w Slacku, więc dołączy tylko ktoś z tego workspace'u."""
        nazwa = nazwa or self._nazwa_zespolu()
        q = {"dolacz": zespol or "1"}
        if nazwa:
            q["zespol"] = nazwa
        return f"{self.strona}?{urlencode(q)}"

    def _dla_innych(self, kanal: str) -> tuple[str, str | None] | None:
        try:
            return self._inne_konto(kanal)
        except Exception:  # noqa: BLE001  (zostaje zwykła karta; przed pracą wykonawca sprawdza to jeszcze raz)
            log.warning("zespół: nie udało się sprawdzić konta AI dla innej osoby", exc_info=True)
            return None

    def zaproszone(self, kanal: str, zespol: str) -> set[str]:
        """Osoby, którym Kamil wysłał zaproszenie w ostatniej dobie."""
        with self._lock:
            z = (self._wczytaj().get(kanal, {}).get(zespol) or {}).get("zaproszone") or {}
        return {o for o, kiedy in z.items() if time.time() - kiedy < ZAPROSZENIE_WAZNE_S}

    def zajmij_zaproszenie(self, kanal: str, zespol: str, osoba: str) -> bool:
        """True: zaproszenie do tej osoby wysyła ten, kto pyta. False: poszło już w ostatniej dobie."""
        teraz = time.time()
        with self._lock:
            d = self._wczytaj()
            m = self._miejsce(d, kanal, zespol)
            wazne = {o: t for o, t in (m.get("zaproszone") or {}).items() if teraz - t < ZAPROSZENIE_WAZNE_S}
            if osoba in wazne:
                return False
            m["zaproszone"] = {**wazne, osoba: teraz}
            self._zapisz(d)
        return True

    def cofnij_zaproszenie(self, kanal: str, zespol: str, osoba: str) -> None:
        """Wiadomość nie wyszła: tę osobę można zaprosić jeszcze raz."""
        with self._lock:
            d = self._wczytaj()
            if (self._miejsce(d, kanal, zespol).get("zaproszone") or {}).pop(osoba, None) is not None:
                self._zapisz(d)

    # --- prośby, które czekają na konto AI tej osoby --------------------------------------------------
    def zapamietaj_prosbe(self, zl: Zlecenie, szkic: int | None = None) -> bool:
        """Osoba bez konta AI napisała prośbę. Pamiętamy, gdzie ona jest (nie jej treść), żeby Kamil tej osoby zrobił ją
        sam, gdy połączy ona swoje AI (kamile.py). False: nie ma jak jej przekazać, więc nic nie obiecujemy."""
        from openkamil import kamile

        m = zl.miejsce
        ts = next((w.wiadomosc for w in reversed(zl.historia or []) if w.autor == zl.zlecajacy), None)
        if m.kanal != "slack" or not (ts and m.watek and zl.zlecajacy and kamile.wlaczone()):
            return False
        skrot = hashlib.sha256(" ".join((zl.tekst or "").split()).casefold().encode()).hexdigest()[:16]
        wpis = {"rozmowa": m.rozmowa, "watek": m.watek, "ts": ts, "czas": time.time(), "skrot": skrot, "szkic": szkic}
        with self._lock:
            d = self._wczytaj()
            prosby = self._miejsce(d, m.kanal, m.zespol).setdefault("prosby", {})
            for osoba in list(prosby):
                prosby[osoba] = [p for p in prosby[osoba] if time.time() - p["czas"] < PROSBY_WAZNE_S]
                if not prosby[osoba]:
                    prosby.pop(osoba)
            stare = [p for p in prosby.get(zl.zlecajacy, []) if (p["rozmowa"], p["ts"]) != (m.rozmowa, ts)]
            prosby[zl.zlecajacy] = [*stare, wpis][-PROSBY_NA_OSOBE:]
            self._zapisz(d)
        return True

    def wez_prosby(self, kanal: str, zespol: str, osoba: str) -> list[dict]:
        """Prośby tej osoby, najstarsze pierwsze. Od tej chwili ten Kamil już ich nie pamięta."""
        with self._lock:
            d = self._wczytaj()
            prosby = (self._miejsce(d, kanal, zespol).get("prosby") or {}).pop(osoba, None) or []
            if prosby:
                self._zapisz(d)
        return [p for p in prosby if time.time() - p["czas"] < PROSBY_WAZNE_S]

    # --- bramka ---------------------------------------------------------------------------------------
    def bramka(self, wykonaj: Wykonaj) -> Wykonaj:
        """Zlecenie idzie na konto AI tylko od właściciela. Inni dostają krótką odpowiedź z przyciskiem
        „Połącz swoje AI” (adres zaproszenia schowany w przycisku, nic do przepisywania)."""

        def przez_bramke(zl: Zlecenie) -> str | Odpowiedz:
            m = zl.miejsce
            self.zapamietaj(m.kanal, m.zespol, zl.zlecajacy)
            wl = self.wlasciciel(m.kanal, m.zespol)
            if wl is None and zl.zlecajacy and self._jedyna_osoba(m.kanal, m.zespol, zl.zlecajacy):
                wl = self._przyjmij_wlasciciela(m.kanal, m.zespol, zl.zlecajacy)
            if wl is not None and zl.zlecajacy == wl:
                return wykonaj(zl)
            przycisk = _przycisk(self.adres_zaproszenia(m.zespol if m.kanal == "slack" else None), zl)
            if wl is None:
                nazwa = self.nazwa(m.kanal, m.zespol, zl.zlecajacy)
                polecenie = ustawienia().polecenie_ai
                # Na serwerze zespołu drugie konto AI nic tu nie da: przycisk zaproszenia prowadzi do aplikacji.
                tekst = _w_jezyku(odpowiedz_nieznany_wlasciciel(nazwa, m.kanal, polecenie), zl)
                return Odpowiedz(tekst, None if polecenie else przycisk)
            kto = f"<@{wl}>" if m.kanal == "slack" else None
            if (inne := self._dla_innych(m.kanal)) is not None and inne[1] is None:
                return self.odmowa_konta(zl, inne[0])
            if self._prosba is None:
                return Odpowiedz(_w_jezyku(odpowiedz_inna_osoba(kto, self.zapamietaj_prosbe(zl)), zl), przycisk)
            try:
                w = self._prosba(zl, wl, self.nazwa(m.kanal, m.zespol, zl.zlecajacy), *([inne] if inne else []))
            except Exception:  # noqa: BLE001  (bez karty zostaje droga „połącz swoje AI”, nic nie ginie po cichu)
                log.warning("zespół: nie udało się przekazać prośby właścicielowi", exc_info=True)
                return Odpowiedz(_w_jezyku(odpowiedz_inna_osoba(kto, self.zapamietaj_prosbe(zl)), zl), przycisk)
            tekst = odpowiedz_prosba(kto or _PODLACZYL, w, zl.miejsce.kanal, self.zapamietaj_prosbe(zl, w.szkic))
            return Odpowiedz(_w_jezyku(tekst, zl), przycisk)

        def prosba(zl: Zlecenie) -> bool:
            """Zlecenie nie ruszy bez zgody właściciela, więc przed nią nie robimy dla niego ciężkiej pracy."""
            return not self.pracuje_dla(zl.miejsce.kanal, zl.miejsce.zespol, zl.zlecajacy)

        przez_bramke.prosba = prosba
        return przez_bramke

    def odmowa_konta(self, zl: Zlecenie, konto: str | None) -> Odpowiedz:
        """Prośba innej osoby, gdy żadne połączone konto na nią nie pozwala: od razu droga przez własne konto AI."""
        adres = self.adres_zaproszenia(zl.miejsce.zespol if zl.miejsce.kanal == "slack" else None)
        # Prośbę, na którą właściciel już się zgodził, prowadzi jego Kamil w jego imieniu: nie ma jej komu oddać.
        wroce = not zl.od_innej and self.zapamietaj_prosbe(zl)
        return Odpowiedz(_w_jezyku(odpowiedz_tylko_wlasciciel(konto, wroce), zl), _przycisk(adres, zl))


DALEJ = (
    f"Kliknij „{PRZYCISK}” poniżej: otworzy się aplikacja OpenKamil (albo jej pobranie, gdy jej nie masz). "
    "Tam wybierz Claude albo ChatGPT i kliknij „Zezwól”. Bez kodów, to 2 minuty."
)


def _przycisk(adres: str, zl: Zlecenie) -> Przycisk:
    return Przycisk(_w_jezyku(dwa(PRZYCISK), zl), adres)


def _w_jezyku(tekst: str, zl: Zlecenie) -> str:
    """Pierwsze słowa Kamila do tej osoby są w języku, w którym napisała."""
    from openkamil.kolejka import zleca_po_angielsku

    return str(wersja(tekst, zleca_po_angielsku(zl)))


_PODLACZYL = z_przekladem("osoby, która mnie podłączyła", "the person who connected me")


WROCE = "Gdy to zrobisz, sam wrócę do tej prośby i zrobię ją na Twoim koncie."


def odpowiedz_inna_osoba(wlasciciel: str | None, wroce: bool = False) -> str:
    """`wroce`: po połączeniu konta prośba ruszy sama; bez tego osoba musi napisać jeszcze raz."""
    return polacz(
        dwa(
            "Tutaj pracuję na koncie AI {}, więc zlecenia przyjmuję tylko od tej osoby. "
            "Żebym pracował też dla Ciebie, połącz swoje konto AI.",
            wlasciciel or _PODLACZYL,
        ),
        " ",
        dwa(DALEJ),
        "\n",
        dwa(WROCE) if wroce else dwa("Potem napisz do mnie jeszcze raz."),
    )


def odpowiedz_tylko_wlasciciel(konto: str | None, wroce: bool = False) -> str:
    """`wroce`: tak jak w `odpowiedz_inna_osoba`."""
    return polacz(
        dwa(
            "Tutaj pracuję na koncie {}, a z takiego konta może korzystać tylko osoba, która je połączyła. Dlatego zrobię "
            "to na Twoim koncie AI: połącz je raz, a potem pracuję też dla Ciebie.",
            konto or z_przekladem("AI", "AI"),
        ),
        " ",
        dwa(DALEJ),
        "\n",
        dwa(WROCE) if wroce else dwa("Potem napisz do mnie jeszcze raz."),
    )


def odpowiedz_prosba(  # `w`: zespol_prosby.Wynik
    wlasciciel: str,
    w,  # noqa: ANN001
    kanal: str = "slack",
    wroce: bool = False,
) -> str:
    """Osoba spoza konta AI: co się stało z jej prośbą do właściciela i jak może pracować na własnym koncie."""
    wlasne = polacz(dwa("Wolisz nie czekać? Połącz swoje konto AI."), dwa(DALEJ), sep=" ")
    if wroce:
        wlasne = polacz(wlasne, dwa(WROCE), sep=" ")
    if w.szkic is None:
        od_kogo = (
            z_przekladem("od Ciebie", "from you") if w.powod == "osoba" else z_przekladem("od zespołu", "from the team")
        )
        pelno = dwa(
            "Tutaj pracuję na koncie AI {}, a czeka już za dużo próśb {}, więc tej nie dodałem. "
            "Poczekaj, aż {} odpowie na te, które już są.",
            wlasciciel,
            od_kogo,
            wlasciciel,
        )
        return polacz(pelno, wlasne, sep=" ")
    if not w.powiadomiony:
        gdzie = z_przekladem(
            tu("w aplikacji OpenKamil na komputerze tej osoby"), tu("in the OpenKamil app on that person’s computer")
        )
    elif kanal == "email":
        gdzie = z_przekladem("mailem", "by email")
    else:
        gdzie = z_przekladem("w prywatnej wiadomości", "in a private message")
    pierwsze = (
        "Tutaj pracuję na koncie AI {}. Ta prośba już czeka na zgodę tej osoby {} (karta ważna 7 dni)."
        if w.powtorka
        else "Tutaj pracuję na koncie AI {}. Przekazałem Twoją prośbę do zgody tej osoby {} (karta ważna 7 dni)."
    )
    dalej = dwa("Gdy się zgodzi, zrobię to w tym wątku i dam tu znać; gdy odmówi, też napiszę.")
    return polacz(dwa(pierwsze, wlasciciel, gdzie), dalej, wlasne, sep=" ")


def odpowiedz_nieznany_wlasciciel(nazwa: str | None = None, kanal: str = "slack", polecenie: str | None = None) -> str:
    """Pytanie zostaje tylko wtedy, gdy do Kamila pisze kilka osób, a Slack (Teams) nie wie, kto go zainstalował."""
    if kanal == "teams":
        w, skad = z_przekladem("w tych Teams", "in this Teams"), z_przekladem("z Teams", "from Teams")
    else:
        w, skad = z_przekladem("w tym Slacku", "in this Slack"), z_przekladem("ze Slacka", "from Slack")
    if polecenie:  # serwer zespołu: bez aplikacji, właściciela wskazuje osoba, która ma dostęp do serwera
        return dwa(
            "Nie wiem jeszcze, kto jest moim właścicielem {}, więc tego zlecenia nie zrobiłem. Zlecenia przyjmuję od "
            "jednej osoby: tej, na której koncie AI pracuję.\nOsoba, która zajmuje się serwerem, wpisuje na nim, w folderze "
            "OpenKamil: `{}` i wybiera właściciela z listy. Potem właściciel pisze do mnie jeszcze raz.",
            w,
            polecenie,
        )
    przy = dwa("przy „{}”", nazwa) if nazwa else dwa("przy swoim imieniu {}", skad)
    return polacz(
        dwa(
            "Do Kamila {} pisze już kilka osób i nie wiem, na czyim komputerze i koncie AI mam pracować, "
            "więc tego zlecenia jeszcze nie zrobiłem.",
            w,
        ),
        "\n- ",
        dwa(
            tu(
                "Jeśli Kamil działa na Twoim komputerze: otwórz aplikację OpenKamil › Ustawienia › Zespół, kliknij „To ja” "
                "{} i napisz jeszcze raz."
            ),
            przy,
        ),
        "\n- ",
        dwa("Jeśli nie: połącz swoje konto AI."),
        " ",
        dwa(DALEJ),
    )


_zespol: Zespol | None = None


def zespol() -> Zespol:
    """Jeden na proces serwera. Właściciela w Slacku zna instalacja „Dodaj do Slacka” (centrala)."""
    global _zespol
    if _zespol is None:
        u = ustawienia()

        def ze_slacka(team: str) -> str | None:
            from openkamil.kanaly.slack_centrala import centrala

            return centrala().wlasciciel(team)

        def nazwa() -> str | None:
            from openkamil.kanaly.slack_centrala import centrala
            from openkamil.kanaly.slack_lokalny import menedzer

            return centrala().stan().get("nazwa_zespolu") or menedzer().stan().get("nazwa_zespolu")

        def imie(team: str, osoba: str) -> str | None:
            from openkamil.kanaly.slack_centrala import centrala
            from openkamil.kanaly.slack_lokalny import menedzer

            for klient in (centrala().klient(), menedzer().klient()):
                if klient is None:
                    continue
                p = (klient.users_info(user=osoba).get("user") or {}).get("profile") or {}
                if n := p.get("display_name") or p.get("real_name"):
                    return n
            return None

        def ludzie(team: str) -> list[str] | None:
            """Ludzie w workspace (bez botów i usuniętych). None, gdy Slack nie daje listy (brak uprawnienia)."""
            from slack_sdk.errors import SlackApiError

            from openkamil.kanaly.slack_centrala import centrala
            from openkamil.kanaly.slack_lokalny import menedzer

            for zrodlo in (centrala(), menedzer()):
                klient = zrodlo.klient()
                if klient is None or zrodlo.zespol() != team:
                    continue
                try:
                    r = klient.users_list(limit=200)
                except SlackApiError:
                    continue
                if r.get("response_metadata", {}).get("next_cursor"):
                    return []  # ponad 200 osób: na pewno nie jedna
                return [
                    o["id"]
                    for o in r.get("members") or []
                    if not o.get("is_bot") and not o.get("deleted") and o.get("id") != "USLACKBOT"
                ]
            return None

        def z_teams(tenant: str) -> str | None:
            from openkamil.kanaly.teams_centrala import teams_centrala

            return teams_centrala().wlasciciel(tenant)

        def z_email(adres_kamila: str) -> str | None:
            from openkamil.kanaly.email_kanal import email_kanal

            return email_kanal().wlasciciel(adres_kamila)

        def z_kanalu(kanal: str, zespol: str) -> str | None:
            if kanal == "telegram":
                from openkamil.kanaly.telegram_lokalny import menedzer as telegram

                return telegram().wlasciciel(zespol)
            if kanal == "discord":
                from openkamil.kanaly.discord_lokalny import menedzer as discord

                return discord().wlasciciel(zespol)
            return None

        from openkamil import konto_czeka, zespol_prosby

        _zespol = Zespol(
            Path(u.katalog_danych),
            u.strona_zaproszenia,
            ze_slacka,
            nazwa,
            imie,
            ludzie,
            z_teams,
            z_email,
            z_kanalu,
            prosba_do_wlasciciela=zespol_prosby.przekaz,
            dla_innych=konto_czeka.dla_innych,
        )
    return _zespol
