// Lista urządzeń konta i ich sesje. Wpis na liście niczego nie otwiera: o dostępie decyduje komputer z Kamilem (gałąź 5).

import { DOBA, GODZINA, MINUTA, bearer, ipSkrot, iso, json, limit, losowy, nowyId, obiektJson, odmowa, pierwszy, skrot, sql, wszystkie, zmien } from './wspolne.js';
import { stop, tekst } from './teksty.js';

const SESJA = 180 * DOBA; // od ostatniego użycia
const PO_ZMIANIE = 10 * MINUTA;
const ODSWIEZ = 5 * MINUTA;
const WPUST = 15 * MINUTA; // kod QR działa 5 minut, a telefon może dokończyć wejście chwilę po połączeniu
const NAJWIECEJ = 50;
const RODZAJE = ['komputer', 'serwer', 'telefon', 'przegladarka'];

/** Jedna linia bez znaków sterujących i odwracających tekst, żeby nazwa nie udawała czegoś innego na ekranie zgody. */
const czystaNazwa = t => (typeof t === 'string' ? [...t.normalize('NFC').replace(/[\p{C}\p{Zl}\p{Zp}\s]+/gu, ' ').trim()].slice(0, 60).join('').trim() : '');
const zKamilem = (rodzaj, kamil) => (kamil === true && (rodzaj === 'komputer' || rodzaj === 'serwer') ? 1 : 0);

export async function opisUrzadzenia(d, jezyk) {
  if (!d || typeof d !== 'object' || !/^[0-9a-f]{64}$/.test(d.znak) || !RODZAJE.includes(d.rodzaj)) throw stop(400, 'urzadzenie', jezyk);
  return {
    znak_skrot: await skrot(d.znak),
    rodzaj: d.rodzaj,
    nazwa: czystaNazwa(d.nazwa) || tekst(jezyk, 'nazwy')[d.rodzaj],
    kamil: zKamilem(d.rodzaj, d.kamil),
    klucz: d.rodzaj === 'komputer' && /^[\w-]{87}$/.test(d.klucz) ? d.klucz : null, // 65 bajtów: klucz publiczny P-256
  };
}

/** Podpis jest dla komputera z Kamilem. Nieczytelny traktujemy jak brak, bo odłączenie zgubionego telefonu ma zadziałać zawsze. */
const czytajPodpis = async req => {
  const { podpis } = await obiektJson(req.clone()).catch(() => ({}));
  return typeof podpis === 'string' && /^[\w.~-]{1,4000}$/.test(podpis) ? podpis : null;
};

const koniecSesji = (env, teraz, konto, warunek, ...p) => sql(env, `UPDATE sesje SET koniec = ?1 WHERE koniec IS NULL AND urzadzenie_id IN (SELECT id FROM urzadzenia WHERE konto_id = ?2 AND ${warunek})`, teraz, konto, ...p);

/**
 * Odłącza od konta i zostawia o tym wiadomość dla komputera z Kamilem, także takiego, który teraz śpi. Komputer bez ważnego podpisu tylko
 * wstrzymuje dostęp: odłączyć może też złodziej skrzynki, a telefon właściciela ma wtedy dalej móc zatrzymać odzyskanie.
 * Raz podany podpis nie znika po odłączeniu bez podpisu, a nazwa i znak zostają, żeby to samo urządzenie mogło wrócić na swoje miejsce.
 */
const odlacz = (env, teraz, konto, podpis, warunek, ...p) => [
  koniecSesji(env, teraz, konto, warunek.replaceAll('?4', '?3'), ...p),
  sql(env, `UPDATE urzadzenia SET podpis = COALESCE(?3, podpis), odlaczone = CASE WHEN na_liscie = 1 OR odlaczone IS NULL THEN ?1 ELSE odlaczone END, na_liscie = 0
    WHERE konto_id = ?2 AND ${warunek}`, teraz, konto, podpis, ...p),
];

const NADMIAR = 'id IN (SELECT id FROM urzadzenia WHERE konto_id = ?2 AND na_liscie = 1 AND znak_skrot IS NOT (SELECT komputer FROM konta WHERE id = ?2) ORDER BY ostatnio DESC, od DESC LIMIT -1 OFFSET ?3)';

