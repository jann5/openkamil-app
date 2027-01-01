"""Skąd stałe zadanie z kanału wzięło treść wpisu.

Wpis złożony tylko z tego, co osoby na kanale już widzą, niczego im nie ujawnia i nikomu nic nowego nie obiecuje, więc
nie wymaga osobnej zgody na „ofertę” czy „termin” (`zgody.Dzialanie.widziane`). Decyduje kod po narzędziach, których
użył Kamil, a nie słowa we wpisie ani to, co mówi model. Narzędzie, którego tu nie ma, liczy się jako obce źródło, więc
każde wbudowane musi tu być (pilnuje tego test). Plik z komputera właściciela wziąć może każde narzędzie, które przyjmuje
pełną ścieżkę, dlatego zaznacza go samo wzięcie (`dysk.zaznacz`), a nie nazwa narzędzia.

Źródło to nazwa („poczta”) albo nazwa ze szczegółem po dwukropku („rozmowa:sprzedaz”, „aplikacja:notion”,
„komputer:/Users/ola/umowa.txt”). Lista albo szukanie na dysku nie wnosi treści, tylko nazwy plików („nazwy:umowa.txt”). Które są prywatne i które osoba nazwała przy zakładaniu, mówi `zrodla_zgody`."""

from __future__ import annotations

import os
import re
from collections.abc import Collection
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

ZEWNATRZ = "zewnatrz"  # wpis czytają też osoby spoza zespołu
INNE = "inne"
ROZMOWA, APLIKACJA, KOMPUTER = "rozmowa", "aplikacja", "komputer"
OBCA = "obca"  # praca czytała cudzą treść, choć żadne źródło tego nie mówi (obca_tresc.py)
PRZERWA = "przerwa"  # to uruchomienie wróciło po przerwie
NAZWY = "nazwy"  # Kamil widział nazwy plików na dysku, ale nie to, co w nich jest
WIDZIANE = "widziane"  # „widziane:<miejsce>><źródło>”: ta treść już tam była, więc drugi raz nic nie ujawnia
MAX_NAZW = 30
MAX_Z_LISTY = 200

