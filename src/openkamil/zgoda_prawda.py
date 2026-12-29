"""To, co Kamil mówi o zgodzie, zgadza się z tym, co jest zapisane i co zrobi przy następnej rzeczy.

Trzy miejsca, w których dawniej się to rozjeżdżało:
- osoba mówi ogólnie („nie pytaj mnie o wpisy minus umowy”), a model zapisuje zgodę tylko dla jednego stałego zadania:
  `zakres_slow` ustala ze słów osoby, że zgoda jest ogólna, a `na_start` zapisuje ją, zanim model ruszy;
- jedna wiadomość daje kilka zapisów: osoba dostaje jedną informację, a o reszcie mówi odpowiedź (`po_odpowiedzi`);
- model obiecuje „robię to sam”, a niczego nie zapisał: `po_odpowiedzi` dopisuje, jak jest naprawdę.

Zdanie o zgodzie (`zakres.zdanie`) powstaje z zapisanego wiersza, a nie z tego, co model podał."""

from __future__ import annotations

import logging
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from openkamil import cofniecie_o_czym as o_czym
from openkamil import kanal_zadania, ktora_zgoda, wlasne_slowa, zakres, zakres_strona, zakres_wpis, zgody
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.jezyk_okna import dwa, po_angielsku, polacz, wersja, z_przekladem
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)

# --- czy osoba mówi ogólnie -------------------------------------------------------------------------------------------
_WYJATEK = (
    r"(?:minus|oprócz|oprocz|prócz|procz|poza|ale|lecz|tylko\s+nie|chyba|z\s+wyjątkiem|za\s+wyjątkiem|wyjąwszy|bez\s+tych|"
    r"except|but|unless|excluding|apart\s+from|other\s+than|just\s+not|only\s+not)"
)
_WYJATEK_NA_POCZATKU = re.compile(rf"^\W*{_WYJATEK}\b[^,;]*[,;]", re.I)
_WYJATEK_DALEJ = re.compile(rf"[,;(]?\s*\b{_WYJATEK}\b.*$", re.I | re.S)
_WYJATEK_W_SLOWIE = re.compile(r"\b(?:non|nie)-\w+", re.I)
# Ta jedna rzecz, ta pora albo ta rozmowa: takie słowa nie są zgodą na wszystko tego rodzaju.
_KONKRET = re.compile(
    r"\b(?:to|ten|te|ta|tę|tą|tym|tymi|tych|tego|tej|temu|nim|nich|niego|niej|je|go|ją|zadani\w*|(?<!od )(?:dziś|dzis|dzisiaj|teraz|jutro)|"
    r"codzien\w*|co\s+(?:dzień|dzien|tydzień|godzin\w*|rano|wieczór)|rano|wieczorem|najpierw|potem|następn\w*|"
    r"kana[łl]|kanale|kana[łl]u|channel|"  # bez nazwy: „ten kanał, o którym mówimy”
    r"poniedział\w*|wtor\w*|środ\w*|czwart\w*|piąt\w*|sobot\w*|niedziel\w*|raz|jeden|jedn[aąe]|"
    r"this|that|it|its|them|these|those|task|tasks|today|tonight|tomorrow|once|daily|weekly|hourly|every\s+(?:day|week|"
    r"hour|morning|evening|\w+day)|now(?<!from now)|next|first|then|a|an|one)\b|\d{1,2}[:.]\d{2}",
    re.I,
)
_JEDNORAZOWO = re.compile(  # „wyślij maila bez pytania” to jedna rzecz, „wysyłaj maile bez pytania” to zgoda na stałe
    r"\b(?:wyślij|wyslij|napisz|wrzuć|wrzuc|opublikuj|dodaj|zrób|zrob|zapisz|usuń|usun|przenieś|przenies|przygotuj|zmień|"
    r"zmien|puść|pusc|odpisz|odpowiedz|umów|umow|dopisz|uporządkuj|posprzątaj)\b",
    re.I,
)
_RODZAJ = re.compile(
    r"^(?:wpis|post|publik|pisz|pisa|wiadomo|messag|wrzuc|oglosz|udostep|share|sharing|mail|poczt|email|e-mail|kalendarz|"
    r"wydarze|spotka|calendar|event|meeting|plik|dysk|folder|file|disk|drive|notat|notk|note|obsidian|formularz|zglosz|"
    r"zgloszen|stron|form|page|site|ticket|komentarz|comment|slack|teams|telegram|discord|imessage|whatsapp|wiki|wiedz)"
)
_WSZYSTKO = re.compile(
    r"\b(?:nic|niczego|wszystk\w*|zgod[yę]?|zgody|anything|everything|permissions?|approvals?)\b", re.I
)
_CZYNNOSC = re.compile(
    r"^(?:dodaw|zmienia|porzadk|sprzata|przenos|usuwa|zapis|dopis|tworz|uzupelni|aktualiz|edyt|prowadz|zarzadz|ogarnia|rob|radz|"
    r"sobie|stop|przest|zawsze|wysyl|add|creat|updat|edit|chang|organi|tidy|clean|sav|mov|manag|handl|mak|do$|stare|nowe|moje|"
    r"mojej|moja|moich|swobod|dowoln|spokojnie|smialo|freely|always|just|please|prosze)"
)


