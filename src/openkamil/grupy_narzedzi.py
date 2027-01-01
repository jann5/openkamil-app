"""Do której aplikacji należy każde narzędzie Kamila. Z tego korzysta zawężanie specjalistów (specjalisci.py).

Każde narzędzie stoi tu z nazwy: w grupie albo wśród wspólnych. Zgadywanie po początku nazwy przepuszczało nowe
narzędzia, np. specjalista od samej poczty czytał rozmowę ze Slacka przez `rozmowa_cala`. Nowego narzędzia, którego tu nie
ma, zawężony specjalista nie dostanie, a tests/test_grupy_narzedzi.py nie przejdzie, dopóki go tu nie dopiszesz.

Jak wybrać: narzędzie czyta z aplikacji albo coś w niej robi: jej grupa. Działa na plikach zlecenia, pamięci, listach i
stałych zadaniach albo odpowiada w tej rozmowie: DLA_KAZDEGO. Zagląda do kilku aplikacji naraz: DLA_KAZDEGO, a każde jego źródło
sprawdza `specjalisci.zrodlo_poza` (tak robi o_kliencie.uruchom_razem)."""

from __future__ import annotations

DLA_KAZDEGO = "dla_kazdego"
NIEZNANA = "nieznana"  # nie ma jej żaden specjalista, więc zawężony nie dostanie takiego narzędzia

# grupa: (jak się nazywa, inne nazwy, którymi mówi o niej człowiek)
GRUPY: dict[str, tuple[str, tuple[str, ...]]] = {
    "poczta": ("poczta", ("mail", "maile", "e-mail", "email", "gmail", "outlook", "skrzynka")),
    "kalendarz": ("kalendarz", ("calendar", "spotkania")),
    "rozmowy": (
        "wiadomości w komunikatorach",
        ("slack", "teams", "telegram", "discord", "komunikatory", "wiadomosci"),
    ),
    "dysk": ("foldery na komputerze", ("foldery", "pliki na komputerze", "finder")),
    "przegladarka": ("przeglądarka", ("strony", "chrome", "browser")),
    "komputer": ("programy na komputerze", ("mac", "ekran", "terminal", "programy")),
    "bazy": ("bazy danych", ("baza", "baza danych", "sql")),
    "notatki": ("notatki Obsidian", ("obsidian",)),
    "wiedza": ("aplikacje z wiedzą firmy", ("wiedza firmy", "notion", "google drive")),
}