# Nie wnoszą nic, czego kanał nie widzi: pamięć tego miejsca (cudzej i prywatnej tu nie ma), pliki i folder tego
# zlecenia, rachunki na nich, ustawienia samego Kamila i wysyłka, która ma własną kartę.
Z_KANALU = frozenset(
    "pamiec_szukaj pamiec_lista pamiec_o pamiec_encja pamiec_historia pamiec_ustalenia pamiec_zapisz pamiec_zmien "
    "pamiec_lekcja pamiec_zrobione pamiec_cofnij pamiec_tylko_dla_mnie pamiec_przypnij procedura_przelacz "
    "procedury_lista procedura_czytaj procedura_historia procedura_zapisz procedura_zaproponuj "
    "plik_czytaj plik_podglad plik_wyslij plik_zmien plik_dopisz docx_dokument pdf_dokument pdf_strony pdf_zamaz "
    "xlsx_utworz seria_dokumentow zdjecia_zmien etykiety_utworz listy_porownaj tabela_policz tabele_do_excela "
    "wykres_utworz prezentacja_utworz dokumenty_porownaj zrodla_sprawdz waluty_przelicz film_zloz lektor_nagraj film_obejrzyj "
    "film_scena film_kadry "
    "narzedzia_szukaj narzedzia_opisz narzedzia_wywolaj popros_o_mozliwosc druga_opinia postep pytania_zadaj "
    "pytania_odpowiedz formularz_zadaj "
    "slack_zareaguj "
    "ustalenia_z_rozmowy slack_napisz teams_napisz telegram_napisz discord_napisz wpis_popraw wpis_usun rutyna_bez_wiadomosci rutyna_notatka "
    "rutyna_co_w_wyniku zgoda_cofnij zgoda_zapisz ustawienia_kamila ustawienia_gdzie "
    "poczta_wyslij poczta_seria poczta_porzadkuj poczta_styl poczta_podpis poczta_pokaz_wazny powloka_zatrzymaj powloka_adresy powloka_zezwol_adres "
    "procedura_przywroc procedura_wczytaj procedura_wyslij notatka_z_nagrania grafika_utworz trasa_uloz cennik_importuj "
    "aplikacje_lista aplikacja_podlacz aplikacja_odlacz aplikacja_wlacz aplikacja_testuj konto_ai_zgoda zadanie_zgoda zadanie_zrodla zadanie_zgoda_karta zgoda_podpowiedz_karta polecenie_zgoda miejsce_zgoda "
    "szkice_zatwierdz karta_wycofaj czekaj_na_odpowiedz przypomnienie_ustaw rutyna_zaloz rutyna_zmien "
    "rutyna_zaproponuj przypomnienia_zaproponuj rutyny_lista rutyna_wpis rutyna_plik_dla_osoby zgody_lista kanal_wiedza kanal_wiedza_wlacz "
    "kanal_odpowiedz pomocnicy_zlec pomocnicy_dopisz pomocnicy_wynik czesc_zapisz mac_powiadom windows_powiadom zespol_popros zespol_oddaj zespol_odmow "
    "zespol_zlecenie skrzynka_zgoda "
    # Strona albo aplikacja, którą Kamil robi w folderze tej rozmowy; co na niej zapisali ludzie, czyta projekt_stan.
    "projekt_uruchom projekt_zatrzymaj projekt_pokaz projekt_spakuj projekt_cofnij kod_zmien "
    # Własny plan długiego zadania. Po przerwie wznowiona rutyna i tak liczy swoją treść jako z nieznanego źródła.
    "plan_zadania "
    # Pytanie do zespołu, przekazanie spraw i strona dla nowej osoby mają własną kartę z całą treścią, a zakończenie
    # zbierania mówi tylko, ile osób odpowiedziało: podsumowanie wysyła program.
    "zbierz_odpowiedzi zbieranie_zakoncz zastepstwo_przekaz nowa_osoba_wyslij "
    # Tablica i przypominanie z listy mają własną kartę, a kto zobaczy listę, sprawdza przy każdym odświeżeniu. Stan mówi tylko, gdzie stoją.
    "lista_przypominaj tablica_wystaw tablica_stan tablica_zamknij "
    # Zmiana kanału i zadania dla ludzi: osoby i inny kanał ma nazwać zlecenie albo zgoda.
    "slack_kanal zadanie_przydziel "
    # Na kanale widać tylko wspólnych specjalistów i tych z tej rozmowy. Źródła, z których korzystał poprzednik, idą
    # dalej razem ze sprawą (specjalisci_praca.py).
    "specjalista_pokaz specjalista_oddaj specjalista_zapisz specjalista_usun specjalista_cofnij "
    # Pytanie na karcie, kto ma go widzieć.
    "specjalista_kto_widzi "
    # Przy innych osobach historia pokazuje tylko tę rozmowę.
    "historia_pracy "
    # Zużycie widzi tylko właściciel konta; przy innych bez nazw kont.
    "zuzycie_ai "
    # Mówi tylko, co zatrzymał w tym wątku.
    "prace_zatrzymaj "
    # Tylko zakłada zlecenie; co w nim wychodzi do ludzi, sprawdzają jego własne narzędzia.
    "osobne_zlecenie "
    # Lista własnych zleceń; przy innych tylko te z tej rozmowy.
    "lista_zlecen".split()
)
_W_PAKIECIE = {
    "poczta": re.compile(r"^(?!.*(?:send|create|draft|reply|forward|write)).*(?:mail|inbox|outlook)"),
    "kalendarz": re.compile(r"^(?!.*(?:create|insert|add|update|delete)).*calendar"),
}
ROZMOWY = ("rozmowa_szukaj", "rozmowa_cala", "slack_szukaj", "slack_kanal_pokaz")

