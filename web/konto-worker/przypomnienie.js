// „Przypomnij mi”: człowiek zostawia mail na stronie, a gdy pobieranie ruszy, dostaje jedną wiadomość. Zapis niczego nie wysyła i data też nie:
// wysyłkę włącza osobny przełącznik PRZYPOMNIENIE. Kody logowania mają pierwszeństwo, bo dzienny limit poczty jest wspólny dla całego konta.

import { DOBA, GODZINA, Odmowa, ipSkrot, jezykZ, json, limit, obiektJson, odmowa, pierwszy, sql, wszystkie, zmien } from './wspolne.js';
import { czytajEmail, ulozMail, wDobie, zaliczMail, znakPrzypomnienia } from './logowanie.js';
import { strona } from './zmiany.js';
import { STRONA_PRZYPOMNIENIA, mailPrzypomnienie, tekst } from './teksty.js';
import { zaloguj } from './dziennik.js';

/** 28.02.2027 o północy w Polsce: lista znika, choćby nic nie wyszło. */
export const KONIEC = Date.UTC(2027, 1, 27, 23);
const PO_WYSYLCE = 7 * DOBA;
const START = 'przypomnienia:start'; // ślad pierwszej wysyłki; od niej nie przyjmujemy zapisów, więc skasowany adres nie dostanie drugiego maila

const liczba = (v, domyslna) => (/^\d{1,7}$/.test(v ?? '') ? Number(v) : domyslna);

/** Ta sama odpowiedź dla nowego i zapisanego adresu. Poprawka języka albo adresu w tej samej skrzynce zastępuje stary wpis. */
export async function przypomnij(env, req, teraz, jezykOkna) {
  const d = await obiektJson(req, 1024);
  const jezyk = d.jezyk ? jezykZ(d.jezyk) : jezykOkna;
  await limit(env, `przypomnij:${await ipSkrot(env, req)}`, 20, GODZINA, teraz, jezyk);
  const email = czytajEmail(d.mail);
  if (!email) throw odmowa(400, 'email', jezyk);
  if (teraz >= KONIEC || env.PRZYPOMNIENIE === 'wlaczone' || await pierwszy(env, 'SELECT 1 FROM limity WHERE klucz = ?1', START)) {
    throw new Odmowa(410, 'po_starcie', tekst(jezyk, 'po_starcie'));
  }
  await limit(env, 'przypomnij', 600, GODZINA, teraz, jezyk); // gdy ktoś zapisuje obcych z wielu sieci naraz
  await zmien(
    env,
    `INSERT INTO przypomnienia (znak, email, jezyk, zapisano) VALUES (?1, ?2, ?3, ?4)
     ON CONFLICT (znak) DO UPDATE SET email = excluded.email, jezyk = excluded.jezyk WHERE wyslano IS NULL`,
    await znakPrzypomnienia(env, email), email, jezyk, teraz,
  );
  return json(200, { ok: true });
}

/** Odmowy, po których wiadomość na pewno nie wyszła, a następna też nie wyjdzie: oddajemy adres kolejce i kończymy do następnej godziny. */
const NIE_TERAZ = /^E_(DAILY_LIMIT|RATE_LIMIT|ACCOUNT_SUSPENDED|SENDER_|EMAIL_SENDING_NOT_READY|RECIPIENT_PLAN|HEADER|CONTENT)/;
/** Ta skrzynka nie przyjmuje poczty, następna może. E_RECIPIENT_NOT_ALLOWED tu nie ma, bo znaczy też źle podłączoną domenę nadawcy. */
const TEN_ADRES = 'E_RECIPIENT_SUPPRESSED';

