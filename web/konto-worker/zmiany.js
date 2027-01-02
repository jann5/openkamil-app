// Zmiana maila i usunięcie konta. Konto nie odróżni właściciela od kogoś, kto wszedł przez jego skrzynkę, więc potwierdza komputer,
// który założył konto: podpisem pod jednorazowym numerem. Konto założone na telefonie czeka 7 dni, a stary adres dostaje wiadomość,
// którą to odwoła. Gdy pierwszy komputer przepadł, o usunięcie prosi każde urządzenie, ale konto znika dopiero po 7 dniach od prośby
// i 21 dniach ciszy tamtego komputera. Ciszę przerywa tylko jego podpis, a wtedy prośba czeka na decyzję przy nim.

import { DOBA, GODZINA, MINUTA, hmac, ipSkrot, iso, jezykZ, json, limit, losowy, naszeStrony, obiektJson, odmowa, pierwszy, rowne, skrot, sql, wszystkie, zmien } from './wspolne.js';
import { PROB, WAZNY, bezpiecznik, czystyKod, czytajEmail, doCzytania, nowyKod, skrzynka, tylkoTestujacy, wyslij, znakPrzypomnienia } from './logowanie.js';
import { ZALOZYCIEL, ZALOZYCIEL_NA_LISCIE, czekajaca, potwierdzajacy, zSesji } from './urzadzenia.js';
import { STRONA_ODWOLANIA, mailCzeka, mailCzekaNaCisze, mailUsuniete, mailZKodemZmiany, mailZmieniony, stop } from './teksty.js';
import { zaloguj } from './dziennik.js';

const NUMER = 5 * MINUTA;
const CZEKA = 7 * DOBA;
const CISZA = 21 * DOBA;
/** Konto `k` nie ma komputera, który by potwierdził, albo ten milczy od prośby `z` i od co najmniej 21 dni. `?1` to teraz. */
const BEZ_KOMPUTERA = `(k.klucz IS NULL OR (z.co = 'usun' AND k.slyszany < z.od AND k.slyszany <= ?1 - ${CISZA}))`;

const bajty = t => Uint8Array.from(atob(t.replace(/-/g, '+').replace(/_/g, '/')), z => z.charCodeAt(0));

export async function podpisPasuje(klucz, podpis, tresc) {
  try {
    const k = await crypto.subtle.importKey('raw', bajty(klucz), { name: 'ECDSA', namedCurve: 'P-256' }, false, ['verify']);
    return await crypto.subtle.verify({ name: 'ECDSA', hash: 'SHA-256' }, k, bajty(podpis), new TextEncoder().encode(tresc));
  } catch {
    return false;
  }
}

/** Numer zapisujemy razem z tym, do czego służy: wydany na usunięcie nie zadziała przy zmianie maila. */
const skrotNumeru = (co, numer) => skrot(`${co}:${numer}`);

/** Numer do podpisania, tylko dla komputera, który założył konto. Następny unieważnia poprzedni. */
export async function zgoda(env, req, teraz, jezyk) {
  const co = (await obiektJson(req)).co === 'mail' ? 'mail' : 'usun';
  const s = await zSesji(env, req, teraz, jezyk, co === 'mail' ? ZALOZYCIEL_NA_LISCIE : ZALOZYCIEL);
  if (!s.potwierdza) throw stop(403, 'na_komputerze', jezyk);
  const numer = losowy(16);
  await zmien(env, 'UPDATE konta SET numer = ?2, numer_do = ?3 WHERE id = ?1', s.konto_id, await skrotNumeru(co, numer), teraz + NUMER);
  return json(200, { numer, urzadzenie: s.id });
}

