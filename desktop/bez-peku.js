'use strict';
// Próby aplikacji (--sejf-plik, a przy samej przeglądarce Kamila --przegladarka-sam) nie sięgają do pęku logowania:
// leży w nim prawdziwy klucz do haseł człowieka, który ma OpenKamil na tym samym komputerze. Klucz sejfu powstaje wtedy
// w katalogu danych próby, a hasła baz danych czekają na zwykłe uruchomienie. To jedyne miejsce, które o tym decyduje.

const bezPeku = (argv = process.argv) => argv.includes('--sejf-plik') || argv.includes('--przegladarka-sam');

/** Przed „ready”: silnik przeglądarki też szyfruje kluczem z pęku („OpenKamil Safe Storage”), więc dostaje zastępczy. */
function przelaczniki(app, argv = process.argv, system = process.platform) {
  if (!bezPeku(argv)) return;
  if (system === 'darwin') app.commandLine.appendSwitch('use-mock-keychain');
  if (system === 'linux') app.commandLine.appendSwitch('password-store', 'basic');
}

/** Z czym uruchomić aplikację ponownie poza app.relaunch() (po aktualizacji). Zwykła aplikacja: bez argumentów. */
const argumenty = (argv = process.argv) =>
  bezPeku(argv) ? argv.filter((a) => a === '--sejf-plik' || a === '--bez-autostartu' || a.startsWith('--user-data-dir=')) : [];

module.exports = { bezPeku, przelaczniki, argumenty };
