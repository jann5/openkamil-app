// „Dodaj do Slacka” jednym kliknięciem: jedna aplikacja Kamil w Slacku (publiczna dystrybucja), a praca dzieje się
// w aplikacji OpenKamil na komputerze klienta, na jego subskrypcji AI.
//
// 1. Aplikacja na komputerze otwiera /slack/dodaj?pokoj=<jej pokój w przekaźniku>&n=<jednorazowy kod>. Stąd idzie zgoda
//    w Slacku (OAuth v2). Kod wraca do komputera razem z tokenem: bez niego komputer instalację odrzuca.
// 2. Slack wraca na /slack/oauth. Wymieniamy kod na token bota, zapisujemy „workspace → pokój” i wkładamy token do
//    pokoju komputera (komputer odbiera go od razu albo po wybudzeniu; potem znika ze skrzynki przekaźnika).
// 3. Zdarzenia Slacka (wiadomości, wzmianki, przyciski) przychodzą na /slack/zdarzenia. Sprawdzamy podpis Slacka
//    i przekazujemy treść do pokoju właściwego komputera. Komputer odpowiada w Slacku sam, swoim tokenem bota.
// 4. Komputer wyłączony: na prośbę do Kamila pokój odpisuje raz w wątku „Kamil jest teraz wyłączony…” (przekaznik.js).
//    Token bota do tego komputer daje tylko swojemu pokojowi po każdym połączeniu; rejestr dalej nie zna tokenów.
//
// Każdy pracuje na swoim koncie AI. Rejestr pamięta „osoba w Slacku → pokój jej komputera”: zdarzenie od osoby
// z własnym komputerem idzie do niej, reszta do komputera, który dodał Kamila do workspace'u (tam Kamil prosi
// o podłączenie własnego konta). Kolega dołącza tym samym przyciskiem w trybie osoby (&tryb=osoba): zapisuje
// tylko siebie i nie przejmuje całego zespołu.
//
// Rejestr i pokoje są w UE (ue.js). /slack/dodaj nic nie zapisuje (stan jest podpisany), a /slack/oauth i
// /slack/zdarzenia działają tylko z kodem albo podpisem Slacka, więc tu limitów na adres IP nie ma.
//
// Sekrety Workera: SLACK_CLIENT_SECRET, SLACK_SIGNING_SECRET. Zmienna: SLACK_CLIENT_ID.
import { DurableObject } from 'cloudflare:workers';
import { DLUZEJ, DLUZEJ_EN, jezykProgramu, jezykTekstu } from './odpowiedzi.js';
import { stronaBez, stronaGotowe } from './slack_strony.js';
import { przeniesRejestr, stary, tabele, wUe } from './ue.js';

const POKOJ = /^[0-9a-f]{32}$/;
export const ZESPOL = /^[TE][A-Z0-9]{2,20}$/;
export const OSOBA = /^[UW][A-Z0-9]{2,20}$/;
// Te same co w src/openkamil/kanaly/slack_manifest.yml (pilnuje tego tests/test_slack_uprawnienia.py). Starsza instalacja
// bez nowego zakresu działa dalej: nowe rzeczy dochodzą po ponownym „Zezwól”.
const ZAKRESY = [
  'app_mentions:read',
  'channels:history',
  'channels:join', // wejście na kanał publiczny, gdy ktoś o to prosi
  'channels:manage', // założenie kanału, ludzie, nazwa, temat i opis
  'channels:read', // lista kanałów: szkic tylko na istniejący kanał
  'groups:history',
  'groups:read',
  'groups:write', // to samo na kanałach prywatnych, na których jest
  'im:history',
  'mpim:history',
  'chat:write',
  'chat:write.customize', // nazwa i ikona specjalisty przy jego wiadomości
  'commands', // „Oddaj Kamilowi” w menu wiadomości, „Zleć Kamilowi” i `/kamil`
  'files:read',
  'files:write',
  'pins:read',
  'pins:write',
  'usergroups:read', // kto jest w grupie, np. @marketing
  'users:read',
  'users:read.email', // osoba po adresie e-mail
  'reactions:read',
  'reactions:write',
].join(',');
const WAZNOSC_STANU_S = 30 * 60; // tyle człowiek ma na kliknięcie „Zezwól” w Slacku
const MAX_ZDARZENIE = 200 * 1024;
const MAX_ZMIANA = 1024 * 1024; // edycja długiej wiadomości niesie ją dwa razy; stąd bierzemy tylko jej numer
const KANAL = /^[CDG][A-Z0-9]{2,30}$/;
const ZNACZNIK = /^\d{1,12}\.\d{1,8}$/; // ts wiadomości w Slacku
const NOWA_WIADOMOSC = [undefined, null, 'file_share', 'thread_broadcast', 'me_message']; // jak _NOWA w kanaly/slack.py
const CZAS_SLACKA_MS = 2500; // Slack czeka na potwierdzenie zdarzenia 3 s
const CZAS_PROFILU_MS = 1000; // język z profilu to dodatek: odpowiedź nie może na niego długo czekać
const CZAS_ZGODY_MS = 15000; // wymiana kodu na token: człowiek patrzy na stronę
const NAZWA_REJESTRU = 'zespoly';
const TABELE_REJESTRU = ['zespoly', 'osoby', 'pule'];

