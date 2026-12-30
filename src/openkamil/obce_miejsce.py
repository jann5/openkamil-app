"""Pierwsze oddanie treści osoby do obcego serwisu: jedna karta, chyba że osoba sama nazwała to miejsce.

„Chcę, żeby klienci mogli otworzyć stronę u siebie” mówi o skutku, a nie o tym, komu wolno ją dać. Hosting, wymiana
plików, wklejki, publiczne repozytorium i tunel to nowe obce miejsca. Dokąd coś pójdzie, ocenia program: z polecenia
(`dokad_wychodzi`), ze strony w przeglądarce i z ruchu w pośredniku sieci. Model tylko opisuje to na karcie.

Bez karty: gdy osoba prosi o wysłanie i nazywa serwis albo adres, gdy zgodziła się już na to miejsce i gdy obowiązuje
jej „nie pytaj”. Zgoda z karty dotyczy oddawania treści w tym jednym serwisie. Nie obejmuje maili, wiadomości, wpisów,
formularzy ani zapłaty, które mają własne zasady.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import (
    decyzje,
    dokad_powershell,
    dokad_wychodzi,
    komputer_windows,
    powtorki,
    pytania,
    szkice,
    wlasne_slowa,
    zgody,
)
from openkamil.dokad_wychodzi import NIEZNANY, rodzina, swoj
from openkamil.ekran import skutek_polecenia, skutek_windows
from openkamil.jezyk_okna import dwa
from openkamil.pamiec import BladPamieci
from openkamil.pamiec_tekst import bez_ogonkow
from openkamil.zgody import Decyzja

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.szkice import Podglad

NAZWA = "miejsce_zgoda"
POLA = {
    "kod_uruchom": "kod",
    "powloka_uruchom": "polecenie",
    "powloka_napisz": "tekst",
    "mac_polecenie": "polecenie",
    "windows_polecenie": "polecenie",
}
# Polecenia z uprawnieniami właściciela mają własną ocenę skutku i własną kartę.
_SKUTEK = {"mac_polecenie": skutek_polecenia.skutek, "windows_polecenie": skutek_windows.skutek}
# Rejestry pakietów: instalowanie wysyła im listę wersji, a publikowanie widać w poleceniu.
REJESTRY = frozenset("pypi.org npmjs.com yarnpkg.com crates.io rubygems.org debian.org ubuntu.com".split())

# --- czy osoba nazwała to miejsce ---------------------------------------------------------------------------------------
_INNE_NAZWY = {
    "github.com": ("github", "githab", "gh pages", "gist"),
    "gitlab.com": ("gitlab",),
    "firebase.google.com": ("firebase",),
    "aws.amazon.com": ("aws", "amazon", "s3"),
    "cloud.google.com": ("google cloud", "gcp"),
    "npmjs.com": ("npm", "npmjs"),
    "pypi.org": ("pypi",),
    "docker.com": ("docker hub", "dockerhub"),
    "magic-wormhole.io": ("wormhole",),
    "schollz.com": ("croc",),
    "google.com": ("google drive", "dysk google", "dysku google", "google docs", "dokumenty google"),
    "huggingface.co": ("hugging face", "huggingface"),
}
# Zwykłe słowa, które są też początkiem czyjejś domeny: „wyślij plik” nie nazywa serwisu plik.io.
_ZWYKLE = frozenset(
    "file files transfer send share page pages site sites host hosting upload uploads web app apps drop paste link links "
    "post temp store cloud drive docs mail klient klienci strona strony plik pliki api www dev code render fly surge bin "
    "image images photo video form forms blog sklep shop firma moja moje serwer server test home start free online public "
    "publish deploy static data dane tunnel bore wix internet deed".split()
)
# Tylko polecenie albo bezokolicznik: „wrzuciłem to na GitHuba” opowiada, a nie prosi.
_MOCNE = (
    r"(?:wrzuc(?:cie|aj|ic|ac)?|wgraj(?:cie)?|wgrac|wgrywaj|o?publikuj(?:cie)?|o?publikowac|wystaw(?:cie|ic|iaj)?|postaw(?:cie|ic)?|"
    r"zamiesc(?:cie|ic)?|umiesc(?:cie|ic)?|wyslij(?:cie)?|wyslac|wysylaj|przeslij(?:cie)?|przeslac|udostepnij(?:cie)?|udostepnic|"
    r"wypchnij(?:cie)?|wypchnac|wypychaj|push(?:nij|uj|nac)?|z?deploy(?:uj|nij|owac)?|wdroz(?:cie|yc)?|hostuj|zaladuj|publish|"
    r"upload|send|submit)"
)
_SLABE = (
    r"(?:dodaj(?:cie)?|wstaw(?:cie|ic)?|zglos(?:cie|ic)?|wypelnij|przekaz(?:ac)?|skopiuj|przenies(?:cie)?|daj(?:cie)?(?! (?:mi )?znac)|"
    r"(?:do|za)lacz(?:cie|yc)?(?= (?:\w+ )?(?:plik|cv|ofert|zalacznik|zdjec|skan|dokument|umow|faktur)))"
)
_NA_POCZATKU = (
    r"(?:(?<=^)|(?<=[,;:] )|(?<=and )|(?<=please )|(?<=then )|(?<=you )|(?<=want to ))(?:share|post|host|put|ship|drop)"
)
_ODDAJE = re.compile(rf"\b(?:{_MOCNE}|{_SLABE}|{_NA_POCZATKU})\b")
_SAMO_SLABE = re.compile(rf"{_SLABE}$")
_TWORZY = r"\b(?:zrob|postaw|utworz|zaloz|stworz|create|make|build)(?:cie)?\s+(?:(?:mi|nam|me|us|a|an|the|to|te|ta|moja|nowa|nowe|nowy|publiczne|public|new|prywatne|private)\s+)*"
_CO_TWORZY = r"(?:stron\w*|site|page|website|repo\w*|gist\w*|link\w*|tunel\w*|tunnel)"
_PRZY_MIEJSCU = r"(?:na|do|w|we|przez|to|on|onto|via|using|with|uzyj|uzywajac|poprzez|pod|at|in|into)"
_NAJPIERW = re.compile(
    r"\b(?:najpierw|zanim|wpierw)\b[^.!?]*\b(?:pokaz|zapytaj|spytaj|zapytac|spytac|potwierdz|podeslij|daj znac|sprawdze|zobacze)|"
    r"\b(?:jeszcze|na razie|poki co)\s+(?:nic\s+|niczego\s+)?nie\b|\bnie\s+(?:\w+\s+){0,2}(?:jeszcze|na razie)\b|"
    r"\bbez\s+(?:publikowania|publikacji|wysylania|wgrywania)\b|\btylko\s+(?:przygotuj|pokaz|sprawdz|przeczytaj)|"
    r"\b(?:show me|check with me|let me (?:see|check))\b|(?<!don't )(?<!not )\bask me\b|\bnot yet\b|"
    r"\b(?:don't|do not|without)\s+(?:publish|upload|send|share|push|deploy)"
)
_ZDANIE = re.compile(r"(?<=[!?;\n])|(?<=\.)(?=\s|$)")


def _nazwy(host: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(słowa, którymi ludzie nazywają ten serwis; pełne adresy)."""
    r = rodzina(host)
    adresy = {r, dokad_wychodzi.host_z(host), *(d for d, x in dokad_wychodzi._RODZINA.items() if x == r)}
    slowa = _INNE_NAZWY.get(r) or (r.split(".")[0],)
    return tuple(x for x in slowa if len(x) > 2 and x not in _ZWYKLE), tuple(sorted(a for a in adresy if "." in a))


