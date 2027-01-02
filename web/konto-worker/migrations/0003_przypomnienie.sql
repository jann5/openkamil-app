-- Jedno przypomnienie, że OpenKamila można już pobrać. Tylko mail, język i data. Znika 7 dni po wysyłce, a bez niej 28.02.2027.

CREATE TABLE przypomnienia (
  znak TEXT PRIMARY KEY,       -- HMAC skrzynki: jedna skrzynka to jeden mail, a link „Usuń mój adres” nie niesie adresu
  email TEXT NOT NULL,
  jezyk TEXT NOT NULL,
  zapisano INTEGER NOT NULL,
  wyslano INTEGER              -- wpisywane PRZED wysłaniem, więc przerwana wysyłka nigdy nie wyśle drugi raz
);
CREATE INDEX przypomnienia_kolejka ON przypomnienia (wyslano, zapisano);
CREATE INDEX przypomnienia_email ON przypomnienia (email);