def _zdanie_zgody(p: Praca, cytat: str) -> str:
    """Całe zdanie osoby, z którego model wziął cytat: „nie pytaj” wycięte ze środka mogłoby znaczyć co innego."""
    for t in p.slowa:
        if not zakres_wpis._ma(t, cytat):
            continue
        moje = wlasne_slowa.wlasne(t)
        zdania = [
            z for z in re.split(r"(?<=[.!?])\s+|\n+", moje) if zakres_wpis._ma(z, cytat) or zakres_wpis._ma(cytat, z)
        ]
        sam = [z for z in zdania if zakres_wpis.samodzielnie(_bez_wyjatku(z))]
        return " ".join(sam[0].split()) if len(sam) == 1 else ("" if zdania else " ".join(cytat.split()))
    return ""


def _bez_wyjatku(zdanie: str) -> str:
    t = _WYJATEK_W_SLOWIE.sub(" ", zdanie)
    t = _WYJATEK_NA_POCZATKU.sub(" ", t)
    return _WYJATEK_DALEJ.sub("", t)


def wyjatek_slowami(tekst: str) -> str:
    """Wyjątek dosłownie tak, jak go napisała osoba: „minus umowy”."""
    for z in re.split(r"(?<=[.!?])\s+|\n+", tekst):
        for wzor in (_WYJATEK_NA_POCZATKU, _WYJATEK_W_SLOWIE, _WYJATEK_DALEJ):
            if (m := wzor.search(z)) is not None and (t := m[0].strip(" ,;(.!")):
                return " ".join(t.split())[:160]
    return ""


def _norm(t: str) -> list[str]:
    return o_czym.slowa(t)


def ogolnie(zdanie: str) -> bool:
    """„Nie pytaj mnie o wpisy minus umowy”: zgoda na cały rodzaj rzeczy, na stałe. Zdanie, które wskazuje jedną rzecz,
    temat, porę albo zadanie, ogólne nie jest."""
    glowne = _bez_wyjatku(zdanie)
    adresy = re.sub(r"(?:\b(?:kana[łl]\w*|channels?)\s*)?(?:<[#@][^>]*>|#[\w-]+)", " ", glowne)
    adresy = o_czym._ADRES.sub(" ", zakres_strona._ADRES.sub(" ", adresy))
    if re.search(r"\b(?:ask|asking|without|need|from\s+now)\b", adresy, re.I):
        adresy = re.sub(r"\bto\b", " ", adresy, flags=re.I)  # „post to…”, a nie polskie „to”
    if not zakres_wpis.samodzielnie(glowne) or _JEDNORAZOWO.search(adresy) or _KONKRET.search(adresy):
        return False
    if (z := zgody.rozpoznaj(zgody.Slowa("", zdanie))) is not None and (z.intencja != zgody.STALA or z.raz):
        return False
    slowa = _norm(adresy)
    if not any(_RODZAJ.match(x) for x in slowa) and not _WSZYSTKO.search(adresy) and not _miejsca_w(glowne):
        return False
    return not [x for x in ktora_zgoda._tresc(adresy) if not _RODZAJ.match(x) and not _CZYNNOSC.match(x)]


