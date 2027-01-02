"""Gotowe zadania na jedno kliknięcie, dla komunikatorów. Te same słowa i ta sama kolejność co na ekranie głównym aplikacji
(web/aplikacja/src/app/zadaniaStart.ts i i18n/*/zadaniaStart.ts); pilnuje tego tests/test_slack_biurko.py.

Komunikatory pokazują pierwsze cztery, aplikacja resztę po „Więcej gotowych zadań”. Polecenie działa od razu, nic w nim
nie trzeba uzupełniać, i samo niczego nie wysyła."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

ILE = 4
UMIEJETNOSC = "umiejetnosc:"  # początek id zadania z własnej umiejętności osoby


@dataclass(frozen=True)
class Zadanie:
    id: str
    nazwa: str
    wynik: str
    polecenie: str


# Aplikacje z katalogu (aplikacje/katalog.py), które pasują do zadania.
PASUJE: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("zadania", ("linear", "atlassian", "monday", "clickup", "todoist", "asana")),
    ("klienci", ("hubspot", "close", "attio")),
    ("wplaty", ("stripe", "paypal", "square")),
)
Z_ZESPOLEM = ("przekazanie", "nowaOsoba")  # czytają rozmowy zespołu
ZAWSZE = ("przypomnienie", "porownanie", "przepisy", "wolne", "lista", "oferta", "budzet")

# id: (nazwa, wynik, polecenie); `{}` to nazwa aplikacji.
PL: dict[str, tuple[str, str, str]] = {
    "przeglad": (
        "Przejrzyj moją pocztę",
        "Co nowego i na co trzeba dziś odpisać",
        "Przejrzyj moją pocztę z ostatniej doby i napisz, co nowego i na co trzeba dziś odpisać.",
    ),
    "ominelo": (
        "Co mnie ominęło?",
        "Kto czeka na Twoją odpowiedź i co ustalono",
        "Sprawdź, co mnie ominęło w rozmowach zespołu od poprzedniego dnia roboczego. Napisz, kto czeka na moją "
        "odpowiedź, co ustalono i co zmieniło się w moich sprawach.",
    ),
    "spotkanie": (
        "Przygotuj mnie do spotkania",
        "Z kim, co ustalono i co jest otwarte",
        "Przygotuj mnie na najbliższe spotkanie z kalendarza: kiedy i gdzie jest, z kim, co ostatnio ustaliliśmy i co "
        "jest otwarte. Krótko, z linkami. Czego nie ma, tego nie zgaduj.",
    ),
    "odpowiedzi": (
        "Przygotuj odpowiedzi na maile",
        "Szkice do sprawdzenia, nic nie wyjdzie bez Ciebie",
        "Przygotuj szkice odpowiedzi na nieprzeczytane maile od klientów. Niczego nie wysyłaj bez mojej zgody.",
    ),
    "faktury": (
        "Zbierz faktury z poczty",
        "Tabela w Excelu: od kogo, ile i do kiedy",
        "Znajdź w mojej poczcie faktury z ostatniego miesiąca i zrób z nich tabelę w Excelu: od kogo, na jaką kwotę i do "
        "kiedy trzeba zapłacić.",
    ),
    "zadania": (
        "Moje zadania: {}",
        "Co pilne, co po terminie i od czego zacząć",
        "Sprawdź w aplikacji {} moje zadania na ten tydzień. Napisz, co jest pilne, co po terminie i od czego zacząć.",
    ),
    "klienci": (
        "Klienci bez kontaktu: {}",
        "Do kogo się odezwać i w jakiej sprawie",
        "Sprawdź w aplikacji {}, z którymi klientami od dwóch tygodni nikt się nie kontaktował. Wypisz, do kogo się "
        "odezwać i w jakiej sprawie.",
    ),
    "wplaty": (
        "Wpłaty: {}",
        "Podsumowanie tygodnia w Excelu",
        "Podsumuj wpłaty w aplikacji {} z ostatnich siedmiu dni i zrób z nich tabelę w Excelu.",
    ),
    "przypomnienie": (
        "Napisz przypomnienie o fakturze",
        "Uprzejmy mail do klienta, gotowy do skopiowania",
        "Napisz uprzejmego maila do klienta z przypomnieniem o niezapłaconej fakturze. Tylko treść, nic nie wysyłaj.",
    ),
    "porownanie": (
        "Porównaj programy do faktur",
        "Tabela w Excelu z cenami i linkami",
        "Porównaj pięć popularnych w Polsce programów do wystawiania faktur. Zrób tabelę w Excelu: cena, najważniejsze "
        "funkcje i link do cennika.",
    ),
    "przepisy": (
        "Sprawdź zmiany w przepisach",
        "Pięć punktów z linkami do źródeł",
        "Sprawdź w internecie, co w ostatnim miesiącu zmieniło się w przepisach dla małych firm w Polsce. Streść to w "
        "pięciu punktach z linkami do źródeł.",
    ),
    "wolne": (
        "Zrób kalendarz dni wolnych",
        "Excel ze świętami i długimi weekendami",
        "Zrób w Excelu kalendarz dni wolnych od pracy w Polsce na najbliższe 12 miesięcy. Zaznacz długie weekendy i "
        "podpowiedz, kiedy najlepiej wziąć urlop.",
    ),
    "przekazanie": (
        "Przekaż sprawy przed urlopem",
        "Spis otwartych spraw i co komu oddać",
        "Niedługo mam wolne. Zbierz moje otwarte sprawy i zaproponuj, co przekazać osobie na zastępstwo. Pokaż mi "
        "listę i niczego jeszcze nie wysyłaj.",
    ),
    "nowaOsoba": (
        "Przygotuj start dla nowej osoby",
        "Jedna strona: kto, co, gdzie i jak",
        "Przygotuj jedną stronę na start dla nowej osoby w naszym zespole: kto czym się zajmuje, jak pracujemy, co "
        "jest w toku i gdzie leżą pliki. Niczego nie wysyłaj.",
    ),
    "lista": (
        "Załóż listę spraw",
        "Tabela, którą Kamil prowadzi dalej",
        "Załóż listę „Sprawy” z kolumnami: sprawa, kto się tym zajmuje, do kiedy i czy zrobione. Potem napisz, jak "
        "dopisywać do niej kolejne rzeczy.",
    ),
    "oferta": (
        "Zrób wzór oferty",
        "Dokument Word z miejscami do wpisania",
        "Zrób w Wordzie wzór oferty dla klienta na jedną stronę: opis usługi, zakres prac, cena, termin i warunki "
        "płatności. Miejsca do uzupełnienia zaznacz kolorem.",
    ),
    "budzet": (
        "Zrób budżet na najbliższe 12 miesięcy",
        "Excel, który sam liczy wynik",
        "Zrób w Excelu prosty budżet małej firmy na najbliższe 12 miesięcy: przychody i koszty co miesiąc. Wynik i "
        "sumy mają liczyć się same.",
    ),
}
EN: dict[str, tuple[str, str, str]] = {
    "przeglad": (
        "Check my inbox",
        "What’s new and what needs a reply today",
        "Go through my inbox from the last 24 hours and tell me what’s new and what needs a reply today.",
    ),
    "ominelo": (
        "What did I miss?",
        "Who’s waiting for your reply and what was agreed",
        "Check what I missed in the team’s conversations since the previous working day. Tell me who’s waiting "
        "for my reply, what was agreed and what changed in my work.",
    ),
    "spotkanie": (
        "Prepare me for my meeting",
        "Who’s coming, what was agreed and what’s open",
        "Prepare me for the next meeting in my calendar: when and where it is, who’s coming, what we agreed last time "
        "and what’s still open. Keep it short, with links. If something isn’t there, don’t guess.",
    ),
    "odpowiedzi": (
        "Prepare email replies",
        "Drafts to review, nothing goes out without you",
        "Draft replies to unread emails from customers. Don’t send anything without my approval.",
    ),
    "faktury": (
        "Collect invoices from email",
        "An Excel table: who, how much and when it’s due",
        "Find invoices in my email from the past month and put them in an Excel table: who sent them, the amount and when "
        "they’re due.",
    ),
    "zadania": (
        "My tasks in {}",
        "What’s urgent, what’s overdue and where to start",
        "Check my tasks for this week in {}. Tell me what’s urgent, what’s overdue and where to start.",
    ),
    "klienci": (
        "Customers to contact: {}",
        "Who to contact and what about",
        "Check in {} which customers nobody has contacted for two weeks. List who to get in touch with and what about.",
    ),
    "wplaty": (
        "Payments in {}",
        "A summary of the week in Excel",
        "Summarise the payments in {} from the last seven days and put them in an Excel table.",
    ),
    "przypomnienie": (
        "Write an invoice reminder",
        "A polite email to a customer, ready to copy",
        "Write a polite email to a customer reminding them about an unpaid invoice. Just the text, don’t send anything.",
    ),
    "porownanie": (
        "Compare invoicing apps",
        "An Excel table with prices and links",
        "Compare five popular invoicing apps for small businesses. Make an Excel table with the price, main features and "
        "a link to the pricing page.",
    ),
    "przepisy": (
        "Check for rule changes",
        "Five points with links to sources",
        "Search the internet for what changed last month in US regulations for small businesses. Summarise it in five "
        "points with links to sources.",
    ),
    "wolne": (
        "Make a public holiday calendar",
        "An Excel file with holidays and long weekends",
        "Make an Excel calendar of public holidays in the United States for the next 12 months. Mark the long weekends "
        "and suggest the best days to take off.",
    ),
    "przekazanie": (
        "Hand over work before time off",
        "Your open items and what to pass on",
        "I’m going on leave soon. Collect my open items and suggest what to hand over to the person covering for me. "
        "Show me the list and don’t send anything yet.",
    ),
    "nowaOsoba": (
        "Prepare a page for a new teammate",
        "One page: who, what, where and how",
        "Prepare a one-page starting guide for a new person on our team: who does what, how we work, what’s in "
        "progress and where the files are. Don’t send anything.",
    ),
    "lista": (
        "Start a to-do list",
        "A table that Kamil keeps up to date",
        "Create a list called “To do” with columns for the task, who does it, the due date and whether it’s done. "
        "Then tell me how to add more items to it.",
    ),
    "oferta": (
        "Make a quote template",
        "A Word document with places to fill in",
        "Make a one-page Word template of a quote for a customer: description of the service, scope, price, deadline "
        "and payment terms. Highlight the places to fill in.",
    ),
    "budzet": (
        "Make a budget for the next 12 months",
        "An Excel file that adds itself up",
        "Make a simple Excel budget for a small business for the next 12 months: income and costs for each month. "
        "The totals and the result should calculate themselves.",
    ),
}


def _zadanie(id_: str, en: bool, aplikacja: str = "") -> Zadanie:
    return Zadanie(id_, *(t.replace("{}", aplikacja) for t in (EN if en else PL)[id_]))


def dostepne(
    poczta: bool,
    aplikacje: Iterable[dict],
    en: bool,
    umiejetnosc: tuple[str, str] | None = None,
    zespol: bool = False,
    kalendarz: bool = False,
) -> list[Zadanie]:
    """Wszystkie pasujące, od najlepiej dobranych. `umiejetnosc`: (nazwa, opis) własnej umiejętności osoby; staje
    zaraz za zadaniami z podłączonych aplikacji. `zespol`: Kamil widzi rozmowy zespołu (Slack albo Teams).
    `kalendarz`: Kalendarz na Macu, na którym działa Kamil; tylko dla jego właściciela."""
    dzialaja = [
        a for a in aplikacje if a.get("polaczona") and not (a.get("wygaslo") or a.get("wylaczona")) and a.get("katalog")
    ]
    z_aplikacji = []
    for id_, katalog in PASUJE:
        a = next((x for x in dzialaja if x["katalog"] in katalog), None)
        if a is not None:
            z_aplikacji.append(_zadanie(id_, en, a["nazwa"]))
    wlasna = []
    if umiejetnosc:
        nazwa, opis = umiejetnosc
        uzyj = f"Use the “{nazwa}” skill." if en else f"Użyj umiejętności „{nazwa}”."
        wlasna.append(Zadanie(UMIEJETNOSC + nazwa, nazwa, opis, uzyj))
    return [
        *([_zadanie("przeglad", en)] if poczta else []),
        *([_zadanie("ominelo", en)] if zespol else []),
        *([_zadanie("spotkanie", en)] if kalendarz else []),
        *z_aplikacji,
        *wlasna,
        *([_zadanie("odpowiedzi", en), _zadanie("faktury", en)] if poczta else []),
        *(_zadanie(i, en) for i in ZAWSZE),
        *(_zadanie(i, en) for i in Z_ZESPOLEM if zespol),
    ]
