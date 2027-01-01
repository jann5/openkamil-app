// Przycisk „Połącz z tym komputerem” od Kamila w Teams: strona centrali otwiera openkamil://teams?z=<jednorazowy link>.
// Link może podsunąć każda strona, więc przechodzi tylko w znanym kształcie i sam niczego nie łączy: okno aplikacji
// najpierw pokazuje, z kim łączy, a klika człowiek (web/aplikacja/src/onboarding/teamsLink.ts).
'use strict';

const LINK = /^[0-9a-f]{64}$/;
let czeka = null;

/** Link z adresu albo null. */
function zAdresu(adres) {
  let u;
  try {
    u = new URL(adres);
  } catch {
    return null;
  }
  const z = u.searchParams.get('z') || '';
  return u.protocol === 'openkamil:' && u.hostname === 'teams' && LINK.test(z) ? z : null;
}

/** Zapamiętuje link, aż odbierze go ekran (nowszy zastępuje starszy). True: w adresie był link. */
function przyjmij(adres) {
  const z = zAdresu(adres);
  if (z) czeka = z;
  return z !== null;
}

/** Ekran odbiera link raz. */
function odbierz() {
  const z = czeka;
  czeka = null;
  return z;
}

module.exports = { zAdresu, przyjmij, odbierz };