const enc = new TextEncoder();

async function hmac(klucz, tekst) {
  const k = await crypto.subtle.importKey('raw', enc.encode(klucz), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return [...new Uint8Array(await crypto.subtle.sign('HMAC', k, enc.encode(tekst)))]
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

function rowne(a, b) {
  if (a.length !== b.length) return false;
  let r = 0;
  for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}

function skonfigurowany(env) {
  return Boolean(env.SLACK_CLIENT_ID && env.SLACK_CLIENT_SECRET && env.SLACK_SIGNING_SECRET && env.SLACK_REJESTR && env.PRZEKAZNIK);
}

export function rejestr(env) {
  return wUe(env.SLACK_REJESTR, NAZWA_REJESTRU);
}

export function pokojKomputera(env, pokoj) {
  return wUe(env.PRZEKAZNIK, pokoj);
}

/** Pod wiadomością przekaźnika Slack nie dokleja dużego podglądu strony z linku (tak samo robi aplikacja: kanaly/slack.py). */
export const BEZ_PODGLADOW = { unfurl_links: false, unfurl_media: false };

/** Wywołanie Web API Slacka tokenem bota. Token idzie tylko w nagłówku, nigdy do logu ani w odpowiedzi.
 * Każda wiadomość (`chat.*`) idzie bez podglądów linków. */
export async function doSlacka(token, metoda, tresc, pobierz = fetch) {
  const r = await pobierz(`https://slack.com/api/${metoda}`, {
    method: 'POST',
    headers: { 'content-type': 'application/json; charset=utf-8', authorization: `Bearer ${token}` },
    body: JSON.stringify(metoda.startsWith('chat.') ? { ...tresc, ...BEZ_PODGLADOW } : tresc),
    signal: AbortSignal.timeout(CZAS_SLACKA_MS),
  });
  return r.json().catch(() => ({}));
}

/** Język osoby, której przekaźnik odpisuje: z jej słów, a gdy nic nie mówią, z jej profilu w Slacku (zakres users:read).
 * null: nie wiadomo, więc odpowiedź będzie w obu językach. */
export async function jezykZeSlacka(token, prosba) {
  if (prosba.jezyk) return prosba.jezyk;
  try {
    const r = await fetch(`https://slack.com/api/users.info?include_locale=true&user=${encodeURIComponent(prosba.osoba)}`, {
      headers: { authorization: `Bearer ${token}` },
      signal: AbortSignal.timeout(CZAS_PROFILU_MS),
    });
    const u = (await r.json())?.user;
    return u?.tz ? jezykProgramu(u.locale, u.tz) : null;
  } catch {
    return null;
  }
}

/** Skrót nowej wiadomości osoby (bez treści, tylko jej język) dla pokoju komputera, albo null: zdarzenie, którego Kamil nie bierze do
 * pracy (inny typ, edycja, bot, własna wiadomość Kamila). Czy to prośba do Kamila, rozstrzyga pokój (przekaznik.js):
 * wiadomość prywatna, @wzmianka bota albo dalszy ciąg wątku od osoby, która w nim zleciła. `app_mention` pomijamy,
 * bo ta sama wzmianka przychodzi też jako `message`. */
export function prosbaZeSlacka(dane) {
  const e = dane?.event;
  if (dane?.type !== 'event_callback' || !e || e.type !== 'message' || !NOWA_WIADOMOSC.includes(e.subtype)) return null;
  const bot = String(dane.authorizations?.[0]?.user_id || '');
  if (e.bot_id || !OSOBA.test(String(e.user || '')) || e.user === bot) return null;
  if (!KANAL.test(String(e.channel || '')) || !ZNACZNIK.test(String(e.ts || ''))) return null;
  const watek = ZNACZNIK.test(String(e.thread_ts || '')) ? e.thread_ts : e.ts;
  return {
    zespol: String(dane.team_id || ''),
    kanal: e.channel,
    watek,
    w_watku: watek !== e.ts,
    osoba: e.user,
    prywatna: e.channel_type === 'im',
    wzmianki: [...String(e.text || '').matchAll(/<@([UW][A-Z0-9]{2,20})(?:\|[^>]*)?>/g)].map((m) => m[1]).slice(0, 50),
    bot: OSOBA.test(bot) ? bot : '',
    jezyk: jezykTekstu(e.text),
  };
}

/** Zdarzenie, po którym coś zapamiętanego przez aplikację przestaje być prawdą: usunięta albo zmieniona wiadomość, Kamil
 * poza rozmową, cofnięta zgoda. Same numery, bez treści i osoby. null: nic takiego. */
export function zmianaZeSlacka(dane) {
  const e = dane?.event;
  if (dane?.type !== 'event_callback' || !e) return null;
  const zespol = String(dane.team_id || '');
  const zmiana = (co, kanal = '', ts = '', odKamila = false) => ({ co, zespol, kanal, ts, odKamila });
  if (e.type === 'app_uninstalled' || (e.type === 'tokens_revoked' && e.tokens?.bot?.length)) return zmiana('koniec');
  const kanal = String(e.channel || '');
  if (!KANAL.test(kanal)) return null;
  const bot = String(dane.authorizations?.[0]?.user_id || '');
  const wyszla = e.type === 'member_left_channel' || (e.type === 'message' && ['channel_leave', 'group_leave'].includes(e.subtype));
  if (['channel_left', 'group_left'].includes(e.type) || (wyszla && bot && e.user === bot)) return zmiana('wyszedl', kanal);
  if (e.type !== 'message') return null;
  const m = e.message;
  const ts = String((e.subtype === 'message_deleted' ? e.deleted_ts : e.subtype === 'message_changed' ? m?.ts : '') || '');
  if (!ZNACZNIK.test(ts)) return null;
  // Usunięty początek wątku zostaje w Slacku jako „ta wiadomość została usunięta”.
  if (e.subtype === 'message_deleted' || m.subtype === 'tombstone') return zmiana('usuniete', kanal, ts);
  // Slack dokłada do wiadomości osoby podgląd linku: jej słowa są te same.
  const slowa = (x) => JSON.stringify([x.text, x.blocks, x.files?.map((f) => f.id)]);
  if (!m.bot_id && e.previous_message && slowa(m) === slowa(e.previous_message)) return null;
  return zmiana('zmienione', kanal, ts, Boolean(bot) && m.user === bot);
}

export const BEZ_KOMPUTERA =
  'Ten Slack nie jest teraz połączony z żadnym komputerem z Kamilem. Otwórz aplikację OpenKamil i kliknij „Dodaj do Slacka” (albo poproś o to osobę, która dodała Kamila).\nThis Slack isn’t connected to any computer with Kamil right now. Open the OpenKamil app and click “Add to Slack” (or ask the person who added Kamil to do it).';

/** Okno z menu wiadomości otwiera się tylko od razu (Slack daje na to 3 s), więc kliknięcie przy wyłączonym komputerze nie
 * czeka w kolejce. Przekaźnik nie zna języka osoby, stąd oba. */
export const MENU_WYLACZONY =
  'Komputer z Kamilem jest teraz wyłączony albo uśpiony, więc okno się nie otworzy. Odpisz pod wiadomością i oznacz @Kamil albo napisz do niego prywatnie: zajmie się tym, gdy wróci.\nKamil’s computer is off or asleep right now, so the window can’t open. Reply under the message and mention @Kamil, or write to him privately: he’ll take care of it when he’s back.';

export const MENU_SERWER =
  `Kamil chwilowo nie odpowiada, więc okno się nie otworzy. Odpisz pod wiadomością i oznacz @Kamil albo napisz do niego prywatnie: zajmie się tym, gdy wróci. ${DLUZEJ}\nKamil isn’t responding at the moment, so the window can’t open. Reply under the message and mention @Kamil, or write to him privately: he’ll take care of it when he’s back. ${DLUZEJ_EN}`;

/** `/kamil …` i skrót „Zleć Kamilowi” przy wyłączonym komputerze: też nie czekają. Okno wymaga odpowiedzi od razu, a adres
 * odpowiedzi na komendę wygasa po 30 minutach, więc osoba nie dowiedziałaby się, co się stało z jej prośbą. */
export const KOMENDA_WYLACZONY =
  'Komputer z Kamilem jest teraz wyłączony albo uśpiony, więc tego zlecenia nie przyjął. Napisz do Kamila prywatnie, co ma zrobić: zajmie się tym, gdy wróci.\nKamil’s computer is off or asleep right now, so he didn’t get this task. Write to Kamil privately what to do: he’ll take care of it when he’s back.';

export const KOMENDA_SERWER =
  `Kamil chwilowo nie odpowiada, więc tego zlecenia nie przyjął. Napisz do niego prywatnie, co ma zrobić: zajmie się tym, gdy wróci. ${DLUZEJ}\nKamil isn’t responding at the moment, so he didn’t get this task. Write to him privately what to do: he’ll take care of it when he’s back. ${DLUZEJ_EN}`;

/** To samo, gdy komputer działa, ale ma starszą aplikację, która tych rzeczy nie zna: nie odpowiedziałaby nic. */
export const POLECENIE_NIEZNANE =
  'Kamil nie przyjął tego zlecenia: na jego komputerze jest starsza wersja OpenKamil, która jeszcze tego nie umie. Napisz do niego prywatnie albo oznacz @Kamil, a się tym zajmie. Po aktualizacji OpenKamil zadziała też to.\nKamil didn’t get this task: his computer has an older version of OpenKamil that can’t do this yet. Write to him privately or mention @Kamil and he’ll take care of it. This will work too once OpenKamil is updated.';

export const POLECENIE_NIEZNANE_SERWER =
  'Kamil nie przyjął tego zlecenia: działa na starszej wersji OpenKamil, która jeszcze tego nie umie. Napisz do niego prywatnie albo oznacz @Kamil, a się tym zajmie. Po aktualizacji OpenKamil zadziała też to.\nKamil didn’t get this task: he runs on an older version of OpenKamil that can’t do this yet. Write to him privately or mention @Kamil and he’ll take care of it. This will work too once OpenKamil is updated.';

/** Zdanie dla osoby, której prośby Kamil nie przyjął. Pusty tekst: przyjmie ją. */
async function odmowaPolecenia(komputer, zMenu) {
  const online = await komputer.czyOnline();
  if (online && (await komputer.znaPolecenia())) return '';
  const serwer = await komputer.naSerwerze();
  if (online) return serwer ? POLECENIE_NIEZNANE_SERWER : POLECENIE_NIEZNANE;
  return tekstOdmowy(serwer, zMenu);
}

export function tekstOdmowy(serwer, zMenu) {
  if (zMenu) return serwer ? MENU_SERWER : MENU_WYLACZONY;
  return serwer ? KOMENDA_SERWER : KOMENDA_WYLACZONY;
}

/** Komenda z ukośnikiem przychodzi jako zwykły formularz (bez `payload`). Tylko to, co potrzebne do trasy i odpowiedzi. */
function komendaZFormularza(pola) {
  if (!pola.get('command')) return null;
  return { type: 'slash_command', team_id: pola.get('team_id') || '', user_id: pola.get('user_id') || '', response_url: pola.get('response_url') || '' };
}

/** Odpowiedź na kliknięcie, widoczna tylko dla klikającego. Adres daje sam Slack, więc działa też bez tokenu. */
export async function odpowiedzKlikajacemu(dane, text) {
  const adres = String(dane?.response_url || '');
  if (!/^https:\/\/hooks\.slack\.com\//.test(adres)) return;
  try {
    await fetch(adres, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ response_type: 'ephemeral', replace_original: false, text, ...BEZ_PODGLADOW }),
      signal: AbortSignal.timeout(CZAS_SLACKA_MS),
    });
  } catch {
    /* grzeczność */
  }
}