/** Prawda, gdy potwierdził właściwy komputer. Fałsz, gdy to nie on i trzeba czekać. Zmiana maila bez niego nie idzie wcale. */
async function potwierdzone(env, s, d, co, nowy, teraz, jezyk) {
  if (!s.potwierdza) {
    const k = co === 'mail' && await potwierdzajacy(env, s);
    if (k) throw stop(403, 'na_komputerze', jezyk, { komputer: k.nazwa });
    return false;
  }
  const numer = typeof d.numer === 'string' ? d.numer : '';
  const podpis = typeof d.podpis === 'string' ? d.podpis : '';
  if (!(await podpisPasuje(s.klucz, podpis, `openkamil-konto|1|${co}|${s.id}|${numer}|${nowy}`))) throw stop(403, 'zgoda', jezyk);
  // Numer znika tym samym zapytaniem, które go sprawdza: stara zgoda i drugie kliknięcie już nic nie znajdą.
  if (!(await zmien(env, 'UPDATE konta SET numer = NULL, slyszany = MAX(slyszany, ?3) WHERE id = ?1 AND numer = ?2 AND numer_do > ?3', s.konto_id, await skrotNumeru(co, numer), teraz))) throw stop(403, 'zgoda', jezyk);
  return true;
}

/** Wiadomość po fakcie. Gdy nie wyjdzie, sama zmiana i tak jest zrobiona. */
const powiadom = (env, email, jezyk, m) => wyslij(env, email, jezyk, m[jezyk]()).catch(e => zaloguj('wiadomość o zmianie', e));

/*
 * Wykonanie jest jedną paczką: albo znika wszystko, albo nic i prośba czeka na następną próbę. `kto` to zapytanie o id konta z warunkami
 * tej prośby, sprawdzanymi w tej samej paczce, bo ktoś mógł ją właśnie odwołać. `p` to jego wartości.
 */
const MAIL_KONTA = kto => `email IN (SELECT email FROM konta WHERE id IN (${kto}))`;

async function wykonajUsuniecie(env, kto, ...p) {
  // Przypomnienie mogło być zapisane innym zapisem tej samej skrzynki (`ja+1@…`), a to poznaje tylko skrót.
  const maile = await wszystkie(env, `SELECT email FROM konta WHERE id IN (${kto})`, ...p);
  const znaki = JSON.stringify(await Promise.all(maile.map(k => znakPrzypomnienia(env, k.email))));
  const w = await env.BAZA.batch([
    sql(env, `DELETE FROM przypomnienia WHERE znak IN (SELECT value FROM json_each(?${p.length + 1})) AND EXISTS (SELECT 1 FROM konta WHERE id IN (${kto}))`, ...p, znaki),
    ...[
      `DELETE FROM sesje WHERE urzadzenie_id IN (SELECT id FROM urzadzenia WHERE konto_id IN (${kto}))`,
      `DELETE FROM wpusty WHERE konto_id IN (${kto})`,
      `DELETE FROM urzadzenia WHERE konto_id IN (${kto})`, // razem z prośbami o dostęp
      `DELETE FROM kody WHERE ${MAIL_KONTA(kto)}`,
      `DELETE FROM proby WHERE ${MAIL_KONTA(kto)}`,
      `DELETE FROM konta WHERE id IN (${kto})`, // na końcu, razem z prośbą o usunięcie
    ].map(q => sql(env, q, ...p)),
  ]);
  return w.at(-1).meta.changes > 0;
}

/** Fałsz, gdy prośby już nie ma albo nowy adres ma swoje konto: wtedy zostaje stary. */
async function wykonajMail(env, nowy, kto, ...p) {
  const nr = `?${p.length + 1}`;
  const w = await env.BAZA.batch([
    sql(env, `DELETE FROM kody WHERE ${MAIL_KONTA(kto)}`, ...p),
    sql(env, `DELETE FROM proby WHERE ${MAIL_KONTA(kto)}`, ...p),
    sql(env, `UPDATE konta SET email = ${nr} WHERE id IN (${kto}) AND NOT EXISTS (SELECT 1 FROM konta WHERE email = ${nr})`, ...p, nowy),
    sql(env, `DELETE FROM zmiany WHERE konto_id IN (${kto})`, ...p),
  ]);
  return w[2].meta.changes > 0;
}

/** Zmianę maila na koncie z pierwszym komputerem zawsze potwierdził jego podpis. Nikt inny jej nie nadpisze ani nie odwoła. */
const PODPISANA = "(zmiany.co = 'mail' AND EXISTS (SELECT 1 FROM konta WHERE id = zmiany.konto_id AND klucz IS NOT NULL))";

