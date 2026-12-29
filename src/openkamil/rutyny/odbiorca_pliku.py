"""Czy ta osoba nadal może dostawać plik tam, skąd poprosiła (rutyny/plik_dla_osoby.py).

Stałą zgodę właściciel dał raz, a ludzie odchodzą i na kanał dochodzą obcy, więc pytamy komunikator od nowa przy karcie,
po kliknięciu i przed każdą wysyłką. `odmowa` zwraca pewny powód („nie wysyłaj już”) albo None. Gdy nie da się tego
teraz ustalić (sieć, rozłączony komunikator), rzuca wyjątek: nie wysyłamy, ale zadanie zostaje.
"""

from __future__ import annotations

from openkamil.kanaly import zewnetrzne
from openkamil.rozmowa.model import Miejsce

BEZ_KONTA = (
    "ta osoba nie ma już aktywnego konta w Twojej firmie (konto wyłączone, gość albo konto spoza firmy). Jeśli to "
    "pomyłka, popraw konto"
)
NIE_NA_KANALE = "tej osoby nie ma już na tym kanale. Jeśli ma dalej dostawać plik, dodaj ją tam"
NIE_JEJ_ROZMOWA = "to prywatna rozmowa innej osoby z Kamilem. Niech ta, która ma dostać plik, poprosi o niego w swojej"
BEZ_KANALU = "nie widzę już tej rozmowy (usunięta, zarchiwizowana albo mnie z niej usunięto). Przywróć ją"
OBCY = (
    "w tej rozmowie są osoby spoza Twojej firmy i zobaczyłyby plik. Jeśli mają go widzieć, włącz tam wiedzę zespołu, "
    "pisząc do mnie"
)
BEZ_UPRAWNIENIA = (
    "Slack nie pozwala mi sprawdzić, kto jest w tej rozmowie, więc plik mogę wysyłać tylko w prywatnej rozmowie tej "
    "osoby z Kamilem albo na kanale. Niech tam poprosi"
)
TEAMS_KANAL = (
    "w Teams nie umiem sprawdzić, kto jest na kanale albo na czacie grupowym, więc plik mogę wysyłać tylko w prywatnym "
    "czacie tej osoby z Kamilem. Niech tam poprosi"
)
BEZ_DOSTEPU = "ta osoba nie jest już na liście osób, od których przyjmuję zlecenia. Jeśli ma dostawać plik, dodaj ją"


class Niewiadomo(Exception):
    """Teraz nie da się sprawdzić."""


def odmowa(m: Miejsce, osoba: str) -> str | None:
    sprawdz = {"slack": _slack, "teams": _teams, "telegram": _telegram, "discord": _discord, "email": _email}
    if (f := sprawdz.get(m.kanal)) is None:
        raise Niewiadomo(m.kanal)
    return f(m, osoba)


def obcy_widza(m: Miejsce, osoba: str) -> bool:
    """Właściciel włączył tu wiedzę zespołu, a rozmowę czytają też obcy: karta musi to powiedzieć."""
    return m.kanal in zewnetrzne.KANALY and zewnetrzne.wlaczona(m) and zewnetrzne._sprawdz(m, osoba, True)


def _slack(m: Miejsce, osoba: str) -> str | None:
    from slack_sdk.errors import SlackApiError

    from openkamil.kanaly import slack_rozmowa, slack_wpis
    from openkamil.kanaly.slack_szukaj import _czlonkowie

    client = slack_wpis.klient(m.zespol)
    if client is None:
        raise Niewiadomo("Slack niepodłączony")
    try:
        u = client.users_info(user=osoba).get("user") or {}
        if u.get("deleted") or not zewnetrzne._z_zespolu(u, m.zespol):
            return BEZ_KONTA
        if slack_rozmowa.to_osoba(m.rozmowa) and m.rozmowa != osoba:
            return NIE_JEJ_ROZMOWA
        if slack_rozmowa.prywatna(m.rozmowa):
            return None  # prywatna rozmowa tej osoby z Kamilem
        osoby, wszyscy = _czlonkowie(client, m.rozmowa)
        if osoba not in osoby:
            if not wszyscy:
                raise Niewiadomo("lista osób na kanale niepełna")
            return NIE_NA_KANALE
        if not zewnetrzne.wlaczona(m) and zewnetrzne._slack_obcy(m, osoba, znana=True):
            return OBCY
    except SlackApiError as e:
        kod = e.response.get("error") if e.response is not None else None
        if kod in ("user_not_found", "user_not_visible"):
            return BEZ_KONTA
        if kod in ("channel_not_found", "is_archived", "not_in_channel"):
            return BEZ_KANALU
        if kod == "missing_scope":
            return BEZ_UPRAWNIENIA
        raise
    return None


def _teams(m: Miejsce, osoba: str) -> str | None:
    from openkamil.kanaly.teams import aktywny_kanal

    # Przez centralę Teams oddaje tylko werdykt „czy są obcy”, bez listy osób. W czacie prywatnym czyta tylko ta osoba
    # (z wyłączonym kontem już się nie zaloguje).
    if not m.rozmowa.startswith("a:"):
        return TEAMS_KANAL
    kanal = aktywny_kanal()
    if kanal is None:
        raise Niewiadomo("Teams niepodłączone")
    return OBCY if kanal.obcy(m.rozmowa, m.zespol) is not False and not zewnetrzne.wlaczona(m) else None


def _telegram(m: Miejsce, osoba: str) -> str | None:
    from openkamil.kanaly.telegram_lokalny import menedzer

    return None if _lokalnie(menedzer(), m, osoba) else BEZ_DOSTEPU


def _discord(m: Miejsce, osoba: str) -> str | None:
    from openkamil.kanaly.discord_lokalny import menedzer

    return None if _lokalnie(menedzer(), m, osoba) else BEZ_DOSTEPU


def _lokalnie(kanal, m: Miejsce, osoba: str) -> bool:  # noqa: ANN001  (TelegramNaKomputerze albo Discord…)
    if not kanal.odbiera:
        raise Niewiadomo(f"{m.kanal} niepodłączony")
    return kanal.ma_dostep(m.rozmowa, osoba)


def _email(m: Miejsce, osoba: str) -> str | None:
    from openkamil.kanaly.email_kanal import email_kanal

    k = email_kanal()
    if not k.ustawienia().wlaczony:
        raise Niewiadomo("poczta wyłączona")
    return None if k.wolno_pisac_do(osoba) else BEZ_DOSTEPU