/** Zespół bez zarejestrowanego komputera: nie ma pokoju, w którym zdarzenie mogłoby poczekać, a przekaźnik nie ma tu
 * tokenu Slacka, więc zwykłej wiadomości nie odpisze. Odpowiedzieć można tam, gdzie Slack sam daje do tego adres:
 * kliknięcie w przycisk niesie `response_url` (odpowiedź widzi tylko klikający). Reszta zostawia ślad w logu. */
async function bezKomputera(dane, zespol) {
  await odpowiedzKlikajacemu(dane, BEZ_KOMPUTERA);
  console.log(JSON.stringify({ slack_bez_komputera: zespol, typ: dane?.event?.type || dane?.type || '' })); // wrangler tail
  return new Response('', { status: 200 });
}

/** Czemu Slack wrócił bez zgody. „Anuluj” to `access_denied`. Slack nie opisuje osobnego kodu dla zgody administratora (zwykle
 * zostawia wtedy człowieka na swojej stronie z prośbą), więc inne kody tylko rozpoznajemy po słowach. */
export function powodPrzerwania(blad) {
  if (blad === 'access_denied') return 'anulowane';
  return /approv|admin|restricted/i.test(blad) ? 'zgoda_admina' : 'blad';
}

/** Okno aplikacji czeka na „Zezwól”: niech wie, że nie przyjdzie. Kod `jednorazowy` zna tylko komputer, który zaczął.
 * Pokój wyłączonego komputera nie zatrzyma strony, którą człowiek widzi w przeglądarce. */
