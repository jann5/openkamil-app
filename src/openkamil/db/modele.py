"""Modele danych serwera zespołu. Tabele dochodzą razem z funkcjami (zadania, zgody, dziennik)."""

from datetime import UTC, datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Index, Integer, LargeBinary, String, Text, false, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Baza(DeclarativeBase):
    pass


class Meta(Baza):
    """Wersja schematu i znacznik instalacji. Pierwsza tabela, żeby migracje miały co sprawdzać."""

    __tablename__ = "meta"

    klucz: Mapped[str] = mapped_column(String(64), primary_key=True)
    wartosc: Mapped[str] = mapped_column(String(512))
    zmieniono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class ZdarzenieRozmowy(Baza):
    """Dziennik wątku tylko do dopisywania. Edycja i usunięcie to nowe wiersze, nie nadpisanie.

    To surowy zapis w rozumieniu MVP_TECH.md, punkt 4a: wygasa według ustawień zespołu (pamięć .md nie wygasa).
    """

    __tablename__ = "zdarzenia_rozmowy"
    __table_args__ = (
        Index("ix_zdarzenia_watek", "kanal", "zespol", "rozmowa", "watek", "id"),
        Index("ix_zdarzenia_wiadomosc", "kanal", "zespol", "rozmowa", "wiadomosc"),
        # Komunikatory ponawiają zdarzenia; ta sama wiadomość trafia do dziennika raz.
        Index(
            "uq_zdarzenia_nowa_wiadomosc",
            "kanal",
            "zespol",
            "rozmowa",
            "wiadomosc",
            unique=True,
            postgresql_where=text("rodzaj = 'wiadomosc'"),
            sqlite_where=text("rodzaj = 'wiadomosc'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    kanal: Mapped[str] = mapped_column(String(16))
    zespol: Mapped[str] = mapped_column(String(64))
    rozmowa: Mapped[str] = mapped_column(String(255))
    watek: Mapped[str] = mapped_column(String(64))
    wiadomosc: Mapped[str] = mapped_column(String(64))
    rodzaj: Mapped[str] = mapped_column(String(24))
    autor: Mapped[str | None] = mapped_column(String(255))
    tekst: Mapped[str | None] = mapped_column(Text)
    reakcja: Mapped[str | None] = mapped_column(String(64))
    od_kamila: Mapped[bool] = mapped_column(Boolean, default=False)
    zapisano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class ProwadzonyWatek(Baza):
    """Wątek, w którym Kamil pracuje, i osoba, która go o to poprosiła."""

    __tablename__ = "prowadzone_watki"

    kanal: Mapped[str] = mapped_column(String(16), primary_key=True)
    zespol: Mapped[str] = mapped_column(String(64), primary_key=True)
    rozmowa: Mapped[str] = mapped_column(String(255), primary_key=True)
    watek: Mapped[str] = mapped_column(String(64), primary_key=True)
    zlecajacy: Mapped[str] = mapped_column(String(255))
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    # Zamknięta rozmowa (kanał prywatny, rozmowa kilku osób): wiedza z wątku tylko dla osób z tej rozmowy.
    zamkniety: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class Fakt(Baza):
    """Pamięć Kamila: jeden trwały fakt o osobie albo o zespole („faktury wysyłamy do Oli”).

    `zakres` to "osoba" albo "zespol"; `klucz` mówi czyja: "wlasciciel", "slack:T1:U1", "slack:T1" albo "*" (wspólna dla
    całej instalacji, gdy fakt zapisano w aplikacji, bez zespołu). Pamięć nie wygasa razem z dziennikiem rozmów.
    """

    __tablename__ = "pamiec"
    __table_args__ = (
        Index("ix_pamiec_zakres", "zakres", "klucz"),
        Index("ix_pamiec_temat", "zakres", "klucz", "temat"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    zakres: Mapped[str] = mapped_column(String(16))
    klucz: Mapped[str] = mapped_column(String(160))
    tekst: Mapped[str] = mapped_column(Text)
    autor: Mapped[str | None] = mapped_column(String(160))  # kto o tym powiedział (osoba ze zlecenia)
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    zmieniono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    # Od migracji 0006 (pamięć firmy): rodzaj, stan, temat sprzeczności i ustalenia („kto, co, do kiedy”).
    # zakres "ograniczony": fakt zespołu widoczny tylko dla osób z `pamiec_dostep`.
    rodzaj: Mapped[str] = mapped_column(String(16), default="fakt", server_default="fakt")
    stan: Mapped[str] = mapped_column(String(16), default="aktualny", server_default="aktualny")
    temat: Mapped[str | None] = mapped_column(String(160))
    zastapiony_przez: Mapped[int | None] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))
    kto_obiecal: Mapped[str | None] = mapped_column(String(160))
    termin: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    zrobione: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))


class Procedura(Baza):
    """Procedura zespołu: jak Kamil robi powtarzalną rzecz („raport tygodniowy”, „odpowiedź na reklamację”).

    Każda zmiana zostawia poprzednią wersję w `procedury_wersje`, więc da się ją przywrócić.
    """

    __tablename__ = "procedury"
    __table_args__ = (Index("uq_procedury_nazwa", "zakres", "klucz", "nazwa", unique=True),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    zakres: Mapped[str] = mapped_column(String(16))
    klucz: Mapped[str] = mapped_column(String(160))
    nazwa: Mapped[str] = mapped_column(String(80))
    opis: Mapped[str] = mapped_column(String(300))
    tresc: Mapped[str] = mapped_column(Text)
    wersja: Mapped[int] = mapped_column(Integer, default=1)
    zmieniono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    # Pliki i skrypty umiejętności: JSON {ścieżka: [sha256, rozmiar]}; treść w `procedury_pliki`.
    pliki: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")


class PlikProcedury(Baza):
    """Treść pliku umiejętności. Ta sama treść w kilku wersjach leży raz; wersje wskazują ją po sha256."""

    __tablename__ = "procedury_pliki"
    __table_args__ = (Index("uq_procedury_pliki", "procedura", "sha256", unique=True),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    procedura: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))
    sha256: Mapped[str] = mapped_column(String(64))
    dane: Mapped[bytes] = mapped_column(LargeBinary)


class WersjaProcedury(Baza):
    """Poprzednie wersje procedury (tylko dopisywanie)."""

    __tablename__ = "procedury_wersje"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    procedura: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), index=True)
    wersja: Mapped[int] = mapped_column(Integer)
    opis: Mapped[str] = mapped_column(String(300))
    tresc: Mapped[str] = mapped_column(Text)
    powod: Mapped[str | None] = mapped_column(String(300))  # dlaczego zmieniono (z poprawki człowieka)
    autor: Mapped[str | None] = mapped_column(String(160))
    zapisano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    pliki: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")