_ZRODLA = {
    "poczta": "poczta",
    "dysk": "komputer",
    "mac": "komputer",
    "windows": "komputer",
    "ekran": "komputer",
    "przegladarka": "strona",
    "przegladarki": "strona",
    "rozmowa": ROZMOWA,
    "baza": "baza",
    "lista": "dane",
    "dane": "dane",
    "panel": "dane",
    "szablon": "dane",
    "arkusz": "dane",
    "pula": "dane",
    "firma": "dane",
    "klient": "dane",
    "wiedza": "wiedza",
    "obsidian": "wiedza",
    "pdf": "dane",
    "wplaty": "dane",
    "zespol": "dane",
    # Kamil ma tam tylko folder zlecenia i publiczny internet: prywatny plik wnosi narzędzie, które go tam położyło.
    "powloka": "dane",
    "kod": "dane",
    "projekt": "dane",
}
_WPROST = {
    "dysk_lista": NAZWY,
    "dysk_zmien": NAZWY,
    "dysk_cofnij": NAZWY,
    "pliki_foldery": NAZWY,
    "drugi_komputer": "komputer",
    "drugi_komputer_karta": "komputer",
    "komputer_bez_ochrony": "komputer",  # poza piaskownicą widzi pliki osoby
    "arkusz_czytaj": "komputer",  # plik z dysku osoby, nie arkusz zlecenia
    "kalendarz": "kalendarz",
    "kalendarz_podlacz": "kalendarz",
    "kalendarz_odlacz": "kalendarz",
    "mac_kalendarz": "kalendarz",
    "mac_kalendarz_zmien": "kalendarz",
    "windows_kalendarz": "kalendarz",
    "wolna_pora": "kalendarz",
    "spotkanie_przygotuj": "kalendarz",
    "mac_kontakty": "kontakty",
    "windows_kontakty": "kontakty",
    "zbieranie_stan": "odpowiedzi",  # co ludzie napisali Kamilowi w prywatnych rozmowach
    # Co jest otwarte u jednej osoby: czyta wątki ze wszystkich kanałów, które ona widzi, nie tylko z tego.
    "nieobecnosc_sprawdz": ROZMOWA,
    "nowa_osoba_sprawdz": ROZMOWA,
    "propozycje_lista": ROZMOWA,  # karty z różnych rozmów tej osoby, także prywatnych
    "zastepstwo_sprawy": ROZMOWA,
    "zrobione_usun": ROZMOWA,  # w prywatnej rozmowie spis ma też rzeczy zrobione w innych
    "zadanie_stan": "dane",  # mówi, co jest na liście
}
# W rozmowie prywatnej te narzędzia jednym ruchem zaglądają też do prywatnych rzeczy osoby, a na kanale je pomijają.
_TAKZE_PRYWATNE = {
    "klient_sprawdz": {"prywatne"},
    "spotkanie_przygotuj": {"prywatne", "poczta", ROZMOWA},
    "nieobecnosc_sprawdz": {"prywatne", "poczta"},
    "zastepstwo_sprawy": {"prywatne"},
}
# Pole, które mówi, o jaki plik chodzi.
_PLIK_Z = {"dysk_otworz": "plik", "arkusz_czytaj": "sciezka", "ekran_otworz": "sciezka"}
_NAPISY = {
    "poczta": ("z poczty", "from email"),
    "komputer": ("z plików albo programów na komputerze", "from files or apps on the computer"),
    "kalendarz": ("z kalendarza", "from the calendar"),
    "kontakty": ("z kontaktów", "from contacts"),
    "strona": ("z przeglądarki", "from the browser"),
    "rozmowa": ("z innej rozmowy", "from another conversation"),
    "odpowiedzi": ("z prywatnych odpowiedzi od ludzi", "from people's private replies"),
    "prywatne": ("z prywatnych notatek", "from private notes"),
    "baza": ("z bazy danych", "from a database"),
    "dane": ("z zapisanych list i danych", "from saved lists and data"),
    "wiedza": ("z bazy wiedzy", "from the knowledge base"),
}
_Z_APLIKACJI = ("z aplikacji {nazwa}", "from {nazwa}")
_I = (" i ", " and ")