/** Partia co godzinę. Zawsze zostawia `DLA_KODOW` maili z doby, licząc też te, które wyszły z kodami. */
export async function wyslijPrzypomnienia(env, teraz) {
  const proba = env.PRZYPOMNIENIE === 'proba';
  if (teraz >= KONIEC || (!proba && env.PRZYPOMNIENIE !== 'wlaczone')) return;
  const tylko = proba ? JSON.stringify((env.TEST_ADRESY || '').toLowerCase().split(/[\s,]+/).filter(Boolean)) : null;
  const naDobe = liczba(env.POCZTA_NA_DOBE, 200) - liczba(env.DLA_KODOW, 100);
  let niepewne = 0;
  for (let ile = liczba(env.PRZYPOMNIENIA_NA_GODZINE, 50); ile > 0; ile--) {
    if (await wDobie(env, teraz) >= naDobe) return;
    // Najpierw znak w bazie, potem mail. Równoległy przebieg i ponowienie po awarii tego adresu już nie wezmą.
    const [p] = await wszystkie(
      env,
      `UPDATE przypomnienia SET wyslano = ?1 WHERE wyslano IS NULL AND znak = (SELECT znak FROM przypomnienia
         WHERE wyslano IS NULL AND (?2 IS NULL OR email IN (SELECT value FROM json_each(?2))) ORDER BY zapisano, znak LIMIT 1)
       RETURNING znak, email, jezyk`,
      teraz, tylko,
    );
    if (!p) return;
    const otwiera = !proba && await zmien(env, 'INSERT INTO limity (klucz, ile, koniec) VALUES (?1, 1, ?2) ON CONFLICT (klucz) DO NOTHING', START, KONIEC);
    await zaliczMail(env, teraz);
    const usun = `${env.STRONA_URL}/konto/przypomnienie/usun?jezyk=${p.jezyk}&z=${p.znak}`;
    const pobierz = `${env.STRONA_URL}${p.jezyk === 'en' ? '/' : '/pl/'}#pobierz`;
    try {
      // Jedna próba. Powtórka po błędzie mogłaby wysłać drugi raz to, co już wyszło.
      await env.POCZTA.send(ulozMail(env, p.email, p.jezyk, mailPrzypomnienie[p.jezyk](pobierz, usun), {
        'List-Unsubscribe': `<${usun}>`, 'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click',
      }));
      niepewne = 0;
    } catch (e) {
      zaloguj('przypomnienie', e);
      if (NIE_TERAZ.test(e?.code)) {
        await zmien(env, 'UPDATE przypomnienia SET wyslano = NULL WHERE znak = ?1', p.znak);
        if (otwiera) await zmien(env, 'DELETE FROM limity WHERE klucz = ?1', START); // nic jeszcze nie wyszło
        return;
      }
      // Każdy inny błąd mógł przyjść już po wysłaniu, więc adres zostaje załatwiony. Trzy z rzędu to awaria, nie skrzynka.
      if (e?.code !== TEN_ADRES && ++niepewne === 3) return;
    }
  }
}

export const sprzatnijPrzypomnienia = (env, teraz) => env.BAZA.batch([
  sql(env, 'DELETE FROM przypomnienia WHERE wyslano <= ?1 OR ?2 >= ?3', teraz - PO_WYSYLCE, teraz, KONIEC),
]);

const zLinku = req => new URL(req.url).searchParams.get('z') || '';

/** Link tylko pokazuje przycisk, bo otwierają go też skanery poczty. */
export async function stronaPrzypomnienia(env, req, teraz, jezyk) {
  await limit(env, `odwolaj:${await ipSkrot(env, req)}`, 60, GODZINA, teraz, jezyk);
  const t = STRONA_PRZYPOMNIENIA[jezyk];
  const jest = await pierwszy(env, 'SELECT 1 FROM przypomnienia WHERE znak = ?1', zLinku(req));
  return jest ? strona(200, jezyk, t.tytul, t.opis, t.przycisk) : strona(410, jezyk, t.nie, t.nieOpis);
}

export async function usunPrzypomnienie(env, req, teraz, jezyk) {
  await limit(env, `odwolaj:${await ipSkrot(env, req)}`, 60, GODZINA, teraz, jezyk);
  const t = STRONA_PRZYPOMNIENIA[jezyk];
  return await zmien(env, 'DELETE FROM przypomnienia WHERE znak = ?1', zLinku(req)) ? strona(200, jezyk, t.gotowe, t.gotoweOpis) : strona(410, jezyk, t.nie, t.nieOpis);
}
