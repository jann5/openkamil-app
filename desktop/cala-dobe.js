'use strict';
// „Ten Mac pracuje całą dobę”: Kamil na Macu, który stoi włączony (np. mały Mac w domu). Domyślnie wyłączone.
// Aplikacja robi dwie rzeczy: nie daje Macowi zasnąć z bezczynności, póki OpenKamil działa (ekran może zgasnąć),
// i startuje przy logowaniu. Ustawień systemu nie rusza: tylko je czyta, żeby okno pokazało, co jeszcze zostało człowiekowi.

const fs = require('node:fs');
const { execFile } = require('node:child_process');

/** Strony Ustawień systemowych, które otwiera okno (tylko te, żaden adres nie przychodzi ze strony). */
const USTAWIENIA = {
  energia: 'x-apple.systempreferences:com.apple.Battery-Settings.extension',
  logowanie: 'x-apple.systempreferences:com.apple.LoginItems-Settings.extension',
  uzytkownicy: 'x-apple.systempreferences:com.apple.Users-Groups-Settings.extension',
};

/** Wynik polecenia systemowego albo null, gdy się nie udało (wtedy okno mówi „sprawdź sam”, a nie zgaduje). */
const wykonaj = (program, argumenty) =>
  new Promise((ok) => {
    execFile(program, argumenty, { timeout: 4000, encoding: 'utf8' }, (blad, wyjscie) => ok(blad ? null : wyjscie));
  });

/** Co mówi system: sam odczyt, bez hasła administratora. null = nie wiadomo. */
async function czytajSystem(uruchom = wykonaj) {
  const [zasilanie, ustawienia, szyfrowanie, konto] = await Promise.all([
    uruchom('/usr/bin/pmset', ['-g', 'batt']),
    uruchom('/usr/bin/pmset', ['-g']),
    uruchom('/usr/bin/fdesetup', ['status']),
    uruchom('/usr/bin/defaults', ['read', '/Library/Preferences/com.apple.loginwindow', 'autoLoginUser']),
  ]);
  const poAwarii = ustawienia?.match(/^\s*autorestart\s+(\d)/m);
  const filevault = szyfrowanie === null ? null : /FileVault is On/i.test(szyfrowanie);
  return {
    laptop: zasilanie === null ? null : /InternalBattery/.test(zasilanie),
    naBaterii: zasilanie === null ? null : /'Battery Power'/.test(zasilanie),
    // Laptop nie ma tej opcji, a starszy Mac może jej nie pokazać: wtedy „nie wiadomo”.
    wstajePoAwarii: poAwarii ? poAwarii[1] !== '0' : null,
    filevault,
    // Przy włączonym FileVault system i tak pyta o hasło. Nazwa konta zostaje tutaj, okno jej nie potrzebuje.
    logujeSam: filevault === true ? false : filevault === null ? null : Boolean(konto?.trim()),
  };
}

/**
 * plik: gdzie zapisany jest wybór; blokada: powerSaveBlocker z Electrona;
 * logowanie: { czytaj() -> { openAtLogin, status }, ustaw(wlacz) }.
 */
function calaDobe({ plik, blokada, logowanie, uruchom, powiedz = console.error }) {
  let id = null;
  const zapis = () => {
    try {
      return JSON.parse(fs.readFileSync(plik, 'utf8')) || {};
    } catch {
      return {};
    }
  };
  const trzyma = () => id !== null && blokada.isStarted(id);
  const trzymaj = (wl) => {
    if (wl && !trzyma()) id = blokada.start('prevent-app-suspension');
    if (!wl && id !== null) {
      if (blokada.isStarted(id)) blokada.stop(id);
      id = null;
    }
  };

  async function stan() {
    const start = logowanie.czytaj();
    return {
      wlaczone: zapis().wlaczone === true,
      nieZasypia: trzyma(),
      // macOS może czekać, aż człowiek sam pozwoli aplikacji otwierać się przy logowaniu.
      startPrzyLogowaniu: start.status === 'requires-approval' ? 'zgoda' : start.openAtLogin ? 'tak' : 'nie',
      ...(await czytajSystem(uruchom)),
    };
  }

  /** Tylko po kliknięciu człowieka. Wyłączenie oddaje start przy logowaniu, jeśli włączyło go to ustawienie. */
  async function ustaw(wl) {
    const bylo = zapis();
    const start = logowanie.czytaj().openAtLogin;
    const nasz = wl ? bylo.startNasz === true || !start : false;
    fs.writeFileSync(plik, JSON.stringify({ wlaczone: wl, startNasz: nasz }));
    trzymaj(wl);
    if (wl && !start) logowanie.ustaw(true);
    if (!wl && bylo.startNasz === true && start) logowanie.ustaw(false);
    return stan();
  }

  /** Przy starcie aplikacji: wraca tylko blokada zasypiania. Startu przy logowaniu nie włączamy drugi raz za człowieka. */
  function poStarcie() {
    try {
      trzymaj(zapis().wlaczone === true);
    } catch (e) {
      powiedz('cała doba:', e?.message || e);
    }
  }

  return { stan, ustaw, poStarcie };
}

module.exports = { calaDobe, czytajSystem, USTAWIENIA };