/** Odkłada zmianę i pisze na stary adres. Data to najwcześniejsza chwila: gdy pierwszy komputer się odezwie, nie zdarzy się nic. Bez wysłanej wiadomości nic się nie wykona. Drugie kliknięcie dostaje tę samą datę i nie wysyła maila. */
async function odloz(env, s, co, nowy, teraz, jezyk) {
  const link = losowy(32);
  const komputer = await potwierdzajacy(env, s);
  const kiedy = Math.max(teraz + CZEKA, komputer ? komputer.slyszany + CISZA : 0);
  const nasza = await skrot(link);
  await bezpiecznik(env, teraz, jezyk);
  await zmien(
    env,
    `INSERT INTO zmiany (konto_id, co, nowy, jezyk, od, kiedy, odwolaj_skrot) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)
     ON CONFLICT (konto_id) DO UPDATE SET co = ?2, nowy = ?3, kod_skrot = NULL, jezyk = ?4, od = ?5, kiedy = ?6, odwolaj_skrot = ?7
     WHERE wyslana = 0 AND (kiedy IS NULL OR od <= ?5 - ${MINUTA}) AND NOT (${PODPISANA} AND wazny_do > ?5 AND ile < ${PROB})`,
    s.konto_id, co, nowy, jezyk, teraz, kiedy, nasza,
  );
  const z = await pierwszy(env, 'SELECT co, nowy, kiedy, odwolaj_skrot FROM zmiany WHERE konto_id = ?1', s.konto_id);
  if (z?.odwolaj_skrot !== nasza) {
    if (z?.co !== co || z.nowy !== nowy) throw stop(409, 'czeka', jezyk);
    return json(200, { czeka: await czekaDo(env, s) });
  }
  const adres = `${naszeStrony(env)[0]}/konto/odwolaj?jezyk=${jezyk}&z=${link}`;
  try {
    await wyslij(env, s.email, jezyk, komputer ? mailCzekaNaCisze[jezyk](kiedy, adres, komputer.nazwa) : mailCzeka[jezyk][co](kiedy, adres));
  } catch (e) {
    zaloguj('mail o czekającej zmianie', e);
    await zmien(env, 'DELETE FROM zmiany WHERE konto_id = ?1 AND odwolaj_skrot = ?2', s.konto_id, nasza);
    throw stop(503, 'poczta', jezyk);
  }
  await zmien(env, 'UPDATE zmiany SET wyslana = 1 WHERE konto_id = ?1 AND odwolaj_skrot = ?2', s.konto_id, nasza);
  return json(200, { czeka: iso(kiedy) });
}

const czekaDo = async (env, s) => (await czekajaca(env, s))?.kiedy ?? null;

export async function usunKonto(env, req, teraz, jezykOkna) {
  const s = await zSesji(env, req, teraz, jezykOkna, ZALOZYCIEL);
  const d = await obiektJson(req);
  const jezyk = d.jezyk ? jezykZ(d.jezyk) : jezykOkna;
  if (!(await potwierdzone(env, s, d, 'usun', s.email, teraz, jezyk))) {
    await limit(env, `zmiana:${s.konto_id}`, 5, GODZINA, teraz, jezyk);
    return odloz(env, s, 'usun', null, teraz, jezyk);
  }
  await wykonajUsuniecie(env, '?1', s.konto_id);
  await powiadom(env, s.email, jezyk, mailUsuniete);
  return json(200, { usuniete: true });
}

const kodZmiany = (env, s, nowy, kod) => hmac(env.SEKRET, `zmiana:${s.konto_id}:${nowy}:${kod}`);

