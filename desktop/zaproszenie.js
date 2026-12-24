// Zaproszenie do zespołu niesione ze strony do aplikacji: openkamil://otworz?dolacz=<team_id Slacka>&zespol=<nazwa>.
// Link może podsunąć każda strona, więc przechodzi tylko identyfikator w znanym kształcie i krótka nazwa do pokazania.
// Niczego nie łączy: ekran podpowiada „Dołącz do … w Slacku”, a klika człowiek.
'use strict';

const ZESPOL_SLACKA = /^[TE][A-Z0-9]{2,20}$/;
let czeka = null;

/** { zespol, nazwa } albo null, gdy w adresie nie ma poprawnego zaproszenia. */
function zAdresu(adres) {
  let u;
  try {
    u = new URL(adres);
  } catch {
    return null;
  }
  const zespol = u.searchParams.get('dolacz') || '';
  if (u.protocol !== 'openkamil:' || u.hostname !== 'otworz' || !ZESPOL_SLACKA.test(zespol)) return null;
  const nazwa = (u.searchParams.get('zespol') || '').replace(/[\p{C}\s]+/gu, ' ').trim().slice(0, 80);
  return { zespol, nazwa };
}

/** Zapamiętuje zaproszenie z adresu, aż odbierze je ekran. True: w adresie było zaproszenie. */
function przyjmij(adres) {
  const z = zAdresu(adres);
  if (z) czeka = z;
  return z !== null;
}

/** Ekran odbiera zaproszenie raz. */
function odbierz() {
  const z = czeka;
  czeka = null;
  return z;
}

module.exports = { zAdresu, przyjmij, odbierz };
