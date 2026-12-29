"""Slack na niby z kanałami, które da się zakładać i zmieniać. Odmawia tak jak prawdziwy, gdy brakuje uprawnienia."""

from openkamil import narzedzia
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.test_tablica import SlackTablic
from tests.test_zbieranie import IMIONA, SZEF, blad

ZESPOL, ZARZAD, OGLOSZENIA = "C1ZESPOL", "C2ZARZAD", "C3OGLOSZENIA"
WSZYSTKIE = {
    "channels:manage", "groups:write", "pins:write", "pins:read", "channels:join", "users:read.email", "usergroups:read",
}  # fmt: skip
MAILE = {"U_ANIA": "anna@firma.pl", "U_EWA": "ewa@firma.pl"}


def kanal(nazwa: str, *osoby: str, prywatny: bool = False, obcy: bool = False) -> dict:
    return {"nazwa": nazwa, "osoby": {"U_KAMIL", *osoby}, "prywatny": prywatny, "obcy": obcy, "piny": [], "temat": ""}


class Odpowiedz(dict):
    headers: dict


class SlackKanalow(SlackTablic):
    def __init__(self, zakresy=frozenset(WSZYSTKIE)):
        super().__init__()
        self.zakresy = set(zakresy)
        self.kanaly = {
            ZESPOL: kanal("zespol", "U_SZEF", "U_ANIA", "U_BOB"),
            ZARZAD: kanal("zarzad", "U_SZEF", "U_EWA", prywatny=True),
            OGLOSZENIA: kanal("ogloszenia", "U_ANIA"),
        }
        self.grupy = [
            {"id": "S1MARKET", "handle": "marketing", "name": "Dział marketingu", "users": ["U_EWA", "U_SZEF"]}
        ]
        self.odmowy: dict[str, str] = {}  # osoba albo metoda → kod błędu

    # --- odczyt ---
    def _dane(self, id_: str) -> dict:
        k = self.kanaly[id_]
        return {
            "id": id_,
            "name": k["nazwa"],
            "is_channel": True,
            "is_member": "U_KAMIL" in k["osoby"],
            "is_private": k["prywatny"],
            "is_ext_shared": k["obcy"],
            "topic": {"value": k["temat"]},
            "purpose": {"value": k.get("opis", "")},
        }

    def _k(self, user):
        return {"is_bot": True} if user == "U_KAMIL" else super()._k(user)

    def users_info(self, user):
        return super().users_info(user) if user in IMIONA else {"user": {"id": user, "team_id": "T1", "is_bot": True}}

    def users_list(self, **_):
        """Adres w profilu jest tylko wtedy, gdy Slack pozwolił Kamilowi go widzieć."""
        ludzie = super().users_list()["members"]
        if "users:read.email" in self.zakresy:
            ludzie = [u | {"profile": {"email": MAILE.get(u["id"], "")}} for u in ludzie]
        return {"members": ludzie}

    def auth_test(self):
        r = Odpowiedz(super().auth_test())
        r.headers = {"x-oauth-scopes": ",".join(sorted({"chat:write", *self.zakresy}))}
        return r

    def usergroups_list(self, include_users=False):
        self._wolno("grupy", "usergroups:read")
        assert include_users
        return {"usergroups": self.grupy}

    def conversations_list(self, **_):
        """Kanał prywatny bez Kamila jest dla niego niewidoczny."""
        return {
            "channels": [self._dane(x) for x, k in self.kanaly.items() if not k["prywatny"] or "U_KAMIL" in k["osoby"]]
        }

    def users_conversations(self, user, **_):
        return {"channels": [self._dane(x) for x, k in self.kanaly.items() if user in k["osoby"]]}

    def conversations_info(self, channel):
        return {"channel": self._dane(channel) if channel in self.kanaly else {"id": channel, "is_im": True}}

    def conversations_members(self, channel, **_):
        if channel.startswith("D_"):
            return {"members": [channel[2:], "U_KAMIL"]}
        return {"members": sorted(self.kanaly[channel]["osoby"])}

    # --- zmiany ---
    def conversations_join(self, channel):
        self._wolno("join", "channels:join")
        if self.kanaly[channel]["prywatny"]:
            raise blad("method_not_supported_for_channel_type")
        self.kanaly[channel]["osoby"].add("U_KAMIL")
        return {"channel": self._dane(channel)}

    def _wolno(self, metoda: str, zakres: str):
        if zakres not in self.zakresy:
            raise blad("missing_scope")
        if kod := self.odmowy.get(metoda):
            raise blad(kod)

    def _zmiana(self, metoda: str, channel: str) -> dict:
        k = self.kanaly[channel]
        self._wolno(metoda, "groups:write" if k["prywatny"] else "channels:manage")
        return k

    def conversations_create(self, name, is_private=False):
        self._wolno("create", "groups:write" if is_private else "channels:manage")
        if name in {k["nazwa"] for k in self.kanaly.values()}:
            raise blad("name_taken")
        id_ = f"C{len(self.kanaly) + 1}NOWY"
        self.kanaly[id_] = kanal(name, prywatny=is_private)
        return {"channel": self._dane(id_)}

    def conversations_invite(self, channel, users):
        k, nowi = self._zmiana("invite", channel), users.split(",")
        for u in nowi:
            if kod := self.odmowy.get(u):
                raise blad(kod)
            if u in k["osoby"]:
                raise blad("already_in_channel")
        k["osoby"] |= set(nowi)

    def conversations_kick(self, channel, user):
        k = self._zmiana("kick", channel)
        if user not in k["osoby"]:
            raise blad("not_in_channel")
        k["osoby"].remove(user)

    def conversations_rename(self, channel, name):
        self._zmiana("rename", channel)["nazwa"] = name
        return {"channel": self._dane(channel)}

    def conversations_setTopic(self, channel, topic):  # noqa: N802
        self._zmiana("topic", channel)["temat"] = topic

    def conversations_setPurpose(self, channel, purpose):  # noqa: N802
        self._zmiana("purpose", channel)["opis"] = purpose

    def pins_add(self, channel, timestamp):
        self._wolno("pin", "pins:write")
        self.kanaly[channel]["piny"].append(timestamp)

    def pins_remove(self, channel, timestamp):
        self._wolno("unpin", "pins:write")
        self.kanaly[channel]["piny"].remove(timestamp)

    def pins_list(self, channel):
        self._wolno("pins", "pins:read")
        return {"items": [{"message": {"ts": t, "text": f"Wiadomość {t}"}} for t in self.kanaly[channel]["piny"]]}


def praca(*slowa: str, rozmowa: str = ZESPOL, kto: str = SZEF, watek: str = "1.1"):
    """Zlecenie w tej rozmowie. Właściciel to Jan, każda inna osoba pracuje na swoim koncie."""
    prywatna = rozmowa.startswith("D")
    g = Gdzie(WLASCICIEL if kto == SZEF else kto, "slack:T1", prywatna=prywatna)
    _, p = narzedzia.otworz(g, kto=kto, miejsce=Miejsce("slack", "T1", rozmowa, watek))
    p.slowa = slowa
    p.zadanie = slowa[0] if slowa else ""
    return p


def zrob(p, nazwa: str, /, **a) -> str:
    wynik, zle = narzedzia.wywolaj(p, nazwa, a)
    assert not zle, wynik
    return wynik


def nie(p, nazwa: str, /, **a) -> str:
    wynik, zle = narzedzia.wywolaj(p, nazwa, a)
    assert zle or wynik.startswith("Nie udało się"), wynik  # drugie: odmowa Slacka już w trakcie roboty
    return wynik