NARZEDZIA: dict[str, str] = {
    "poczta": """
        poczta_czytaj poczta_podpis poczta_pokaz_wazny poczta_porzadkuj poczta_proba_reguly poczta_przeglad poczta_seria
        poczta_skrzynki poczta_styl
        poczta_szukaj poczta_wyslij poczta_zalacznik skrzynka_zgoda
    """,
    "kalendarz": """
        kalendarz kalendarz_odlacz kalendarz_podlacz mac_kalendarz mac_kalendarz_zmien spotkanie_przygotuj
        windows_kalendarz wolna_pora
    """,
    "rozmowy": """
        discord_napisz slack_napisz teams_napisz telegram_napisz wpis_popraw wpis_usun
        rozmowa_szukaj rozmowa_cala slack_szukaj slack_zareaguj ustalenia_z_rozmowy
        zbierz_odpowiedzi zbieranie_stan zbieranie_zakoncz tablica_stan tablica_wystaw tablica_zamknij
        slack_kanal slack_kanal_pokaz zadanie_przydziel zadanie_stan
        kanal_odpowiedz kanal_wiedza kanal_wiedza_wlacz
        lista_przypominaj nowa_osoba_wyslij zastepstwo_sprawy zastepstwo_przekaz
    """,
    "dysk": "dysk_cofnij dysk_lista dysk_otworz dysk_zmien",
    "przegladarka": """
        przegladarka_czekaj przegladarka_czekaj_na_czlowieka przegladarka_dolacz_plik przegladarka_hasla
        przegladarka_historia
        przegladarka_karty przegladarka_klawisz przegladarka_kliknij przegladarka_kroki przegladarka_najedz
        przegladarka_odczyt
        przegladarka_otworz przegladarka_pobierz przegladarka_pokaz_czlowiekowi przegladarka_przelacz
        przegladarka_do_pdf przegladarka_przeciagnij przegladarka_widok
        przegladarka_przewin przegladarka_wpisz przegladarka_wpisz_haslo przegladarka_wpisz_kod przegladarka_zaloguj
        przegladarka_zamknij_karte przegladarka_zatwierdz_klik przegladarka_zrzut
        przegladarki_dodaj przegladarki_lista przegladarki_usun przegladarki_wybierz przegladarki_zmien
    """,
    "komputer": """
        arkusz_czytaj drugi_komputer drugi_komputer_karta
        ekran_drzewo ekran_klawisz ekran_kliknij ekran_otworz ekran_otworz_program ekran_popros_o_zgode
        ekran_wpisz ekran_wybierz_plik ekran_zatwierdz_i_zapisz ekran_zatwierdz_krok ekran_zrzut
        ekran_kroki ekran_menu ekran_nagraj ekran_okna ekran_okno ekran_przeciagnij
        mac_kontakty mac_polecenie mac_powiadom mac_schowek
        komputer_bez_ochrony
        powloka_adresy powloka_napisz powloka_podglad powloka_uruchom powloka_zatrzymaj powloka_zezwol_adres
        windows_kontakty windows_polecenie windows_powiadom windows_schowek
    """,
    "bazy": "baza_lista baza_schemat baza_zapytanie baza_zmien",
    "notatki": "obsidian_czytaj obsidian_dopisz obsidian_szukaj obsidian_zapisz",
    "wiedza": "wiedza_czytaj wiedza_narzedzia wiedza_usun wiedza_zmien",
    # Ma je każdy specjalista.
    DLA_KAZDEGO: """
        narzedzia_opisz narzedzia_szukaj narzedzia_wywolaj popros_o_mozliwosc ustawienia_kamila ustawienia_gdzie
        plan_zadania pliki_foldery propozycje_lista
        aplikacja_odlacz aplikacja_podlacz aplikacja_testuj aplikacja_wlacz aplikacje_lista
        historia_pracy zuzycie_ai osobne_zlecenie lista_zlecen
        plik_czytaj plik_podglad plik_wyslij plik_zmien docx_dokument pdf_dokument pdf_oferta pdf_strony pdf_zamaz
        xlsx_utworz prezentacja_utworz wykres_utworz grafika_utworz zdjecia_zmien etykiety_utworz seria_dokumentow
        notatka_z_nagrania dokumenty_porownaj tabele_do_excela lektor_nagraj
        film_scena film_kadry film_zloz film_obejrzyj
        projekt_cofnij projekt_pokaz projekt_spakuj projekt_stan projekt_uruchom projekt_wpisy projekt_zatrzymaj kod_szukaj kod_zmien
        zrobione_usun
        kod_uruchom tabela_policz listy_porownaj wplaty_rozlicz waluty_przelicz trasa_uloz zrodla_sprawdz druga_opinia
        pamiec_cofnij pamiec_encja pamiec_historia pamiec_lekcja pamiec_lista pamiec_o pamiec_szukaj
        pamiec_tylko_dla_mnie pamiec_ustalenia pamiec_zapisz pamiec_zmien pamiec_zrobione
        firma_cofnij firma_profil firma_zmien cennik_importuj
        procedura_czytaj procedura_historia procedura_przywroc procedura_wczytaj procedura_wyslij procedura_zapisz
        procedura_zaproponuj procedury_lista pamiec_przypnij procedura_przelacz
        lista_cofnij lista_czytaj lista_kto_widzi lista_zaloz lista_zapisz lista_zmien dane_policz dane_zmien
        panel_cofnij panel_czytaj panel_zapisz
        szablon_wypelnij szablon_zapisz
        rutyna_bez_wiadomosci rutyna_co_w_wyniku rutyna_notatka rutyna_plik_dla_osoby rutyna_zaloz rutyna_zaproponuj
        rutyna_zmien rutyny_lista przypomnienie_ustaw przypomnienia_zaproponuj czekaj_na_odpowiedz zadanie_zrodla
        postep prace_zatrzymaj pytania_zadaj formularz_zadaj pytania_odpowiedz karta_wycofaj szkice_zatwierdz
        zadanie_zgoda zgoda_zapisz zgoda_cofnij zgody_lista konto_ai_zgoda zadanie_zgoda_karta zgoda_podpowiedz_karta polecenie_zgoda
        miejsce_zgoda
        pomocnicy_dopisz pomocnicy_wynik pomocnicy_zlec czesc_zapisz
        specjalista_cofnij specjalista_kto_widzi specjalista_oddaj specjalista_pokaz specjalista_usun specjalista_zapisz
        pula_szukaj zespol_oddaj zespol_odmow zespol_popros zespol_szukaj zespol_zlecenie
        klient_sprawdz nieobecnosc_sprawdz nowa_osoba_sprawdz
        rutyna_wpis wiedza_zapytaj
    """,
}
# rutyna_wpis: wynik stałego zadania tam, gdzie osoba je ustawiła, jak odpowiedź w wątku. Kartę tworzy program.
# wiedza_zapytaj: pytanie do osoby z zespołu z rozmowy z kimś spoza firmy; samo do żadnej aplikacji nie zagląda.

_GRUPA = {n: g for g, nazwy in NARZEDZIA.items() for n in nazwy.split()}


def grupa(narzedzie: str) -> str:
    """Grupa z GRUPY, numer podłączonej aplikacji, DLA_KAZDEGO albo NIEZNANA."""
    from openkamil.aplikacje.narzedzia_aplikacji import SEP

    if SEP in narzedzie:
        return narzedzie.split(SEP, 1)[0]
    return _GRUPA.get(narzedzie, NIEZNANA)
