#!/usr/bin/env node
// Czy w paczce nie ma bibliotek na licencji GPL: x264 i x265 oraz FFmpeg zbudowanego z nimi. Przychodzą po cichu
// w gotowych pakietach Pythona (av, pillow-heif), więc po zmianie wersji mogłyby wrócić. Patrzymy na nazwy plików i na
// treść programów i bibliotek (także wbudowanych na stałe) z Maca, Windowsa i Linuksa. Podmieniają je
// biblioteki_bez_gpl.sh (Mac) i media_podmien.py (Windows, serwer).
//
// Użycie: node bez-gpl.js <folder> [<folder>…], np. build/kamil/_internal, OpenKamil.app albo /usr /app w obrazie serwera
const fs = require('node:fs');
const path = require('node:path');

const NAZWA = /(^|[^a-z0-9])(lib)?x26[45]([^a-z0-9]|$)/i;
// Napisy, które ma tylko sam koder albo program, który go ładuje. Samo „x264” nie wystarczy: dekoder H.264 w FFmpeg
// rozpoznaje po nim filmy zapisane tym koderem.
const SLADY = [
  ['x264', 'x264_encoder_open'],
  ['x264', 'H.264/MPEG-4 AVC codec - Copy'],
  ['x265', 'x265_api_get'],
  ['x265', 'x265_encoder_open'],
  ['x265', 'H.265/HEVC codec - Copyright 2013'],
  ['FFmpeg z x264', '--enable-libx264'],
  ['FFmpeg z x265', '--enable-libx265'],
  ['FFmpeg na licencji GPL', '--enable-gpl'],
];
const MACH_O = new Set([0xcffaedfe, 0xcefaedfe, 0xcafebabe, 0xcafebabf]);
const ELF = 0x7f454c46;
const PE = 0x4d5a; // „MZ”
const program = (b) => MACH_O.has(b.readUInt32BE(0)) || b.readUInt32BE(0) === ELF || b.readUInt16BE(0) === PE;

function slady(plik) {
  const fd = fs.openSync(plik, 'r');
  try {
    const b = Buffer.alloc(4);
    if (fs.readSync(fd, b, 0, 4, 0) < 4 || !program(b)) return null;
  } finally {
    fs.closeSync(fd);
  }
  const dane = fs.readFileSync(plik);
  return [...new Set(SLADY.filter(([, slad]) => dane.includes(slad)).map(([co]) => co))];
}

/** Spis kłopotów i liczba sprawdzonych programów. Dowiązania sprawdzamy po nazwie, a ich cele jako pliki. */
function sprawdz(katalog) {
  const klopoty = [];
  let programy = 0;
  for (const w of fs.readdirSync(katalog, { recursive: true, withFileTypes: true })) {
    const pelna = path.join(w.parentPath, w.name);
    const krotka = path.relative(katalog, pelna);
    if (w.isDirectory()) continue;
    if (NAZWA.test(w.name)) klopoty.push(`${krotka}: nazwa`);
    if (!w.isFile()) continue;
    const s = slady(pelna);
    if (s === null) continue;
    programy += 1;
    if (s.length) klopoty.push(`${krotka}: ${s.join(', ')}`);
  }
  return { klopoty, programy };
}

module.exports = { sprawdz };

if (require.main === module) {
  const foldery = process.argv.slice(2);
  const wyniki = foldery.map((f) => ({ f, ...sprawdz(f) }));
  const klopoty = wyniki.flatMap((w) => w.klopoty.map((k) => (foldery.length > 1 ? path.join(w.f, k) : k)));
  const programy = wyniki.reduce((ile, w) => ile + w.programy, 0);
  if (klopoty.length || !programy) {
    console.error(
      klopoty.length
        ? `W paczce są biblioteki na licencji GPL, tak nie można jej rozdawać (biblioteki_bez_gpl.sh, media_podmien.py):\n  ${klopoty.join('\n  ')}`
        : `Nie znalazłem żadnego programu w ${foldery.join(', ')}, więc niczego nie sprawdziłem.`,
    );
    process.exit(1);
  }
  console.log(`Bez x264 i x265: sprawdzone programy i biblioteki: ${programy}.`);
}
