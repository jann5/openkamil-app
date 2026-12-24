"""Ikony specjalistów: człowiek podaje je słowem („niech Księgowość ma kalkulator”), a bez tego dobiera je rola.

W bazie leży klucz, czyli nazwa emoji w Slacku. Są tu tylko przedmioty i zwierzęta: twarz człowieka przy nazwie
sugerowałaby, że pisze człowiek.
"""

from __future__ import annotations

import re

from openkamil import seria

# klucz (nazwa emoji w Slacku): (znak, nazwa po polsku, inne słowa, role, do których pasuje: początki słów)
IKONY: dict[str, tuple[str, str, tuple[str, ...], tuple[str, ...]]] = {
    "abacus": ("🧮", "kalkulator", ("liczydlo", "calculator", "abacus"), ("ksiegow", "rachunk", "accounting", "bookkeep")),
    "receipt": ("🧾", "paragon", ("rachunek", "receipt"), ("faktur", "rozliczen", "paragon", "invoic", "billing")),
    "moneybag": ("💰", "worek pieniędzy", ("pieniadze", "money", "kasa"), ("finans", "budzet", "windykac", "finance", "budget")),
    "credit_card": ("💳", "karta płatnicza", ("karta kredytowa", "credit card"), ("platnosc", "wydatk", "payment", "expense")),
    "bank": ("🏦", "bank", ("bank",), ("bank", "kredyt", "loan")),
    "chart_with_upwards_trend": ("📈", "wykres rosnący", ("wykres", "chart", "trend"), ("sprzedaz", "handl", "wzrost", "sales", "growth")),
    "bar_chart": ("📊", "wykres słupkowy", ("slupki", "bar chart"), ("raport", "analiz", "analit", "statyst", "report", "analy", "data")),
    "mega": ("📣", "megafon", ("tuba", "megaphone"), ("marketing", "reklam", "promoc", "kampani", "advert", "campaign")),
    "newspaper": ("📰", "gazeta", ("newspaper",), ("prasa", "prasow", "newslet", "media", "press")),
    "pencil2": ("✏️", "ołówek", ("pencil", "dlugopis", "pioro", "pen"), ("tekst", "copywrit", "redakc", "korekt", "tresc", "content", "writer", "editor")),
    "art": ("🎨", "paleta", ("farby", "palette"), ("grafik", "projektow", "kreac", "design", "graphic", "creative")),
    "camera": ("📷", "aparat", ("aparat fotograficzny", "camera"), ("zdjec", "fotograf", "photo", "instagram")),
    "clapper": ("🎬", "klaps filmowy", ("film", "movie", "clapper"), ("wideo", "video", "film", "youtube", "tiktok")),
    "scales": ("⚖️", "waga", ("scales",), ("praw", "umow", "legal", "law", "contract", "compliance", "rodo")),
    "books": ("📚", "książki", ("ksiazka", "books"), ("wiedz", "bibliotek", "dokumentac", "knowledge", "documentation")),
    "mortar_board": ("🎓", "czapka absolwenta", ("graduation cap",), ("szkolen", "nauk", "edukac", "onboarding", "training", "education")),
    "handshake": ("🤝", "uścisk dłoni", ("handshake",), ("partner", "wspolprac", "negocjac", "partnership")),
    "clipboard": ("📋", "podkładka z listą", ("lista", "schowek", "clipboard"), ("kadr", "rekrutac", "personaln", "hr", "human", "recruit", "zadan", "tasks")),
    "speech_balloon": ("💬", "dymek", ("rozmowa", "speech bubble"), ("obslug", "klient", "czat", "support", "customer", "chat")),
    "leftwards_arrow_with_hook": ("↩️", "strzałka powrotu", ("strzalka", "return arrow"), ("reklamac", "zwrot", "complaint", "returns", "refund")),
    "telephone_receiver": ("📞", "słuchawka", ("telefon", "phone"), ("telefon", "infolin", "call", "phone")),
    "email": ("✉️", "koperta", ("mail", "list", "envelope"), ("poczt", "korespondenc", "mail", "email")),
    "calendar": ("📅", "kalendarz", ("calendar",), ("kalendarz", "termin", "grafik pracy", "harmonogram", "calendar", "schedul")),
    "alarm_clock": ("⏰", "budzik", ("zegar", "alarm clock"), ("przypomn", "czas pracy", "remind")),
    "truck": ("🚚", "ciężarówka", ("truck",), ("logist", "dostaw", "transport", "wysylk", "deliver", "shipping")),
    "package": ("📦", "paczka", ("pudelko", "karton", "box"), ("magazyn", "paczk", "zapas", "warehouse", "stock", "inventory")),
    "shopping_trolley": ("🛒", "wózek sklepowy", ("koszyk", "cart"), ("zakup", "zaopatrz", "sklep", "purchas", "procurement", "shop")),
    "factory": ("🏭", "fabryka", ("factory",), ("produkc", "fabryk", "production", "manufactur")),
    "wrench": ("🔧", "klucz francuski", ("narzedzie", "wrench"), ("serwis", "techn", "napraw", "utrzyman", "maintenance", "repair", "service")),
    "building_construction": ("🏗️", "dźwig", ("budowa", "crane"), ("budow", "inwestyc", "construction")),
    "house": ("🏠", "dom", ("house",), ("nieruchom", "mieszkan", "najem", "najm", "estate", "rent")),
    "office": ("🏢", "biurowiec", ("budynek", "office building"), ("administrac", "biur", "office", "admin")),
    "computer": ("💻", "laptop", ("komputer", "computer"), ("informatyk", "program", "developer", "software", "it")),
    "globe_with_meridians": ("🌐", "globus z siatką", ("internet", "siec", "web"), ("stron", "internet", "seo", "tlumacz", "jezyk", "translat", "language", "website")),
    "earth_africa": ("🌍", "kula ziemska", ("globus", "ziemia", "earth", "globe"), ("eksport", "zagranic", "export", "international")),
    "airplane": ("✈️", "samolot", ("airplane", "plane"), ("podroz", "delegac", "wyjazd", "travel", "trip")),
    "car": ("🚗", "samochód", ("auto", "car"), ("flot", "samochod", "fleet", "leasing")),
    "bulb": ("💡", "żarówka", ("lampka", "light bulb"), ("pomysl", "innowac", "strateg", "idea", "innovation", "strategy")),
    "mag": ("🔍", "lupa", ("magnifying glass",), ("badan", "wyszuk", "audyt", "research", "audit")),
    "white_check_mark": ("✅", "ptaszek", ("odhaczone", "check mark"), ("jakosc", "kontrol", "quality", "qa", "test")),
    "dart": ("🎯", "tarcza", ("cel", "target"), ("cele", "okr", "leady", "lead", "goals")),
    "shield": ("🛡️", "tarcza obronna", ("shield",), ("bezpieczen", "ochron", "ubezpiecz", "security", "insurance")),
    "key": ("🔑", "klucz", ("key",), ("dostep", "access")),
    "bell": ("🔔", "dzwonek", ("bell",), ("alert", "powiadom", "alarm", "notif")),
    "pushpin": ("📌", "pinezka", ("pin", "pushpin"), ("projekt", "koordynac", "project")),
    "file_folder": ("📁", "teczka", ("folder", "file folder"), ("dokument", "archiw", "papier", "document", "archive")),
    "trophy": ("🏆", "puchar", ("trophy",), ("konkurs", "przetarg", "tender", "contest")),
    "gift": ("🎁", "prezent", ("gift",), ("prezent", "benefit", "gift")),
    "tada": ("🎉", "konfetti", ("party",), ("wydarzen", "event", "imprez", "integrac")),
    "coffee": ("☕", "kawa", ("kubek", "coffee"), ("gastronom", "kawiar", "cafe")),
    "fork_and_knife": ("🍴", "sztućce", ("widelec", "cutlery"), ("restaurac", "kuchni", "catering", "menu", "restaurant")),
    "bed": ("🛏️", "łóżko", ("bed",), ("hotel", "rezerwac", "recepc", "booking", "reservation")),
    "seedling": ("🌱", "sadzonka", ("roslina", "seedling", "plant"), ("ekolog", "srodowisk", "ogrod", "esg", "garden")),
    "hospital": ("🏥", "szpital", ("hospital",), ("medycz", "zdrow", "gabinet", "medical", "health")),
    "microscope": ("🔬", "mikroskop", ("microscope",), ("laborator", "lab")),
    "gear": ("⚙️", "zębatka", ("trybik", "gear", "cog"), ("operac", "proces", "automat", "operations", "process")),
    "star": ("⭐", "gwiazda", ("gwiazdka", "star"), ("opini", "recenz", "review")),
    "rocket": ("🚀", "rakieta", ("rocket",), ("startup", "wdrozen", "launch")),
    "compass": ("🧭", "kompas", ("compass",), ("planow", "doradz", "planning", "advis")),
    "puzzle_piece": ("🧩", "puzzel", ("puzzle", "ukladanka"), ("integracj", "integration")),
    "owl": ("🦉", "sowa", ("owl",), ()),
    "fox_face": ("🦊", "lis", ("fox",), ()),
    "bee": ("🐝", "pszczoła", ("bee",), ()),
    "blue_book": ("📘", "niebieska książka", ("blue book",), ()),
}  # fmt: skip
NEUTRALNE = ("blue_book", "owl", "compass", "puzzle_piece", "bee", "fox_face", "star", "gear")
MIN_POCZATEK = 5