def _miejsca_w(zdanie: str) -> list[str]:
    """Kanały, adresy i strony nazwane w zdaniu, bez tych z wyjątku."""
    maile = re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", zdanie)
    strony = [m for m in zakres_strona._ADRES.findall(re.sub(r"\S+@\S+", " ", zdanie))]
    osoby = re.findall(r"<@[A-Z0-9]+(?:\|[^>]*)?>", zdanie)
    return list(dict.fromkeys([*kanal_zadania.kanaly_w(zdanie), *osoby, *maile, *strony]))


@dataclass(frozen=True)
class ZakresSlow:
    """Czego naprawdę dotyczą słowa osoby. `miejsca`: gdzie Kamil i tak pisze za nią, już sprawdzone przez program."""

    rutyna: int | None
    na_stale: bool
    komu: list[str]
    miejsca: tuple[str, ...] = ()


_PASUJE = {"mail": "mail:", "slack": "slack:", "teams": "teams:", "telegram": "telegram:", "discord": "discord:"}


def _do_tych(narzedzia: Iterable[Narzedzie], miejsca: Iterable[str]) -> list[str]:
    przedrostki = {
        v
        for n in narzedzia
        for k, v in _PASUJE.items()
        if any(k in r for r in zakres._RODZAJE.get(zakres.nazwa(n), ()))
    }
    return [
        m for m in miejsca if any(m.startswith(x) for x in przedrostki) or (m[:1] == "#" and "slack:" in przedrostki)
    ]


def _gdzie_pisze(p: Praca, cytat: str, narzedzia: list[Narzedzie]) -> tuple[str, ...]:
    """Miejsca, na które stałe zadania tej osoby i tak piszą: przy „nie pytaj mnie o wpisy” nie musi ich wyliczać.
    Tak samo kanały i adresy, które sama wymieniła w tej rozmowie."""
    from openkamil import rutyny

    miejsca = [m for r in rutyny.lista(p.zlecajacy) if r["aktywna"] for m in zakres_wpis.miejsca(r["id"], cytat)]
    if miejsca := _do_tych(narzedzia, miejsca):
        return tuple(dict.fromkeys(miejsca))
    if not {zakres.nazwa(n) for n in narzedzia} <= {"slack_napisz"}:
        return ()
    wynik = []
    for z in (z for t in p.slowa for z in re.split(r"(?<=[.!?])\s+|\n+", wlasne_slowa.wlasne(t))):
        zamiar, bez = zgody.rozpoznaj(zgody.Slowa("", z)), _bez_wyjatku(z)
        if (zamiar is None or zamiar.intencja == zgody.STALA) and not re.search(
            r"\b(?:nie|don.?t|not|never)\b", bez, re.I
        ):
            wynik += [zakres._odbiorca_ze_slow(p, k) for k in kanal_zadania.kanaly_w(bez)]
    return tuple(dict.fromkeys(wynik))