class Lista(Baza):
    """Lista, którą Kamil prowadzi na stałe (reklamacje, zapisy, urządzenia): listy.py.

    `zakres`: "zespol", "osoba" albo "rozmowa" (lista z zamkniętej rozmowy, widoczna tylko w niej).
    """

    __tablename__ = "listy"
    __table_args__ = (Index("ix_listy_zakres", "zakres", "klucz"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    zakres: Mapped[str] = mapped_column(String(16))
    klucz: Mapped[str] = mapped_column(String(400))
    nazwa: Mapped[str] = mapped_column(String(80))
    opis: Mapped[str] = mapped_column(String(500), default="")
    kolumny: Mapped[str] = mapped_column(Text)  # JSON: [{"nazwa", "typ", "opcje"}]
    klucz_wiersza: Mapped[str] = mapped_column(Text, default="[]")  # JSON: kolumny, po których poznać ten sam wiersz
    nastepny: Mapped[int] = mapped_column(Integer, default=1)  # numer następnego wiersza; numery nie wracają
    autor: Mapped[str | None] = mapped_column(String(160))
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    zmieniono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    usunieta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WierszListy(Baza):
    __tablename__ = "listy_wiersze"
    __table_args__ = (Index("uq_listy_wiersze", "lista", "nr", unique=True),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    lista: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))
    nr: Mapped[int] = mapped_column(Integer)
    dane: Mapped[str] = mapped_column(Text)  # JSON: {kolumna: wartość}; liczby jako tekst, bez zaokrągleń
    autor: Mapped[str | None] = mapped_column(String(160))
    dodano: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    zmieniono: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ZmianaListy(Baza):
    """Stan sprzed zmiany (tylko to, co się zmieniło), do cofnięcia. Cofnięta zmiana znika z tej tabeli."""

    __tablename__ = "listy_zmiany"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    lista: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), index=True)
    autor: Mapped[str | None] = mapped_column(String(160))
    kiedy: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    opis: Mapped[str] = mapped_column(String(300))
    przed: Mapped[str] = mapped_column(Text)


class Panel(Baza):
    """Panel: liczby, wykresy i tabele z list i baz, które same się odświeżają (panele.py).

    `zakres`: "osoba" albo "zespol". `zespol`: czyje wspólne listy widzi panel osoby (None: aplikacja, wszystkie).
    `tresc` to JSON z kafelkami, a `wyniki` ostatni udany odczyt każdego kafelka i powód, gdy kolejny się nie udał."""

    __tablename__ = "panele"
    __table_args__ = (Index("ix_panele_zakres", "zakres", "klucz"), Index("ix_panele_nastepna", "nastepna"))

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    zakres: Mapped[str] = mapped_column(String(16))
    klucz: Mapped[str] = mapped_column(String(400))
    zespol: Mapped[str | None] = mapped_column(String(160))
    nazwa: Mapped[str] = mapped_column(String(80))
    tresc: Mapped[str] = mapped_column(Text)
    wyniki: Mapped[str] = mapped_column(Text, default="{}")
    autor: Mapped[str | None] = mapped_column(String(160))
    nastepna: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # kiedy program odczyta bazy (UTC)
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    zmieniono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    usuniety: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WersjaPanelu(Baza):
    """Panel sprzed zmiany, do cofnięcia. Cofnięta zmiana znika z tej tabeli."""

    __tablename__ = "panele_wersje"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    panel: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), index=True)
    autor: Mapped[str | None] = mapped_column(String(160))
    kiedy: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    opis: Mapped[str] = mapped_column(String(300))
    przed: Mapped[str] = mapped_column(Text)