class NieznanaIkona(ValueError):
    pass


def znak(klucz: str) -> str:
    return IKONY[klucz][0] if klucz in IKONY else ""


def opis(klucz: str) -> str:
    return f"{IKONY[klucz][0]} {IKONY[klucz][1]}" if klucz in IKONY else klucz


def _bez_wariantu(t: str) -> str:
    return t.replace("\ufe0f", "").strip()


def znajdz(t: str) -> str:
    """Klucz ikony ze słowa („kalkulator”, „kalkulatorem”), znaku („🧮”) albo nazwy ze Slacka („:abacus:”)."""
    szukane = _bez_wariantu(t)
    if (k := szukane.strip(":").casefold().replace(" ", "_")) in IKONY:
        return k
    for k, (z, *_) in IKONY.items():
        if szukane and _bez_wariantu(z) == szukane:
            return k
    s = seria.klucz(szukane)
    nazwy = {k: [seria.klucz(n) for n in (nazwa, *inne)] for k, (_, nazwa, inne, _r) in IKONY.items()}
    if s:
        for k, n in nazwy.items():
            if s in n:
                return k
        for k, n in nazwy.items():  # odmiana: „kalkulatorem”, „ciężarówkę”
            if any(len(x) >= MIN_POCZATEK and s.startswith(x[: max(MIN_POCZATEK, len(x) - 1)]) for x in n):
                return k
    raise NieznanaIkona(f"nie ma ikony „{t}”. Są: {', '.join(opis(k) for k in IKONY)}")


def _z_roli(tekst: str) -> str | None:
    """Pierwsze słowo, które coś mówi: „Faktury i sprzedaż” to paragon, nie wykres."""
    for slowo in re.split(r"[\W_]+", seria.klucz(tekst)):
        for k, (*_, role) in IKONY.items():
            if any(slowo == r or (len(r) >= 4 and slowo.startswith(r)) for r in role):
                return k
    return None


def domyslna(nazwa: str, rola: str, id_: int) -> str:
    """Ikona, gdy nikt jej nie wybrał: z nazwy, potem z roli, a gdy nic nie pasuje, zawsze ta sama neutralna."""
    return _z_roli(nazwa) or _z_roli(rola) or NEUTRALNE[id_ % len(NEUTRALNE)]
