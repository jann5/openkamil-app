-- Baza OpenKamil z dawnej wersji (0006) i to, co dopisywały do niej następne. Wszystko jest zmyślone.
-- Pierwszy odcinek to zrzut całej bazy: tabele założyły migracje 0001-0006, a wiersze są stąd, z czasu każdej z nich.
-- Dalej są same wiersze: odcinek „-- wersja N” wchodzi po migracji N, bo dopiero ona zna te tabele i kolumny.
-- Nowa migracja, która zakłada tabelę albo kolumnę, dostaje tu swój odcinek (pilnuje tego test_stara_baza.py).

-- wersja 0006
CREATE TABLE alembic_version (
	version_num VARCHAR(32) NOT NULL, 
	CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);
INSERT INTO "alembic_version" VALUES('0006');
CREATE TABLE dziennik_bez_pytania (
	id INTEGER NOT NULL, 
	kto VARCHAR(160) NOT NULL, 
	rodzaj VARCHAR(40) NOT NULL, 
	odbiorcy TEXT NOT NULL, 
	tytul VARCHAR(200) NOT NULL, 
	powod VARCHAR(300) NOT NULL, 
	zgoda INTEGER, 
	szkic INTEGER, 
	narzedzie VARCHAR(80), 
	rutyna VARCHAR(80), 
	wynik TEXT, 
	kiedy DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
INSERT INTO "dziennik_bez_pytania" VALUES(1,'slack:T1:UANIA','mail','["biuro@zielony-dom.example"]','Raport za listopad','stała zgoda',1,1,'plik_dopisz',NULL,'wysłano','2026-12-11 10:00:00.000000');
CREATE TABLE encje (
	id INTEGER NOT NULL, 
	zakres VARCHAR(16) NOT NULL, 
	klucz VARCHAR(160) NOT NULL, 
	rodzaj VARCHAR(16) NOT NULL, 
	nazwa VARCHAR(160) NOT NULL, 
	aliasy TEXT NOT NULL, 
	opis TEXT NOT NULL, 
	stan VARCHAR(16) NOT NULL, 
	autor VARCHAR(160), 
	utworzono DATETIME NOT NULL, 
	zmieniono DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
INSERT INTO "encje" VALUES(1,'zespol','slack:T1','firma','Zielony Dom','["ZD"]','klient','aktualny','UANIA','2026-12-11 09:15:00.250000','2026-12-11 10:00:00.000000');
INSERT INTO "encje" VALUES(2,'zespol','slack:T1','osoba','Ola','[]','','aktualny',NULL,'2026-12-11 09:15:00.250000','2026-12-11 09:15:00.250000');
CREATE TABLE encje_powiazania (
	id INTEGER NOT NULL, 
	encja_a INTEGER NOT NULL, 
	encja_b INTEGER NOT NULL, 
	rodzaj VARCHAR(40) NOT NULL, 
	autor VARCHAR(160), 
	utworzono DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
INSERT INTO "encje_powiazania" VALUES(1,2,1,'opiekun','UANIA','2026-12-11 09:15:00.250000');
CREATE TABLE meta (
	klucz VARCHAR(64) NOT NULL, 
	wartosc VARCHAR(512) NOT NULL, 
	zmieniono DATETIME NOT NULL, 
	PRIMARY KEY (klucz)
);
INSERT INTO "meta" VALUES('proba_starej_bazy','Żółta łódź; ''cudzysłów''','2026-12-11 09:15:00.250000');
CREATE TABLE "pamiec" (
	id INTEGER NOT NULL, 
	zakres VARCHAR(16) NOT NULL, 
	klucz VARCHAR(160) NOT NULL, 
	tekst TEXT NOT NULL, 
	autor VARCHAR(160), 
	utworzono DATETIME NOT NULL, 
	zmieniono DATETIME NOT NULL, 
	rodzaj VARCHAR(16) DEFAULT 'fakt' NOT NULL, 
	stan VARCHAR(16) DEFAULT 'aktualny' NOT NULL, 
	temat VARCHAR(160), 
	zastapiony_przez INTEGER, 
	kto_obiecal VARCHAR(160), 
	termin DATETIME, 
	zrobione BOOLEAN DEFAULT 0 NOT NULL, 
	PRIMARY KEY (id)
);
INSERT INTO "pamiec" VALUES(1,'zespol','slack:T1','Klient Zielony Dom płaci w 14 dni','UANIA','2026-12-11 09:15:00.250000','2026-12-11 10:00:00.000000','fakt','aktualny',NULL,NULL,NULL,NULL,0);
INSERT INTO "pamiec" VALUES(2,'osoba','slack:T1:UANIA','Ania woli krótkie odpowiedzi',NULL,'2026-12-11 09:15:00.250000','2026-12-11 09:15:00.250000','fakt','aktualny',NULL,NULL,NULL,NULL,0);
INSERT INTO "pamiec" VALUES(3,'zespol','slack:T1','Ola wyśle umowę do piątku','UOLA','2026-12-11 09:15:00.250000','2026-12-11 10:00:00.000000','ustalenie','aktualny','umowa',NULL,'UOLA','2026-12-11 10:00:00.000000',1);
CREATE TABLE pamiec_dostep (
	fakt INTEGER NOT NULL, 
	osoba VARCHAR(160) NOT NULL, 
	PRIMARY KEY (fakt, osoba)
);
INSERT INTO "pamiec_dostep" VALUES(2,'slack:T1:UANIA');
CREATE TABLE pamiec_encje (
	fakt INTEGER NOT NULL, 
	encja INTEGER NOT NULL, 
	PRIMARY KEY (fakt, encja)
);
INSERT INTO "pamiec_encje" VALUES(1,1);
CREATE TABLE pamiec_wersje (
	id INTEGER NOT NULL, 
	fakt INTEGER NOT NULL, 
	tekst TEXT NOT NULL, 
	stan VARCHAR(16) NOT NULL, 
	zakres VARCHAR(16) NOT NULL, 
	klucz VARCHAR(160) NOT NULL, 
	temat VARCHAR(160), 
	powod VARCHAR(300), 
	autor VARCHAR(160), 
	zapisano DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
INSERT INTO "pamiec_wersje" VALUES(1,1,'Klient Zielony Dom płaci w 7 dni','aktualny','zespol','slack:T1',NULL,'poprawka','UANIA','2026-12-11 09:15:00.250000');
CREATE TABLE pamiec_zrodla (
	id INTEGER NOT NULL, 
	fakt INTEGER NOT NULL, 
	kanal VARCHAR(16), 
	miejsce VARCHAR(200), 
	autor VARCHAR(160), 
	opis VARCHAR(300), 
	zapisano DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
INSERT INTO "pamiec_zrodla" VALUES(1,1,'slack','C1/100.1','UANIA','rozmowa','2026-12-11 09:15:00.250000');
CREATE TABLE procedury (
	id INTEGER NOT NULL, 
	zakres VARCHAR(16) NOT NULL, 
	klucz VARCHAR(160) NOT NULL, 
	nazwa VARCHAR(80) NOT NULL, 
	opis VARCHAR(300) NOT NULL, 
	tresc TEXT NOT NULL, 
	wersja INTEGER NOT NULL, 
	zmieniono DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
INSERT INTO "procedury" VALUES(1,'zespol','slack:T1','Raport tygodniowy','raport z faktur','Krok 1: zbierz faktury.
Krok 2: policz.',2,'2026-12-11 10:00:00.000000');
CREATE TABLE procedury_wersje (
	id INTEGER NOT NULL, 
	procedura INTEGER NOT NULL, 
	wersja INTEGER NOT NULL, 
	opis VARCHAR(300) NOT NULL, 
	tresc TEXT NOT NULL, 
	powod VARCHAR(300), 
	autor VARCHAR(160), 
	zapisano DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
INSERT INTO "procedury_wersje" VALUES(1,1,1,'raport','Krok 1: zbierz faktury.','doszło liczenie','UANIA','2026-12-11 09:15:00.250000');
CREATE TABLE prowadzone_watki (
	kanal VARCHAR(16) NOT NULL, 
	zespol VARCHAR(64) NOT NULL, 
	rozmowa VARCHAR(64) NOT NULL, 
	watek VARCHAR(64) NOT NULL, 
	zlecajacy VARCHAR(64) NOT NULL, 
	utworzono DATETIME NOT NULL, 
	PRIMARY KEY (kanal, zespol, rozmowa, watek)
);
INSERT INTO "prowadzone_watki" VALUES('slack','T1','C1','100.1','UANIA','2026-12-11 09:15:00.250000');
CREATE TABLE szkice (
	id INTEGER NOT NULL, 
	kto VARCHAR(160) NOT NULL, 
	osoba VARCHAR(160) NOT NULL, 
	zespol VARCHAR(160), 
	autor VARCHAR(160), 
	narzedzie VARCHAR(80) NOT NULL, 
	argumenty TEXT NOT NULL, 
	tytul VARCHAR(200) NOT NULL, 
	podglad TEXT NOT NULL, 
	plik VARCHAR(500), 
	stan VARCHAR(16) NOT NULL, 
	kanal VARCHAR(16), 
	rozmowa VARCHAR(64), 
	watek VARCHAR(64), 
	rozstrzygnal VARCHAR(160), 
	uwaga TEXT, 
	wynik TEXT, 
	utworzono DATETIME NOT NULL, 
	rozstrzygnieto DATETIME, 
	PRIMARY KEY (id)
);
INSERT INTO "szkice" VALUES(1,'slack:T1:UANIA','wlasciciel','slack:T1','UANIA','plik_dopisz','{"plik": "proba.txt", "linia": "pierwsza"}','Dopisać linię do pliku proba.txt','pierwsza',NULL,'wykonany','slack','C1','100.1','slack:T1:UANIA',NULL,'Dopisano.','2026-12-11 09:15:00.250000','2026-12-11 10:00:00.000000');
CREATE TABLE wlasne_adresy (
	kto VARCHAR(160) NOT NULL, 
	adres VARCHAR(320) NOT NULL, 
	zrodlo VARCHAR(40) NOT NULL, 
	dodano DATETIME NOT NULL, 
	PRIMARY KEY (kto, adres)
);
INSERT INTO "wlasne_adresy" VALUES('slack:T1:UANIA','ania@firma.example','profil','2026-12-11 09:15:00.250000');
CREATE TABLE zdarzenia_rozmowy (
	id INTEGER NOT NULL, 
	kanal VARCHAR(16) NOT NULL, 
	zespol VARCHAR(64) NOT NULL, 
	rozmowa VARCHAR(64) NOT NULL, 
	watek VARCHAR(64) NOT NULL, 
	wiadomosc VARCHAR(64) NOT NULL, 
	rodzaj VARCHAR(24) NOT NULL, 
	autor VARCHAR(64), 
	tekst TEXT, 
	reakcja VARCHAR(64), 
	od_kamila BOOLEAN NOT NULL, 
	zapisano DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
INSERT INTO "zdarzenia_rozmowy" VALUES(1,'slack','T1','C1','100.1','100.1','wiadomosc','UANIA','Zrób raport sprzedaży
za grudzień 🧾',NULL,0,'2026-12-11 09:15:00.250000');
INSERT INTO "zdarzenia_rozmowy" VALUES(2,'slack','T1','C1','100.1','100.1','reakcja','UOLA',NULL,'ok_hand',0,'2026-12-11 10:00:00.000000');
CREATE TABLE zgody (
	id INTEGER NOT NULL, 
	kto VARCHAR(160) NOT NULL, 
	zespol VARCHAR(160), 
	rodzaj VARCHAR(40) NOT NULL, 
	odbiorcy TEXT NOT NULL, 
	rutyna VARCHAR(80), 
	klasy TEXT NOT NULL, 
	opis VARCHAR(300) NOT NULL, 
	zrodlo VARCHAR(16) NOT NULL, 
	cytat TEXT, 
	udzielil VARCHAR(160) NOT NULL, 
	utworzono DATETIME NOT NULL, 
	wazna_do DATETIME, 
	cofnieto DATETIME, 
	cofnal VARCHAR(160), 
	PRIMARY KEY (id)
);
INSERT INTO "zgody" VALUES(1,'slack:T1:UANIA',NULL,'mail','["biuro@zielony-dom.example"]',NULL,'[]','raporty do Zielonego Domu','polecenie','wysyłaj im raporty bez pytania','slack:T1:UANIA','2026-12-11 09:15:00.250000',NULL,NULL,NULL);
CREATE INDEX ix_zdarzenia_watek ON zdarzenia_rozmowy (kanal, zespol, rozmowa, watek, id);
CREATE INDEX ix_zdarzenia_wiadomosc ON zdarzenia_rozmowy (kanal, zespol, rozmowa, wiadomosc);
CREATE UNIQUE INDEX uq_zdarzenia_nowa_wiadomosc ON zdarzenia_rozmowy (kanal, zespol, rozmowa, wiadomosc) WHERE rodzaj = 'wiadomosc';
CREATE UNIQUE INDEX uq_procedury_nazwa ON procedury (zakres, klucz, nazwa);
CREATE INDEX ix_procedury_wersje_procedura ON procedury_wersje (procedura);
CREATE INDEX ix_szkice_kto_stan ON szkice (kto, stan);
CREATE INDEX ix_szkice_osoba_stan ON szkice (osoba, stan);
CREATE INDEX ix_zgody_kto ON zgody (kto);
CREATE INDEX ix_dziennik_bez_pytania_kto_kiedy ON dziennik_bez_pytania (kto, kiedy);
CREATE INDEX ix_pamiec_zakres ON pamiec (zakres, klucz);
CREATE INDEX ix_pamiec_temat ON pamiec (zakres, klucz, temat);
CREATE INDEX ix_encje_zakres ON encje (zakres, klucz);
CREATE UNIQUE INDEX uq_powiazania ON encje_powiazania (encja_a, encja_b, rodzaj);
CREATE INDEX ix_encje_powiazania_encja_a ON encje_powiazania (encja_a);
CREATE INDEX ix_encje_powiazania_encja_b ON encje_powiazania (encja_b);
CREATE INDEX ix_pamiec_encje_encja ON pamiec_encje (encja);
CREATE INDEX ix_pamiec_zrodla_fakt ON pamiec_zrodla (fakt);
CREATE INDEX ix_pamiec_wersje_fakt ON pamiec_wersje (fakt);
CREATE INDEX ix_pamiec_dostep_osoba ON pamiec_dostep (osoba);

-- wersja 0009
INSERT INTO "prowadzone_watki" (kanal, zespol, rozmowa, watek, zlecajacy, utworzono, zamkniety) VALUES ('teams', 't1', '19:abc', '5', 'u1', '2026-12-11 09:15:00.250000', 1);

-- wersja 0010
INSERT INTO "firma_profil" (zespol, klucz, wartosc, autor, zmieniono) VALUES ('slack:T1', 'nazwa', 'Kwiaty i Spółka', 'UANIA', '2026-12-11 09:15:00.250000');
INSERT INTO "firma_wersje" (id, zespol, klucz, stara, nowa, autor, zrodlo, zapisano) VALUES (1, 'slack:T1', 'nazwa', NULL, 'Kwiaty i Spółka', 'UANIA', 'rozmowa', '2026-12-11 09:15:00.250000');
INSERT INTO "cennik_wersje" (id, zespol, plik, autor, cofniety, zapisano) VALUES (1, 'slack:T1', 'cennik żółty.csv', 'UANIA', 0, '2026-12-11 09:15:00.250000');
INSERT INTO "cennik_pozycje" (id, wersja, nazwa, jednostka, cena_netto, vat, kod) VALUES (1, 1, 'Bukiet róż', 'szt.', '49.90', '8%', 'R-1');

-- wersja 0011
INSERT INTO "zlecenia" (id, stan, zrodlo, kanal, zespol, rozmowa, watek, wiadomosc, zlecajacy, dane, proby, blad, utworzono, zaczeto, sygnal_zycia, zakonczono) VALUES (1, 'gotowe', 'rozmowa', 'slack', 'T1', 'C1', '100.1', '100.1', 'UANIA', '{"wiadomosc": "100.1", "tekst": "policz faktury"}', 1, NULL, '2026-12-11 09:15:00.250000', '2026-12-11 09:15:00.250000', '2026-12-11 10:00:00.000000', '2026-12-11 10:00:00.000000');

-- wersja 0012
INSERT INTO "zlecenia" (id, stan, zrodlo, kanal, zespol, rozmowa, watek, wiadomosc, zlecajacy, dane, proby, blad, utworzono, zaczeto, sygnal_zycia, zakonczono, nie_przed) VALUES (2, 'blad', 'rozmowa', 'slack', 'T1', 'C1', '101.1', '101.1', 'UANIA', '{"wiadomosc": "101.1", "tekst": "wyślij"}', 3, 'limit konta AI', '2026-12-11 09:15:00.250000', '2026-12-11 09:15:00.250000', '2026-12-11 10:00:00.000000', '2026-12-11 10:00:00.000000', '2026-12-11 10:00:00.000000');

-- wersja 0013
INSERT INTO "rutyny" (id, nazwa, wlasciciel, kanal, zespol, rozmowa, prywatna, tresc, pora, strefa, aktywna, nastepna, ostatnio, wynik, bledy, alarm, warunek, warunek_stan, zgoda_id, utworzono) VALUES (1, 'raport', 'UANIA', 'slack', 'T1', 'D1', 1, 'przygotuj raport z faktur', '{"rodzaj": "codziennie", "godzina": 9, "minuta": 0, "dni": [], "dzien": 1, "co": 60, "data": ""}', 'Europe/Warsaw', 0, NULL, '2026-12-11 10:00:00.000000', 'ok', 0, 0, NULL, NULL, 1, '2026-12-11 09:15:00.250000');
INSERT INTO "zlecenia" (id, stan, zrodlo, kanal, zespol, rozmowa, watek, wiadomosc, zlecajacy, dane, proby, blad, utworzono, zaczeto, sygnal_zycia, zakonczono, nie_przed, rutyna_id) VALUES (3, 'gotowe', 'rutyna', 'slack', 'T1', 'D1', '', 'rutyna-1', 'UANIA', '{"wiadomosc": "rutyna-1", "tekst": "przygotuj raport z faktur"}', 1, NULL, '2026-12-11 09:15:00.250000', '2026-12-11 09:15:00.250000', '2026-12-11 10:00:00.000000', '2026-12-11 10:00:00.000000', NULL, 1);

-- wersja 0014
INSERT INTO "rutyny" (id, nazwa, wlasciciel, kanal, zespol, rozmowa, prywatna, tresc, pora, strefa, aktywna, nastepna, ostatnio, wynik, bledy, alarm, warunek, warunek_stan, zgoda_id, utworzono, mail) VALUES (2, 'raport mailem', 'UANIA', 'slack', 'T1', 'D1', 1, 'wyślij raport', '{"rodzaj": "codziennie", "godzina": 8, "minuta": 30, "dni": [], "dzien": 1, "co": 60, "data": ""}', 'Europe/Warsaw', 0, NULL, NULL, NULL, 2, 1, NULL, NULL, NULL, '2026-12-11 09:15:00.250000', '{"do": ["ania@firma.example"]}');

-- wersja 0015
INSERT INTO "rutyny" (id, nazwa, wlasciciel, kanal, zespol, rozmowa, prywatna, tresc, pora, strefa, aktywna, nastepna, ostatnio, wynik, bledy, alarm, warunek, warunek_stan, zgoda_id, utworzono, mail, watek, przypomnienie) VALUES (3, 'telefon', 'UANIA', 'slack', 'T1', 'C1', 0, 'zadzwoń do Zielonego Domu', '{"rodzaj": "raz", "godzina": 12, "minuta": 0, "dni": [], "dzien": 1, "co": 60, "data": "2026-12-11"}', 'Europe/Warsaw', 0, NULL, '2026-12-11 10:00:00.000000', 'ok', 0, 0, NULL, NULL, NULL, '2026-12-11 09:15:00.250000', NULL, '100.1', 1);
INSERT INTO "wiadomosci_aplikacji" (id, utworzono, watek, rutyna_id, tytul, tekst, pliki, szkice, odebrana) VALUES (1, '2026-12-11 09:15:00.250000', 'w1', 1, 'Raport', 'Raport gotowy', '[]', '[1]', 1);

-- wersja 0016
INSERT INTO "teams_wiadomosci" (id, zespol, rozmowa, watek, wiadomosc, autor, imie, tekst, pliki, edytowana, usunieta, czas) VALUES (1, 't1', '19:abc', '5', '6', 'u1', 'Ola', 'Kto jutro otwiera?', NULL, 1, 0, '2026-12-11 09:15:00.250000');
INSERT INTO "teams_miejsca" (rozmowa, zespol, rodzaj, nazwa, ostatnio) VALUES ('19:abc', 't1', 'channel', 'Biuro', '2026-12-11 09:15:00.250000');

-- wersja 0017
INSERT INTO "rozmowy_aplikacji" (id, dane, utworzono, zmieniono) VALUES ('w1', '{"tytul": "Raport", "wiadomosci": []}', '2026-12-11 09:15:00.250000', '2026-12-11 10:00:00.000000');

-- wersja 0018
INSERT INTO "procedury" (id, zakres, klucz, nazwa, opis, tresc, wersja, zmieniono, pliki) VALUES (2, 'zespol', 'slack:T1', 'Oferta', 'oferta z szablonu', 'Użyj szablonu.', 1, '2026-12-11 09:15:00.250000', '{"szablon.txt": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"}');
INSERT INTO "procedury_pliki" (id, procedura, sha256, dane) VALUES (1, 2, '9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08', X'74657374');

-- wersja 0019
INSERT INTO "listy" (id, zakres, klucz, nazwa, opis, kolumny, klucz_wiersza, nastepny, autor, utworzono, zmieniono, usunieta) VALUES (1, 'zespol', 'slack:T1', 'Reklamacje', '', '[{"nazwa": "Klient", "typ": "tekst"}]', '[]', 2, 'UANIA', '2026-12-11 09:15:00.250000', '2026-12-11 10:00:00.000000', NULL);
INSERT INTO "listy_wiersze" (id, lista, nr, dane, autor, dodano, zmieniono) VALUES (1, 1, 1, '{"Klient": "Zielony Dom"}', 'UANIA', '2026-12-11 09:15:00.250000', '2026-12-11 09:15:00.250000');
INSERT INTO "listy_zmiany" (id, lista, autor, kiedy, opis, przed) VALUES (1, 1, 'UANIA', '2026-12-11 09:15:00.250000', 'nowa lista', '{}');

-- wersja 0020
INSERT INTO "zbierania" (id, rutyna, kto, pyta, kanal, zespol, pytanie, opcje, osoby, minuty, przypomnien, cel, en, start, odwolane, utworzono) VALUES (1, 1, 'slack:T1:UANIA', 'slack:T1:UANIA', 'slack', 'T1', 'Kto bierze dyżur?', '[]', '[{"id": "UOLA", "imie": "Ola"}]', 60, 1, '{}', 0, '2026-12-11 09:15:00.250000', 1, '2026-12-11 09:15:00.250000');
INSERT INTO "zbierania_rundy" (id, zbieranie, poczatek, termin, zamknieta, wynik, decyzje, gdzie, watek, wiadomosc) VALUES (1, 1, '2026-12-11 09:15:00.250000', '2026-12-11 10:00:00.000000', '2026-12-11 10:00:00.000000', 'komplet', '[]', 'D1', NULL, '300.1');
INSERT INTO "zbierania_odpowiedzi" (id, runda, zespol, osoba, imie, stan, rozmowa, wiadomosc, wybor, slowa, kiedy, powod, przypomniano, cisza, strefa, en) VALUES (1, 1, 'T1', 'UOLA', 'Ola', 'odpowiedz', 'D2', '301.1', NULL, '["ja"]', '2026-12-11 10:00:00.000000', NULL, 1, 0, 'Europe/Warsaw', 0);

-- wersja 0021
INSERT INTO "specjalisci" (id, zakres, klucz, nazwa, rola, instrukcja, umiejetnosci, wiedza, aplikacje, autor, utworzono, zmieniono, usuniety) VALUES (1, 'zespol', 'slack:T1', 'Księgowość', 'faktury', 'Pilnuj terminów.', '[]', '[]', NULL, 'UANIA', '2026-12-11 09:15:00.250000', '2026-12-11 10:00:00.000000', NULL);
INSERT INTO "specjalisci_zmiany" (id, specjalista, autor, kiedy, opis, przed) VALUES (1, 1, 'UANIA', '2026-12-11 09:15:00.250000', 'nowy', '{}');
INSERT INTO "specjalisci_watki" (id, klucz, specjalista, kiedy) VALUES (1, 'slack:T1:C1:100.1', 1, '2026-12-11 09:15:00.250000');

-- wersja 0022
INSERT INTO "tablice" (id, kanal, zespol, rozmowa, wiadomosc, kto, lista, tytul, wstep, widok, en, strefa, stan, powod, wersja, lista_z, dzien, odcisk, odswiezono, bledy, nastepna, utworzono) VALUES (1, 'slack', 'T1', 'C1', '900.1', 'slack:T1:UANIA', 1, 'Reklamacje', '', '{}', 0, 'Europe/Warsaw', 'koniec', 'reczny', 3, '2026-12-11 10:00:00.000000', '2026-12-11', 'abc', '2026-12-11 10:00:00.000000', 0, NULL, '2026-12-11 09:15:00.250000');

-- wersja 0023
INSERT INTO "specjalisci" (id, zakres, klucz, nazwa, rola, instrukcja, umiejetnosci, wiedza, aplikacje, autor, utworzono, zmieniono, usuniety, ikona) VALUES (2, 'zespol', 'slack:T1', 'Sprzedaż', 'oferty', '', '[]', '[]', '[]', 'UOLA', '2026-12-11 09:15:00.250000', '2026-12-11 10:00:00.000000', NULL, '🧾');

-- wersja 0024
INSERT INTO "panele" (id, zakres, klucz, zespol, nazwa, tresc, wyniki, autor, nastepna, utworzono, zmieniono, usuniety) VALUES (1, 'zespol', 'slack:T1', 'T1', 'Sprzedaż', '{"bloki": []}', '{}', 'slack:T1:UANIA', '2026-12-12 09:15:00.250000', '2026-12-11 09:15:00.250000', '2026-12-11 10:00:00.000000', NULL);
INSERT INTO "panele_wersje" (id, panel, autor, kiedy, opis, przed) VALUES (1, 1, 'slack:T1:UANIA', '2026-12-11 09:15:00.250000', 'nowy', '{}');

-- wersja 0025
INSERT INTO "decyzje_zgody" (id, kto, zespol, skutek, miejsce, nazwa, zadanie, temat, decyzja, razem, zgoda, granice, cytat, zrodlo, udzielil, utworzono, wazna_do, koniec, zakonczyl, poprzednia) VALUES (1, 'slack:T1:UANIA', 'T1', 'wysylka', 'biuro@piekarnia.pl', 'Piekarnia Kłos', 'slack:T1:C1:100.1', '', 'tak', 1, 1, '{}', 'Tak, wysyłaj', 'karta', 'slack:T1:UANIA', '2026-12-11 09:15:00.250000', '2026-12-12 09:15:00.250000', '2026-12-11 10:00:00.000000', 'slack:T1:UANIA', 1);

-- wersja 0026
INSERT INTO "slowa_rozmow" (id, rozmowa, rodzaj, wiadomosc, odcisk, tekst, utworzono) VALUES (1, 'r1', 'czesc', 12, 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855', 'tylko do Ani', '2026-12-11 09:15:00.250000');