/**
 * Zakłada konto, gdy go nie ma, i loguje urządzenie. Ten sam telefon po ponownym zalogowaniu wraca na swoje miejsce.
 * Komputer, który założył konto, zostaje jedynym, który potwierdza zmianę maila i usunięcie. Zapis powstaje razem z kontem i nigdy się nie zmienia.
 */
export async function nowaSesja(env, email, u, teraz, wejscie = 'mail', warunki = null) {
  await zmien(
    env,
    // Przyjęte warunki zapisują się raz, a potem dopiero przy nowszej wersji.
    `INSERT INTO konta (id, email, utworzono, komputer, klucz, slyszany, warunki, warunki_przyjeto) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)
     ON CONFLICT (email) DO UPDATE SET warunki = excluded.warunki, warunki_przyjeto = excluded.warunki_przyjeto WHERE excluded.warunki > COALESCE(konta.warunki, '')`,
    nowyId('kon'), email, teraz, u.klucz && u.znak_skrot, u.klucz, u.klucz && teraz, warunki, warunki && teraz,
  );
  const konto = (await pierwszy(env, 'SELECT id FROM konta WHERE email = ?1', email)).id;
  const sesja = losowy(32);
  const TO = '(SELECT id FROM urzadzenia WHERE konto_id = ?1 AND znak_skrot = ?2)';
  const w = await env.BAZA.batch([
    sql(env, `INSERT INTO urzadzenia (id, konto_id, znak_skrot, nazwa, rodzaj, kamil, od, ostatnio, wejscie) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?7, ?8)
      ON CONFLICT (konto_id, znak_skrot) DO UPDATE SET rodzaj = excluded.rodzaj, kamil = MAX(kamil, excluded.kamil), na_liscie = 1, ostatnio = excluded.ostatnio, wejscie = excluded.wejscie
      RETURNING id`, nowyId('urz'), konto, u.znak_skrot, u.nazwa, u.rodzaj, u.kamil, teraz, wejscie),
    // Poprzedni klucz tego urządzenia dożywa chwili, bo aplikacja mogła jeszcze nie zapisać nowego.
    sql(env, `UPDATE sesje SET wazna_do = MIN(wazna_do, ?3) WHERE urzadzenie_id = ${TO}`, konto, u.znak_skrot, teraz + PO_ZMIANIE),
    sql(env, `INSERT INTO sesje (token_skrot, urzadzenie_id, od, wazna_do) VALUES (?3, ${TO}, ?4, ?5)`, konto, u.znak_skrot, await skrot(sesja), teraz, teraz + SESJA),
    // Zapas na nadużycia: przy pięćdziesięciu z listy schodzi najdawniej używane, bo odmowa zamknęłaby drogę komuś, kto ma w ręku tylko nowy telefon.
    // To nie jest odłączenie, więc komputer się o nim nie dowiaduje. Inaczej 50 logowań zabierałoby dostęp właścicielowi.
    // Komputer, który założył konto, nie schodzi nigdy.
    koniecSesji(env, teraz, konto, NADMIAR, NAJWIECEJ),
    sql(env, `UPDATE urzadzenia SET na_liscie = 0 WHERE konto_id = ?2 AND ${NADMIAR.replace('?3', '?1')}`, NAJWIECEJ, konto),
  ]);
  return { sesja, urzadzenie: w[0].results[0].id };
}

/** Komputer z Kamilem także po wylogowaniu. */
const KAMIL = s => s.kamil && s.wazna_do > s.teraz;
/**
 * Komputer, który założył konto: usunie je także wylogowany, odłączony i po wygaśnięciu sesji. Sesja mówi wtedy tylko, o które konto
 * chodzi, a rozstrzyga podpis. Inaczej ktoś ze skrzynką odłączałby go bez końca i blokował właściciela.
 */
export const ZALOZYCIEL = s => s.potwierdza;
/** Maila zmieni także wylogowany, ale po odłączeniu dopiero, gdy znowu się zaloguje. Inaczej skradziony i odłączony laptop przejąłby konto. */
export const ZALOZYCIEL_NA_LISCIE = s => s.potwierdza && s.na_liscie;
/** Odłączony pierwszy komputer ma wiedzieć, że zostało mu tylko usunięcie konta. */
const odlaczony = s => (s.potwierdza && !s.na_liscie ? { odlaczony: true } : {});

