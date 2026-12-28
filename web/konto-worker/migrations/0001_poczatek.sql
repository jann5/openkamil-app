-- Konto to książka adresowa: mail, urządzenia i sesje. Bez rozmów, plików, haseł i adresów IP.
-- Czasy w milisekundach. Kody i klucze sesji tylko jako skróty.

CREATE TABLE konta (
  id TEXT PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  utworzono INTEGER NOT NULL
);

CREATE TABLE urzadzenia (
  id TEXT PRIMARY KEY,
  konto_id TEXT NOT NULL REFERENCES konta (id),
  znak_skrot TEXT,                  -- tajny znak urządzenia: po nim ten sam telefon wraca na swoje miejsce na liście
  nazwa TEXT NOT NULL,
  rodzaj TEXT NOT NULL,             -- komputer, serwer, telefon, przegladarka
  kamil INTEGER NOT NULL DEFAULT 0, -- na nim pracuje Kamil
  adres TEXT,                       -- gdzie poprosić ten komputer o dostęp i jaki ma klucz publiczny; sam adres nikogo nie wpuszcza
  wejscie TEXT NOT NULL DEFAULT 'mail', -- mail albo qr
  od INTEGER NOT NULL,
  ostatnio INTEGER NOT NULL,
  na_liscie INTEGER NOT NULL DEFAULT 1,
  odlaczone INTEGER,                -- ostatnie odłączenie; zostaje też po ponownym zalogowaniu, żeby komputer z Kamilem się o nim dowiedział
  podpis TEXT,                      -- podpis zaufanego urządzenia pod odłączeniem; konto go nie ocenia, tylko przekazuje
  UNIQUE (konto_id, znak_skrot)
);

CREATE TABLE sesje (
  token_skrot TEXT PRIMARY KEY,
  urzadzenie_id TEXT NOT NULL REFERENCES urzadzenia (id),
  od INTEGER NOT NULL,
  wazna_do INTEGER NOT NULL,
  koniec INTEGER                    -- wylogowana przez człowieka; to co innego niż wygasła
);
CREATE INDEX sesje_urzadzenia ON sesje (urzadzenie_id);

-- Jedno wpisywanie kodu na jednym urządzeniu: liczy pomyłki. Znika po godzinie.
CREATE TABLE proby (
  id_skrot TEXT PRIMARY KEY,
  email TEXT NOT NULL,
  ile INTEGER NOT NULL DEFAULT 0,
  utworzono INTEGER NOT NULL
);

CREATE TABLE kody (
  kod_skrot TEXT PRIMARY KEY,       -- HMAC z adresu i kodu
  email TEXT NOT NULL,
  wazny_do INTEGER NOT NULL,
  uzyty_przez TEXT                  -- znak urządzenia: tylko ono może powtórzyć, gdy zginęła odpowiedź
);
CREATE INDEX kody_email ON kody (email);

-- Prośba o dostęp: konto mówi komputerowi tylko, które urządzenie ją wysłało. Klucze i cyfry idą obok konta. Znika po godzinie.
CREATE TABLE prosby (
  nr TEXT PRIMARY KEY,
  urzadzenie_id TEXT NOT NULL REFERENCES urzadzenia (id) ON DELETE CASCADE,
  komputer_id TEXT NOT NULL REFERENCES urzadzenia (id) ON DELETE CASCADE,
  utworzono INTEGER NOT NULL
);

-- Wejście na konto dla urządzenia, które komputer z Kamilem właśnie połączył kodem QR.
CREATE TABLE wpusty (
  wpust_skrot TEXT PRIMARY KEY,
  konto_id TEXT NOT NULL REFERENCES konta (id),
  wazny_do INTEGER NOT NULL,
  uzyty_przez TEXT                  -- znak urządzenia: tylko ono może powtórzyć, gdy zginęła odpowiedź
);

CREATE TABLE limity (
  klucz TEXT PRIMARY KEY,
  ile INTEGER NOT NULL,
  koniec INTEGER NOT NULL
);