/** Krok 1: potwierdzenie i kod na nowy adres. Stary działa dalej, dopóki ktoś nie poda tego kodu. */
export async function mailZmien(env, req, teraz, jezykOkna) {
  const s = await zSesji(env, req, teraz, jezykOkna, ZALOZYCIEL_NA_LISCIE);
  const d = await obiektJson(req);
  const jezyk = d.jezyk ? jezykZ(d.jezyk) : jezykOkna;
  const nowy = czytajEmail(d.nowy);
  if (!nowy) throw odmowa(400, 'email', jezyk);
  if (nowy === s.email) throw stop(400, 'ten_sam', jezyk);
  tylkoTestujacy(env, nowy, jezyk);
  const podpisana = await potwierdzone(env, s, d, 'mail', nowy, teraz, jezyk);
  // Osobny licznik: prośby z innych urządzeń nie zużyją tego, co należy się komputerowi z podpisem.
  await limit(env, `${podpisana ? 'zmiana_podpis' : 'zmiana'}:${s.konto_id}`, 5, GODZINA, teraz, jezyk);
  await limit(env, `zmiana_na:${await hmac(env.SEKRET, `skrzynka:${skrzynka(nowy)}`)}`, 5, GODZINA, teraz, jezyk);
  await bezpiecznik(env, teraz, jezyk);
  const kod = nowyKod();
  const kodSkrot = await kodZmiany(env, s, nowy, kod);
  const zapisana = await zmien(
    env,
    `INSERT INTO zmiany (konto_id, co, nowy, kod_skrot, wazny_do, jezyk, od) VALUES (?1, 'mail', ?2, ?3, ?4, ?5, ?6)
     ON CONFLICT (konto_id) DO UPDATE SET co = 'mail', nowy = ?2, kod_skrot = ?3, wazny_do = ?4, ile = 0, jezyk = ?5, od = ?6, kiedy = NULL, odwolaj_skrot = NULL, wyslana = 0
     WHERE ?7 = 1 OR kiedy IS NULL`,
    s.konto_id, nowy, kodSkrot, teraz + WAZNY, jezyk, teraz, podpisana ? 1 : 0,
  );
  if (!zapisana) throw stop(409, 'czeka', jezyk);
  try {
    await wyslij(env, nowy, jezyk, mailZKodemZmiany[jezyk](doCzytania(kod)));
  } catch (e) {
    zaloguj('kod na nowy adres', e);
    await zmien(env, 'DELETE FROM zmiany WHERE konto_id = ?1 AND kod_skrot = ?2', s.konto_id, kodSkrot);
    throw stop(503, 'poczta', jezyk);
  }
  return json(200, { wazny_s: WAZNY / 1000 });
}

/** Krok 2: kod z nowej skrzynki. Komputer potwierdził już w pierwszym kroku dokładnie ten adres. */
export async function mailKod(env, req, teraz, jezyk) {
  const s = await zSesji(env, req, teraz, jezyk, ZALOZYCIEL_NA_LISCIE);
  const { kod } = await obiektJson(req);
  const k = await potwierdzajacy(env, s);
  if (k && !s.potwierdza) throw stop(403, 'na_komputerze', jezyk, { komputer: k.nazwa });
  // Liczymy przed sprawdzeniem, tak jak przy logowaniu.
  const z = await pierwszy(env, 'UPDATE zmiany SET ile = ile + 1 WHERE konto_id = ?1 AND kiedy IS NULL AND wazny_do > ?2 AND ile < ?3 RETURNING nowy, kod_skrot, ile, jezyk', s.konto_id, teraz, PROB);
  if (!z) throw stop(410, 'wygasl', jezyk);
  if (z.kod_skrot !== await kodZmiany(env, s, z.nowy, czystyKod(kod))) throw z.ile >= PROB ? stop(403, 'proby', jezyk) : stop(403, 'zly', jezyk, { zostalo: PROB - z.ile });
  // Dopiero teraz, gdy wiadomo, że to jego skrzynka, mówimy, że adres ma już konto.
  const zajety = () => pierwszy(env, 'SELECT 1 FROM konta WHERE email = ?1 AND id <> ?2', z.nowy, s.konto_id);
  if (await zajety()) throw stop(409, 'zajety', jezyk);
  if (!k) return odloz(env, s, 'mail', z.nowy, teraz, z.jezyk);
  if (await wykonajMail(env, z.nowy, 'SELECT konto_id FROM zmiany WHERE konto_id = ?1 AND kod_skrot = ?2 AND kiedy IS NULL', s.konto_id, z.kod_skrot)) await powiadom(env, s.email, z.jezyk, mailZmieniony);
  else if (!(await pierwszy(env, 'SELECT 1 FROM konta WHERE id = ?1 AND email = ?2', s.konto_id, z.nowy))) throw await zajety() ? stop(409, 'zajety', jezyk) : stop(410, 'wygasl', jezyk);
  return json(200, { mail: z.nowy });
}