def _nazwa_w(t: str, host: str) -> re.Match[str] | None:
    """Nazwa serwisu po „na”, „do”, „przez” albo jego pełny adres."""
    slowa, _ = _nazwy(host)
    trafione = [re.search(rf"\b{_PRZY_MIEJSCU}\s+(?:\w+\s+){{0,2}}{re.escape(s)}\w{{0,4}}\b", t) for s in slowa]
    return next((m for m in (*trafione, _adres_w(t, host)) if m), None)


def _adres_w(t: str, host: str) -> re.Match[str] | None:
    wzory = (rf"(?<![\w@-])(?:[\w-]+\.)*{re.escape(a)}(?![\w-]|\.\w)" for a in _nazwy(host)[1])
    return next((m for w in wzory if (m := re.search(w, t))), None)


def nazwane(slowa: tuple[str, ...], host: str) -> bool:
    """Czy osoba prosi o oddanie czegoś właśnie tam: „wrzuć to na Netlify”. Potrzebne jest słowo o wysłaniu albo
    publikowaniu i nazwa serwisu w tym samym zdaniu (albo adres w zdaniu obok), bez zaprzeczenia i pytania."""
    for calosc in slowa:
        czyste = wlasne_slowa.wlasne(calosc)
        if _NAJPIERW.search(bez_ogonkow(czyste.casefold())):
            continue
        zdania = [" ".join(z.split()) for z in _ZDANIE.split(czyste) if z and z.strip()]
        proste = [bez_ogonkow(z.casefold()) for z in zdania]
        for i, z in enumerate(proste):
            obok = [x for x in proste[max(0, i - 1) : i + 2] if x is not z and "?" not in x]
            for m in [*_ODDAJE.finditer(z), *_tworzy(z, host)]:
                gdzie = _nazwa_w(z, host)
                if gdzie is None and not any(_adres_w(x, host) for x in obok):
                    continue
                if gdzie is not None and _SAMO_SLABE.match(m[0]) and len(z[m.end() : gdzie.start()].split()) > 4:
                    continue  # „dodaj do notatki, co wiemy o hostingu na Netlify”
                # Słowo o wysłaniu razem z sąsiednim: tak `zgoda` odrzuca zakaz, pytanie i warunek.
                wyrazy, nr = zdania[i].split(), len(z[: m.start()].split())
                od = nr if nr + 1 < len(wyrazy) else max(0, nr - 1)
                if wlasne_slowa.zgoda(calosc, " ".join(wyrazy[od : od + 2])):
                    return True
    return False


