// Konto OpenKamila: logowanie kodem z maila i lista urządzeń. Osobny Worker i osobna baza, bez Stripe i bez treści rozmów,
// więc jego awaria nie rusza strony, przekaźnika ani telefonów, które już są połączone.
// Żądania przychodzą przez openkamil.com/konto/*. Bez ciasteczek: klucz sesji trzyma urządzenie i podaje go w nagłówku.

import { Odmowa, jezykZ, json, odmowa, tekst, tylkoNaszaStrona } from './wspolne.js';
import { wejscie, wyslijKod } from './logowanie.js';
import {
  moje, odlaczInne, porzadki, prosba, prosbaSprawdz, prosbaToNieJa, stan, toUrzadzenie, usuniete, wejscieQr, wpust, wyloguj, wylogujWszedzie,
} from './urzadzenia.js';
import { mailKod, mailZmien, odwolaj, odwolajZMaila, stronaOdwolania, usunKonto, wykonajCzekajace, zgoda, zyje, zyjeNumer } from './zmiany.js';
import { przypomnij, sprzatnijPrzypomnienia, stronaPrzypomnienia, usunPrzypomnienie, wyslijPrzypomnienia } from './przypomnienie.js';
import { stop } from './teksty.js';
import { zaloguj } from './dziennik.js';

const TRASY = {
  'POST kod': wyslijKod,
  'POST wejscie': wejscie,
  'GET moje': moje,
  'GET stan': stan,
  'POST usuniete': usuniete,
  'POST to-urzadzenie': toUrzadzenie,
  'POST prosba': prosba,
  'POST prosba/sprawdz': prosbaSprawdz,
  'POST prosba/to-nie-ja': prosbaToNieJa,
  'POST wpust': wpust,
  'POST wejscie-qr': wejscieQr,
  'POST wyloguj': wyloguj,
  'POST wyloguj-wszedzie': wylogujWszedzie,
  'POST zgoda': zgoda,
  'POST usun-konto': usunKonto,
  'POST mail': mailZmien,
  'POST mail/kod': mailKod,
  'POST zmiana/odwolaj': odwolaj,
  'POST zyje/numer': zyjeNumer,
  'POST zyje': zyje,
  'POST przypomnij': przypomnij,
};
const LOGOWANIE = [wyslijKod, wejscie, wpust, wejscieQr, mailZmien, mailKod];
// Otwierane z maila zwykłą przeglądarką, więc bez naszego nagłówka. Przepustką jest tajny link.
const Z_MAILA = {
  'GET odwolaj': stronaOdwolania, 'POST odwolaj': odwolajZMaila,
  'GET przypomnienie/usun': stronaPrzypomnienia, 'POST przypomnienie/usun': usunPrzypomnienie,
};

async function trasa(req, env, teraz, jezyk) {
  const sciezka = new URL(req.url).pathname.replace(/^\/konto\//, '');
  const klucz = `${req.method} ${sciezka}`;
  if (Object.hasOwn(Z_MAILA, klucz)) return Z_MAILA[klucz](env, req, teraz, jezyk);
  tylkoNaszaStrona(env, req);
  if (typeof env.SEKRET !== 'string' || env.SEKRET.length < 32) throw Object.assign(new Error(), { kod: 'brak_SEKRET' });
  const id = /^urzadzenia\/([\w-]{1,80})\/odlacz$/.exec(sciezka);
  if (id && req.method === 'POST') return odlaczInne(env, req, id[1], teraz, jezyk);
  const f = Object.hasOwn(TRASY, klucz) && TRASY[klucz];
  if (!f) throw odmowa(404, 'nie_ma', jezyk);
  // Wyłącznik zatrzymuje nowe logowania. Kto już jest na koncie, nadal może odłączyć zgubiony telefon i usunąć konto.
  if (LOGOWANIE.includes(f) && !['test', 'wlaczone'].includes(env.KONTO)) throw stop(503, 'wylaczone', jezyk);
  return f(env, req, teraz, jezyk);
}

export async function obsluz(req, env, teraz) {
  const jezyk = jezykZ(new URL(req.url).searchParams.get('jezyk') || (req.headers.get('accept-language') || '').slice(0, 2).toLowerCase());
  try {
    return await trasa(req, env, teraz, jezyk);
  } catch (e) {
    if (e instanceof Odmowa) return json(e.status, e.dane, e.naglowki);
    zaloguj('żądanie', e);
    return json(500, { detail: tekst(jezyk, 'awaria'), kod: 'awaria' });
  }
}

export async function coGodzine(env, teraz) {
  await wykonajCzekajace(env, teraz);
  await porzadki(env, teraz);
  // Na końcu i osobno, żeby przypomnienia nie zatrzymały konta.
  await sprzatnijPrzypomnienia(env, teraz).then(() => wyslijPrzypomnienia(env, teraz)).catch(e => zaloguj('przypomnienia', e));
}

export default {
  fetch: (req, env) => obsluz(req, env, Date.now()),
  scheduled: (zdarzenie, env, ctx) => ctx.waitUntil(coGodzine(env, Date.now())),
};