/** Odwołać może każde urządzenie z konta, bo to nic nie zabiera. Zmianę potwierdzoną podpisem tylko komputer, który ją potwierdził. */
export async function odwolaj(env, req, teraz, jezyk) {
  const s = await zSesji(env, req, teraz, jezyk);
  await zmien(env, `DELETE FROM zmiany WHERE konto_id = ?1 AND (?2 = 1 OR NOT ${PODPISANA})`, s.konto_id, s.potwierdza ? 1 : 0);
  return json(200, { ok: true });
}

/** Raz na godzinę: to, na co przyszedł czas. Prośba, po której pierwszy komputer się odezwał, czeka na niego bez końca. */
export async function wykonajCzekajace(env, teraz) {
  await zmien(env, 'DELETE FROM zmiany WHERE (kiedy IS NULL AND wazny_do <= ?1) OR (kiedy IS NOT NULL AND wyslana = 0 AND od <= ?1)', teraz - GODZINA);
  const l = await wszystkie(env, `SELECT z.konto_id, z.co, z.nowy, z.jezyk, z.od, k.email FROM zmiany z JOIN konta k ON k.id = z.konto_id WHERE z.wyslana = 1 AND z.kiedy <= ?1 AND ${BEZ_KOMPUTERA} LIMIT 50`, teraz);
  for (const z of l) {
    try {
      // Warunki jeszcze raz, w paczce, która wykonuje prośbę: ktoś mógł ją właśnie odwołać, a komputer się odezwać.
      const kto = [`SELECT z.konto_id FROM zmiany z JOIN konta k ON k.id = z.konto_id WHERE z.konto_id = ?2 AND z.od = ?3 AND z.wyslana = 1 AND z.kiedy <= ?1 AND ${BEZ_KOMPUTERA}`, teraz, z.konto_id, z.od];
      if (await (z.co === 'usun' ? wykonajUsuniecie(env, ...kto) : wykonajMail(env, z.nowy, ...kto))) await powiadom(env, z.email, z.jezyk, z.co === 'usun' ? mailUsuniete : mailZmieniony);
    } catch (e) {
      zaloguj('czekająca zmiana', e);
    }
  }
}

/* ---------- czy komputer, który założył konto, jeszcze działa ---------- */

const numerZycia = async (env, klucz, czas) => `${czas}.${await hmac(env.SEKRET, `zyje:${czas}:${klucz}`)}`;
const KLUCZ = /^[\w-]{87}$/;

async function kluczKomputera(env, req, teraz, jezyk) {
  await limit(env, `zyje:${await ipSkrot(env, req)}`, 600, GODZINA, teraz, jezyk);
  const d = await obiektJson(req);
  if (typeof d.klucz !== 'string' || !KLUCZ.test(d.klucz)) throw stop(400, 'urzadzenie', jezyk);
  return d;
}

/** Numer, który komputer podpisze, żeby pokazać, że działa. Bez logowania, bo odłączony i wylogowany też ma się liczyć. */
export async function zyjeNumer(env, req, teraz, jezyk) {
  const { klucz } = await kluczKomputera(env, req, teraz, jezyk);
  return json(200, { numer: await numerZycia(env, klucz, teraz) });
}

/**
 * Podpis kluczem, który założył konto. Tylko on przerywa ciszę, a liczy się chwila wydania numeru, więc przechwycona odpowiedź niczego
 * nie przedłuży. Oddajemy prośby o usunięcie kont tego komputera i przyjmujemy decyzję: `usun` kończy konto, `zostaw` kasuje prośbę.
 * Decyzja dotyczy jednej prośby (`konto` i `od`), więc nie zadziała na następną.
 */