def zakres_slow(
    p: Praca,
    cytat: str,
    narzedzia: list[Narzedzie],
    rutyna: int | None,
    komu: list[str],
    *,
    na_stale: bool,
    limity: bool,
) -> ZakresSlow:
    """Zgoda stałego zadania nie jest ogólna, a ogólna nie jest zgodą jednego zadania: rozstrzygają słowa osoby."""
    zdanie = _zdanie_zgody(p, cytat)
    if limity or not zdanie or p.rutyna is not None or not ogolnie(zdanie) or not _ten_rodzaj(zdanie, narzedzia):
        return ZakresSlow(rutyna, na_stale and rutyna is None, komu)
    nazwane = _miejsca_w(_bez_wyjatku(zdanie))
    moje: tuple[str, ...] = ()
    if not nazwane:
        moje = _gdzie_pisze(p, cytat, narzedzia)
        if rutyna is not None:
            zadania = [zakres_wpis.wlasne_miejsce(rutyna, k, cytat) for k in komu]
            komu = [k for k, m in zip(komu, zadania, strict=True) if m is None]
            moje = tuple(dict.fromkeys([*moje, *(m for m in zadania if m)]))
    komu = komu or nazwane
    if not komu and not moje and any(not n.wraca for n in narzedzia):
        return ZakresSlow(rutyna, na_stale and rutyna is None, komu)
    return ZakresSlow(None, True, komu, moje)


def _ten_rodzaj(zdanie: str, narzedzia: Iterable[Narzedzie]) -> bool:
    """„Nie pytaj mnie o wpisy” nie daje na stałe zgody na maile, choćby model podał ją w tym samym zapisie."""
    z = zgody.rozpoznaj(zgody.Slowa("", zdanie))
    if z is None or not z.rodzaje:
        return True
    return all(not (r := zakres._RODZAJE.get(zakres.nazwa(n), set())) or bool(r & z.rodzaje) for n in narzedzia)


# --- zapis, zanim model ruszy -----------------------------------------------------------------------------------------
_NARZEDZIA = (
    (re.compile(r"^(?:wpis|post|publik)"), ("slack_napisz", "teams_napisz", "telegram_napisz", "discord_napisz")),
    (re.compile(r"^(?:mail|email|e-mail)"), ("poczta_wyslij",)),
    (re.compile(r"^(?:kalendarz|wydarze|calendar|event)"), ("mac_kalendarz_zmien",)),
    (re.compile(r"^(?:notat|notk|note|obsidian)"), ("obsidian_zapisz", "obsidian_dopisz")),
    (re.compile(r"^(?:plik|folder|dysk|file|disk)"), ("dysk_zmien",)),
    (re.compile(r"^(?:formularz|zglosz|zgloszen|form|ticket)"), ("przegladarka_zatwierdz_klik",)),
)


def _nazwane_narzedzia(p: Praca, zdanie: str) -> list[list[str]]:
    """Rodzaje rzeczy nazwane w zdaniu, każdy z narzędziami, które go robią tam, gdzie osoba pisze."""
    slowa = _norm(re.sub(r"<[#@][^>]*>|#[\w-]+", " ", _bez_wyjatku(zdanie)))
    kanal = p.miejsce.kanal if p.miejsce is not None else "slack"
    komunikatory = {"slack_napisz", "teams_napisz", "telegram_napisz", "discord_napisz"}
    return [
        [x for x in xs if x not in komunikatory or x.startswith(kanal)]
        for wzor, xs in _NARZEDZIA
        if any(wzor.match(s) for s in slowa)
    ]