class Tablica(Baza):
    """Żywa tablica: jedna wiadomość w komunikatorze, która pokazuje listę i zmienia się razem z nią (tablica.py).

    `stan`: "wysyla" (zgoda jest, numeru wiadomości jeszcze nie), "zywa", "zamknieta" (`powod` mówi dlaczego),
    "zegna" (osoba usunęła swoje dane, a wiadomość czeka na ostatnią zmianę)."""

    __tablename__ = "tablice"
    __table_args__ = (Index("ix_tablice_lista", "lista"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    kanal: Mapped[str] = mapped_column(String(16))
    zespol: Mapped[str] = mapped_column(String(64))
    rozmowa: Mapped[str] = mapped_column(String(255))
    wiadomosc: Mapped[str | None] = mapped_column(String(64))
    kto: Mapped[str] = mapped_column(String(160))  # kto ją zamówił i zgodził się na nią
    lista: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))
    tytul: Mapped[str] = mapped_column(String(150))
    wstep: Mapped[str] = mapped_column(Text, default="")
    widok: Mapped[str] = mapped_column(Text)  # JSON: kolumny ze zgody, co znaczy „zrobione”, osoba, termin, dostęp
    en: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    strefa: Mapped[str] = mapped_column(String(64))
    stan: Mapped[str] = mapped_column(String(16))
    powod: Mapped[str] = mapped_column(String(16), default="", server_default="")
    wersja: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    lista_z: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # stan listy, który widać na tablicy
    dzien: Mapped[str] = mapped_column(String(10), default="", server_default="")  # „dziś” i „po terminie” na ten dzień
    odcisk: Mapped[str] = mapped_column(String(64), default="", server_default="")
    odswiezono: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bledy: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    nastepna: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # po błędzie: kiedy spróbować znowu
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class Specjalista(Baza):
    """Członek „Zespołu Kamilów” z własną instrukcją, wiedzą i aplikacjami: specjalisci.py.

    `zakres` jak na listach: "zespol", "osoba" albo "rozmowa". `aplikacje`: null to wszystko, co ma osoba zlecająca,
    a pusta lista to praca bez aplikacji.
    """

    __tablename__ = "specjalisci"
    __table_args__ = (Index("ix_specjalisci_zakres", "zakres", "klucz"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    zakres: Mapped[str] = mapped_column(String(16))
    klucz: Mapped[str] = mapped_column(String(400))
    nazwa: Mapped[str] = mapped_column(String(40))
    rola: Mapped[str] = mapped_column(String(200), default="")
    instrukcja: Mapped[str] = mapped_column(Text, default="")
    umiejetnosci: Mapped[str] = mapped_column(Text, default="[]")  # JSON: nazwy umiejętności, po które sięga pierwsze
    wiedza: Mapped[str] = mapped_column(Text, default="[]")  # JSON: krótkie zdania
    aplikacje: Mapped[str | None] = mapped_column(Text)  # JSON: grupy narzędzi albo null
    ikona: Mapped[str | None] = mapped_column(String(40))  # klucz z ikony_specjalistow.py; null: dobrana do roli
    autor: Mapped[str | None] = mapped_column(String(160))
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    zmieniono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    usuniety: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ZmianaSpecjalisty(Baza):
    """Stan sprzed zmiany, do cofnięcia. Cofnięta zmiana znika z tej tabeli."""

    __tablename__ = "specjalisci_zmiany"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    specjalista: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), index=True)
    autor: Mapped[str | None] = mapped_column(String(160))
    kiedy: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    opis: Mapped[str] = mapped_column(String(300))
    przed: Mapped[str] = mapped_column(Text)


