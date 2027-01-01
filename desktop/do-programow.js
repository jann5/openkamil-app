'use strict';
// Mac: kopia uruchomiona spoza folderu Aplikacje (z obrazu dysku, z Pobranych, z folderu tymczasowego systemu) raz pyta, czy
// przenieść ją do Aplikacji. Stamtąd system pamięta zgody, a aktualizacje mają dokąd trafić. Dane i zalogowania leżą
// osobno, więc zostają. Odmowa ani błąd nie zatrzymują startu.

const fs = require('node:fs');
const path = require('node:path');
const { bezPeku } = require('./bez-peku');

const PROGRAMY = '/Applications';
const PROBNE = ['--bez-autostartu', '--w-tle', '--user-data-dir'];

/** Zwykła wydana kopia uruchomiona przez człowieka. Kopie próbne mają inną nazwę, kanał albo własne dane. */
const zwyklaKopia = ({ system, spakowana, nazwa, kanal, argv }) =>
  system === 'darwin' && spakowana && nazwa === 'OpenKamil' && !kanal && !bezPeku(argv) && !argv.some((a) => PROBNE.includes(a.split('=')[0]));

function wydanie(pakiet) {
  try {
    const w = JSON.parse(fs.readFileSync(path.join(pakiet, 'Contents', 'Resources', 'app.asar', 'wydanie.json'), 'utf8')).wydanie;
    return Number.isInteger(w) ? w : 0;
  } catch {
    return 0;
  }
}

/**
 * Co stoi na drodze: '' (można), 'prawa' (bez zapisu system prosiłby o hasło administratora i nadpisał kopię bez pytania)
 * albo 'nowsza' (w Aplikacjach jest już nowsza wersja, więc tej na nią nie kładziemy).
 */
function przeszkoda(cel, moje, { zapis = (p) => fs.accessSync(p, fs.constants.W_OK), jest = fs.existsSync, numer = wydanie } = {}) {
  try {
    zapis(path.dirname(cel));
    if (!jest(cel)) return '';
    zapis(cel);
  } catch {
    return 'prawa';
  }
  return numer(cel) > moje ? 'nowsza' : '';
}

/**
 * Zwraca true tylko wtedy, gdy kopia już się przenosi: aplikacja zaraz się zamknie i otworzy z Aplikacji, więc start
 * trzeba przerwać. W każdym innym przypadku start idzie dalej.
 */
async function zapytaj({ app, dialog, dane, argv = process.argv, system = process.platform, kanal, moje, teksty: t, zLinku = false, pytanie = () => {}, dysk }) {
  const znacznik = path.join(dane, 'pytanie-o-programy');
  let zgoda = false;
  try {
    if (!zwyklaKopia({ system, spakowana: app.isPackaged, nazwa: app.getName(), kanal, argv })) return false;
    if (app.isInApplicationsFolder()) {
      fs.rmSync(znacznik, { force: true }); // następna kopia pobrana ręcznie znów może zapytać
      return false;
    }
    // Start z linku albo razem z komputerem: człowiek robi coś innego, a link by przepadł. Zapytamy przy zwykłym otwarciu.
    if (zLinku || fs.existsSync(znacznik) || app.getLoginItemSettings().wasOpenedAtLogin) return false;
    const cel = path.join(PROGRAMY, path.basename(path.resolve(app.getPath('exe'), '..', '..', '..')));
    if (przeszkoda(cel, moje, dysk)) return false;
    // Zapis przed pytaniem: nawet gdy coś pójdzie źle, następny start już nie pyta.
    fs.mkdirSync(dane, { recursive: true });
    fs.writeFileSync(znacznik, new Date().toISOString());
    pytanie();
    app.focus({ steal: true });
    const { response } = await dialog.showMessageBox({
      type: 'info',
      message: t.pytanie,
      detail: t.opis,
      buttons: [t.przenies, t.nieTeraz],
      defaultId: 0,
      cancelId: 1,
    });
    zgoda = response === 0;
    if (!zgoda) return false;
    // Starsza kopia idzie do Kosza. Działającej nie ruszamy.
    if (app.moveToApplicationsFolder({ conflictHandler: (konflikt) => konflikt === 'exists' })) return true;
  } catch (e) {
    console.error('nie przeniesiono do Aplikacji:', e?.message || e);
  }
  if (zgoda) await dialog.showMessageBox({ type: 'info', message: t.nieUdalo, detail: t.recznie }).catch(() => {});
  return false;
}

module.exports = { zapytaj, zwyklaKopia, przeszkoda };