def na_start(p: Praca, tekst: str) -> str:
    """Osoba ogólnie zwolniła Kamila z pytania o cały rodzaj rzeczy. Gdy program sam wie, czego i gdzie to dotyczy,
    zapisuje zgodę od razu; inaczej mówi modelowi, że bez zapisu nie wolno mu nic obiecać."""
    from openkamil import zakres_narzedzie
    from openkamil.narzedzia import _po_nazwie

    if p.pomocnik or p.obcy or p.rutyna is not None or p.przeglad:
        return ""
    zdania = [z for z in re.split(r"(?<=[.!?])\s+|\n+", wlasne_slowa.wlasne(tekst)) if z.strip()]
    ogolne = [" ".join(z.split()) for z in zdania if zakres_wpis.samodzielnie(_bez_wyjatku(z)) and ogolnie(z)]
    if len(ogolne) != 1:
        return ""
    nazwy = [x for xs in _nazwane_narzedzia(p, ogolne[0]) for x in xs]
    if nazwy := [x for x in nazwy if (n := _po_nazwie(x, p=p)) is not None and n.w_zakresie]:
        try:
            wynik = zakres_narzedzie._wykonaj(p, {"cytat": ogolne[0][:300], "dzialania": nazwy})
            return (
                f"\n\n[OpenKamil: zgodę z tej wiadomości program już zapisał, więc nie zapisuj jej drugi raz. {wynik}]"
            )
        except BladPamieci as e:
            log.info("zgoda ogólna bez zapisu na starcie: %s", e)
        except Exception:  # noqa: BLE001  (zlecenie idzie dalej, model może zapisać zgodę sam)
            log.warning("zgoda ogólna na starcie", exc_info=True)
    return (
        "\n\n[OpenKamil: osoba mówi, żeby jej nie pytać. Działa dopiero zapisana zgoda: zapisz ją narzędziem "
        "zadanie_zgoda (cytat z tej wiadomości, na_stale=true) i powiedz tylko to, co odda jego wynik. Bez zapisu nie "
        "obiecuj, że zrobisz coś bez pytania.]"
    )


# --- po odpowiedzi --------------------------------------------------------------------------------------------------
_OBIECUJE = re.compile(
    r"\bbez\s+(?:pytania|pytań|karty|zatwierdzania|potwierdzania)\b|\bnie\s+(?:będę|bede)\s+(?:\w+\s+){0,3}(?:pyta\w*|prosi\w*)|"
    r"\b(?:już\s+)?nie\s+(?:pytam|zapytam|dopytuję)\b|"
    r"\b(?:od\s+(?:teraz|dziś)|będę|zawsze)\b[^.!?\n]{0,60}\b(?:sam|sama|samodzielnie|od\s+razu)\b|"
    r"\b(?:won.?t|will\s+not|no\s+longer|stop)\s+(?:be\s+)?ask\w*|\bwithout\s+(?:asking|approval|checking)\b|"
    r"\bfrom\s+now\s+on\b[^.!?\n]{0,60}\b(?:myself|automatically|on\s+my\s+own|directly)\b",
    re.I,
)
_ZAPYTA = re.compile(
    r"\b(?:dalej|nadal|jednak|najpierw|still|first)\b[^.!?\n]{0,40}\b(?:pyta|zapyta|pokaż|ask|show)\w*", re.I
)


def _wazne(p: Praca) -> dict[int, zakres.Zakres]:
    """Zgody z tego zlecenia, które dalej obowiązują: druga mogła zastąpić pierwszą albo osoba zdążyła je cofnąć."""
    wynik = {}
    for n in p.zgody_w_pracy:
        if (z := zakres.aktualna(n, zakres.osoba(p))) is not None:
            wynik[z.id] = z
    return wynik


def _powiedziane(z: zakres.Zakres, odpowiedz: str) -> bool:
    slowa = [x for x in _norm(re.sub(r"[<>#|]", " ", str(z.zgoda.opis))) if len(x) > 3 and x not in _WYPELNIACZ]
    return bool(slowa) and sum(o_czym.pasuje((x,), odpowiedz) for x in slowa) * 2 >= len(slowa)


_WYPELNIACZ = {"odbiorcy", "takze", "innych", "rozmowach", "pisac", "wysylac", "robic"}


def po_odpowiedzi(p: Praca | None, odpowiedz: str) -> str:
    """Dopisek programu pod odpowiedzią: zgody, o których osoba jeszcze nie wie, albo obietnica bez pokrycia."""
    if p is None or p.pomocnik or p.rutyna is not None or not odpowiedz.strip():
        return ""
    try:
        return _dopisek(p, odpowiedz)
    except Exception:  # noqa: BLE001  (odpowiedź jest ważniejsza niż dopisek)
        log.warning("dopisek o zgodach", exc_info=True)
        return ""