class SpecjalistaWatku(Baza):
    """Kto prowadzi wątek. Brak wiersza: Kamil bez specjalizacji."""

    __tablename__ = "specjalisci_watki"
    __table_args__ = (Index("uq_specjalisci_watki", "klucz", unique=True),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    klucz: Mapped[str] = mapped_column(String(400))
    specjalista: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))
    kiedy: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class Zbieranie(Baza):
    """Pytanie zadawane kilku osobom na raz albo stale (zbieranie.py). Wszystko poniżej człowiek widział na karcie zgody,
    więc wiersza się nie zmienia: nowa osoba albo treść to nowe zbieranie i nowa zgoda."""

    __tablename__ = "zbierania"
    __table_args__ = (Index("ix_zbierania_rutyna", "rutyna"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    rutyna: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))  # zegar tego zbierania
    kto: Mapped[str] = mapped_column(String(160))  # kto zatwierdził: "slack:T1:U1"
    pyta: Mapped[str] = mapped_column(String(160))  # w czyim imieniu pytamy (osoba zlecająca, zwykle ta sama)
    kanal: Mapped[str] = mapped_column(String(16))
    zespol: Mapped[str] = mapped_column(String(64))
    pytanie: Mapped[str] = mapped_column(Text)
    opcje: Mapped[str] = mapped_column(Text, default="[]")  # JSON: gotowe odpowiedzi do kliknięcia
    osoby: Mapped[str] = mapped_column(Text)  # JSON: [{"id", "imie"}]
    minuty: Mapped[int] = mapped_column(Integer)  # ile trwa jedna runda
    przypomnien: Mapped[int] = mapped_column(Integer, default=0)
    cel: Mapped[str] = mapped_column(Text)  # JSON: {"rozmowa", "watek", "nazwa"}; pusta rozmowa: prywatnie do `pyta`
    en: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # następna runda; None: już żadna
    odwolane: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class RundaZbierania(Baza):
    """Jedno zadanie pytania wszystkim osobom. `wynik`: "" (zbiera), "wysyla" (podsumowanie w drodze), "wyslane"."""

    __tablename__ = "zbierania_rundy"
    __table_args__ = (Index("ix_zbierania_rundy", "zbieranie"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    zbieranie: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))
    poczatek: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    termin: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    zamknieta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wynik: Mapped[str] = mapped_column(String(16), default="", server_default="")
    decyzje: Mapped[str] = mapped_column(Text, default="", server_default="")  # co wymaga decyzji, ze słów osób
    gdzie: Mapped[str | None] = mapped_column(String(255))  # rozmowa z podsumowaniem
    watek: Mapped[str | None] = mapped_column(String(64))  # wątek, gdy podsumowanie idzie do wątku
    wiadomosc: Mapped[str | None] = mapped_column(String(64))