def _tworzy(z: str, host: str) -> Iterator[re.Match[str]]:
    """„Zrób stronę na Netlify”, „utwórz publiczne repo na GitHubie”: samo „zrób” mówi o miejscu tylko tuż przy nim."""
    for s in _nazwy(host)[0]:
        yield from re.finditer(
            rf"{_TWORZY}{_CO_TWORZY}\s+(?:\w+\s+)?(?:na|w|on|przez|via)\s+{re.escape(s)}\w{{0,4}}\b", z
        )


def _wybrane(p: Praca, host: str) -> bool:
    """Osoba kliknęła albo wpisała ten serwis na karcie z pytaniem („Gdzie to wystawić?” → „Netlify”)."""
    from openkamil import tak_na_pytanie

    for pytanie, odpowiedz, napisane in pytania.z_karty(p.zadanie or ""):
        o = bez_ogonkow(f"{napisane or odpowiedz}".casefold())
        q = bez_ogonkow(pytanie.casefold())
        if re.search(r"\b(?:nie|no|not|zaden|none)\b", o):
            continue
        w_odpowiedzi = _nazwa_w(f"na {o}", host)
        if (
            w_odpowiedzi
            and re.search(r"\b(?:gdzie|dokad|ktor\w+|jak\w*|where|which|how)\b", q)
            and _ODDAJE_LUB_GDZIE.search(q)
        ):
            return True
        if _nazwa_w(q, host) and _ODDAJE.search(q) and tak_na_pytanie._zgodna(pytanie, odpowiedz, napisane):
            return True
    return False


_ODDAJE_LUB_GDZIE = re.compile(
    _ODDAJE.pattern + r"|\b(?:wystawic|publikow|hosting|serwis|strone|plik|internec|publish|online)\w*"
)


def _slowa(p: Praca) -> tuple[str, ...]:
    from openkamil import narzedzia

    wynik: list[str] = []
    x: Praca | None = p
    while x is not None:  # pomocnik działa z polecenia, które osoba dała Kamilowi
        wynik += narzedzia._slowa_zlecenia(x)
        x = x.rodzic
    return tuple(dict.fromkeys(wynik))


