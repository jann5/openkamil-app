'use strict';
// Electron odmawia blokady jednej aplikacji w dwóch zupełnie różnych przypadkach: gdy OpenKamil już działa (wtedy ta druga
// tylko pokazuje okno pierwszej i znika) i gdy w folderze danych nie da się nic zapisać, np. dysk jest pełny. W tym drugim
// aplikacja znikała bez słowa. Tu rozróżniamy oba przypadki, żeby człowiek zobaczył powód.
const fs = require('node:fs');
const path = require('node:path');

const PROBA_BAJTOW = 1024 * 1024; // jak w src/openkamil/przyczyna_startu.py: pełny dysk APFS przyjmuje jeszcze drobne pliki
const PELNY = ['ENOSPC', 'EDQUOT'];

function zyje(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (e) {
    return e.code === 'EPERM'; // działa, tylko na innym koncie
  }
}

/** Czy blokadę trzyma działająca aplikacja. Mac i Linux: link SingletonLock → komputer-PID, Windows: otwarty plik lockfile. */
function dzialaDruga(katalog, { windows = process.platform === 'win32', czyZyje = zyje } = {}) {
  try {
    if (windows) return fs.existsSync(path.join(katalog, 'lockfile'));
    const pid = Number(fs.readlinkSync(path.join(katalog, 'SingletonLock')).split('-').pop());
    return Number.isInteger(pid) && pid > 0 && czyZyje(pid);
  } catch {
    return false;
  }
}

/** Kod błędu przy próbie zapisu w folderze danych albo null, gdy zapis działa. */
function bladZapisu(katalog, pliki = fs) {
  const plik = path.join(katalog, `.proba-zapisu-${process.pid}`);
  let f = null;
  try {
    pliki.mkdirSync(katalog, { recursive: true });
    f = pliki.openSync(plik, 'w', 0o600);
    const tresc = Buffer.alloc(PROBA_BAJTOW);
    for (let n = 0; n < tresc.length; ) n += pliki.writeSync(f, tresc, n);
    pliki.fsyncSync(f);
    return null;
  } catch (e) {
    return e.code || String(e.message || e);
  } finally {
    try {
      if (f !== null) pliki.closeSync(f);
    } catch {
      /* zapis i tak się nie udał */
    }
    try {
      pliki.rmSync(plik, { force: true });
    } catch {
      /* jak wyżej */
    }
  }
}

/** Czemu nie ma blokady: null, gdy działa druga aplikacja (albo zapis działa i nie ma czego zgłosić), inaczej powód. */
function powod(katalog, { pliki = fs, ...opcje } = {}) {
  if (dzialaDruga(katalog, opcje)) return null;
  const kod = bladZapisu(katalog, pliki);
  if (!kod) return null;
  return { klucz: PELNY.includes(kod) ? 'brak_miejsca' : 'brak_zapisu', kod, katalog };
}

/** Okienko dla powodu. Bez „Zapisz raport”: Kamil jeszcze nie ruszył, więc w dzienniku nic o tym nie ma. */
function okienko({ klucz, kod, katalog }, t = require('./teksty-aplikacji').t().start) {
  const [message, opis] = t.przyczyny[klucz];
  return {
    type: 'warning',
    title: 'OpenKamil',
    message,
    detail: klucz === 'brak_zapisu' ? `${t.bladZapisu[kod] || t.bladZapisu.inny(kod)}\n\n${opis}\n\n${katalog}` : opis,
    buttons: [t.sprobuj, t.zamknij],
    defaultId: 0,
    cancelId: 1,
  };
}

module.exports = { dzialaDruga, bladZapisu, powod, okienko };
