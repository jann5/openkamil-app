// Kod z maila zamiast hasła. Ten sam ekran zakłada konto i loguje, a odpowiedź nie zdradza, czy konto już jest.

import { DOBA, GODZINA, MINUTA, hmac, ipSkrot, jezykZ, json, limit, losowy, obiektJson, odmowa, pierwszy, skrot, sql, zaCzas, zmien } from './wspolne.js';
import { naHtml, naTekst } from './wyglad-maila.js';
import { LOGO_PNG } from './logo.js';
import { nowaSesja, opisUrzadzenia } from './urzadzenia.js';
import { WARUNKI, mailZKodem, stop } from './teksty.js';
import { zaloguj } from './dziennik.js';

export const WAZNY = 10 * MINUTA;
export const PROB = 5;
const ZNAKI = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'; // 32 znaki bez 0, O, 1 i I, które łatwo pomylić
const ILE = 8;

/** Adres z formularza w jednym zapisie. Pusty, gdy to nie jest adres. Mail idzie zawsze na ten zapis, więc nikt nie wejdzie adresem, który tylko podobnie wygląda. */
export function czytajEmail(v) {
  const email = typeof v === 'string' ? v.normalize('NFC').trim().toLowerCase() : '';
  return email.length <= 254 && /^[^\s\p{C}@<>()",;:]+@[^\s\p{C}@<>()",;:]+\.[^\s\p{C}@<>()",;:]{2,}$/u.test(email) ? email : '';
}

export const nowyKod = () => [...crypto.getRandomValues(new Uint8Array(ILE))].map(b => ZNAKI[b & 31]).join('');
export const czystyKod = t => (typeof t === 'string' ? t.toUpperCase().replace(/[^A-Z0-9]/g, '') : '');
const skrotKodu = (env, email, kod) => hmac(env.SEKRET, `kod:${email}:${kod}`);

/** Jedna skrzynka miewa wiele zapisów (`ja+1@…`, kropki w Gmailu), a limit ma chronić skrzynkę. Do wysyłki idzie adres bez zmian. */
export function skrzynka(email) {
  const [, nazwa, domena] = /^(.*)@(.*)$/.exec(email);
  const bez = nazwa.replace(/(.)\+.*$/, '$1');
  return /^(gmail|googlemail)\.com$/.test(domena) ? `${bez.replace(/\./g, '')}@gmail.com` : `${bez}@${domena}`;
}

/** Klucz przypomnienia: jeden na skrzynkę, niezależnie od zapisu adresu. */
export const znakPrzypomnienia = (env, email) => hmac(env.SEKRET, `przypomnienie:${skrzynka(email)}`);

/** Zero, gdy próba mieści się w limicie, inaczej ile trzeba czekać. */
const czekac = (...x) => limit(...x).then(() => 0, e => {
  if (e.status === 429) return Number(e.naglowki['retry-after']) * 1000;
  throw e;
});

/**
 * Limit chroni skrzynkę przed zasypaniem, ale obcy nie może nim zamknąć właścicielowi drogi: na jego adres co 10 minut i tak wychodzi mail.
 * Kod pasuje do adresu, nie do tego, kto o niego prosił, więc w skrzynce zawsze leży kod, którym właściciel wejdzie.
 * `dalej` idzie przed `zawsze`: kto wyczerpał swój limit, nie może zająć cudzej kolejki bez wysłania maila.
 */
async function czekacNaMail(env, l, teraz) {
  if (!(await czekac(env, l.stad, 5, GODZINA, teraz)) && !(await czekac(env, l.razem, 8, GODZINA, teraz))) return 0;
  return await czekac(env, l.dalej, 10, GODZINA, teraz) || czekac(env, l.zawsze, 1, WAZNY, teraz);
}

export const doCzytania = kod => `${kod.slice(0, 4)}-${kod.slice(4)}`;

export const ulozMail = (env, email, jezyk, m, naglowki) => ({
  to: email,
  from: env.POCZTA_OD,
  subject: m.temat,
  text: naTekst(m),
  html: naHtml(m, jezyk),
  attachments: [{ filename: 'openkamil.png', type: 'image/png', disposition: 'inline', contentId: 'znak', content: LOGO_PNG }],
  headers: { 'Auto-Submitted': 'auto-generated', ...naglowki },
});

export async function wyslij(env, email, jezyk, m) {
  const wiadomosc = ulozMail(env, email, jezyk, m);
  // Człowiek czeka przy ekranie, więc bez kolejki: druga próba od razu, z tym samym kodem.
  await env.POCZTA.send(wiadomosc).catch(() => env.POCZTA.send(wiadomosc));
}

export function tylkoTestujacy(env, email, jezyk) {
  if (env.KONTO === 'test' && !(env.TEST_ADRESY || '').toLowerCase().split(/[\s,]+/).includes(email)) throw stop(403, 'proba', jezyk);
}

/** Ile maili wyszło w ostatniej dobie, w kubełkach godzinowych. Przypomnienia sprawdzają to, żeby zostawić miejsce dla kodów. */
export const zaliczMail = (env, teraz) => zmien(
  env, 'INSERT INTO limity (klucz, ile, koniec) VALUES (?1, 1, ?2) ON CONFLICT (klucz) DO UPDATE SET ile = ile + 1',
  `poczta:${Math.floor(teraz / GODZINA)}`, (Math.floor(teraz / GODZINA) + 1) * GODZINA + DOBA,
);
export const wDobie = async (env, teraz) => (await pierwszy(env, "SELECT COALESCE(SUM(ile), 0) AS ile FROM limity WHERE klucz LIKE 'poczta:%' AND koniec > ?1", teraz)).ile;

/** Na wypadek, gdyby ktoś rozsyłał nasze maile do obcych z wielu sieci. */
export async function bezpiecznik(env, teraz, jezyk) {
  if (!(await czekac(env, 'maile', Number(env.MAILE_NA_GODZINE) || 300, GODZINA, teraz))) return zaliczMail(env, teraz).catch(e => zaloguj('licznik maili', e)); // sam licznik nie zatrzyma kodu
  zaloguj('limit maili', { kod: 'pelny' });
  throw stop(503, 'poczta', jezyk);
}

export async function wyslijKod(env, req, teraz, jezykOkna) {
  const d = await obiektJson(req);
  const jezyk = d.jezyk ? jezykZ(d.jezyk) : jezykOkna;
  const email = czytajEmail(d.email);
  if (!email) throw odmowa(400, 'email', jezyk);
  tylkoTestujacy(env, email, jezyk);
  const ip = await ipSkrot(env, req);
  await limit(env, `prosba:${ip}`, 60, GODZINA, teraz, jezyk); // całe biuro bywa za jednym adresem
  const adres = await hmac(env.SEKRET, `skrzynka:${skrzynka(email)}`);
  const l = { stad: `kod:${adres}:${ip}`, razem: `kod:${adres}`, dalej: `kod_dalej:${adres}:${ip}`, zawsze: `kod_zawsze:${await hmac(env.SEKRET, `adres:${email}`)}` };
  let wazny = teraz + WAZNY;
  const czekaj = await czekacNaMail(env, l, teraz);
  if (!czekaj) {
    await bezpiecznik(env, teraz, jezyk);
    const kod = nowyKod();
    const kodSkrot = await skrotKodu(env, email, kod);
    await zmien(env, 'INSERT INTO kody (kod_skrot, email, wazny_do) VALUES (?1, ?2, ?3)', kodSkrot, email, wazny);
    try {
      await wyslij(env, email, jezyk, mailZKodem[jezyk](doCzytania(kod)));
    } catch (e) {
      zaloguj('mail z kodem', e);
      await env.BAZA.batch([
        sql(env, 'DELETE FROM kody WHERE kod_skrot = ?1', kodSkrot),
        // Nieudana wysyłka nie zużywa człowiekowi prób.
        sql(env, 'UPDATE limity SET ile = MAX(ile - 1, 0) WHERE klucz IN (?1, ?2)', l.stad, l.razem),
        sql(env, 'DELETE FROM limity WHERE klucz = ?1', l.zawsze),
      ]);
      throw stop(503, 'poczta', jezyk);
    }
  } else {
    // Mail z ostatnich 10 minut leży w skrzynce i dalej działa. Gdy go nie ma, mówimy uczciwie, kiedy wyjdzie następny.
    const k = await pierwszy(env, 'SELECT MAX(wazny_do) AS do FROM kody WHERE email = ?1 AND uzyty_przez IS NULL AND wazny_do > ?2', email, teraz);
    if (!k.do) throw zaCzas('za_duzo_prob', jezyk, czekaj);
    wazny = k.do;
  }
  const proba = losowy(32);
  await zmien(env, 'INSERT INTO proby (id_skrot, email, utworzono, warunki) VALUES (?1, ?2, ?3, ?4)', await skrot(proba), email, teraz, d.warunki === true ? WARUNKI : null);
  return json(200, { proba, wazny_s: Math.floor((wazny - teraz) / 1000), nowy_za_s: 30 });
}

export async function wejscie(env, req, teraz, jezyk) {
  const d = await obiektJson(req);
  await limit(env, `wejscie:${await ipSkrot(env, req)}`, 300, GODZINA, teraz, jezyk);
  const u = await opisUrzadzenia(d.urzadzenie, jezyk);
  const id = await skrot(typeof d.proba === 'string' ? d.proba : '');
  // Liczymy przed sprawdzeniem, jednym zapytaniem: równoległe zgadywanie też kosztuje próby.
  const p = await pierwszy(env, 'UPDATE proby SET ile = ile + 1 WHERE id_skrot = ?1 AND utworzono > ?2 AND ile < ?3 RETURNING email, ile, warunki', id, teraz - GODZINA, PROB);
  if (!p) throw await pierwszy(env, 'SELECT 1 FROM proby WHERE id_skrot = ?1 AND ile >= ?2', id, PROB) ? stop(403, 'proby', jezyk) : stop(410, 'wygasl', jezyk);

  const kodSkrot = await skrotKodu(env, p.email, czystyKod(d.kod));
  const k = await pierwszy(env, 'SELECT 1 FROM kody WHERE kod_skrot = ?1', kodSkrot);
  if (!k) {
    // Gdy żaden kod już nie działa, wpisywanie od nowa nic nie da.
    if (!(await pierwszy(env, 'SELECT 1 FROM kody WHERE email = ?1 AND wazny_do > ?2', p.email, teraz))) throw stop(410, 'wygasl', jezyk);
    throw p.ile >= PROB ? stop(403, 'proby', jezyk) : stop(403, 'zly', jezyk, { zostalo: PROB - p.ile });
  }
  // Kod działa raz. Powtórzyć może go tylko to samo urządzenie, bo mogła zginąć odpowiedź.
  const wziety = await zmien(env, 'UPDATE kody SET uzyty_przez = ?2 WHERE kod_skrot = ?1 AND wazny_do > ?3 AND (uzyty_przez IS NULL OR uzyty_przez = ?2)', kodSkrot, u.znak_skrot, teraz);
  if (!wziety) throw stop(410, 'wygasl', jezyk);
  return json(200, { ...(await nowaSesja(env, p.email, u, teraz, 'mail', p.warunki)), mail: p.email });
}
