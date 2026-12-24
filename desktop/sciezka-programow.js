// PATH dla Kamila na Macu. Bierzemy go z powłoki logowania właściciela (to samo, co widzi w Terminalu: Homebrew,
// nvm, pyenv, własne foldery), a stałe foldery Homebrew i /usr/local dokładamy jako zapas. Reszta środowiska
// Kamila nadal jest budowana od zera, bez zmiennych z powłoki.
const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const UZYTKOWNIKA = ['/opt/homebrew/bin', '/opt/homebrew/sbin', '/usr/local/bin', '/usr/local/sbin'];
const SYSTEMOWE = ['/usr/bin', '/bin', '/usr/sbin', '/sbin'];
const ZNANE_POWLOKI = new Set(['zsh', 'bash', 'sh', 'ksh', 'fish', 'dash', 'tcsh', 'csh']);
const ZNACZNIK = '__OPENKAMIL_PATH__';
const LIMIT_MS = 5000;

// Wyciąga PATH z wyjścia powłoki (pliki startowe mogą coś wypisać, więc szukamy między znacznikami).
function zWyjscia(tekst) {
  const m = new RegExp(`${ZNACZNIK}([\\s\\S]*?)${ZNACZNIK}`).exec(tekst || '');
  if (!m) return [];
  // fish oddziela elementy spacją, pozostałe powłoki dwukropkiem.
  const czesci = m[1].includes(':') ? m[1].split(':') : m[1].split(/\s+/);
  return czesci.map((k) => k.trim()).filter((k) => path.isAbsolute(k));
}

function zPowlokiLogowania(powloka = process.env.SHELL, uruchom = spawnSync) {
  const nazwa = path.basename(powloka || '');
  const program = powloka && ZNANE_POWLOKI.has(nazwa) ? powloka : '/bin/zsh';
  try {
    const w = uruchom(program, ['-lic', `printf '%s%s%s' '${ZNACZNIK}' "$PATH" '${ZNACZNIK}'`], {
      timeout: LIMIT_MS,
      maxBuffer: 64 * 1024,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
      env: { HOME: process.env.HOME, USER: process.env.USER, LOGNAME: process.env.LOGNAME, TERM: 'dumb' },
    });
    return zWyjscia(w && w.stdout);
  } catch {
    return [];
  }
}

let zapamietana = null;

function sciezkaProgramow({ istnieje = (k) => fs.existsSync(k), zPowloki = zPowlokiLogowania, odNowa = false } = {}) {
  if (zapamietana && !odNowa) return zapamietana;
  const wszystkie = [...zPowloki(), ...UZYTKOWNIKA.filter((k) => istnieje(k)), ...SYSTEMOWE];
  zapamietana = [...new Set(wszystkie)].join(':');
  return zapamietana;
}

module.exports = { sciezkaProgramow, zPowlokiLogowania, zWyjscia, UZYTKOWNIKA, SYSTEMOWE };