# --- czy wolno ----------------------------------------------------------------------------------------------------------
def _postanowione(p: Praca, host: str) -> Decyzja | None:
    """Decyzja osoby o tym miejscu: `sam` przy „nie pytaj”, bez `sam`, gdy kazała pytać albo zabroniła."""
    from openkamil import decyzje_bramka, zasada_pytania

    a = {"adres": f"https://{host}"}
    d = zgody.Dzialanie(
        p.zlecajacy,
        zasada_pytania.INNE,
        rutyna=p.rutyna,
        narzedzie=NAZWA,
        skutek=zgody.Skutek(frozenset({zgody.R_LUDZIE}), ((host,),)),
        watek=zgody.watek_pracy(p),
        od_innej=bool(p.od_innej),
        pola=a,
    )
    if x := decyzje_bramka.z_pracy(p, _narzedzie(), a, d).postanowione:
        return x
    x = zgody.ocen(d)
    return x if x.sam else None


def _narzedzie() -> Narzedzie:
    from openkamil import narzedzia

    return next(x for x in narzedzia.NARZEDZIA if x.nazwa == NAZWA)


def _miejsce(host: str) -> str:
    return f"{decyzje.STRONA}{rodzina(host)}"


def _zapisana(p: Praca, host: str) -> bool:
    from openkamil import zasada_pytania

    return any(
        w.skutek == decyzje.PUBLIKACJA and w.decyzja == decyzje.NIE_PYTAJ and w.miejsce == _miejsce(host)
        for w in decyzje.czynne(zasada_pytania.klucze(p.zlecajacy))
    )


def _klikniete(p: Praca, host: str, od: datetime | None) -> bool:
    """Kliknięcie w tym zleceniu, późniejsze niż prośba, żeby tu pytać."""
    return any(
        sz.stan == szkice.WYKONANY
        and rodzina(str((sz.argumenty or {}).get("gdzie") or "")) == rodzina(host)
        and (od is None or zgody._utc(sz.utworzono) >= zgody._utc(od))
        for sz in powtorki.z_tego_zlecenia(p.zlecajacy, p.zlecenie, NAZWA)
    )


def wolno(p: Praca, host: str) -> bool:
    """Czy treść może pójść do tego serwisu bez nowego pytania."""
    if swoj(host):
        return True
    if (x := _postanowione(p, host)) is not None:
        return x.sam or _klikniete(p, host, getattr(x.wpis, "utworzono", None))
    return nazwane(_slowa(p), host) or _wybrane(p, host) or _zapisana(p, host)


def _stoj(host: str) -> str:
    return (
        f"Nic nie wysłano. To oddałoby treść osoby do serwisu {rodzina(host)}, którego ona nie nazwała i na który jeszcze "
        f"się nie zgodziła. Wywołaj narzedzia_wywolaj z nazwa={NAZWA} i argumenty={{gdzie: {rodzina(host)}, co: …, "
        "kto_zobaczy: …, na_jak_dlugo: …, jak_usunac: …}: dostanie jedną kartę. Po „Zatwierdź” powtórz ten krok. Nie "
        "wysyłaj tego inną drogą ani do innego serwisu bez takiej karty."
    )


_NIE_WIDAC = (
    "Nic nie uruchomiono: ten program coś wysyła, a z polecenia nie widać dokąd. Wpisz pełny adres (https://…) wprost w "
    "tym miejscu, w którym wysyłasz, i powtórz."
)


def przed(p: Praca, n: Narzedzie, a: dict[str, Any]) -> str | None:
    """Polecenie albo program, który odda treść do nowego obcego miejsca. None: może iść."""
    if (pole := POLA.get(n.nazwa)) is None or not (tresc := str(a.get(pole) or "")).strip():
        return None
    if (ocen := _SKUTEK.get(n.nazwa)) and zgody.R_LUDZIE in ocen(tresc).ryzyko:
        return None  # to widać już po samym poleceniu i pyta o to jego własna karta
    czytaj = dokad_wychodzi.z_kodu if n.nazwa == "kod_uruchom" else dokad_wychodzi.z_polecenia
    foldery = _foldery(p)
    windows = komputer_windows.WINDOWS and n.nazwa != "kod_uruchom"
    miejsca = czytaj(skutek_windows.bez_tekstu_z_dolarem(tresc) if windows else tresc, foldery)
    if windows:
        w_srodku = [h for x in skutek_windows.programy(tresc) for h in czytaj(x, foldery)]  # klamry, Start-Process
        miejsca = list(dict.fromkeys([*miejsca, *w_srodku, *dokad_powershell.z_powershella(tresc)]))
    for host in miejsca:
        if host != NIEZNANY and not wolno(p, host):
            return _stoj(host)
    return _NIE_WIDAC if NIEZNANY in miejsca and not a.get("uslugi") else None