def _ta_sama(x: zakres.Zakres, y: zakres.Zakres) -> bool:
    """Ta sama zgoda dla kolejnego zadania, pliku albo wysyłki: te same narzędzia, miejsca, wyjątki i limit."""

    def co(z: zakres.Zakres) -> tuple:
        return z.narzedzia, z.odbiorcy, frozenset(z.zgoda.klasy), z.dziennie, z.kazdemu, z.konto

    return co(x) == co(y)


def _zadanie(z: zakres.Zakres) -> str:
    from openkamil import rutyny

    r = z.zgoda.rutyna or ""
    return ((rutyny.jedna(int(r)) or {}).get("nazwa") or "") if r.isdigit() else ""


def _tez_dla(grupa: Iterable[zakres.Zakres], odpowiedz: str = "") -> str:
    """„Ta sama zgoda obejmuje też: …”, gdy osoba przeczytała o jednym zadaniu, a zgoda jest w kilku."""
    nazwy = [x for x in dict.fromkeys(map(_zadanie, grupa)) if x and x.casefold() not in odpowiedz.casefold()]
    if not nazwy:
        return ""
    lista = z_przekladem(", ".join(f"„{x}”" for x in nazwy), ", ".join(f"“{x}”" for x in nazwy))
    return dwa("Ta sama zgoda obejmuje też: {}.", lista)


def kolejna_taka(p: Praca, z: zakres.Zakres) -> str | None:
    """Co model ma zrobić ze zgodą, która powtarza inną z tego samego zlecenia. None: osoba o takiej jeszcze nie wie."""
    if not any(n != z.id and _ta_sama(x, z) for n, x in _wazne(p).items()):
        return None
    tez = wersja(_tez_dla([z]), bool(z.en))
    return (
        "To ta sama zgoda co przed chwilą, dla następnej rzeczy z tego zlecenia. Osoba już o niej wie: nie pisz o niej "
        + (
            f"drugi raz. Gdy skończysz, w odpowiedzi wystarczy jedno zdanie o wszystkich takich naraz, np. „{tez}”"
            if tez
            else "drugi raz."
        )
    )


def _dopisek(p: Praca, odpowiedz: str) -> str:
    wazne = _wazne(p)
    ogloszona = zakres.aktualna(p.zgoda_ogloszona, zakres.osoba(p)) if p.zgoda_ogloszona else None
    # Ogłoszona i niezmieniona: osoba już ją zna. Zastąpiona nową mówi co innego, niż przeczytała.
    znana = p.zgoda_ogloszona if ogloszona is not None and ogloszona.id == p.zgoda_ogloszona else None
    reszta, tez = [], []
    for n, z in wazne.items():
        if n == znana:
            continue
        if any(_ta_sama(x, z) for x in (*([ogloszona] if znana else []), *reszta)):
            tez.append(z)  # jedna zgoda dana kilku zadaniom, plikom albo wysyłkom to jedno zdanie
        elif not _powiedziane(z, odpowiedz):
            reszta.append(z)
    o_reszcie = str(wersja(_tez_dla(tez, odpowiedz), p.en))
    if not reszta and o_reszcie:
        return o_reszcie
    if reszta:
        if len(reszta) == 1:
            return " ".join(x for x in (zakres.zdanie(reszta[0]), o_reszcie) if x)
        opisy = [polacz("\n• ", z_przekladem(z.zgoda.opis, z.en or po_angielsku(z.zgoda.opis))) for z in reszta]
        return str(wersja(polacz(dwa("Bez pytania robię też:"), *opisy), p.en))
    if wazne or p.przywrocone_zgody or not _OBIECUJE.search(odpowiedz) or _ZAPYTA.search(odpowiedz):
        return ""
    nowe = [wlasne_slowa.wlasne(t) for t in _nowe(p)]
    if not any(zakres_wpis.samodzielnie(_bez_wyjatku(t)) for t in nowe) or _jest_zgoda(p):
        return ""
    if all(_juz_dziala(p, x, t, odpowiedz) for t in nowe for x in _prosby(t)):
        return ""
    return str(
        wersja(
            dwa(
                "Tej zgody jeszcze nie zapisałem, więc następną taką rzecz najpierw Ci pokażę. Żebym robił to sam, napisz, "
                "co i gdzie, np. „wpisy na #marketing publikuj bez pytania”."
            ),
            p.en,
        )
    )