/** Kto pyta. `wylogowano` znaczy, że ktoś zakończył sesję celowo, a `zaloguj`, że klucz wygasł albo jest nieznany. `mimo`: kogo wpuścić i tak. */
export async function zSesji(env, req, teraz, jezyk, mimo = () => false) {
  const token = bearer(req);
  const s = token && await pierwszy(
    env,
    `SELECT s.token_skrot, s.wazna_do, s.koniec, u.id, u.konto_id, u.rodzaj, u.kamil, u.na_liscie, u.ostatnio, k.email, k.klucz, k.komputer = u.znak_skrot AS potwierdza
     FROM sesje s JOIN urzadzenia u ON u.id = s.urzadzenie_id JOIN konta k ON k.id = u.konto_id WHERE s.token_skrot = ?1`,
    await skrot(token),
  );
  if (!s) throw stop(401, 'zaloguj', jezyk);
  if ((s.koniec || s.wazna_do <= teraz) && !mimo({ ...s, teraz })) throw stop(401, s.koniec ? 'wylogowano' : 'zaloguj', jezyk, odlaczony(s));
  if (s.ostatnio < teraz - ODSWIEZ) {
    await env.BAZA.batch([
      sql(env, 'UPDATE urzadzenia SET ostatnio = ?2 WHERE id = ?1', s.id, teraz),
      // Klucz zastąpiony nowym logowaniem już się nie przedłuża.
      sql(env, 'UPDATE sesje SET wazna_do = ?2 WHERE token_skrot = ?1 AND wazna_do > ?3', s.token_skrot, teraz + SESJA, teraz + PO_ZMIANIE),
    ]);
  }
  return s;
}

/**
 * Komputer, który potwierdza zmianę maila i usunięcie konta, także wylogowany i odłączony. Null, gdy konto założył telefon.
 * Rozstrzyga klucz zapisany przy założeniu konta, nie wpis na liście, żeby odłączenie nie robiło z konta takiego bez komputera.
 */
export async function potwierdzajacy(env, s) {
  const u = await pierwszy(env, 'SELECT u.id, u.nazwa, k.slyszany FROM konta k LEFT JOIN urzadzenia u ON u.konto_id = k.id AND u.znak_skrot = k.komputer WHERE k.id = ?1 AND k.klucz IS NOT NULL', s.konto_id);
  return u && { id: u.id, nazwa: u.nazwa || 'OpenKamil', ten: u.id === s.id, slyszany: u.slyszany };
}

/** Zmiana, która czeka. `komputer`: konto założył komputer i o usunięciu decyduje jego cisza albo on sam, gdy `odezwal`. */
export async function czekajaca(env, s) {
  const z = await pierwszy(env, 'SELECT z.co, z.kiedy, k.slyszany >= z.od AS odezwal FROM zmiany z JOIN konta k ON k.id = z.konto_id WHERE z.konto_id = ?1 AND z.wyslana = 1', s.konto_id);
  if (!z) return null;
  const k = await potwierdzajacy(env, s);
  return { co: z.co, kiedy: z.odezwal ? null : iso(z.kiedy), komputer: k && k.nazwa, odezwal: !!z.odezwal };
}

export async function moje(env, req, teraz, jezyk) {
  const s = await zSesji(env, req, teraz, jezyk);
  // Odłączony komputer z Kamilem zostaje widoczny z dopiskiem, bo złodziej skrzynki mógłby go schować przed właścicielem z nowym telefonem.
  const lista = await wszystkie(
    env,
    `SELECT id, nazwa, rodzaj, kamil, adres, wejscie, ostatnio, na_liscie,
       EXISTS (SELECT 1 FROM sesje WHERE urzadzenie_id = urzadzenia.id AND koniec IS NULL AND wazna_do > ?2) AS zalogowane
     FROM urzadzenia WHERE konto_id = ?1 AND (na_liscie = 1 OR kamil = 1) ORDER BY na_liscie DESC, ostatnio DESC, od DESC LIMIT 200`,
    s.konto_id, teraz,
  );
  const k = await potwierdzajacy(env, s);
  const wpis = u => ({ id: u.id, nazwa: u.nazwa, rodzaj: u.rodzaj, ostatnio: iso(u.ostatnio), zalogowane: !!u.zalogowane, ten: u.id === s.id });
  return json(200, {
    mail: s.email,
    potwierdza: k && { id: k.id, nazwa: k.nazwa, ten: k.ten },
    zmiana: await czekajaca(env, s),
    komputery: lista.filter(u => u.kamil).map(u => ({ ...wpis(u), serwer: u.rodzaj === 'serwer', odlaczony: !u.na_liscie, adres: u.adres })),
    urzadzenia: lista.filter(u => !u.kamil).map(u => ({ ...wpis(u), wejscie: u.wejscie })),
  });
}