class OdpowiedzZbierania(Baza):
    """Jedna osoba w jednej rundzie. `stan`: nowa, pytam (wiadomość w drodze), czeka, odpowiedz, odmowa, nie_doszlo."""

    __tablename__ = "zbierania_odpowiedzi"
    __table_args__ = (
        Index("uq_zbierania_odpowiedzi", "runda", "osoba", unique=True),
        Index("ix_zbierania_odpowiedzi_osoba", "zespol", "osoba"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    runda: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))
    zespol: Mapped[str] = mapped_column(String(64))
    osoba: Mapped[str] = mapped_column(String(64))
    imie: Mapped[str] = mapped_column(String(120))
    stan: Mapped[str] = mapped_column(String(16), default="nowa")
    rozmowa: Mapped[str | None] = mapped_column(String(64))  # rozmowa prywatna z tą osobą
    wiadomosc: Mapped[str | None] = mapped_column(String(64))  # pytanie; odpowiedzi w jego wątku
    wybor: Mapped[str | None] = mapped_column(String(80))  # kliknięta opcja
    slowa: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")  # JSON: [[numer wiadomości, tekst]]
    kiedy: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    powod: Mapped[str | None] = mapped_column(String(200))  # dlaczego pytanie nie doszło
    przypomniano: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cisza: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # bez przypomnień
    strefa: Mapped[str | None] = mapped_column(String(64))
    en: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class Szkic(Baza):
    """Działanie czekające na zgodę człowieka (E1): narzędzie zapisujące nie robi nic samo, zapisuje szkic.

    Wykonanie tylko po kliknięciu „Zatwierdź” przez osobę, która zleciła, i dokładnie raz: zmiana stanu z "czeka" na
    "zatwierdzony" to jeden UPDATE z warunkiem na stan. Stany: czeka, zatwierdzony, odrzucony, wykonany, blad.
    """

    __tablename__ = "szkice"
    __table_args__ = (Index("ix_szkice_kto_stan", "kto", "stan"), Index("ix_szkice_osoba_stan", "osoba", "stan"))

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    kto: Mapped[str] = mapped_column(String(160))  # kto zlecił: "slack:T1:U1" albo "wlasciciel" (aplikacja)
    osoba: Mapped[str] = mapped_column(String(160))  # czyja praca i pamięć (Gdzie.osoba)
    zespol: Mapped[str | None] = mapped_column(String(160))  # Gdzie.zespol
    autor: Mapped[str | None] = mapped_column(String(160))
    narzedzie: Mapped[str] = mapped_column(String(80))
    argumenty: Mapped[str] = mapped_column(Text)  # JSON
    tytul: Mapped[str] = mapped_column(String(200))
    podglad: Mapped[str] = mapped_column(Text)
    plik: Mapped[str | None] = mapped_column(String(500))
    stan: Mapped[str] = mapped_column(String(16), default="czeka")
    # Gdzie odpisać po wykonaniu (wątek w komunikatorze); w aplikacji puste.
    kanal: Mapped[str | None] = mapped_column(String(16))
    rozmowa: Mapped[str | None] = mapped_column(String(255))
    watek: Mapped[str | None] = mapped_column(String(64))
    rozstrzygnal: Mapped[str | None] = mapped_column(String(160))
    uwaga: Mapped[str | None] = mapped_column(Text)
    wynik: Mapped[str | None] = mapped_column(Text)
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    rozstrzygnieto: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ZgodaStala(Baza):
    """Zgoda stała (model zgód, zgody.py): na jeden rodzaj działania wobec wskazanych odbiorców, z wyraźnych słów
    osoby albo z przycisku. Model AI nie tworzy jej sam. Cofnięta zostaje w bazie jako historia (`cofnieto`)."""

    __tablename__ = "zgody"
    __table_args__ = (Index("ix_zgody_kto", "kto"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    kto: Mapped[str] = mapped_column(String(160))  # w czyim imieniu działa Kamil: "slack:T1:U1" albo "wlasciciel"
    zespol: Mapped[str | None] = mapped_column(String(160))
    rodzaj: Mapped[str] = mapped_column(String(40))  # "mail", "slack_wpis", "slack_dm", "arkusz", ...
    odbiorcy: Mapped[str] = mapped_column(Text)  # JSON: posortowana lista znormalizowanych odbiorców
    rutyna: Mapped[str | None] = mapped_column(String(80))  # zgoda tylko dla tej rutyny
    klasy: Mapped[str] = mapped_column(Text, default="[]")  # JSON: klasy treści dozwolone (cena, umowa, ...)
    opis: Mapped[str] = mapped_column(String(300))  # po ludzku, na ekran „Na co Kamil ma zgodę”
    zrodlo: Mapped[str] = mapped_column(String(16))  # "slowa", "przycisk", "rutyna"
    cytat: Mapped[str | None] = mapped_column(Text)  # słowa osoby, z których powstała
    udzielil: Mapped[str] = mapped_column(String(160))
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    wazna_do: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cofnieto: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cofnal: Mapped[str | None] = mapped_column(String(160))


class DecyzjaZgody(Baza):
    """Jedna decyzja „pytaj”, „nie pytaj” albo „zakaz” dla osoby, skutku i miejsca (decyzje.py). Czynna jest zawsze
    najwyżej jedna o tym samym; zakończona zostaje jako historia."""

    __tablename__ = "decyzje_zgody"
    __table_args__ = (
        Index("ix_decyzje_zgody_kto", "kto"),
        Index("ix_decyzje_zgody_zgoda", "zgoda"),
        Index(
            "uq_decyzje_zgody_czynna",
            "kto",
            "skutek",
            "miejsce",
            "zadanie",
            "temat",
            unique=True,
            postgresql_where=text("koniec IS NULL"),
            sqlite_where=text("koniec IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    kto: Mapped[str] = mapped_column(String(160))
    zespol: Mapped[str | None] = mapped_column(String(160))
    skutek: Mapped[str] = mapped_column(String(80))  # "wysylka", "zmiana", "usuwanie", …, "wszystko"
    miejsce: Mapped[str] = mapped_column(String(500))  # "slack:T1:C1", "mail:ania@firma.pl", "plik:/…", "*"
    nazwa: Mapped[str] = mapped_column(String(200), default="")  # jak pokazać miejsce człowiekowi
    zadanie: Mapped[str] = mapped_column(String(255), default="")  # puste: na stałe
    temat: Mapped[str] = mapped_column(String(200), default="")  # „o parkingu pytaj”: tylko ta treść
    decyzja: Mapped[str] = mapped_column(String(16))
    razem: Mapped[int | None] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))  # wyjątek tej decyzji
    zgoda: Mapped[int | None] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))  # dawny zapis w `zgody`
    granice: Mapped[str] = mapped_column(Text, default="{}")  # JSON: czego dawny zapis nie obejmował
    cytat: Mapped[str | None] = mapped_column(Text)
    zrodlo: Mapped[str] = mapped_column(String(16))
    udzielil: Mapped[str] = mapped_column(String(160))
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    wazna_do: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    koniec: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    zakonczyl: Mapped[str | None] = mapped_column(String(160))  # osoba albo „nr:7”, gdy zastąpiła ją nowsza decyzja
    poprzednia: Mapped[int | None] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))


class DzialanieBezPytania(Baza):
    """Dziennik: każde działanie, które Kamil zrobił bez karty, z podstawą (zgoda stała albo ocena ryzyka)."""

    __tablename__ = "dziennik_bez_pytania"
    __table_args__ = (Index("ix_dziennik_bez_pytania_kto_kiedy", "kto", "kiedy"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    kto: Mapped[str] = mapped_column(String(160))
    rodzaj: Mapped[str] = mapped_column(String(40))
    odbiorcy: Mapped[str] = mapped_column(Text)  # JSON
    tytul: Mapped[str] = mapped_column(String(200))
    powod: Mapped[str] = mapped_column(String(300))
    zgoda: Mapped[int | None] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))
    szkic: Mapped[int | None] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))
    narzedzie: Mapped[str | None] = mapped_column(String(80))
    rutyna: Mapped[str | None] = mapped_column(String(80))
    wynik: Mapped[str | None] = mapped_column(Text)
    kiedy: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class WlasnyAdres(Baza):
    """Adresy, które należą do samej osoby (jej skrzynka, mail z profilu w Slacku): wiadomość tam to „do siebie”."""

    __tablename__ = "wlasne_adresy"

    kto: Mapped[str] = mapped_column(String(160), primary_key=True)
    adres: Mapped[str] = mapped_column(String(320), primary_key=True)  # znormalizowany, np. "mail:jan@firma.pl"
    zrodlo: Mapped[str] = mapped_column(String(40))  # "skrzynka", "slack_profil", "przycisk"
    dodano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