def _prosby(tekst: str) -> list[str]:
    """Zdania, które zwalniają z pytania; gdy zwalnia dopiero całość („wpisy na #social. Rób to sam”), cała treść."""
    if not zakres_wpis.samodzielnie(_bez_wyjatku(tekst)):
        return []
    zdania = [z for z in re.split(r"(?<=[.!?])\s+|\n+", tekst) if zakres_wpis.samodzielnie(_bez_wyjatku(z))]
    return zdania or [tekst]


def _juz_dziala(p: Praca, prosba: str, calosc: str, odpowiedz: str) -> bool:
    """Osoba powtarza zgodę, która już obowiązuje: nie ma czego zapisywać, a „jeszcze nie zapisałem” byłoby nieprawdą.
    Liczą się zapisane zgody, które działają w tej rozmowie, na każdą nazwaną rzecz i każde nazwane miejsce."""
    w_mocy = [z for z in zakres.zakresy(p) if z.zgoda.rutyna is None or z.zgoda.rutyna == str(p.rutyna)]
    if not (rodzaje := _nazwane_narzedzia(p, prosba)):  # „Nie pytaj mnie o to”: o czym, mówi reszta wiadomości
        prosba, rodzaje = calosc, _nazwane_narzedzia(p, calosc)
    miejsca = _miejsca_w(_bez_wyjatku(prosba))
    if rodzaje:
        return all(
            any(set(xs) & z.narzedzia and all(_w_zgodzie(p, m, z) for m in miejsca) for z in w_mocy) for xs in rodzaje
        )
    # Bez znanej nazwy rzeczy („rób to sam”): zgoda, na którą powołuje się odpowiedź, numerem albo opisem.
    numery = {int(n) for n in re.findall(r"\b(?:nr|numer|no\.?|number|#)\s*(\d+)", odpowiedz, re.I)}
    return any(z.id in numery or _powiedziane(z, odpowiedz) for z in w_mocy)


def _w_zgodzie(p: Praca, miejsce: str, z: zakres.Zakres) -> bool:
    try:
        o = zakres._odbiorca_ze_slow(p, miejsce)
    except BladPamieci:
        return False
    return o in z.odbiorcy or zakres_strona.objeta(o, z.odbiorcy)


def _nowe(p: Praca) -> Collection[str]:
    na_start = p.slowa_na_start or p.slowa
    return (*p.slowa[:1], *(t for t in p.slowa[1:] if t not in na_start))


def _jest_zgoda(p: Praca) -> bool:
    """Czy te słowa mają pokrycie: zgoda powstała w tym zleceniu (także z karty albo przy stałym zadaniu) albo osoba
    mówi o czymś, na co zgoda już jest."""
    from openkamil import rutyny

    od = p.start - timedelta(seconds=1)
    if any(zgody._utc(z.utworzono) >= od for z in zgody.lista(p.zlecajacy)):
        return True
    moje = " ".join(_norm(" ".join(_nowe(p))))
    if any(c and (c in moje or moje in c) for x in ktora_zgoda.sprawy(p.zlecajacy) for c in x.cytaty):
        return True
    with sesja() as s:
        moje = [x for r in rutyny.lista(p.zlecajacy) if (x := s.get(Rutyna, r["id"])) is not None]
        return any(zgody._utc(x.utworzono) >= od for x in moje)