/**
 * Dla komputera z Kamilem: kogo odłączono. Podpis sprawdza on sam, na własnej liście zaufanych, bo konto mogłoby kłamać: bez ważnego podpisu
 * wstrzymuje, z ważnym usuwa. Odpowiadamy też komputerowi wylogowanemu i odłączonemu, bo inaczej złodziej skrzynki odciąłby od odzyskania
 * serwer bez ekranu. Nic więcej taki komputer nie zobaczy.
 */
export async function stan(env, req, teraz, jezyk) {
  const s = await zSesji(env, req, teraz, jezyk, KAMIL);
  const l = await wszystkie(env, 'SELECT id, odlaczone, podpis FROM urzadzenia WHERE konto_id = ?1 AND odlaczone IS NOT NULL ORDER BY odlaczone', s.konto_id);
  return json(200, { zalogowane: !s.koniec, ...odlaczony(s), ...(s.koniec ? {} : { mail: s.email, zmiana: await czekajaca(env, s) }), odlaczone: l.map(u => ({ id: u.id, kiedy: iso(u.odlaczone), podpis: u.podpis })) });
}

/** Komputer z Kamilem usunął klucz, więc nazwa i znak nie są już potrzebne. To urządzenie wróci jako nowe. */
export async function usuniete(env, req, teraz, jezyk) {
  const s = await zSesji(env, req, teraz, jezyk, KAMIL);
  const { id } = await obiektJson(req);
  if (!s.kamil || typeof id !== 'string') throw odmowa(404, 'nie_ma', jezyk);
  await zmien(env, `UPDATE urzadzenia SET nazwa = '', znak_skrot = NULL WHERE id = ?1 AND konto_id = ?2 AND kamil = 0 AND na_liscie = 0 AND odlaczone IS NOT NULL
    AND znak_skrot IS NOT (SELECT komputer FROM konta WHERE id = ?2)`, id, s.konto_id);
  return json(200, { ok: true });
}

/** Zmiana nazwy albo to, że zaczął (lub przestał) tu pracować Kamil. Tylko o sobie. */
export async function toUrzadzenie(env, req, teraz, jezyk) {
  const s = await zSesji(env, req, teraz, jezyk);
  const d = await obiektJson(req);
  const kamil = typeof d.kamil === 'boolean' ? zKamilem(s.rodzaj, d.kamil) : s.kamil;
  const adres = kamil && typeof d.adres === 'string' && /^[\w.~-]{1,400}$/.test(d.adres) ? d.adres : null;
  await zmien(
    env,
    "UPDATE urzadzenia SET nazwa = COALESCE(NULLIF(?2, ''), nazwa), kamil = ?3, adres = CASE WHEN ?3 = 1 THEN COALESCE(?4, adres) END WHERE id = ?1",
    s.id, czystaNazwa(d.nazwa), kamil, adres,
  );
  return json(200, { ok: true });
}

const NR = /^[0-9a-f]{32}$/;

/**
 * Nowe urządzenie zapowiada prośbę o dostęp do wybranego komputera. Konto zapisuje tylko, kto o nią prosi: sama prośba, klucze i cyfry idą
 * przekaźnikiem prosto do komputera. Dzięki temu komputer nie liczy ani nie pokazuje próśb kogoś spoza konta.
 */