async function powiedzOPrzerwaniu(env, pokoj, jednorazowy, powod) {
  try {
    await pokojKomputera(env, pokoj).odSlacka(JSON.stringify({ typ: 'instalacja_przerwana', jednorazowy, powod }));
  } catch {
    /* okno i tak przestanie czekać, gdy kod wygaśnie */
  }
}

/** Obsługa /slack/* w Workerze. Zwraca null dla innych adresów. */
export async function slack(req, env) {
  const url = new URL(req.url);
  if (!url.pathname.startsWith('/slack/')) return null;
  const sciezka = url.pathname.slice('/slack'.length);

  if (sciezka === '/zdarzenia' && req.method === 'POST') return zdarzenie(req, env);
  if (!['GET', 'HEAD'].includes(req.method)) return new Response('Niedozwolona metoda.', { status: 405 });
  if (!skonfigurowany(env)) return stronaBez(req, 'uruchamiane');
  const powrot = `${url.origin}/slack/oauth`;

  if (sciezka === '/dodaj') {
    const pokoj = url.searchParams.get('pokoj') || '';
    const jednorazowy = url.searchParams.get('n') || '';
    const tryb = url.searchParams.get('tryb') === 'osoba' ? 'osoba' : 'zespol';
    const wybranyZespol = url.searchParams.get('zespol') || '';
    if (!POKOJ.test(pokoj) || !POKOJ.test(jednorazowy)) {
      return stronaBez(req, 'z_aplikacji');
    }
    const do_ = Math.floor(Date.now() / 1000) + WAZNOSC_STANU_S;
    const stan = `${pokoj}.${jednorazowy}.${do_}.${tryb}.${await hmac(env.SLACK_CLIENT_SECRET, `stan|${pokoj}|${jednorazowy}|${do_}|${tryb}`)}`;
    const cel = new URL('https://slack.com/oauth/v2/authorize');
    cel.searchParams.set('client_id', env.SLACK_CLIENT_ID);
    cel.searchParams.set('scope', ZAKRESY);
    cel.searchParams.set('redirect_uri', powrot);
    cel.searchParams.set('state', stan);
    if (ZESPOL.test(wybranyZespol)) cel.searchParams.set('team', wybranyZespol); // zaproszenie: od razu właściwy workspace
    return Response.redirect(cel.toString(), 302);
  }

  if (sciezka === '/oauth') {
    const blad = url.searchParams.get('error');
    const [pokoj, jednorazowy, do_, tryb, podpis] = (url.searchParams.get('state') || '').split('.');
    const dobryPodpis =
      POKOJ.test(pokoj || '') &&
      POKOJ.test(jednorazowy || '') &&
      /^\d+$/.test(do_ || '') &&
      ['zespol', 'osoba'].includes(tryb) &&
      rowne(podpis || '', await hmac(env.SLACK_CLIENT_SECRET, `stan|${pokoj}|${jednorazowy}|${do_}|${tryb}`));
    const wazny = dobryPodpis && Number(do_) >= Date.now() / 1000;
    if (blad) {
      const powod = powodPrzerwania(blad);
      if (wazny) await powiedzOPrzerwaniu(env, pokoj, jednorazowy, powod);
      return stronaBez(req, powod === 'blad' ? 'odmowa' : powod);
    }
    if (!wazny) {
      return stronaBez(req, 'wygasl');
    }
    const kod = url.searchParams.get('code') || '';
    const r = await fetch('https://slack.com/api/oauth.v2.access', {
      method: 'POST',
      headers: { 'content-type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({ client_id: env.SLACK_CLIENT_ID, client_secret: env.SLACK_CLIENT_SECRET, code: kod, redirect_uri: powrot }),
      signal: AbortSignal.timeout(CZAS_ZGODY_MS),
    }).catch(() => null);
    const o = (await r?.json().catch(() => null)) || {};
    if (o.error === 'code_already_used') return stronaBez(req, 'juz_zrobione');
    if (!o.ok || !o.access_token || !ZESPOL.test(o.team?.id || '')) {
      await powiedzOPrzerwaniu(env, pokoj, jednorazowy, 'blad');
      return stronaBez(req, 'odmowa');
    }
    const zespol = o.team.id;
    const kto = o.authed_user?.id || '';
    const rej = rejestr(env);
    const obecny = await rej.pobierz(zespol);
    // Zwykłe „Dodaj do Slacka” od kolegi nie zabiera workspace'u właścicielowi: gdy Kamila w tym workspace obsługuje
    // już komputer innej osoby, to jest tryb osoby. Właściciel z nowego komputera przejmuje workspace jak wcześniej.
    let tryb_ = tryb;
    if (tryb === 'zespol' && obecny && obecny !== pokoj) {
      const wlasciciel = await rej.wlasciciel(zespol);
      if (wlasciciel && wlasciciel !== kto) tryb_ = 'osoba';
    }
    // Tryb osoby zapisuje tylko tę osobę; workspace przejmuje dopiero, gdy nikt go jeszcze nie obsługuje.
    const staraOsoby = OSOBA.test(kto) ? await rej.pobierzOsobe(zespol, kto) : null;
    if (tryb_ === 'zespol' || !obecny) await rej.ustaw(zespol, pokoj);
    if (OSOBA.test(kto)) await rej.ustawOsobe(zespol, kto, pokoj);
    const komputer = pokojKomputera(env, pokoj);
    if (OSOBA.test(kto)) await komputer.zapiszZgodeSlacka(zespol, kto, tryb_);
    // Pokoje, które straciły trasę, mówią to swojemu komputerowi (aplikacja nie pokaże tam Slacka jako działającego).
    const stracily = new Set([tryb_ === 'zespol' ? obecny : null, staraOsoby].filter((p) => p && p !== pokoj));
    for (const p of stracily) await pokojKomputera(env, p).trasaZmieniona();
    await komputer.odSlacka(
      JSON.stringify({
        typ: 'instalacja',
        jednorazowy, // komputer przyjmuje token tylko z instalacji, którą sam zaczął (ten kod zna tylko on)
        token_bota: o.access_token,
        zespol,
        nazwa_zespolu: o.team.name || '',
        bot: o.bot_user_id || '',
        aplikacja: o.app_id || '',
        instalujacy: kto,
        tryb: tryb_,
      }),
    );
    const otworz = `https://slack.com/app_redirect?app=${encodeURIComponent(o.app_id || '')}&team=${encodeURIComponent(zespol)}`;
    return stronaGotowe(req, { nazwa: o.team.name, tylkoOsoba: tryb_ === 'osoba', adres: otworz });
  }
  return new Response('Nie znaleziono.', { status: 404 });
}

async function zdarzenie(req, env) {
  const cialo = await req.text();
  const zaDuze = cialo.length > MAX_ZDARZENIE;
  if (zaDuze) console.log(JSON.stringify({ slack_za_duze: true, bajty: cialo.length, max: MAX_ZDARZENIE })); // bez treści
  if (cialo.length > MAX_ZMIANA) return new Response('Za duże.', { status: 413 });
  const typTresci = req.headers.get('content-type') || '';
  let dane = null;
  try {
    if (typTresci.includes('application/json')) dane = JSON.parse(cialo);
    else {
      const pola = new URLSearchParams(cialo);
      dane = pola.has('payload') ? JSON.parse(pola.get('payload')) : komendaZFormularza(pola);
    }
  } catch {
    dane = null;
  }
  if (!env.SLACK_SIGNING_SECRET) {
    // Slack sprawdza adres przy zakładaniu aplikacji, zanim mamy sekret: odpowiadamy tylko na to pytanie.
    if (dane?.type === 'url_verification') return Response.json({ challenge: String(dane.challenge || '') });
    return new Response('Nieskonfigurowane.', { status: 503 });
  }
  const ts = req.headers.get('x-slack-request-timestamp') || '';
  const podpis = req.headers.get('x-slack-signature') || '';
  if (!/^\d+$/.test(ts) || Math.abs(Date.now() / 1000 - Number(ts)) > 300) return new Response('Stare.', { status: 401 });
  if (!rowne(podpis, `v0=${await hmac(env.SLACK_SIGNING_SECRET, `v0:${ts}:${cialo}`)}`)) return new Response('Zły podpis.', { status: 401 });
  if (dane?.type === 'url_verification') return Response.json({ challenge: String(dane.challenge || '') });
  const zespol = dane?.team_id || dane?.team?.id || dane?.authorizations?.[0]?.team_id || '';
  if (!ZESPOL.test(zespol) || !skonfigurowany(env)) return new Response('', { status: 200 });
  const r = rejestr(env);
  // Przed samym zdarzeniem: zmienioną wiadomość komputer najpierw zapomina, a potem dostaje w nowej wersji.
  const zmiana = zmianaZeSlacka(dane);
  const doszlo = !zmiana || (await rozeslijZmiane(env, r, zmiana, dane.event.message));
  const wynik = () => new Response('', { status: doszlo ? 200 : 500 }); // 500: Slack ponowi, a znacznik dojdzie wtedy
  // Ponowienia Slacka pomijamy: pierwsza próba już jest w pokoju komputera (albo w jego kolejce).
  if (req.headers.get('x-slack-retry-num')) return wynik();
  if (zaDuze) return new Response('Za duże.', { status: 413 });
  // Zdarzenie od osoby z własnym komputerem idzie do niej; reszta do komputera, który dodał Kamila.
  const kto = dane?.event?.user || dane?.user?.id || dane?.user_id || '';
  const pokoj = (OSOBA.test(kto) && (await r.pobierzOsobe(zespol, kto))) || (await r.pobierz(zespol));
  if (!pokoj) return bezKomputera(dane, zespol);
  const typ = dane?.event?.type;
  const prosba = typTresci.includes('application/json') ? prosbaZeSlacka(dane) : null;
  const komputer = pokojKomputera(env, pokoj);
  let gdyNieDojdzie = null; // te polecenia nie czekają na komputer, więc osoba ma usłyszeć, gdy przepadły po drodze
  if (['message_action', 'shortcut', 'slash_command'].includes(dane?.type)) {
    const zMenu = dane.type === 'message_action';
    const adres = dane.type === 'shortcut' ? '' : String(dane.response_url || '');
    gdyNieDojdzie = { zespol, osoba: kto, adres, zMenu, okno: dane.type !== 'slash_command' };
    const odmowa = await odmowaPolecenia(komputer, zMenu);
    if (odmowa) {
      if (dane.type === 'shortcut') await komputer.napiszOsobie(zespol, kto, odmowa); // skrót nie niesie adresu odpowiedzi
      else await odpowiedzKlikajacemu(dane, odmowa);
      return new Response('', { status: 200 });
    }
  }
  const rozmowaLudzi = ['message', 'app_mention'].includes(typ);
  await komputer.odSlacka(JSON.stringify({ typ: 'zdarzenie', cialo, typ_tresci: typTresci }), prosba, rozmowaLudzi, gdyNieDojdzie);
  if (typ === 'app_uninstalled') {
    await komputer.zapomnijSlacka(zespol);
    await r.usun(zespol);
  } else if (typ === 'tokens_revoked' && dane?.event?.tokens?.bot?.length) {
    await komputer.zapomnijSlacka(zespol); // token bota cofnięty: nie trzymamy martwego tokenu
  }
  return wynik();
}

/** Zmiana idzie do każdego komputera z Kamilem w tym Slacku: tę samą wiadomość mógł zapamiętać każdy z nich. */
async function rozeslijZmiane(env, r, zmiana, nowa) {
  const pokoje = new Set([await r.pobierz(zmiana.zespol), ...(await r.osobyZespolu(zmiana.zespol)).map((o) => o.pokoj)]);
  pokoje.delete(null);
  const tresc = zmiana.co === 'zmienione' ? nowa : null; // tylko dla prośby, która już czeka w kolejce
  const w = await Promise.allSettled([...pokoje].map((p) => pokojKomputera(env, p).zmianaSlacka(zmiana, tresc)));
  return w.every((x) => x.status === 'fulfilled');
}

/** Który komputer obsługuje który workspace Slacka (tylko identyfikatory, bez tokenów). */
export class SlackRejestr extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    ctx.blockConcurrencyWhile(async () => {
      this.ctx.storage.sql.exec('CREATE TABLE IF NOT EXISTS zespoly (zespol TEXT PRIMARY KEY, pokoj TEXT NOT NULL, czas INTEGER NOT NULL)');
      this.ctx.storage.sql.exec(
        'CREATE TABLE IF NOT EXISTS osoby (zespol TEXT NOT NULL, osoba TEXT NOT NULL, pokoj TEXT NOT NULL, czas INTEGER NOT NULL, PRIMARY KEY (zespol, osoba))',
      );
      // Kamil–Kamil: imię osoby i jednozdaniowy opis jej puli udostępnionych (bez listy plików).
      this.ctx.storage.sql.exec(
        'CREATE TABLE IF NOT EXISTS pule (zespol TEXT NOT NULL, osoba TEXT NOT NULL, nazwa TEXT NOT NULL, opis TEXT NOT NULL, czas INTEGER NOT NULL, PRIMARY KEY (zespol, osoba))',
      );
      await przeniesRejestr(ctx, env?.SLACK_REJESTR, NAZWA_REJESTRU, TABELE_REJESTRU);
    });
  }

  /** Stary rejestr (bez jurysdykcji) daje kopię rejestrowi w UE. Rejestr w UE nie daje nic. */
  kopiaDoUe() {
    return stary(this.ctx, this.env?.SLACK_REJESTR, NAZWA_REJESTRU) ? tabele(this.ctx.storage.sql, TABELE_REJESTRU) : null;
  }

  async usunPoPrzeniesieniu() {
    if (stary(this.ctx, this.env?.SLACK_REJESTR, NAZWA_REJESTRU)) await this.ctx.storage.deleteAll();
  }

  ustawPule(zespol, osoba, nazwa, opis) {
    this.ctx.storage.sql.exec(
      'INSERT INTO pule (zespol, osoba, nazwa, opis, czas) VALUES (?, ?, ?, ?, ?) ON CONFLICT(zespol, osoba) DO UPDATE SET nazwa = excluded.nazwa, opis = excluded.opis, czas = excluded.czas',
      zespol,
      osoba,
      String(nazwa || '').slice(0, 80),
      String(opis || '').slice(0, 200),
      Date.now(),
    );
  }

  /** Osoby zespołu z własnym komputerem (każda ma swojego Kamila), z imieniem i opisem puli. */
  osobyZespolu(zespol) {
    return this.ctx.storage.sql
      .exec(
        'SELECT o.osoba, o.pokoj, COALESCE(p.nazwa, \'\') AS nazwa, COALESCE(p.opis, \'\') AS opis FROM osoby o LEFT JOIN pule p ON p.zespol = o.zespol AND p.osoba = o.osoba WHERE o.zespol = ? ORDER BY o.osoba',
        zespol,
      )
      .toArray();
  }

  ustaw(zespol, pokoj) {
    this.ctx.storage.sql.exec(
      'INSERT INTO zespoly (zespol, pokoj, czas) VALUES (?, ?, ?) ON CONFLICT(zespol) DO UPDATE SET pokoj = excluded.pokoj, czas = excluded.czas',
      zespol,
      pokoj,
      Date.now(),
    );
  }

  pobierz(zespol) {
    return this.ctx.storage.sql.exec('SELECT pokoj FROM zespoly WHERE zespol = ?', zespol).toArray()[0]?.pokoj || null;
  }

  ustawOsobe(zespol, osoba, pokoj) {
    this.ctx.storage.sql.exec(
      'INSERT INTO osoby (zespol, osoba, pokoj, czas) VALUES (?, ?, ?, ?) ON CONFLICT(zespol, osoba) DO UPDATE SET pokoj = excluded.pokoj, czas = excluded.czas',
      zespol,
      osoba,
      pokoj,
      Date.now(),
    );
  }

  pobierzOsobe(zespol, osoba) {
    return this.ctx.storage.sql.exec('SELECT pokoj FROM osoby WHERE zespol = ? AND osoba = ?', zespol, osoba).toArray()[0]?.pokoj || null;
  }

  /** Osoba, która dodała Kamila do workspace'u: jej własna trasa prowadzi do pokoju całego zespołu. */
  wlasciciel(zespol) {
    return (
      this.ctx.storage.sql
        .exec('SELECT o.osoba FROM osoby o JOIN zespoly z ON o.zespol = z.zespol AND o.pokoj = z.pokoj WHERE z.zespol = ? LIMIT 1', zespol)
        .toArray()[0]?.osoba || null
    );
  }

  usun(zespol) {
    this.ctx.storage.sql.exec('DELETE FROM zespoly WHERE zespol = ?', zespol);
    this.ctx.storage.sql.exec('DELETE FROM osoby WHERE zespol = ?', zespol);
    this.ctx.storage.sql.exec('DELETE FROM pule WHERE zespol = ?', zespol);
  }
}
