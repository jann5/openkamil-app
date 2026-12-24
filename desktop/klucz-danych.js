// Klucz do szyfrowania haseł baz danych, które człowiek podaje Kamilowi (src/openkamil/bazy/polaczenia.py).
// Losowe 32 bajty, zapisane zaszyfrowane kluczem systemu (pęk kluczy, DPAPI), w środowisku procesu `kamil` jako base64.
// Bez pęku kluczy zwraca null: Kamil trzyma wtedy klucz sam, w pliku dostępnym tylko dla tego użytkownika.
'use strict';

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const PLIK = 'klucz-danych.bin';

/**
 * `szyfruj(tekst) -> Buffer` i `odszyfruj(Buffer) -> tekst`; bez `szyfruj` zwraca null.
 * `czyStary(Buffer)`: plik zapisany starym szyfrem systemu; po udanym odczycie zostaje zapisany na nowo.
 * Nieczytelny plik zostaje nietknięty (np. po zmianie pęku kluczy): nowy klucz przekreśliłby zapisane hasła na zawsze.
 */
function kluczDanych({ katalog, szyfruj, odszyfruj, czyStary }) {
  if (!szyfruj || !odszyfruj) return null;
  const plik = path.join(katalog, PLIK);
  let zapisany = null;
  try {
    zapisany = fs.readFileSync(plik);
  } catch (e) {
    if (e.code !== 'ENOENT') return null;
  }
  if (zapisany) {
    try {
      const k = odszyfruj(zapisany);
      if (Buffer.from(k, 'base64').length !== 32) return null;
      if (czyStary?.(zapisany)) {
        try {
          const tymczasowy = `${plik}.${process.pid}.tmp`;
          fs.writeFileSync(tymczasowy, szyfruj(k), { mode: 0o600 });
          fs.renameSync(tymczasowy, plik);
        } catch {
          // zostaje stary zapis: następne uruchomienie spróbuje znowu
        }
      }
      return k;
    } catch {
      return null;
    }
  }
  const k = crypto.randomBytes(32).toString('base64');
  fs.mkdirSync(katalog, { recursive: true });
  try {
    fs.writeFileSync(plik, szyfruj(k), { mode: 0o600, flag: 'wx' });
  } catch {
    return null; // drugi proces zdążył pierwszy albo nie da się zapisać: Kamil użyje własnego klucza
  }
  return k;
}

module.exports = { kluczDanych, PLIK };