export async function prosba(env, req, teraz, jezyk) {
  const s = await zSesji(env, req, teraz, jezyk);
  const d = await obiektJson(req);
  if (!NR.test(d.nr) || !(await pierwszy(env, 'SELECT 1 FROM urzadzenia WHERE id = ?1 AND konto_id = ?2 AND kamil = 1 AND na_liscie = 1', String(d.komputer), s.konto_id))) throw odmowa(404, 'nie_ma', jezyk);
  await limit(env, `prosba_o_dostep:${s.id}`, 30, GODZINA, teraz, jezyk);
  if (!(await zmien(env, 'INSERT INTO prosby (nr, urzadzenie_id, komputer_id, utworzono) VALUES (?1, ?2, ?3, ?4) ON CONFLICT (nr) DO NOTHING', d.nr, s.id, d.komputer, teraz))) throw odmowa(409, 'nie_ma', jezyk);
  return json(200, { ok: true });
}

/** Tylko komputer, do którego wysłano prośbę, i tylko dopóki tamto urządzenie jest na koncie. */
async function mojaProsba(env, req, teraz, jezyk) {
  const s = await zSesji(env, req, teraz, jezyk);
  const { nr } = await obiektJson(req);
  const u = s.kamil && NR.test(nr) && await pierwszy(
    env,
    `SELECT u.id, u.nazwa, u.odlaczone, u.podpis FROM prosby p JOIN urzadzenia u ON u.id = p.urzadzenie_id
     WHERE p.nr = ?1 AND p.komputer_id = ?2 AND p.utworzono > ?3 AND u.na_liscie = 1`,
    nr, s.id, teraz - GODZINA,
  );
  if (!u) throw odmowa(404, 'nie_ma', jezyk);
  return { s, u };
}

export async function prosbaSprawdz(env, req, teraz, jezyk) {
  const { u } = await mojaProsba(env, req, teraz, jezyk);
  return json(200, { id: u.id, nazwa: u.nazwa, odlaczone: u.odlaczone ? iso(u.odlaczone) : null, podpis: u.podpis });
}

/** „To nie ja”: tamto urządzenie wypada z konta. Pozostałe zostają. */
export async function prosbaToNieJa(env, req, teraz, jezyk) {
  const { s, u } = await mojaProsba(env, req, teraz, jezyk);
  await env.BAZA.batch([
    ...odlacz(env, teraz, s.konto_id, null, 'id = ?4', u.id),
    sql(env, 'DELETE FROM prosby WHERE urzadzenie_id = ?1', u.id),
  ]);
  return json(200, { ok: true });
}

/** Komputer z Kamilem prosi o jednorazowe wejście na konto. Odda je zaszyfrowane urządzeniu, które właśnie połączył kodem QR. */
export async function wpust(env, req, teraz, jezyk) {
  const s = await zSesji(env, req, teraz, jezyk);
  if (!s.kamil) throw odmowa(404, 'nie_ma', jezyk);
  await limit(env, `wpust:${s.id}`, 30, GODZINA, teraz, jezyk);
  const w = losowy(32);
  await zmien(env, 'INSERT INTO wpusty (wpust_skrot, konto_id, wazny_do) VALUES (?1, ?2, ?3)', await skrot(w), s.konto_id, teraz + WPUST);
  return json(200, { wpust: w });
}

export async function wejscieQr(env, req, teraz, jezyk) {
  const d = await obiektJson(req);
  await limit(env, `wejscie:${await ipSkrot(env, req)}`, 300, GODZINA, teraz, jezyk);
  const u = await opisUrzadzenia({ ...d.urzadzenie, kamil: false }, jezyk);
  const w = await pierwszy(
    env,
    `UPDATE wpusty SET uzyty_przez = ?2 WHERE wpust_skrot = ?1 AND wazny_do > ?3 AND (uzyty_przez IS NULL OR uzyty_przez = ?2)
     RETURNING (SELECT email FROM konta WHERE id = konto_id) AS email`,
    await skrot(typeof d.wpust === 'string' ? d.wpust : ''), u.znak_skrot, teraz,
  );
  if (!w) throw stop(410, 'wygasl', jezyk);
  return json(200, { ...(await nowaSesja(env, w.email, u, teraz, 'qr')), mail: w.email });
}

