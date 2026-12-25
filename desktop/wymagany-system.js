#!/usr/bin/env node
// Czy paczka działa na najstarszym macOS, który obiecuje. Każda biblioteka i program (Mach-O) ma w nagłówku najniższy
// system, na którym się wczyta. Gdy choć jeden wymaga nowszego niż aplikacja, budowanie i sprawdzenie paczki stają:
// inaczej aplikacja na starszym Macu otwiera się, a część funkcji pada dopiero w środku pracy.
//
// Obiecany system jest w jednym miejscu: build.mac.minimumSystemVersion w package.json.
//
// Użycie: node wymagany-system.js                      wypisuje obiecany system
//         node wymagany-system.js build/kamil          katalog: porównuje z package.json
//         node wymagany-system.js OpenKamil.app        aplikacja: porównuje z jej własnym Info.plist
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

const ARM64 = 0x0100000c;
const LC_VERSION_MIN_MACOSX = 0x24;
const LC_BUILD_VERSION = 0x32;
const MACOS = 1;

const obiecany = () => require('./package.json').build.mac.minimumSystemVersion;

function porownaj(a, b) {
  const [x, y] = [a, b].map((w) => String(w).split('.').map(Number));
  for (let i = 0; i < 3; i += 1) {
    const roznica = (x[i] || 0) - (y[i] || 0);
    if (roznica) return roznica;
  }
  return 0;
}

const wersja = (n) => [n >>> 16, (n >>> 8) & 255, n & 255].join('.').replace(/^(\d+\.\d+)\.0$/, '$1');

/**
 * Najniższy macOS, na którym wczyta się plik (część dla Apple Silicon). null: to nie jest Mach-O dla tego procesora.
 * Rzuca, gdy Mach-O nie mówi, czego wymaga: nieznane nie może wyglądać jak sprawdzone.
 */
function wymaga(plik) {
  const fd = fs.openSync(plik, 'r');
  try {
    const czytaj = (od, ile) => {
      const b = Buffer.alloc(ile);
      return b.subarray(0, fs.readSync(fd, b, 0, ile, od));
    };
    let poczatek = 0;
    let glowa = czytaj(0, 8);
    if (glowa.length < 8) return null;
    const magia = glowa.readUInt32BE(0);
    if (magia === 0xcafebabe || magia === 0xcafebabf) {
      const ile = glowa.readUInt32BE(4);
      if (ile > 20) return null; // plik .class Javy ma tę samą sygnaturę
      const krok = magia === 0xcafebabf ? 32 : 20;
      const spis = czytaj(8, ile * krok);
      poczatek = -1;
      for (let o = 0; o + krok <= spis.length; o += krok) {
        if (spis.readUInt32BE(o) !== ARM64) continue;
        poczatek = krok === 32 ? Number(spis.readBigUInt64BE(o + 8)) : spis.readUInt32BE(o + 8);
      }
      if (poczatek < 0) return null;
    }
    glowa = czytaj(poczatek, 32);
    if (glowa.length < 32 || glowa.readUInt32LE(0) !== 0xfeedfacf || glowa.readUInt32LE(4) !== ARM64) return null;
    const polecenia = czytaj(poczatek + 32, glowa.readUInt32LE(20));
    for (let i = 0, o = 0; i < glowa.readUInt32LE(16) && o + 16 <= polecenia.length; i += 1) {
      const rodzaj = polecenia.readUInt32LE(o);
      if (rodzaj === LC_VERSION_MIN_MACOSX) return wersja(polecenia.readUInt32LE(o + 8));
      if (rodzaj === LC_BUILD_VERSION && polecenia.readUInt32LE(o + 8) === MACOS) return wersja(polecenia.readUInt32LE(o + 12));
      const rozmiar = polecenia.readUInt32LE(o + 4);
      if (rozmiar < 8) break;
      o += rozmiar;
    }
    throw new Error(`${plik}: nie da się odczytać, jakiego macOS wymaga`);
  } finally {
    fs.closeSync(fd);
  }
}

/** Sprawdza wszystkie pliki w katalogu (dowiązania pomija: ich cel jest sprawdzany na swoim miejscu). */
function sprawdz(katalog, granica) {
  const zaNowe = [];
  let sprawdzone = 0;
  const wejdz = (gdzie) => {
    for (const wpis of fs.readdirSync(gdzie, { withFileTypes: true })) {
      const pelna = path.join(gdzie, wpis.name);
      if (wpis.isDirectory()) wejdz(pelna);
      if (!wpis.isFile()) continue;
      const system = wymaga(pelna);
      if (!system) continue;
      sprawdzone += 1;
      if (porownaj(system, granica) > 0) zaNowe.push({ plik: path.relative(katalog, pelna).split(path.sep).join('/'), system });
    }
  };
  wejdz(katalog);
  zaNowe.sort((a, b) => porownaj(b.system, a.system) || a.plik.localeCompare(b.plik));
  return { sprawdzone, zaNowe };
}

function main([katalog]) {
  if (!katalog) return void console.log(obiecany());
  const granica = katalog.replace(/\/$/, '').endsWith('.app')
    ? execFileSync('plutil', ['-extract', 'LSMinimumSystemVersion', 'raw', path.join(katalog, 'Contents/Info.plist')], { encoding: 'utf8' }).trim()
    : obiecany();
  const { sprawdzone, zaNowe } = sprawdz(katalog, granica);
  if (!sprawdzone) throw new Error(`w ${katalog} nie ma żadnego programu ani biblioteki do sprawdzenia`);
  if (zaNowe.length) {
    for (const { plik, system } of zaNowe) console.error(`macOS ${system}  ${plik}`);
    throw new Error(
      `aplikacja obiecuje macOS ${granica}, a ${zaNowe.length} z ${sprawdzone} plików wymaga nowszego (lista wyżej). ` +
        'Weź wersję biblioteki dla starszego systemu (pyproject.toml, uv.lock) albo podnieś minimumSystemVersion i opisy.',
    );
  }
  console.log(`OK  wszystkie pliki (${sprawdzone}) działają na macOS ${granica} i nowszych`);
}

module.exports = { obiecany, porownaj, sprawdz, wymaga };

if (require.main === module) {
  try {
    main(process.argv.slice(2));
  } catch (e) {
    console.error(`BŁĄD  ${e.message}`);
    process.exit(1);
  }
}
