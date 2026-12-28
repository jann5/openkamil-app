// Szyfrowanie systemu na Macu: klucz w pęku kluczy, zapisywany i czytany systemowym narzędziem /usr/bin/security.
//
// Dlaczego nie safeStorage: wpis, który tworzy sama aplikacja, macOS przypina do jej podpisu (lista aplikacji i partycja
// wpisu). Aplikacja bez certyfikatu Apple Developer ID ma w każdej wersji inny podpis, więc po każdej aktualizacji macOS
// prosi o hasło do Maca. Stały własny certyfikat tego nie naprawia: partycja wpisu to wtedy skrót jednej wersji
// („cdhash:…”), stała jest tylko dla Developer ID („teamid:…”). Wpis utworzony przez /usr/bin/security należy do
// narzędzia Apple, którego podpis się nie zmienia (partycja „apple-tool:”), więc aktualizacja o nic nie pyta.
//
// Cena: każdy program uruchomiony na koncie tego użytkownika może przez /usr/bin/security przeczytać ten klucz bez pytania
// (tak samo trzymają logowanie np. Claude Code i GitHub CLI). Hasła w sejfie zostają zaszyfrowane (AES-256-GCM), a klucz
// nie leży na dysku: pęk kluczy jest zaszyfrowany hasłem logowania. Z certyfikatem Developer ID można wrócić do wpisu
// przypiętego do aplikacji.
//
// Dane zapisane wcześniej przez safeStorage (początek „v10”) aplikacja odczytuje raz, przy pierwszym uruchomieniu nowej
// wersji, i od razu szyfruje na nowo tym kluczem. To jedyne okno z hasłem; gdy człowiek odmówi, aplikacja nie pyta
// ponownie aż do następnego uruchomienia.
'use strict';

const crypto = require('node:crypto');
const { execFileSync } = require('node:child_process');
const { bezPeku } = require('./bez-peku');

const SECURITY = '/usr/bin/security';
const USLUGA = 'OpenKamil Klucz Sejfu';
const KONTO = 'OpenKamil';
const OPIS = 'Klucz, którym aplikacja OpenKamil szyfruje hasła z sejfu i hasła baz danych.';
const ZNAK = Buffer.from('ok1'); // początek szyfrogramu tym kluczem (safeStorage zaczyna od „v10”)
const BRAK_WPISU = 44; // kod wyjścia /usr/bin/security, gdy wpisu nie ma

function security(argumenty, wejscie) {
  return execFileSync(SECURITY, argumenty, {
    input: wejscie,
    encoding: 'utf8',
    stdio: ['pipe', 'pipe', 'pipe'],
    timeout: 20000,
  });
}

/**
 * `wykonaj(argumenty, wejście) -> stdout` uruchamia /usr/bin/security (testy podają własne).
 * `stary(Buffer) -> tekst` odszyfrowuje dane sprzed tej wersji (safeStorage); woła go najwyżej raz z błędem na proces.
 */
function szyfrMac({ wykonaj = security, stary = null } = {}) {
  let klucz = null;
  let staryNiedostepny = false;

  function czytaj() {
    let tekst;
    try {
      tekst = wykonaj(['find-generic-password', '-s', USLUGA, '-a', KONTO, '-w']);
    } catch (e) {
      if (e.status === BRAK_WPISU) return null;
      throw new Error('pęk kluczy niedostępny');
    }
    const b = Buffer.from(String(tekst).trim(), 'base64');
    if (b.length !== 32) throw new Error('uszkodzony klucz w pęku kluczy');
    return b;
  }

  // Jedno odczytanie na uruchomienie: potem klucz jest w pamięci procesu.
  function wez() {
    if (klucz) return klucz;
    klucz = czytaj();
    if (klucz) return klucz;
    const nowy = crypto.randomBytes(32).toString('base64');
    // Polecenie przez wejście, nie w argumentach: klucz nie trafia na listę procesów.
    try {
      wykonaj(['-i'], `add-generic-password -s "${USLUGA}" -a "${KONTO}" -l "${USLUGA}" -j "${OPIS}" -w "${nowy}"\n`);
    } catch {
      // drugi proces mógł zapisać pierwszy: liczy się to, co jest w pęku kluczy
    }
    klucz = czytaj();
    if (!klucz) throw new Error('nie udało się zapisać klucza w pęku kluczy');
    return klucz;
  }

  const czyStary = (b) => !Buffer.from(b).subarray(0, ZNAK.length).equals(ZNAK);

  return {
    /** Czy klucz jest dostępny (tworzy go przy pierwszym razie; nigdy nie pokazuje okna). */
    dziala() {
      try {
        wez();
        return true;
      } catch {
        return false;
      }
    },
    szyfruj(t) {
      const iv = crypto.randomBytes(12);
      const c = crypto.createCipheriv('aes-256-gcm', wez(), iv);
      const ct = Buffer.concat([c.update(String(t), 'utf8'), c.final()]);
      return Buffer.concat([ZNAK, iv, c.getAuthTag(), ct]);
    },
    odszyfruj(dane) {
      const b = Buffer.from(dane);
      if (!czyStary(b)) {
        const r = b.subarray(ZNAK.length);
        if (r.length < 28) throw new Error('uszkodzony wpis');
        const d = crypto.createDecipheriv('aes-256-gcm', wez(), r.subarray(0, 12));
        d.setAuthTag(r.subarray(12, 28));
        return Buffer.concat([d.update(r.subarray(28)), d.final()]).toString('utf8');
      }
      if (!stary || staryNiedostepny) throw new Error('dane sprzed aktualizacji są na razie nieczytelne');
      try {
        return stary(b);
      } catch (e) {
        staryNiedostepny = true; // odmowa albo brak dostępu: bez kolejnych okien w tym uruchomieniu
        throw e;
      }
    },
    /** Czy szyfrogram pochodzi sprzed tej wersji (do jednorazowego przeszyfrowania). */
    czyStary,
  };
}

// Jeden szyfr na proces aplikacji: main.js (klucz baz danych) i sejf.js dzielą klucz i pamięć o odmowie.
// null: próba aplikacji, która pęku nie dotyka (bez-peku.js); hasła szyfruje wtedy klucz z pliku.
let wspolny = null;
function szyfrAplikacji() {
  if (bezPeku()) return null;
  if (!wspolny) {
    const { safeStorage } = require('electron');
    wspolny = szyfrMac({ stary: (b) => safeStorage.decryptString(b) });
  }
  return wspolny;
}

module.exports = { szyfrMac, szyfrAplikacji, USLUGA, KONTO };