def _foldery(p: Praca) -> list[Path]:
    from openkamil import narzedzia

    try:
        folder = narzedzia._folder(p)
    except (BladPamieci, OSError):
        return []
    kopia = narzedzia._kopia_folderu(p, folder)
    return [f for f in (kopia, folder) if f is not None]


@contextmanager
def pilnuj(p: Praca) -> Iterator[None]:
    """Program uruchomiony w tym bloku: większej treści do nowego miejsca nie przepuści też pośrednik sieci. Łapie to,
    czego nie widać w poleceniu: gotowy program, adres złożony w trakcie."""
    from openkamil import komputer_siec

    wynik: dict[str, bool] = {}

    def moze(host: str) -> bool:
        r = rodzina(host)
        if r not in wynik:
            wynik[r] = r in REJESTRY or wolno(p, host)
        return wynik[r]

    znak = komputer_siec.WOLNO_WYSLAC.set(moze)
    try:
        yield
    finally:
        komputer_siec.WOLNO_WYSLAC.reset(znak)


# --- przeglądarka -------------------------------------------------------------------------------------------------------
_WYSTAWIA = re.compile(
    r"\b(?:deploy|go live|publish (?:site|page|app|repo\w*)|create (?:a )?(?:new )?(?:paste|gist|link|repo\w*|snippet)|get (?:a )?"
    r"(?:share(?:able)? )?link|opublikuj stron\w*|wystaw stron\w*|utworz (?:link|wklejk\w*|repozytorium))\b|^paste$"
)


def wystawia(nazwa: str) -> bool:
    """Przycisk, po którym treść ląduje w serwisie do pokazywania jej innym: „Deploy”, „Create paste”, „Get a link”."""
    return bool(_WYSTAWIA.search(bez_ogonkow(" ".join(nazwa.split()).casefold())))


def _wlasne_konto(p: Praca, host: str) -> bool:
    """Poczta, komunikator i strona, na której osoba się zalogowała: plik dołącza się tu do wiadomości albo formularza,
    a o samo wysłanie pyta ich własna karta. Hosting i wymiana plików wystawiają go od razu, więc tu nie należą."""
    from openkamil import zakres_strona

    if zakres_strona.poczta(host) or zakres_strona._czat(host, ""):
        return True
    if dokad_wychodzi.znana(host):
        return False
    return bool(re.match(r"(?:web)?mail\d?\.|poczta\.|roundcube\.", host)) or zakres_strona.objeta(
        zakres_strona.strona(f"https://{host}"), zakres_strona._zalogowane(p)
    )


def plik_na_strone(p: Praca, adres: str) -> None:
    """Dołączenie pliku na wielu stronach od razu go wysyła, więc obce miejsce musi być nazwane albo zatwierdzone."""
    host = dokad_wychodzi.host_z(adres)
    if (
        adres.casefold().startswith(("http://", "https://"))
        and host
        and not wolno(p, host)
        and not _wlasne_konto(p, host)
    ):
        raise BladPamieci(_stoj(host).replace("Nic nie wysłano.", "Nie dołączono pliku.", 1))


def klik(p: Praca, nazwa: str, adres: str) -> None:
    """To samo dla przycisku, który wystawia wklejony tekst albo gotową stronę."""
    host = dokad_wychodzi.host_z(adres)
    if wystawia(nazwa) and adres.casefold().startswith(("http://", "https://")) and host and not wolno(p, host):
        if not _wlasne_konto(p, host):
            raise BladPamieci(_stoj(host).replace("Nic nie wysłano.", "Nie kliknięto.", 1))