# --- pamięć firmy (migracja 0006) ---------------------------------------------------------------------------------------
class Encja(Baza):
    """Ktoś albo coś, o czym firma wie: osoba, klient, kontrahent, projekt, dokument. Łączy fakty z różnych wątków.

    Zakres jak przy faktach: encja wspomniana tylko w rozmowie prywatnej jest prywatna tej osoby.
    `aliasy`: JSON z innymi zapisami nazwy („Hurt. Demo”, „HD”). `stan`: aktualna albo zapomniana.
    """

    __tablename__ = "encje"
    __table_args__ = (Index("ix_encje_zakres", "zakres", "klucz"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    zakres: Mapped[str] = mapped_column(String(16))
    klucz: Mapped[str] = mapped_column(String(160))
    rodzaj: Mapped[str] = mapped_column(String(16))
    nazwa: Mapped[str] = mapped_column(String(160))
    aliasy: Mapped[str] = mapped_column(Text, default="[]")
    opis: Mapped[str] = mapped_column(Text, default="")
    stan: Mapped[str] = mapped_column(String(16), default="aktualna")
    autor: Mapped[str | None] = mapped_column(String(160))
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    zmieniono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class Powiazanie(Baza):
    """Krawędź między encjami: klient ↔ projekt ↔ osoba ↔ dokument („prowadzi”, „dotyczy”, „pracuje w”)."""

    __tablename__ = "encje_powiazania"
    __table_args__ = (Index("uq_powiazania", "encja_a", "encja_b", "rodzaj", unique=True),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    encja_a: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), index=True)
    encja_b: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), index=True)
    rodzaj: Mapped[str] = mapped_column(String(40))
    autor: Mapped[str | None] = mapped_column(String(160))
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class FaktEncja(Baza):
    """Którego klienta, projektu albo osoby dotyczy fakt (wiele do wielu)."""

    __tablename__ = "pamiec_encje"

    fakt: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    encja: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, index=True)


class ZrodloFaktu(Baza):
    """Skąd Kamil wie: wątek, data i kto powiedział. Duplikat z innego wątku dopisuje tu kolejne źródło."""

    __tablename__ = "pamiec_zrodla"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    fakt: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), index=True)
    kanal: Mapped[str | None] = mapped_column(String(16))  # slack, teams, aplikacja, import
    miejsce: Mapped[str | None] = mapped_column(String(200))  # rozmowa/wątek w komunikatorze
    autor: Mapped[str | None] = mapped_column(String(160))
    opis: Mapped[str | None] = mapped_column(String(300))  # „zlecenie”, „przegląd po zleceniu”, „aplikacja”…
    zapisano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class WersjaFaktu(Baza):
    """Poprzednie stany faktu (tylko dopisywanie): każda poprawka, zastąpienie i „Zapomnij” da się cofnąć."""

    __tablename__ = "pamiec_wersje"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    fakt: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), index=True)
    tekst: Mapped[str] = mapped_column(Text)
    stan: Mapped[str] = mapped_column(String(16))
    zakres: Mapped[str] = mapped_column(String(16))
    klucz: Mapped[str] = mapped_column(String(160))
    temat: Mapped[str | None] = mapped_column(String(160))
    powod: Mapped[str | None] = mapped_column(String(300))
    autor: Mapped[str | None] = mapped_column(String(160))
    zapisano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class DostepFaktu(Baza):
    """Kto widzi fakt o zakresie „ograniczony” (oprócz autora)."""

    __tablename__ = "pamiec_dostep"

    fakt: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    osoba: Mapped[str] = mapped_column(String(160), primary_key=True, index=True)


