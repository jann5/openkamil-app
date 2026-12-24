'use strict';
// „Kawałek ekranu”: człowiek zaznacza to, co widzi (błąd w programie, tabelkę, fragment strony), a obraz trafia do pola
// wiadomości. Zaznacza systemowym celownikiem Maca, tym samym co ⌘⇧4 (spacja: całe okno, Esc: rezygnacja).
// Kamil dostaje tylko zaznaczony kawałek i tylko wtedy, gdy człowiek sam wyśle wiadomość.
// Bez Electrona: main.js podaje zgodę systemu, okno i okienka.

const { execFile } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const NAJDLUZEJ_MS = 5 * 60_000; // celownik zostawiony na ekranie nie blokuje następnej próby na zawsze

/**
 * Celownik systemu. Oddaje { dane } z obrazem PNG, { rezygnacja: true } albo { blad: tekst }.
 * Obraz leży na dysku tylko na chwilę, w folderze, który widzi jedynie ten użytkownik.
 */
async function zaznacz({ program = '/usr/sbin/screencapture', najdluzej = NAJDLUZEJ_MS } = {}) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'openkamil-ekran-'));
  const plik = path.join(folder, 'ekran.png');
  try {
    const blad = await new Promise((gotowe) => {
      execFile(program, ['-i', '-x', '-t', 'png', plik], { timeout: najdluzej }, (e, _out, err) =>
        gotowe(String(err || '').trim() || (e && typeof e.code === 'string' ? e.code : '')), // sam kod wyjścia to Esc
      );
    });
    if (fs.existsSync(plik) && fs.statSync(plik).size) return { dane: fs.readFileSync(plik) };
    return blad ? { blad } : { rezygnacja: true };
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
}

const dwie = (n) => String(n).padStart(2, '0');
/** „Kawałek ekranu 2026-12-22 09.05.07.png” */
const nazwaObrazu = (poczatek, d = new Date()) =>
  `${poczatek} ${d.getFullYear()}-${dwie(d.getMonth() + 1)}-${dwie(d.getDate())} ${dwie(d.getHours())}.${dwie(d.getMinutes())}.${dwie(d.getSeconds())}.png`;

/**
 * `wez(zOkna)`: całe zaznaczanie. Wywołane w oknie Kamila najpierw je chowa, żeby było widać to, co pod nim,
 * a po rezygnacji albo błędzie oddaje je z powrotem. Drugie kliknięcie w trakcie niczego nie dubluje.
 */
function kawalekEkranu({ wolno, popros, schowaj, pokaz, oddaj, powiedzBlad, obraz = zaznacz }) {
  let trwa = false;
  return async function wez(zOkna = false) {
    if (trwa) return;
    trwa = true;
    try {
      if (!wolno()) return await popros();
      if (zOkna) await schowaj();
      const w = await obraz().catch((e) => ({ blad: e.message }));
      if (w.dane) return oddaj(w.dane);
      if (zOkna) pokaz();
      if (w.blad) await powiedzBlad(w.blad);
    } finally {
      trwa = false;
    }
  };
}

module.exports = { kawalekEkranu, zaznacz, nazwaObrazu };