export async function odlaczInne(env, req, id, teraz, jezyk) {
  const s = await zSesji(env, req, teraz, jezyk);
  if (!(await pierwszy(env, 'SELECT 1 FROM urzadzenia WHERE id = ?1 AND konto_id = ?2', id, s.konto_id))) throw odmowa(404, 'nie_ma', jezyk);
  await env.BAZA.batch(odlacz(env, teraz, s.konto_id, await czytajPodpis(req), 'id = ?4', id));
  return json(200, { ok: true });
}

export async function wyloguj(env, req, teraz, jezyk) {
  const s = await zSesji(env, req, teraz, jezyk);
  await env.BAZA.batch(odlacz(env, teraz, s.konto_id, await czytajPodpis(req), 'id = ?4', s.id));
  return json(200, { ok: true });
}

/** Kończy wszystkie sesje. Telefony i przeglądarki znikają z listy jako odłączone bez podpisu, komputery z Kamilem zostają na niej jako wylogowane. */
export async function wylogujWszedzie(env, req, teraz, jezyk) {
  const s = await zSesji(env, req, teraz, jezyk);
  await env.BAZA.batch([
    ...odlacz(env, teraz, s.konto_id, null, 'kamil = 0'),
    // Komputer, który założył konto, a sam jest tylko oknem innego: traci dostęp jak reszta, ale zostaje na koncie, więc dalej potwierdza.
    sql(env, 'UPDATE urzadzenia SET na_liscie = 1 WHERE konto_id = ?2 AND odlaczone = ?1 AND kamil = 0 AND znak_skrot = (SELECT komputer FROM konta WHERE id = ?2)', teraz, s.konto_id),
    sql(env, 'UPDATE sesje SET koniec = ?1 WHERE koniec IS NULL AND urzadzenie_id IN (SELECT id FROM urzadzenia WHERE konto_id = ?2)', teraz, s.konto_id),
    // Kod leżący w skrzynce też przestaje działać.
    sql(env, 'DELETE FROM kody WHERE email = ?1', s.email),
    sql(env, 'DELETE FROM wpusty WHERE konto_id = ?1', s.konto_id),
  ]);
  return json(200, { ok: true });
}

export async function porzadki(env, teraz) {
  await env.BAZA.batch([
    sql(env, 'DELETE FROM limity WHERE koniec <= ?1', teraz),
    sql(env, 'DELETE FROM kody WHERE wazny_do <= ?1', teraz - 60 * MINUTA),
    sql(env, 'DELETE FROM proby WHERE utworzono <= ?1', teraz - 60 * MINUTA),
    sql(env, 'DELETE FROM prosby WHERE utworzono <= ?1', teraz - 60 * MINUTA),
    sql(env, 'DELETE FROM wpusty WHERE wazny_do <= ?1', teraz),
    // Ostatnia sesja komputera, który założył konto, zostaje jako ślad: po niej poznajemy, o które konto chodzi, gdy przyśle podpis.
    sql(env, `DELETE FROM sesje WHERE ((koniec IS NULL AND wazna_do <= ?1) OR koniec <= ?2) AND NOT EXISTS (
      SELECT 1 FROM urzadzenia u JOIN konta k ON k.id = u.konto_id AND k.komputer = u.znak_skrot
      WHERE u.id = sesje.urzadzenie_id AND sesje.od = (SELECT MAX(od) FROM sesje n WHERE n.urzadzenie_id = u.id))`, teraz, teraz - 365 * DOBA),
    // Pierwszy komputer zostaje, żeby człowiek wiedział, na czyje milczenie czeka konto.
    sql(env, `DELETE FROM urzadzenia WHERE na_liscie = 0 AND COALESCE(odlaczone, ostatnio) <= ?1 AND NOT EXISTS (SELECT 1 FROM sesje WHERE urzadzenie_id = urzadzenia.id)
      AND NOT EXISTS (SELECT 1 FROM konta k WHERE k.id = konto_id AND k.komputer = znak_skrot)`, teraz - 365 * DOBA),
    sql(env, 'UPDATE urzadzenia SET odlaczone = NULL, podpis = NULL WHERE na_liscie = 1 AND odlaczone <= ?1', teraz - 365 * DOBA),
  ]);
}
