'use strict';
// Pliki tymczasowe testów aplikacji w jednym folderze na proces, kasowanym na końcu. Wystarczy
// `require('./miejsce-testow')` na górze pliku testów: od tej chwili os.tmpdir() wskazuje ten folder, także
// w podprocesach. Po przebiegu ubitym sprząta następny, bo po numerze widzi, że tamtego procesu już nie ma.
// Do aplikacji ten plik nie wchodzi. Odpowiednik dla testów w Pythonie: tests/miejsce_testow.py.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const NAZWA = /^okt-(\d+)-[A-Za-z0-9_]+$/;

function zyje(pid) {
  try {
    process.kill(pid, 0); // sygnał 0 tylko sprawdza, także na Windowsie
    return true;
  } catch (e) {
    return e.code !== 'ESRCH';
  }
}

function usun(folder) {
  try {
    fs.rmSync(folder, { recursive: true, force: true, maxRetries: 3 });
  } catch {
    // Zostaje następnemu przebiegowi.
  }
}

function posprzatajStare(gdzie) {
  const usuniete = [];
  for (const nazwa of fs.readdirSync(gdzie)) {
    const m = NAZWA.exec(nazwa);
    if (!m || zyje(Number(m[1]))) continue;
    const p = path.join(gdzie, nazwa);
    const st = fs.lstatSync(p, { throwIfNoEntry: false });
    if (!st || !st.isDirectory() || (process.getuid && st.uid !== process.getuid())) continue;
    usun(p);
    usuniete.push(nazwa);
  }
  return usuniete;
}

if (!process.env.OPENKAMIL_ZOSTAW_PLIKI_TESTOW) {
  const gdzie = os.tmpdir();
  posprzatajStare(gdzie);
  const folder = fs.mkdtempSync(path.join(gdzie, `okt-${process.pid}-`));
  for (const z of ['TMPDIR', 'TEMP', 'TMP']) process.env[z] = folder;
  process.on('exit', () => usun(folder));
}

module.exports = { posprzatajStare };