class WpisProfilu(Baza):
    """Profil firmy (pamiec_firma.py): jedna dana firmy na wiersz (nazwa, adres, NIP, podpis, styl...).
    Zespół "*": cała instalacja (aplikacja); dane zespołu nadpisują ją w jego zleceniach."""

    __tablename__ = "firma_profil"

    zespol: Mapped[str] = mapped_column(String(160), primary_key=True)
    klucz: Mapped[str] = mapped_column(String(32), primary_key=True)
    wartosc: Mapped[str] = mapped_column(Text)
    autor: Mapped[str | None] = mapped_column(String(160))
    zmieniono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class WersjaProfilu(Baza):
    """Każda zmiana profilu firmy (tylko dopisywanie): poprzednia wartość do cofnięcia, kto i skąd zmienił."""

    __tablename__ = "firma_wersje"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    zespol: Mapped[str] = mapped_column(String(160), index=True)
    klucz: Mapped[str] = mapped_column(String(32))
    stara: Mapped[str | None] = mapped_column(Text)
    nowa: Mapped[str | None] = mapped_column(Text)
    autor: Mapped[str | None] = mapped_column(String(160))
    zrodlo: Mapped[str | None] = mapped_column(String(300))
    zapisano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class ImportCennika(Baza):
    """Jedna wersja cennika firmy (import z CSV/XLSX albo zmiana). Aktualna: najnowsza niecofnięta."""

    __tablename__ = "cennik_wersje"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    zespol: Mapped[str] = mapped_column(String(160), index=True)
    plik: Mapped[str | None] = mapped_column(String(200))
    autor: Mapped[str | None] = mapped_column(String(160))
    cofniety: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    zapisano: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class PozycjaCennika(Baza):
    __tablename__ = "cennik_pozycje"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    wersja: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), index=True)
    nazwa: Mapped[str] = mapped_column(String(300))
    jednostka: Mapped[str | None] = mapped_column(String(30))
    cena_netto: Mapped[str] = mapped_column(String(32))  # tekst dziesiętny ("4500.00"), bez błędów float
    vat: Mapped[str | None] = mapped_column(String(8))
    kod: Mapped[str | None] = mapped_column(String(60))


