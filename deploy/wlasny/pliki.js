// Pliki dla własnych serwerów (deploy/wlasny) w tym samym magazynie co aplikacja, pod serwer/. Tylko nazwy z tej listy.

const TEKST = 'text/plain; charset=utf-8';
const JSON_ = 'application/json; charset=utf-8';
const PLIKI = {
  '/serwer.sh': ['serwer/serwer.sh', TEKST],
  '/pobierz/serwer/wydanie.json': ['serwer/wydanie.json', JSON_],
  '/pobierz/serwer/wydanie.json.sig': ['serwer/wydanie.json.sig', TEKST],
  '/pobierz/serwer/compose.yml': ['serwer/compose.yml', TEKST],
  '/pobierz/serwer/seccomp.json': ['serwer/seccomp.json', JSON_],
};

export function plikSerwera(sciezka) {
  const narzedzia = /^\/pobierz\/serwer\/(narzedzia-\d{1,12}\.pyz)$/.exec(sciezka);
  if (narzedzia) return [`serwer/${narzedzia[1]}`, 'application/octet-stream'];
  return Object.hasOwn(PLIKI, sciezka) ? PLIKI[sciezka] : null;
}
