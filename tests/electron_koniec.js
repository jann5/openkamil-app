// Wczytywane przed skryptem okna (electron -r), tylko na Windowsie i tylko w testach. Mac i Linux kończą okno
// sygnałem SIGTERM, a Windows sygnału nie ma: „zakończ proces” ubija go w pół zapisu, bez ciasteczek na dysku.
// Aplikacja kończy się tam zwykłym app.quit(), więc test prosi o to samo: tworzy plik i czeka.
const fs = require('node:fs');
const { app } = require('electron');

const znak = process.env.OPENKAMIL_TEST_KONIEC;
if (znak) {
  const zegar = setInterval(() => {
    if (!fs.existsSync(znak)) return;
    clearInterval(zegar);
    app.quit();
  }, 100);
}