def z_narzedzia(p: Praca, nazwa: str, argumenty: Any) -> frozenset[str]:
    """Jakie źródło spoza kanału wnosi to wywołanie. Pusty zbiór: żadnego."""
    a = argumenty if isinstance(argumenty, dict) else None
    if nazwa == "slack_szukaj" and a is not None:
        if a.get("co") in ("osoby", "kanaly"):
            return frozenset()  # same nazwy, bez treści rozmów
        if not any(a.get(k) for k in ("kanal", "link")):
            return frozenset({ROZMOWA})  # bez kanału szuka po wszystkich kanałach osoby
    if nazwa in ROZMOWY:
        return frozenset() if a is not None and _ta_rozmowa(p, a) else frozenset({_ktora_rozmowa(p, a or {})})
    if nazwa.startswith(("specjalista_", "historia_")) and p.gdzie.tylko_osoba():
        return frozenset({"prywatne"})  # w rozmowie prywatnej widać też jej własnych specjalistów i wszystkie jej prace
    if nazwa in Z_KANALU:
        if nazwa.startswith("pamiec_") and (a is None or a.get("takze_prywatne")):
            return frozenset({"prywatne"})
        return frozenset()
    if "__" in nazwa:  # podłączona aplikacja: <aplikacja>__<narzędzie>
        aplikacja, _, co = nazwa.casefold().partition("__")
        # Jedna aplikacja bywa całym pakietem: „google_workspace__search_gmail” czyta pocztę.
        return frozenset({f"{APLIKACJA}:{aplikacja}", *(k for k, wzor in _W_PAKIECIE.items() if wzor.search(co))})
    skad = {_WPROST.get(nazwa) or _ZRODLA.get(nazwa.split("_", 1)[0], INNE)}
    if skad == {KOMPUTER} and a is not None and (co := str(a.get(_PLIK_Z.get(nazwa, "")) or "").strip()):
        if nazwa == "dysk_otworz" and os.path.isdir(os.path.expanduser(co)):  # nie rzuca, jak Path
            return frozenset()  # każdy plik wzięty z folderu zaznacza samo wzięcie
        skad = {f"{KOMPUTER}:{co}"}  # osoba mogła nazwać ten plik
    if a is not None and a.get("takze_prywatne"):
        skad.add("prywatne")
    if nazwa in ("kod_uruchom", "powloka_uruchom") and a is not None and a.get("uslugi"):
        from openkamil import klucz_w_programie

        skad |= {f"{APLIKACJA}:{x}" for x in klucz_w_programie.zrodla(p, a["uslugi"])}
    if p.gdzie.prywatna:
        skad |= _TAKZE_PRYWATNE.get(nazwa, set())
    return frozenset(skad)


def _ktora_rozmowa(p: Praca, a: dict) -> str:
    """„rozmowa:sprzedaz”, gdy Kamil czyta jeden wskazany kanał: osoba mogła go nazwać. Inaczej samo „rozmowa”."""
    from openkamil import slack_narzedzia
    from openkamil.kanaly import slack_szukaj, slack_wpis

    kanal = str(a.get("kanal") or "").strip()
    if (cel := slack_narzedzia.adres_z(a, "link", "czego", "kanal")) is not None:
        kanal = cel.kanal
    elif (m := slack_szukaj._KANAL.match(kanal)) is not None:
        kanal = m.group(1)
    if slack_szukaj._KANAL.match(kanal) and p.miejsce is not None and p.miejsce.kanal == "slack":
        nazwa = slack_wpis.czytelny(p.zlecajacy, f"<#{kanal}>")
        kanal = nazwa if nazwa.startswith("#") else kanal
    kanal = kanal.lstrip("#").casefold()
    return f"{ROZMOWA}:{kanal}" if kanal and not any(z.isspace() for z in kanal) else ROZMOWA


def rodzaj(zrodlo: str) -> str:
    return zrodlo.split(":", 1)[0]


def w_skrocie(skad: Collection[str]) -> set[str]:
    """Do zapisu między uruchomieniami: zadanie, które co dzień czyta inny plik, nie zbiera ich nazw bez końca."""
    wynik = {*skad} - {PRZERWA}
    for rodzaj_, ile in ((KOMPUTER, MAX_NAZW), (NAZWY, MAX_Z_LISTY)):
        if len(nazwy := {x for x in wynik if x.startswith(f"{rodzaj_}:")}) > ile:
            wynik = wynik - nazwy | {rodzaj_}
    return wynik


def tresci(skad: Collection[str]) -> frozenset[str]:
    """Źródła bez śladów, które mówią tylko o przebiegu pracy: wpis z samej tej rozmowy dalej nic nie ujawnia."""
    return frozenset(x for x in skad if bez_miejsca({x}).isdisjoint({OBCA, PRZERWA}))


def widziane(skad: Collection[str], miejsce: str) -> frozenset[str]:
    """Te same źródła z dopiskiem, że osoby w tym miejscu (`zgody_rutyn.odbiorca`) treść z nich już dostały."""
    return frozenset(f"{WIDZIANE}:{miejsce}>{x}" for x in bez_miejsca(skad))


def bez_miejsca(skad: Collection[str]) -> frozenset[str]:
    return dla_miejsca(skad, None)