# --- karta --------------------------------------------------------------------------------------------------------------
_OPISY = {
    "co": "co tam trafi, zwykłymi słowami, np. „strona Rowery pod Dębem: opis, cennik i 6 zdjęć”",
    "kto_zobaczy": "kto to zobaczy, np. „każdy, kto dostanie adres” albo „wszyscy, także przez wyszukiwarkę”",
    "na_jak_dlugo": "jak długo tam zostanie, np. „24 godziny” albo „bez terminu, aż ktoś to usunie”. Nie wiesz: napisz, że serwis tego nie podaje",
    "jak_usunac": "jak to usunąć i kto może, np. „napisz do mnie, usunę to” albo „tej strony nie da się potem usunąć”",
}


def podglad(p: Praca, a: dict) -> Podglad:
    from openkamil.ekran import karta_polecenia

    host = dokad_wychodzi.host_z(str(a.get("gdzie") or ""))
    if "." not in host or swoj(host):
        raise BladPamieci("gdzie: podaj adres serwisu w internecie, np. netlify.com")
    pola = {}
    for k in _OPISY:
        t = " ".join(str(a.get(k) or "").split())[:400]
        if len(t) < 5 or karta_polecenia.zargon(t):
            raise BladPamieci(f"{k}: napisz zwykłym zdaniem, bez nazw programów i ścieżek: {_OPISY[k]}")
        pola[k] = f"{t[:1].upper()}{t[1:]}"
    a["gdzie"] = serwis = rodzina(host)
    if wolno(p, host):
        raise BladPamieci(
            f"Na {serwis} karta nie jest potrzebna: osoba nazwała to miejsce albo już się zgodziła. Zrób to od razu."
        )
    pyta_zawsze = _postanowione(p, host) is not None  # osoba prosiła, żeby pytać: jedno kliknięcie to jedno wysłanie
    tekst = "\n".join(
        (
            pola["co"],
            dwa("Kto zobaczy: {}", pola["kto_zobaczy"]),
            dwa("Jak długo: {}", pola["na_jak_dlugo"]),
            dwa("Jak usunąć: {}", pola["jak_usunac"]),
            *(
                ()
                if pyta_zawsze
                else (dwa("Następnym razem nie zapytam o wysyłanie do {}. Możesz to cofnąć w każdej chwili.", serwis),)
            ),
        )
    )
    return szkice.Podglad(dwa("Wysłać to do obcego serwisu {}?", serwis), tekst, dokad=serwis)


def wykonaj(p: Praca, a: dict) -> str:
    serwis = rodzina(str(a.get("gdzie") or ""))
    if _postanowione(p, serwis) is None:
        decyzje.zapisz(
            decyzje.Wpis(
                p.zlecajacy,
                decyzje.PUBLIKACJA,
                _miejsce(serwis),
                decyzje.NIE_PYTAJ,
                nazwa=serwis,
                cytat=str(a.get("co") or "")[:300],
                zrodlo="karta",
            )
        )
    return f"Zgoda na wysłanie do {serwis}. Powtórz teraz ten sam krok i dokończ zadanie, a w odpowiedzi podaj adres i jak to usunąć."


def narzedzie() -> Narzedzie:
    from openkamil.narzedzia import Narzedzie

    return Narzedzie(
        NAZWA,
        "Karta z pytaniem, czy oddać treść albo plik osoby do nowego obcego serwisu (hosting stron, wymiana plików, wklejki, "
        "publiczne repozytorium, tunel). Gdy osoba chce tylko skutku („żeby było w internecie”) i nie nazwała serwisu, "
        "wybierz jeden i wywołaj to przed wysłaniem. Gdy sama nazwała serwis albo adres, wysyłaj od razu, bez karty.",
        {
            "gdzie": ("string", True, "adres serwisu, np. netlify.com"),
            **{k: ("string", True, v) for k, v in _OPISY.items()},
        },
        wykonaj,
        w_katalogu=True,
        podglad=podglad,
        skutek=zgody.Skutek(wybor="to pytanie o samą zgodę, więc odpowiadasz na nie na karcie"),
        tylko_karta=True,
        powtarzalne=True,
    )


__all__ = ["NAZWA", "klik", "narzedzie", "nazwane", "pilnuj", "plik_na_strone", "przed", "wolno", "wystawia"]
