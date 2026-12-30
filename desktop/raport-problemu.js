'use strict';
// „Zapisz raport o problemie”: jeden plik tekstowy, który człowiek może przeczytać i sam wysłać komuś do pomocy.
// Nic nie wychodzi z komputera samo. Z dziennika przepuszczamy tylko znane rodzaje linii (nagłówek wpisu, miejsce
// w kodzie, nazwa błędu), a z nich znikają adresy, nazwy plików, teksty w cudzysłowach, długie numery i klucze.
// Reszta (np. dalsze linie treści) jest pomijana i policzona. Bez Electrona: main.js podaje dane i pokazuje okno zapisu.
const fs = require('node:fs');
const teksty = require('./teksty-aplikacji');

const NAJWIECEJ_LINII = 400;
const CZYTAJ_BAJTOW = 1024 * 1024;
const NAJDLUZSZA = 300;

const WPIS = /^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d )?(DEBUG|INFO|WARNING|ERROR|CRITICAL)(:?\s+)(.*)$/;
const DOSTEP = /"[A-Z]+ [^"]*HTTP\/[\d.]+" (\d{3})/;
const MIEJSCE = /^([\s|+]*)File "([^"]+)", line (\d+), in (\S+)$/;
const POCZATEK = /^[\s|+]*(Traceback \(most recent call last\):|Exception Group Traceback.*)$/;
const LANCUCH = /^(During handling of the above exception|The above exception was the direct cause)/;
const NAZWA_BLEDU = /^([\s|]*)([A-Za-z_][\w.]*)(?:: (.*))?$/;
const AWARIA = /^(Fatal Python error|Segmentation fault|\[PYI-\d+:|dyld\[|Library not loaded)/;

const doWzoru = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** Tekst bez danych człowieka. `slowa`: nazwa użytkownika i komputera. */
function zakryj(tekst, slowa = []) {
  let t = String(tekst);
  t = t.replace(/[^\s<>"'„”(]+@[^\s<>"'„”),;]+/g, '(e-mail)');
  t = t.replace(/\b([a-z][a-z0-9+.-]*):\/\/([^\s/"'?#]+)[^\s"']*/gi, (_, s, host) => `${s}://${host.replace(/^.*@/, '')}/…`);
  // Zapytanie w adresie, a w ścieżce części zapisane znakami % (zwykle nazwy po polsku).
  t = t.replace(/\?[^\s"']+/g, '?…').replace(/\/[^\s/"']*%[0-9A-F]{2}[^\s/"']*/gi, '/…');
  t = t.replace(/"[^"]*"|„[^”]*”|“[^”]*”|(?<![\p{L}\d])'[^']*'/gu, (m) => (/^"[A-Z]+ \/\S* HTTP\/[\d.]+"$/.test(m) ? m : '"…"'));
  // Ścieżka może mieć spacje, więc nie wiadomo, gdzie się kończy: znika do końca linii.
  t = t.replace(/(~|\/(Users|Volumes|home|private|var|tmp)|[A-Z]:\\)[/\\].*$/i, '(plik)');
  t = t.replace(/[\w+/=-]{20,}/g, (m) => (/\d/.test(m) ? '***' : m));
  t = t.replace(/\+?\d(?:[ -]?\d){6,}/g, '***');
  for (const s of slowa) if (s && s.length > 2) t = t.replace(new RegExp(`(?<![\\p{L}\\d])${doWzoru(s)}(?![\\p{L}\\d])`, 'giu'), '***');
  return t.length > NAJDLUZSZA ? `${t.slice(0, NAJDLUZSZA)}…` : t;
}

/** Plik programu w śladzie błędu: dwa ostatnie człony wystarczą, żeby znaleźć miejsce. */
const plikKodu = (p) => p.split(/[/\\]/).slice(-2).join('/');

/** Linie dziennika, które mogą iść do raportu, i ile pominięto. */
function przesiej(dziennik, slowa = []) {
  const linie = [];
  let pominiete = 0;
  let slad = false; // jesteśmy w śladzie błędu, więc linia bez wcięcia to nazwa błędu
  for (const surowa of dziennik.split(/\r?\n/)) {
    if (!surowa.trim()) continue;
    let m;
    if ((m = WPIS.exec(surowa))) {
      slad = false;
      const status = DOSTEP.exec(m[4]);
      if (status && Number(status[1]) < 500) continue; // zwykły ruch okna aplikacji
      linie.push(`${m[1] || ''}${m[2]}${m[3]}${zakryj(m[4], slowa)}`);
    } else if (POCZATEK.test(surowa) || LANCUCH.test(surowa)) {
      slad = slad || POCZATEK.test(surowa);
      linie.push(surowa.trimEnd());
    } else if (slad && (m = MIEJSCE.exec(surowa))) {
      linie.push(`${m[1]}File "${zakryj(plikKodu(m[2]), slowa)}", line ${m[3]}, in ${m[4]}`);
    } else if (slad && !/^\s/.test(surowa) && (m = NAZWA_BLEDU.exec(surowa))) {
      slad = false;
      linie.push(`${m[1]}${m[2]}${m[3] ? `: ${zakryj(m[3], slowa)}` : ''}`);
    } else if (AWARIA.test(surowa)) {
      linie.push(zakryj(surowa, slowa));
    } else pominiete += 1;
  }
  return { linie: linie.slice(-NAJWIECEJ_LINII), pominiete };
}

/** Koniec pliku od pełnej linii; pusty tekst, gdy pliku nie ma. */
function koncowka(plik, ile = CZYTAJ_BAJTOW) {
  let f;
  try {
    f = fs.openSync(plik, 'r');
    const { size } = fs.fstatSync(f);
    const od = Math.max(0, size - ile);
    const b = Buffer.alloc(size - od);
    const n = fs.readSync(f, b, 0, b.length, od);
    const t = b.toString('utf8', 0, n);
    return od ? t.slice(t.indexOf('\n') + 1) : t;
  } catch {
    return '';
  } finally {
    if (f !== undefined) fs.closeSync(f);
  }
}

/** Dziennik razem z poprzednim plikiem (main.js odkłada go jako `.1`), gdy nowy dopiero się zaczął. */
function dziennik(plik) {
  const nowy = koncowka(plik);
  const brakuje = CZYTAJ_BAJTOW - Buffer.byteLength(nowy);
  return brakuje > 0 ? `${koncowka(`${plik}.1`, brakuje)}\n${nowy}` : nowy;
}

/** Treść raportu. `dane`: pary [klucz z napisów, wartość]; puste wartości znikają; to napisy aplikacji, nie dane człowieka. */
function raport({ dane, dziennik: tekst, slowa = [], teraz = new Date(), t = teksty.t().raport }) {
  const { linie, pominiete } = przesiej(tekst, slowa);
  const fakty = dane.filter(([, w]) => w !== null && w !== undefined && w !== '').map(([k, w]) => `${t.pola[k]}: ${w}`);
  return [
    t.tytul,
    t.wstep,
    '',
    `${t.pola.czas}: ${teraz.toISOString().slice(0, 16).replace('T', ' ')} UTC`,
    ...fakty,
    '',
    t.dziennik,
    ...(linie.length ? linie : [t.pusty]),
    ...(pominiete ? ['', t.pominiete(pominiete)] : []),
    '',
  ].join('\n');
}

const nazwaPliku = (teraz = new Date()) => `OpenKamil-raport-${teraz.toISOString().slice(0, 10)}.txt`;

/** Wpis aplikacji w dzienniku, w tym samym kształcie co linie Kamila, więc trafia też do raportu. */
function liniaAplikacji(tresc, teraz = new Date()) {
  const d = new Date(teraz.getTime() - teraz.getTimezoneOffset() * 60000).toISOString().slice(0, 19).replace('T', ' ');
  return `${d} WARNING aplikacja: ${tresc}\n`;
}

/** Linia o zakończeniu Kamila do dziennika: serwer, który padł, sam jej nie napisze. */
const liniaKonca = (kod, sygnal, teraz) => liniaAplikacji(`serwer zakończył pracę (${sygnal ? `sygnał ${sygnal}` : `kod ${kod}`})`, teraz);

/** Powiadomienie, którego system nie pokaże (brak podpisu albo zgody), nie ginie bez śladu: wpis w dzienniku,
 * bez treści powiadomienia. */
function pilnujPowiadomienia(n, plik) {
  n.on('failed', (_e, blad) => {
    try {
      fs.appendFileSync(plik, liniaAplikacji(`system nie pokazał powiadomienia (${String(blad).slice(0, 200)})`));
    } catch {
      /* np. pełny dysk */
    }
  });
  return n;
}

module.exports = { zakryj, przesiej, dziennik, raport, nazwaPliku, liniaKonca, pilnujPowiadomienia, NAJWIECEJ_LINII };