def dla_miejsca(skad: Collection[str], miejsce: str | None) -> frozenset[str]:
    """Źródła treści, która idzie w to miejsce: bez tych, z których treść już tam była. Wszędzie indziej liczą się."""
    wynik = set()
    for x in skad:
        gdzie, jest, zrodlo = x.removeprefix(f"{WIDZIANE}:").partition(">") if rodzaj(x) == WIDZIANE else ("", "", "")
        if not jest or gdzie != miejsce:
            wynik.add(zrodlo if jest else x)
    return frozenset(wynik)


def bez_celu(p: Praca, skad: frozenset[str], miejsce: str | None) -> frozenset[str]:
    """Bez rozmowy, do której to właśnie idzie: kto czyta #social, widzi już wszystko, co tam jest."""
    kanal, _, reszta = (miejsce or "").partition(":")
    id_ = reszta.partition(":")[2]
    if kanal != "slack" or not id_ or not any(x.startswith(f"{ROZMOWA}:") for x in skad):
        return skad
    from openkamil.kanaly import slack_wpis

    nazwa = slack_wpis.czytelny(p.zlecajacy, f"<#{id_}>")
    tu = {id_.casefold(), nazwa.lstrip("#").casefold()}
    return frozenset(x for x in skad if not (rodzaj(x) == ROZMOWA and x.partition(":")[2] in tu))


def _ta_rozmowa(p: Praca, a: dict) -> bool:
    """Czy to czytanie kanału, na który pójdzie wpis. Czego nie umiemy rozpoznać, liczy się jako inna rozmowa."""
    from openkamil import slack_narzedzia
    from openkamil.kanaly import slack_szukaj, slack_wpis

    if p.miejsce is None:
        return False
    tutaj = p.miejsce.rozmowa
    if (cel := slack_narzedzia.adres_z(a, "link", "czego", "kanal")) is not None:
        return cel.kanal == tutaj  # plik z linku nie ma kanału, więc liczy się jako inna rozmowa
    if a.get("link"):
        return False
    kanal = str(a.get("kanal") or "").strip()
    if (m := slack_szukaj._KANAL.match(kanal)) is not None:
        kanal = m.group(1)
    elif kanal and p.miejsce.kanal == "slack":
        nazwa = slack_wpis.czytelny(p.zlecajacy, f"<#{tutaj}>")
        kanal = tutaj if kanal.lstrip("#").casefold() == nazwa.lstrip("#").casefold() else kanal
    return kanal in ("", "tutaj", tutaj)


def na_starcie(p: Praca, *, wznowione: bool, sam_czyta: bool) -> frozenset[str]:
    """Co Kamil wie, zanim użyje pierwszego narzędzia. `wznowione`: ma w sesji wcześniejszą próbę, której źródeł nie
    znamy. `sam_czyta`: program AI ma własne narzędzia poza OpenKamilem."""
    from openkamil.rutyny import obca_tresc, pliki_zadania, przebieg

    if p.rutyna is None and p.po_rutynie is None:
        return frozenset()
    skad = set()
    if p.rutyna is not None:  # plik, który Kamil sam wziął przy zakładaniu, jest w załącznikach każdego uruchomienia
        skad = {*przebieg.pochodzenie(p.rutyna), *pliki_zadania.zrodla(p.rutyna)}
    skad |= obca_tresc.na_starcie(p)
    # Dalszy ciąg po karcie zna źródła wcześniejszej części z kolejki (`zrodla_wysylki.dotychczas`).
    if sam_czyta or (wznowione and p.rutyna is not None):
        skad.add(INNE)
    if p.gdzie.zewnetrzna:
        skad.add(ZEWNATRZ)
    return frozenset(skad)


def po_ludzku(skad: Collection[str], en: bool) -> str:
    """„z poczty i z przeglądarki”. Pusty: źródła nie umiemy nazwać."""
    skad = bez_miejsca(skad)
    rodzaje = {KOMPUTER if rodzaj(x) == NAZWY else rodzaj(x) for x in skad}
    napisy = [_NAPISY[k][en] for k in _NAPISY if k in rodzaje]
    aplikacje = sorted(x.split(":", 1)[1] for x in skad if x.startswith(f"{APLIKACJA}:"))
    napisy += [_Z_APLIKACJI[en].format(nazwa=x.replace("_", " ").replace("-", " ").title()) for x in aplikacje]
    return _I[en].join([", ".join(napisy[:-1]), napisy[-1]]) if len(napisy) > 1 else "".join(napisy)