class ZlecenieWKolejce(Baza):
    """Trwała kolejka zleceń (kilka naraz, wznowienie po restarcie).

    Stany: czeka, pracuje, w_tle (po_tle.py), oddaje (praca skończona, odpowiedź czeka na łącze), gotowe, blad,
    przerwane, zatrzymane. `dane` to zlecenie w JSON (miejsce, kto, tekst, historia), żeby
    po restarcie dało się je podjąć jeszcze raz. `sygnal_zycia` odświeża wątek, który nad nim pracuje."""

    __tablename__ = "zlecenia"
    __table_args__ = (Index("ix_zlecenia_stan", "stan"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    stan: Mapped[str] = mapped_column(String(16), default="czeka")
    zrodlo: Mapped[str] = mapped_column(String(16), default="rozmowa")  # rozmowa, rutyna albo karta
    kanal: Mapped[str] = mapped_column(String(16))
    zespol: Mapped[str] = mapped_column(String(160))
    rozmowa: Mapped[str] = mapped_column(String(255))
    watek: Mapped[str] = mapped_column(String(64))
    wiadomosc: Mapped[str] = mapped_column(String(64))
    zlecajacy: Mapped[str] = mapped_column(String(160))
    dane: Mapped[str] = mapped_column(Text)  # JSON
    proby: Mapped[int] = mapped_column(Integer, default=0)
    blad: Mapped[str | None] = mapped_column(Text)
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    zaczeto: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sygnal_zycia: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    zakonczono: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    nie_przed: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # limit AI albo wybrana godzina
    rutyna_id: Mapped[int | None] = mapped_column(Integer)  # uruchomienie rutyny o stałej porze


class Rutyna(Baza):
    """Zadanie o stałej porze („codziennie o 9 wysyłaj mi raport na DM”).

    `pora` to JSON (rutyny.pora.Pora), `strefa` to strefa czasowa osoby. `nastepna` to najbliższe uruchomienie w UTC.
    Wynik idzie tam, gdzie rutynę założono (rozmowa prywatna albo kanał), a z `mail` mailem ze skrzynki właściciela. `warunek` to tani warunek sprawdzany bez
    modelu AI (rutyny.warunki), a `warunek_stan` jego ostatni odczyt. `bledy` liczy porażki z rzędu."""

    __tablename__ = "rutyny"
    __table_args__ = (Index("ix_rutyny_nastepna", "aktywna", "nastepna"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    nazwa: Mapped[str] = mapped_column(String(120))
    wlasciciel: Mapped[str] = mapped_column(String(160))  # osoba w komunikatorze (Slack: U…, Teams: 29:…)
    kanal: Mapped[str] = mapped_column(String(16))
    zespol: Mapped[str] = mapped_column(String(160))
    rozmowa: Mapped[str] = mapped_column(String(255))
    prywatna: Mapped[bool] = mapped_column(Boolean, default=True)
    tresc: Mapped[str] = mapped_column(Text)
    pora: Mapped[str] = mapped_column(Text)
    strefa: Mapped[str] = mapped_column(String(64))
    aktywna: Mapped[bool] = mapped_column(Boolean, default=True)
    nastepna: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ostatnio: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wynik: Mapped[str | None] = mapped_column(String(16))  # ok, blad, bez_zmian, zatrzymane
    bledy: Mapped[int] = mapped_column(Integer, default=0)
    alarm: Mapped[bool] = mapped_column(Boolean, default=False)
    warunek: Mapped[str | None] = mapped_column(Text)
    warunek_stan: Mapped[str | None] = mapped_column(Text)
    zgoda_id: Mapped[int | None] = mapped_column(Integer)
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    mail: Mapped[str | None] = mapped_column(Text)  # JSON: adresy, na które idzie wynik mailem (None: do rozmowy)
    # Jednorazowe: wątek, w którym padła prośba (przypomnienie wraca tam). `przypomnienie`: o czasie OpenKamil wysyła
    # sam tekst `tresc`, bez pracy modelu AI.
    watek: Mapped[str | None] = mapped_column(String(64))
    przypomnienie: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class WiadomoscAplikacji(Baza):
    """Wiadomość Kamila do aplikacji na tym komputerze (wynik stałego zadania, przypomnienie), gdy wynik ma przyjść
    „w aplikacji”, nie w komunikatorze. Aplikacja pokazuje ją jako zlecenie z powiadomieniem i oznacza jako odebraną.
    `watek`: zlecenie w aplikacji, w którym padła prośba (wynik trafia do niego, gdy jest jeszcze otwarte)."""

    __tablename__ = "wiadomosci_aplikacji"
    __table_args__ = (Index("ix_wiadomosci_aplikacji_odebrana", "odebrana", "id"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    watek: Mapped[str | None] = mapped_column(String(64))
    rutyna_id: Mapped[int | None] = mapped_column(Integer)
    tytul: Mapped[str | None] = mapped_column(String(200))
    tekst: Mapped[str] = mapped_column(Text)
    pliki: Mapped[str | None] = mapped_column(Text)  # JSON: ścieżki gotowych plików
    szkice: Mapped[str | None] = mapped_column(Text)  # JSON: numery szkiców do zgody (karta pod wiadomością)
    odebrana: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class WiadomoscTeams(Baza):
    """Wiadomość z Teams, którą Kamil dostał (kanał i czat grupowy przez uprawnienia RSC, rozmowa prywatna), także bez
    „@Kamil”. Bez Microsoft Graph bot nie czyta starszych wiadomości, więc to jedyna historia: kontekst wątku i
    rozmowa_szukaj po restarcie. Surowy zapis: wygasa po kilkudziesięciu dniach (kanaly/teams_historia.py)."""

    __tablename__ = "teams_wiadomosci"
    __table_args__ = (
        Index("uq_teams_wiadomosci", "rozmowa", "wiadomosc", unique=True),
        Index("ix_teams_wiadomosci_czas", "rozmowa", "czas"),
        Index("ix_teams_wiadomosci_autor", "zespol", "autor"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    zespol: Mapped[str] = mapped_column(String(64))  # tenant
    rozmowa: Mapped[str] = mapped_column(String(255))  # kanał bez ;messageid, czat grupowy albo rozmowa prywatna
    watek: Mapped[str] = mapped_column(String(64))  # post kanału; w czacie i rozmowie prywatnej sama wiadomość
    wiadomosc: Mapped[str] = mapped_column(String(64))
    autor: Mapped[str] = mapped_column(String(255))
    imie: Mapped[str | None] = mapped_column(String(80))
    tekst: Mapped[str] = mapped_column(Text, default="")
    pliki: Mapped[str | None] = mapped_column(Text)  # JSON: nazwy plików (bez adresów)
    edytowana: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    usunieta: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    czas: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class MiejsceTeams(Baza):
    """Rozmowa w Teams, z której Kamil dostał wiadomość: nazwa do szukania i pisania („Sprzedaż › Ogólny”)."""

    __tablename__ = "teams_miejsca"

    rozmowa: Mapped[str] = mapped_column(String(255), primary_key=True)
    zespol: Mapped[str] = mapped_column(String(64))
    rodzaj: Mapped[str] = mapped_column(String(16))  # channel, groupChat, personal
    nazwa: Mapped[str | None] = mapped_column(String(200))
    ostatnio: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class RozmowaAplikacji(Baza):
    """Rozmowa w oknie aplikacji na tym komputerze (wątek z listy po lewej) z całą treścią, żeby przetrwała zamknięcie
    okna, restart i aktualizację aplikacji. `dane`: wątek w JSON-ie aplikacji (tytuł, wiadomości, projekt, przypięcie).
    Kolejność na liście: najnowsze na górze (`utworzono`)."""

    __tablename__ = "rozmowy_aplikacji"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dane: Mapped[str] = mapped_column(Text)
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    zmieniono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class SlowaRozmowy(Baza):
    """Trwały znak przy wiadomości z okna i telefonu: co w niej napisał człowiek (slowa_rozmow.py). Wiersz `podpowiedz`
    to zdanie ułożone przez Kamila, które można tu kliknąć. Wiadomość bez znaku nie jest zgodą."""

    __tablename__ = "slowa_rozmow"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    rozmowa: Mapped[str] = mapped_column(String(200), index=True)
    rodzaj: Mapped[str] = mapped_column(String(16))  # wiadomosc, podpowiedz
    wiadomosc: Mapped[int | None] = mapped_column(BigInteger().with_variant(Integer, "sqlite"))  # numer w rozmowie
    odcisk: Mapped[str] = mapped_column(String(64))  # sha256 całego polecenia, które dostał Kamil
    tekst: Mapped[str] = mapped_column(Text)  # słowa człowieka albo treść podpowiedzi
    utworzono: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
