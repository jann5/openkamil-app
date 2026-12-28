-- Zmiana maila i usunięcie konta. Potwierdza je komputer, którego zalogowanie założyło konto, własnym kluczem z tamtej chwili.
-- Komputera ani klucza nie da się potem dopisać ani podmienić, więc kto wszedł na konto przez skrzynkę, nie zrobi z siebie potwierdzającego.

ALTER TABLE konta ADD COLUMN komputer TEXT;   -- skrót tajnego znaku tego komputera
ALTER TABLE konta ADD COLUMN klucz TEXT;      -- jego klucz publiczny do podpisów (P-256)
ALTER TABLE konta ADD COLUMN numer TEXT;      -- skrót numeru, który ma teraz podpisać; działa raz
ALTER TABLE konta ADD COLUMN numer_do INTEGER;
-- Kiedy ten komputer ostatnio udowodnił kluczem, że działa. Logowanie, odłączenie i wylogowanie tego nie zmieniają.
ALTER TABLE konta ADD COLUMN slyszany INTEGER;
CREATE INDEX konta_klucz ON konta (klucz);    -- odzywa się samym kluczem, bez logowania

-- Warunki konta: wersja i chwila pierwszego udanego logowania po jej pokazaniu.
ALTER TABLE konta ADD COLUMN warunki TEXT;
ALTER TABLE konta ADD COLUMN warunki_przyjeto INTEGER;
ALTER TABLE proby ADD COLUMN warunki TEXT;    -- wersja obowiązująca, gdy człowiek prosił o kod i widział to zdanie

-- Najwyżej jedna rozpoczęta zmiana na koncie. Dopóki się nie dokończy, stary mail działa.
CREATE TABLE zmiany (
  konto_id TEXT PRIMARY KEY REFERENCES konta (id) ON DELETE CASCADE, -- znika razem z kontem, nigdy przed nim
  co TEXT NOT NULL,                 -- mail albo usun
  nowy TEXT,                        -- nowy adres
  kod_skrot TEXT,                   -- kod wysłany na nowy adres
  wazny_do INTEGER,
  ile INTEGER NOT NULL DEFAULT 0,   -- pomyłki w kodzie
  jezyk TEXT NOT NULL,
  od INTEGER NOT NULL,
  -- Niżej zmiana, która czeka, bo komputer jej nie potwierdził. Najwcześniejszy termin i skrót linku do odwołania.
  kiedy INTEGER,
  odwolaj_skrot TEXT,
  wyslana INTEGER NOT NULL DEFAULT 0 -- wiadomość na stary adres wyszła; bez niej zmiana nigdy się nie wykona
);
