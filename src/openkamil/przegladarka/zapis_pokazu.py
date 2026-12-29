"""Co człowiek zrobił, gdy pokazywał Kamilowi zadanie w przeglądarce: kroki po nazwach, nigdy treść wpisu.

Zapis żyje tylko w pamięci programu, do końca pokazu (pokaz_strony.py). Zostają w nim: adres strony bez parametrów,
nazwa i rola klikniętego elementu, pozycja wybrana z listy i to, że w pole coś wpisano. Hasła, kodu ani danych karty
nie bierzemy nawet na chwilę. Zwykły wpis trzymamy przez czas pokazu tylko po to, żeby go wyciąć, gdy strona powtórzy
go w nazwie przycisku albo w tytule („Wyniki dla …”)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

MAX_KROKOW = 200
MAX_NAZWA = 120
WPISANE = "[to, co wpisano]"
_POUFNE = re.compile(
    r"has[łl]o|password|passwor[dt]|passcode|passphrase|\bpin\b|\bcvv2?\b|\bcvc2?\b|\bcsc\b|\botp\b|2fa|"
    r"\bkod\w* (sms|z sms|jednoraz|weryf|autoryz|dostęp|bezpiecz|zabezp)|one.?time|"
    r"(verification|security|access|sms) code|numer karty|card number|karta p[łl]atnicza|"
    r"wa[żz]no[śs][ćc] karty|data wa[żz]no[śs]ci|expir|seed phrase|recovery (code|key)|klucz (api|prywatny)|api key",
    re.I,
)
_ZNAK_W_ADRESIE = re.compile(r"(?=.*\d)(?=.*[A-Za-z])[\w.~+=-]{20,}|[0-9a-fA-F-]{16,}|[\w~+=-]{40,}")
# Rola elementu -> jak nazwać go po polsku w opisie dla Kamila.
_ROLE = {
    "button": "przycisk",
    "link": "link",
    "tab": "zakładka",
    "menuitem": "pozycja menu",
    "option": "pozycja listy",
    "select": "lista",
    "combobox": "lista z wpisywaniem",
    "checkbox": "pole zaznaczenia",
    "radio": "opcja",
    "switch": "przełącznik",
    "textbox": "pole",
    "searchbox": "pole szukania",
    "file": "pole na plik",
}


def poufne(nazwa: str) -> bool:
    return bool(_POUFNE.search(nazwa))


def adres_bez_danych(adres: str) -> str:
    """Strona i ścieżka. Parametry, login w adresie i długie losowe kawałki (klucze, sesje) odpadają."""
    try:
        u = urlsplit(adres)
        gospodarz, port = u.hostname or "", u.port
    except ValueError:
        return ""
    if u.scheme not in ("http", "https") or not gospodarz:
        return ""

    def czysta(sciezka: str) -> str:
        kawalki = [unquote(k) for k in sciezka.split("/")]
        return "/".join("…" if _ZNAK_W_ADRESIE.fullmatch(k) or "@" in k else k[:80] for k in kawalki)

    droga = czysta(u.path)
    if u.fragment.startswith(("/", "!/")):  # aplikacje, które całą nawigację trzymają po „#”
        droga += "#" + czysta(u.fragment.partition("?")[0])
    return f"{u.scheme}://{gospodarz}{f':{port}' if port else ''}{droga}"[:300]


@dataclass
class Krok:
    co: str  # strona | klik | wpis | wybor | klawisz | pytanie
    nazwa: str = ""
    rola: str = ""
    dodatek: str = ""  # tytuł strony, wybrana pozycja, odpowiedź na pytanie, „zaznaczono”
    miejsce: str = ""  # nagłówek, okienko albo formularz, w którym jest element
    poufne: bool = False


@dataclass
class Zapis:
    kroki: list[Krok] = field(default_factory=list)
    ucieto: bool = False
    _wpisy: dict[str, str] = field(default_factory=dict, repr=False)  # tylko na czas pokazu, tylko zwykłe pola

    def __repr__(self) -> str:  # treść wpisów nie ma prawa wyjść do dziennika
        return f"Zapis({len(self.kroki)})"

    @property
    def pusty(self) -> bool:
        """Samo oglądanie strony to jeszcze nie pokaz."""
        return not any(k.co != "strona" for k in self.kroki)

    def ile(self) -> int:
        return sum(k.co != "strona" for k in self.kroki)

    def _bez_wpisow(self, tekst: str) -> str:
        for wpis in sorted({w.strip() for w in self._wpisy.values()}, key=len, reverse=True):
            if len(wpis) >= 3:
                tekst = re.sub(re.escape(wpis), WPISANE, tekst, flags=re.I)
        return tekst

    def _czysty(self, tekst: object) -> str:
        return self._bez_wpisow(" ".join(str(tekst or "").split()))[: MAX_NAZWA + 40]

    def _dodaj(self, k: Krok) -> None:
        if len(self.kroki) >= MAX_KROKOW:
            self.ucieto = True
            return
        self.kroki.append(k)

    def strona(self, adres: str, tytul: str) -> None:
        if not (czysty := self._bez_wpisow(adres_bez_danych(adres))):
            return
        ostatnia = next((k for k in reversed(self.kroki) if k.co == "strona"), None)
        if ostatnia is not None and ostatnia.nazwa == czysty:
            nowy = self._czysty(tytul) or ostatnia.dodatek
            # Ten sam adres po ruchu człowieka może być inną stroną (np. po zalogowaniu). Licznik w tytule nią nie jest.
            bez_cyfr = [re.sub(r"[\W\d_]+", "", t) for t in (nowy, ostatnia.dodatek)]
            if ostatnia is self.kroki[-1] or bez_cyfr[0] == bez_cyfr[1]:
                ostatnia.dodatek = nowy  # tytuł bywa później niż adres
                return
        self._dodaj(Krok("strona", czysty, dodatek=self._czysty(tytul)))

    def klik(self, e: dict) -> None:
        """`e`: opis elementu ze strony, zrobiony tuż przed kliknięciem (pokaz_strony.JS)."""
        if e.get("cyfry"):  # klawiatura do kodu na stronie: z kolejnych kliknięć dałoby się odczytać kod
            ostatni = self.kroki[-1] if self.kroki else None
            if not (ostatni and ostatni.co == "wpis" and ostatni.rola == "cyfry"):
                self._dodaj(Krok("wpis", "klawiatura z cyframi na stronie", "cyfry", poufne=True))
            return
        k = self._krok("klik", e)
        if e.get("poufne") or (e.get("pole") and poufne(k.nazwa)):
            k.poufne = True
        elif e.get("zaznaczony") is not None:
            k.dodatek = "odznaczono" if e["zaznaczony"] else "zaznaczono"
        self._dodaj(k)

    def _krok(self, co: str, e: dict) -> Krok:
        return Krok(co, self._czysty(e.get("nazwa")), str(e.get("rola") or ""), miejsce=self._czysty(e.get("miejsce")))

    def wpis(self, e: dict, tekst: str) -> None:
        k = self._krok("wpis", e)
        k.poufne = bool(e.get("poufne")) or poufne(k.nazwa) or bool(e.get("ramka"))
        self._scal(k)
        if not k.poufne:
            klucz = self._klucz(k)
            self._wpisy[klucz] = (self._wpisy.get(klucz, "") + tekst)[-500:]

    def _klucz(self, k: Krok) -> str:
        strona = next((s.nazwa for s in reversed(self.kroki) if s.co == "strona"), "")
        return f"{strona}\n{k.miejsce}\n{k.nazwa}"

    def cofnij_litere(self, e: dict) -> None:
        klucz = self._klucz(self._krok("wpis", e))
        if self._wpisy.get(klucz):
            self._wpisy[klucz] = self._wpisy[klucz][:-1]

    def _scal(self, k: Krok) -> None:
        """Kliknięcie w pole i kolejne litery to jeden krok: „w pole X coś wpisano”."""
        ostatni = self.kroki[-1] if self.kroki else None
        if ostatni and ostatni.co in ("klik", k.co) and (ostatni.nazwa, ostatni.miejsce) == (k.nazwa, k.miejsce):
            self.kroki[-1] = k
        else:
            self._dodaj(k)

    def wybor(self, e: dict, pozycja: str) -> None:
        k = self._krok("wybor", e)
        k.poufne = bool(e.get("poufne")) or poufne(k.nazwa)
        k.dodatek = "" if k.poufne else self._czysty(pozycja)
        self._scal(k)

    def klawisz(self, nazwa: str) -> None:
        self._dodaj(Krok("klawisz", nazwa))

    def pytanie(self, tekst: str, ok: bool, wpisano: bool) -> None:
        jak = "wpisano odpowiedź" if wpisano and ok else "zatwierdzono" if ok else "anulowano"
        self._dodaj(Krok("pytanie", self._czysty(tekst[:200]), dodatek=jak))

    def opis(self) -> str:
        """Kroki po kolei, jeden w wierszu."""
        wiersze = []
        for nr, k in enumerate(self.kroki, 1):
            gdzie = f" (część strony: „{k.miejsce}”)" if k.miejsce else ""
            rola = _ROLE.get(k.rola, "element")
            nazwa = f"„{k.nazwa}”" if k.nazwa else "bez nazwy"
            if k.co == "strona":
                t = f"strona {k.nazwa}" + (f", tytuł: „{k.dodatek}”" if k.dodatek else "")
            elif k.co == "wpis":
                co = "wpisano coś poufnego (treści nie zapisano)" if k.poufne else "coś wpisano"
                t = f"{rola if k.rola in _ROLE else 'pole'} {nazwa}{gdzie}: {co}"
            elif k.co == "wybor":
                t = f"lista {nazwa}{gdzie}: " + (f"wybrano „{k.dodatek}”" if k.dodatek else "coś wybrano")
            elif k.co == "klawisz":
                t = f"klawisz {k.nazwa}"
            elif k.co == "pytanie":
                t = f"strona zapytała „{k.nazwa}”: {k.dodatek}"
            else:
                t = f"kliknięto: {rola} {nazwa}{gdzie}" + (f", {k.dodatek}" if k.dodatek else "")
            wiersze.append(f"{nr}. {t}")
        if self.ucieto:
            wiersze.append(f"(pokaz był dłuższy: zapisano pierwsze {MAX_KROKOW} kroków)")
        return "\n".join(wiersze)