export async function zyje(env, req, teraz, jezykOkna) {
  const d = await kluczKomputera(env, req, teraz, jezykOkna);
  const jezyk = d.jezyk ? jezykZ(d.jezyk) : jezykOkna;
  const numer = typeof d.numer === 'string' ? d.numer : '';
  const wydany = Number(/^\d{1,15}(?=\.)/.exec(numer)?.[0] ?? NaN);
  const { decyzja = '', konto = '', od = '' } = d;
  if (!(wydany <= teraz && wydany > teraz - NUMER) || !rowne(numer, await numerZycia(env, d.klucz, wydany)) || !['', 'usun', 'zostaw'].includes(decyzja)
    || !(await podpisPasuje(d.klucz, d.podpis, `openkamil-zyje|1|${numer}|${decyzja}|${konto}|${od}`))) throw stop(403, 'zgoda', jezyk);
  const zna = await zmien(env, 'UPDATE konta SET slyszany = MAX(slyszany, ?2) WHERE klucz = ?1', d.klucz, wydany);
  if (decyzja) {
    const kto = ["SELECT z.konto_id FROM zmiany z JOIN konta k ON k.id = z.konto_id WHERE k.id = ?1 AND k.klucz = ?2 AND z.co = 'usun' AND z.wyslana = 1 AND z.od = ?3", String(konto), d.klucz, Number(od)];
    const k = await pierwszy(env, `SELECT email FROM konta WHERE id IN (${kto[0]})`, ...kto.slice(1));
    const zrobione = k && await (decyzja === 'usun' ? wykonajUsuniecie(env, ...kto) : zmien(env, `DELETE FROM zmiany WHERE konto_id IN (${kto[0]})`, ...kto.slice(1)));
    if (!zrobione) throw stop(403, 'zgoda', jezyk);
    if (decyzja === 'usun') await powiadom(env, k.email, jezyk, mailUsuniete);
  }
  const prosby = await wszystkie(env, "SELECT k.id AS konto, k.email AS mail, z.od FROM zmiany z JOIN konta k ON k.id = z.konto_id WHERE k.klucz = ?1 AND z.co = 'usun' AND z.wyslana = 1 ORDER BY z.od", d.klucz);
  // Numery, pod którymi ten komputer jest na swoich kontach. Bez nich nie odróżni własnego konta od cudzego, na które się zalogował.
  const urzadzenia = await wszystkie(env, 'SELECT u.id FROM urzadzenia u JOIN konta k ON k.id = u.konto_id AND k.komputer = u.znak_skrot WHERE k.klucz = ?1 ORDER BY u.od', d.klucz);
  return json(200, { zna: zna > 0, prosby, urzadzenia: urzadzenia.map(u => u.id) });
}

const esc = t => t.replace(/[&<>"]/g, z => `&#${z.charCodeAt(0)};`);
const link = req => new URL(req.url).searchParams.get('z') || '';

export function strona(status, jezyk, tytul, opis, przycisk = '') {
  return new Response(`<!doctype html><html lang="${jezyk}"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta name="robots" content="noindex"><title>${esc(tytul)}</title>
<style>:root{color-scheme:light dark}body{font:17px/1.5 system-ui,sans-serif;max-width:26em;margin:18vh auto 0;padding:0 24px}h1{font-size:26px;line-height:1.2}button{font:600 17px system-ui,sans-serif;padding:12px 22px;border:0;border-radius:12px;background:#1d1d1f;color:#fff;cursor:pointer}@media(prefers-color-scheme:dark){button{background:#fff;color:#1d1d1f}}</style>
<h1>${esc(tytul)}</h1><p>${esc(opis)}</p>${przycisk ? `<form method="post"><button>${esc(przycisk)}</button></form>` : ''}</html>`, {
    status,
    headers: {
      'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store', 'referrer-policy': 'no-referrer', 'x-content-type-options': 'nosniff',
      'content-security-policy': "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    },
  });
}

export async function stronaOdwolania(env, req, teraz, jezyk) {
  await limit(env, `odwolaj:${await ipSkrot(env, req)}`, 60, GODZINA, teraz, jezyk);
  const t = STRONA_ODWOLANIA[jezyk];
  const jest = await pierwszy(env, 'SELECT 1 FROM zmiany WHERE odwolaj_skrot = ?1', await skrot(link(req)));
  return jest ? strona(200, jezyk, t.tytul, t.opis, t.przycisk) : strona(410, jezyk, t.nie, t.nieOpis);
}

export async function odwolajZMaila(env, req, teraz, jezyk) {
  await limit(env, `odwolaj:${await ipSkrot(env, req)}`, 60, GODZINA, teraz, jezyk);
  const t = STRONA_ODWOLANIA[jezyk];
  return await zmien(env, 'DELETE FROM zmiany WHERE odwolaj_skrot = ?1', await skrot(link(req))) ? strona(200, jezyk, t.gotowe, t.gotoweOpis) : strona(410, jezyk, t.nie, t.nieOpis);
}
