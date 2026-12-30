// Przygotowanie próby przycisku „Aktualizuj” na zainstalowanej aplikacji, bez klucza wydań:
//   node sprawdz_podmiana.js <app.asar zainstalowanej kopii> <instalator.exe> <opis wydania .json> <folder na wydanie>
// W tej jednej zainstalowanej kopii podmienia klucz publiczny na jednorazowy (ta sama długość, więc archiwum zostaje
// całe), a w folderze kładzie instalator i wersja.json z wyższym numerem, podpisany tym kluczem. Instalator się nie
// zmienia: po aktualizacji w aplikacji znowu jest prawdziwy klucz i po tym widać, że pliki naprawdę się podmieniły.
'use strict';

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const podpis = require('./podpis-aktualizacji');

function podmienKlucz(asar, stary, nowy) {
  if (Buffer.byteLength(stary) !== Buffer.byteLength(nowy)) throw new Error('klucze mają różną długość');
  const dane = fs.readFileSync(asar);
  const miejsce = dane.indexOf(stary);
  if (miejsce < 0) throw new Error(`w ${asar} nie ma klucza wydań`);
  dane.write(nowy, miejsce);
  fs.writeFileSync(asar, dane);
}

function przygotuj(asar, instalator, opis, folder) {
  const { privateKey } = crypto.generateKeyPairSync('ed25519');
  const { klucze } = JSON.parse(fs.readFileSync(path.join(__dirname, 'klucze-aktualizacji.json'), 'utf8'));
  podmienKlucz(asar, klucze[0], podpis.zapisKlucza(privateKey));
  const { windows } = JSON.parse(fs.readFileSync(opis, 'utf8'));
  const wpis = { ...windows, wydanie: windows.wydanie + 1, url: `/${path.basename(instalator)}` };
  wpis.podpis = podpis.podpisz(privateKey, 'windows', wpis);
  fs.mkdirSync(folder, { recursive: true });
  fs.copyFileSync(instalator, path.join(folder, path.basename(instalator)));
  fs.writeFileSync(path.join(folder, 'wersja.json'), JSON.stringify({ windows: wpis }));
  return wpis;
}

module.exports = { przygotuj };
if (require.main === module) {
  const wpis = przygotuj(...process.argv.slice(2, 6));
  console.log(`Próbne wydanie ${wpis.wydanie} gotowe.`);
}
