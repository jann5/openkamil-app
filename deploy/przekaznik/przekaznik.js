// Przekaźnik OpenKamil: telefon pisze do Kamila na komputerze w domu, bez otwierania portów.
// Komputer i telefon łączą się wychodząco (WebSocket) z tym samym „pokojem” (Durable Object). Przekaźnik tylko przekazuje
// zaszyfrowane wiadomości: klucze ma komputer i sparowany telefon (z kodu QR), przekaźnik ich nie zna i nie widzi treści.
// Gdy komputer śpi, wiadomości telefonu czekają tu w kolejce (zaszyfrowane, z limitem), a telefon od razu słyszy „offline”.
// Gdy telefon jest zamknięty, wyniki od komputera czekają w jego skrzynce do następnego otwarcia.
// Kamil–Kamil: komputer pisze do Kamili innych osób ze swojego zespołu w Slacku. Kto pisze, sprawdza przekaźnik
// (osoba zapisana w rejestrze przy „Dodaj do Slacka” z tego pokoju), a odbiorca dostaje to razem z treścią.
// Teams: aktywności z Teams (po sprawdzeniu tokenu Microsoftu w teams.js) idą do komputera tak jak zdarzenia Slacka.
// Odpowiedzi komputera do Teams wysyła przekaźnik hasłem bota (komputer go nie zna), tylko do rozmów, z których ten
// pokój dostał aktywność, i tylko na zapamiętany adres serviceUrl.
// Komputer wyłączony: na prośbę do Kamila (wiadomość prywatna, @wzmianka, dalszy ciąg wątku osoby, która zleciła)
// przekaźnik odpisuje raz w wątku „Kamil jest teraz wyłączony…” w języku tej osoby (odpowiedzi.js), a wiadomość czeka w
// kolejce jak zawsze. Do Slacka
// pisze tokenem bota, który komputer daje swojemu pokojowi po każdym połączeniu (tylko ten pokój go zna; „Odłącz”
// na komputerze i błąd tokenu w Slacku go kasują). Do Teams pisze hasłem bota jak przy odpowiedziach komputera.
// Kolega właściciela komputera (Slack) nie może go włączyć ani w nim nic poprawić: słyszy, że wiadomość czeka i kogo
// poprosić w pilnej sprawie.
// Po powrocie komputer dostaje z kolejki także chwilę, od której był wyłączony (`wylaczony_od`), do dopisku w odpowiedzi.
// O planach serwera przekaźnik nie mówi nikomu: te zdania czytają też koledzy i całe kanały. Właściciel dowie się o tym po
// włączeniu komputera z aplikacji (podpowiedz_serwera.py). Kamil na serwerze (Docker, nasz hosting) łączy się z `serwer=1`
// i ma inną radę na dłuższą ciszę: kogo zawiadomić.
// Aplikacja, która zna `/kamil`, „Oddaj Kamilowi” i „Zleć Kamilowi”, łączy się z `umie=polecenia`. Starsza tego nie mówi:
// połknęłaby je bez słowa, więc osobie odpowiada przekaźnik (slack.js).
// Aplikacja, która zapamiętuje wiadomości ze Slacka (`umie=zmiany`), musi wiedzieć też o tych, które w tym czasie usunięto
// albo zmieniono. Przekaźnik trzyma dla niej sam znacznik (Slack, rozmowa, numer wiadomości, bez treści i osoby), aż
// potwierdzi, że go przerobiła, i nie dłużej niż WAZNOSC_ZMIAN_MS. Pilnuje tego budzik pokoju, więc termin działa też wtedy,
// gdy komputer nigdy nie wróci.
// Połączenie komputera bywa zerwane, a przekaźnik dowiaduje się o tym dopiero z ciszy (ZYWY_MS): `send` się udaje, a nic nie
// dochodzi. Aplikacja z `umie=potwierdzenia` dostaje więc zdarzenia z numerem i odpisuje `odebrane`, gdy zapisze je u
// siebie (doKomputera). Do tej chwili zdarzenie jest tylko w pamięci pokoju. Na dysk, do tej samej kolejki i z tymi samymi
// limitami co przy wyłączonym komputerze, trafia dopiero bez potwierdzenia, i przychodzi jeszcze raz po połączeniu, z tym
// samym numerem. Rozmowy ludzi bez Kamila idą bez numeru, bo w kolejce nie zostają nigdy.
// Pokoje są w UE (ue.js). Pokój powstaje dopiero przy pierwszym połączeniu komputera z tokenem i nie więcej niż
// NOWE_POKOJE_NA_IP na godzinę z jednego adresu (limity.js); odrzucona próba nie zapisuje nic. Jeden pokój przyjmuje
// najwyżej POLACZENIA_KOMPUTERA i POLACZENIA_TELEFONU na 10 minut. Ponad limit: 429 z Retry-After.
import { DurableObject } from 'cloudflare:workers';
import { adresIp, policz, zaDuzo } from './limity.js';
import { DLUZEJ, DLUZEJ_EN, wJezyku } from './odpowiedzi.js';
import { OSOBA, ZESPOL, doSlacka, jezykZeSlacka, odpowiedzKlikajacemu, pokojKomputera, rejestr, tekstOdmowy } from './slack.js';
import { bazaRozmowy, doTeams, obcyWTeams } from './teams.js';
import { sprzatanie } from './sprzatanie.js';
import { dzialaj, skrzynka } from './skrzynka.js';
import { stary, tabele, wUe, wstaw } from './ue.js';

const POKOJ = /^[0-9a-f]{32}$/; // 128 bitów losowych z komputera
const URZADZENIE = /^[0-9a-f]{16}$/;
const MAX_WIADOMOSC = 256 * 1024; // zaszyfrowany wynik zlecenia z zapasem
const MAX_W_SKRZYNCE = 50; // na odbiorcę
const WAZNOSC_MS = 3 * 24 * 3600 * 1000; // potem wiadomość przepada (3 dni: komputer wyłączony na weekend, od piątku do poniedziałku)
// Prośby do Kamila (Slack, Teams) czekają dłużej i nie wypychają się nawzajem: osobna pula, osobny limit na wątek.
// Po powrocie komputer dostaje je wszystkie (z `z_kolejki`), także starsze niż WAZNOSC_MS, i odpisuje „widzę, że pisałaś w piątek”.
const WAZNOSC_PROSBY_MS = 30 * 24 * 3600 * 1000;
const MAX_PROSB_W_WATKU = 20;
const MAX_PROSB = 300;
const WAZNOSC_ZMIAN_MS = 30 * 24 * 3600 * 1000; // aplikacja i tak trzyma wiadomości najwyżej tyle
const MAX_ZMIAN = 3000; // więcej: jeden znacznik „zapomnij wszystko”
const ZYWY_MS = 45 * 1000; // komputer wysyła „ping” co 15 s; dłuższa cisza = śpi albo nie ma sieci
const ODBIOR_MS = 10 * 1000; // komputer potwierdza zwykle w ułamku sekundy; po tym czasie zdarzenie idzie do kolejki
const MAX_W_DRODZE = 100; // tyle zdarzeń (i tyle znaków) czeka na potwierdzenie w pamięci, dalsze od razu w kolejce
const MAX_W_DRODZE_ZNAKOW = 16 * 1024 * 1024;
const MAX_ROZMOW_TEAMS = 5000; // rozmowy Teams, do których ten pokój może pisać (najstarsze wypadają)
export const WYLACZONY = 'Kamil jest teraz wyłączony. Odpowie, gdy jego komputer się włączy.';
const CZEKA = 'Wiadomość czeka, nie pisz jej drugi raz.'; // tylko przy prośbach, które trafiły do kolejki
// Każda blokada mówi, co dalej: komputer bywa włączony, a wiadomości i tak tu nie dochodzą (np. trafiają do pokoju
// innego komputera). Aplikacja pokazuje wtedy przy komunikatorze, co jest nie tak, i przycisk, który to naprawia.
const WLACZONY = (gdzie) => `Komputer jest włączony, a Kamil milczy? Otwórz na nim OpenKamil i kliknij ${gdzie} na pasku po lewej: zobaczysz, co poprawić.`;
// Kamil na serwerze: nie ma komputera, który ktoś wyłączył albo włączy, więc dalszy krok to osoba, która go dodała.
export const WYLACZONY_SERWER = `Kamil chwilowo nie odpowiada. Wiadomość czeka i odpowie na nią, gdy wróci, więc nie pisz jej drugi raz. ${DLUZEJ}`;
// Slack: to słyszy właściciel komputera (kolega: WYLACZONY_KOLEGA). Teams nie mówi, kto pisze, więc jest też rada dla kolegi.
export const WYLACZONY_SLACK = `${WYLACZONY} ${CZEKA} ${WLACZONY('Slack')}`;
export const WYLACZONY_TEAMS = `${WYLACZONY} ${CZEKA} Pilne? Daj znać osobie, która dodała Kamila. ${WLACZONY('Teams')}`;
export const ZA_DUZA = 'Ta wiadomość jest za duża, żeby Kamil mógł ją przyjąć. Wyślij ją krótszą albo podziel na kilka wiadomości.';
// Kolega (nie właściciel tego komputera): co z wiadomością i kogo poprosić, bez rad do cudzej aplikacji.
export const WYLACZONY_KOLEGA = `${WYLACZONY} ${CZEKA} Pilne? Poproś o włączenie komputera osobę, która dodała Kamila.`;
export const KLIK_WYLACZONY = 'Komputer z Kamilem jest teraz wyłączony albo uśpiony. Kliknij jeszcze raz, gdy będzie włączony.';
export const KLIK_SERWER = `Kamil chwilowo nie odpowiada, więc nie przyjął tego kliknięcia. Kliknij jeszcze raz za chwilę. ${DLUZEJ}`;
// To samo po angielsku (odpowiedzi.js wybiera język osoby).
export const WYLACZONY_EN = 'Kamil is off right now. He’ll reply once his computer is back on.';
const CZEKA_EN = 'Your message is waiting, so there’s no need to send it again.';
const WLACZONY_EN = (gdzie) => `Is the computer on, but Kamil isn’t replying? Open OpenKamil on it and click ${gdzie} in the sidebar on the left: you’ll see what to fix.`;
export const WYLACZONY_SERWER_EN = `Kamil isn’t responding at the moment. Your message is waiting and he’ll reply when he’s back, so there’s no need to send it again. ${DLUZEJ_EN}`;
export const WYLACZONY_SLACK_EN = `${WYLACZONY_EN} ${CZEKA_EN} ${WLACZONY_EN('Slack')}`;
export const WYLACZONY_TEAMS_EN = `${WYLACZONY_EN} ${CZEKA_EN} Urgent? Let the person who added Kamil know. ${WLACZONY_EN('Teams')}`;
export const ZA_DUZA_EN = 'This message is too big for Kamil to receive. Send a shorter one or split it into a few messages.';
export const WYLACZONY_KOLEGA_EN = `${WYLACZONY_EN} ${CZEKA_EN} Urgent? Ask the person who added Kamil to turn the computer on.`;
export const KLIK_WYLACZONY_EN = 'Kamil’s computer is off or asleep right now. Click again once it’s back on.';
export const KLIK_SERWER_EN = `Kamil isn’t responding at the moment, so he didn’t get this click. Click again in a moment. ${DLUZEJ_EN}`;
// Sygnał z innego programu: ten pokój nie wie, czy Kamil stoi na komputerze, czy na serwerze (rutyny/zaczep.py łączy się
// bez `serwer=1`), ani w jakim języku czyta nadawca. Zdanie jest więc prawdziwe w obu przypadkach i ma obie wersje.
export const ZACZEP_CZEKA = `Przyjęte. Kamil teraz nie odpowiada: zadanie ruszy, gdy wróci, więc nie wysyłaj sygnału drugi raz. ${DLUZEJ}\nAccepted. Kamil isn’t responding right now: the task will start when he’s back, so don’t send the signal again. ${DLUZEJ_EN}`;
const PAMIEC_WYLACZONY_MS = 24 * 3600 * 1000; // wątek, w którym już to powiedzieliśmy (do włączenia komputera)
const MAX_WYLACZONY = 1000;
const PAMIEC_WATKOW_MS = 30 * 24 * 3600 * 1000; // kto zlecił Kamilowi pracę w wątku kanału Slacka
const MAX_WATKOW = 2000;
const TOKEN_SLACKA = /^xoxb-[0-9A-Za-z-]{10,250}$/;
const ZLY_TOKEN_SLACKA = ['invalid_auth', 'not_authed', 'token_revoked', 'account_inactive'];
export const MAX_ZACZEP = 64 * 1024; // treść sygnału z innego programu (webhook)
export const ZACZEPY = 60; // sygnałów na 10 minut na pokój
const GODZINA_MS = 3600 * 1000;
const DZIESIEC_MIN_MS = 10 * 60 * 1000;
// Jeden komputer zakłada 1–2 pokoje (Slack/Teams i telefon) raz na zawsze; serwer naszego hostingu z wieloma
// Kamilami za jednym adresem zakłada po jednym na nowego klienta. 20 na godzinę to duży zapas dla ludzi, a mało dla
// skryptu, który zakłada pokoje bez końca.
export const NOWE_POKOJE_NA_IP = 20;
// Komputer łączy się ponownie z przerwą 1 s, 2 s, 4 s… do 60 s, a po udanym połączeniu od nowa: 60 prób w 10 minut
// wystarcza nawet przy bardzo niestabilnej sieci. Telefonów może być kilka, każdy z przerwą do 30 s.
export const POLACZENIA_KOMPUTERA = 60;
export const POLACZENIA_TELEFONU = 120;
// Poczekalnia: osobny pokój komputera na prośby urządzeń, których jeszcze nie zna. Jego adres zna więcej osób, więc limit
// jest na adres IP w szerszym limicie pokoju, a nic nie czeka w skrzynce. Główny pokój i jego limity to nie rusza.
export const POCZEKALNIA_ADRES = 20;
export const POCZEKALNIA_RAZEM = 600;
export const POCZEKALNIA_WIADOMOSC = 8192;
// Odmowa telefonu: przeglądarka nie widzi statusu HTTP odrzuconego WebSocketu (tylko ogólny błąd), więc przyjmujemy
// połączenie i od razu zamykamy je kodem, który strona telefonu rozumie (web/aplikacja/src/onboarding/telefonStan.ts).
export const KOD_NIEZNANY_POKOJ = 4404;
export const KOD_LIMIT = 4429; // powód zamknięcia: za ile sekund spróbować znowu
const MAX_PRZENIESIENIE = 24 * 1024 * 1024; // kolejka brana ze starego pokoju (zapas pod limitem wywołań obiektu)
const TABELE_POKOJU = ['ustawienia', 'skrzynka', 'teams_rozmowy', 'wylaczony_watki', 'slack_watki', 'slack_zmiany'];

/** Przyjmuje połączenie telefonu tylko po to, żeby zamknąć je kodem (bez zapisu w pokoju i bez hibernacji). */
/** Odrzucenie jednej wiadomości połączenia: nadawca dostaje powód i limit, połączenie zostaje otwarte. */
function odrzuc(ws, powod) {
  try {
    ws.send(JSON.stringify({ typ: 'odrzucone', powod, max: MAX_WIADOMOSC }));
  } catch {
    /* połączenie właśnie się zamknęło */
  }
}

function odmowTelefonowi(klient, serwer, kod, powod) {
  serwer.accept();
  serwer.close(kod, powod);
  return new Response(null, { status: 101, webSocket: klient });
}

/** Obsługa adresu /przekaznik/<pokoj> w Workerze. Zwraca null dla innych adresów. */
export function przekaznik(req, env) {
  const url = new URL(req.url);
  if (url.pathname.startsWith('/przekaznik/skrzynka/')) return skrzynka(req, env, { czytajDo, sha256 });
  const z = url.pathname.match(/^\/przekaznik\/([^/]+)\/zaczep\/[0-9a-f]{32}$/);
  if (z) {
    if (!POKOJ.test(z[1]) || !env.PRZEKAZNIK) return new Response('Nieznany adres.', { status: 404 });
    if (req.method !== 'POST') return new Response('Ten adres przyjmuje tylko POST.', { status: 405, headers: { allow: 'POST' } });
    return wUe(env.PRZEKAZNIK, z[1]).fetch(req);
  }
  if (url.pathname === '/przekaznik/sprzatanie') return sprzatanie(req, env);
  const m = url.pathname.match(/^\/przekaznik\/([^/]+)$/);
  if (!m) return null;
  if (!POKOJ.test(m[1])) return new Response('Nieznany pokój.', { status: 404 });
  if (req.headers.get('upgrade') !== 'websocket') return new Response('Tylko WebSocket.', { status: 426 });
  if (!env.PRZEKAZNIK) return new Response('Przekaźnik wyłączony.', { status: 503 });
  return wUe(env.PRZEKAZNIK, m[1]).fetch(req);
}

/** Nowy pokój z adresu IP tego zapytania: 0 albo ile sekund poczekać. Licznik w jednym z 16 obiektów `limity:<0-f>`. */
async function limitNowychPokoi(env, req) {
  if (!env?.PRZEKAZNIK) return 0;
  const ip = adresIp(req);
  return wUe(env.PRZEKAZNIK, `limity:${(await sha256(ip))[0]}`).policzLimit(`pokoj:${ip}`, GODZINA_MS, NOWE_POKOJE_NA_IP);
}

/** Treść zapytania jako tekst, najwyżej `max` bajtów (więcej: null, bez czytania reszty). */
async function czytajDo(req, max) {
  if (!req.body) return '';
  const czytnik = req.body.getReader();
  const czesci = [];
  let razem = 0;
  for (;;) {
    const { done, value } = await czytnik.read();
    if (done) return new Blob(czesci).text();
    razem += value.byteLength;
    if (razem > max) {
      await czytnik.cancel();
      return null;
    }
    czesci.push(value);
  }
}

async function sha256(tekst) {
  const h = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(tekst));
  return [...new Uint8Array(h)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

export class Przekaznik extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.klikniecia = new Map(); // id → funkcja kończąca czekanie na odpowiedź komputera (kliknięcie w karcie Teams)
    this.wDrodze = new Map(); // numer → zdarzenie wysłane komputerowi, którego jeszcze nie potwierdził
    // Odpowiedź na „ping” bez budzenia obiektu; czas ostatniej odpowiedzi mówi, czy komputer żyje.
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair('ping', 'pong'));
    // Pusty pokój (nigdy nie połączył się z nim komputer) nie ma tabel, dopóki nie zostanie założony: próba z
    // dowolnym identyfikatorem, odrzucona tokenem albo limitem, nie zostawia po sobie danych.
    this.zalozony = false;
    ctx.blockConcurrencyWhile(async () => {
      const sa = ctx.storage.sql.exec("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'ustawienia'").toArray();
      if (sa.length) this.zaloz();
      await this.przeniesDoUe();
      if (this.zalozony && (await ctx.storage.getAlarm?.()) === null) this.nastawBudzik(); // kolejka sprzed budzika
    });
  }

  /** Tabele pokoju (raz na uruchomienie obiektu; IF NOT EXISTS dokłada tabele z nowszych wersji). */
  zaloz() {
    if (this.zalozony) return;
    this.zalozony = true;
    this.ctx.storage.sql.exec('CREATE TABLE IF NOT EXISTS ustawienia (k TEXT PRIMARY KEY, v TEXT NOT NULL)');
    this.ctx.storage.sql.exec(
      'CREATE TABLE IF NOT EXISTS skrzynka (id INTEGER PRIMARY KEY AUTOINCREMENT, do_kogo TEXT NOT NULL, od TEXT NOT NULL, dane TEXT NOT NULL, czas INTEGER NOT NULL, prosba INTEGER NOT NULL DEFAULT 0, watek TEXT NOT NULL DEFAULT \'\', nr TEXT)',
    );
    // Starsze pokoje mają tabelę bez tych kolumn: dokładamy je (drugi raz SQLite odmawia, i dobrze).
    for (const kol of ["prosba INTEGER NOT NULL DEFAULT 0", "watek TEXT NOT NULL DEFAULT ''", 'nr TEXT']) {
      try {
        this.ctx.storage.sql.exec(`ALTER TABLE skrzynka ADD COLUMN ${kol}`);
      } catch {
        /* kolumna już jest */
      }
    }
    this.ctx.storage.sql.exec(
      'CREATE TABLE IF NOT EXISTS teams_rozmowy (rozmowa TEXT PRIMARY KEY, service_url TEXT NOT NULL, czas INTEGER NOT NULL)',
    );
    // Wątki, w których przy wyłączonym komputerze już padło „Kamil jest teraz wyłączony” (czyści je powrót komputera).
    this.ctx.storage.sql.exec('CREATE TABLE IF NOT EXISTS wylaczony_watki (klucz TEXT PRIMARY KEY, czas INTEGER NOT NULL)');
    // Wątki kanałów Slacka zaczęte @wzmianką: osoba, która zleciła, pisze dalej bez wzmianki (jak w rdzeniu rozmowy).
    this.ctx.storage.sql.exec('CREATE TABLE IF NOT EXISTS slack_watki (klucz TEXT PRIMARY KEY, osoba TEXT NOT NULL, czas INTEGER NOT NULL)');
    this.ctx.storage.sql.exec(
      'CREATE TABLE IF NOT EXISTS slack_zmiany (id INTEGER PRIMARY KEY AUTOINCREMENT, zespol TEXT NOT NULL, co TEXT NOT NULL, kanal TEXT NOT NULL, ts TEXT NOT NULL, czas INTEGER NOT NULL, UNIQUE (zespol, kanal, ts))',
    );
    if (this.wUeSprawdzony) this.ctx.storage.sql.exec("INSERT OR REPLACE INTO ustawienia (k, v) VALUES ('ue', '1')");
  }

  /** Pokój w UE przy pierwszym uruchomieniu bierze dane starego pokoju o tej nazwie (bez jurysdykcji), patrz ue.js. */
  async przeniesDoUe() {
    const nazwa = this.ctx.id?.name;
    const ns = this.env?.PRZEKAZNIK;
    if (!nazwa || !POKOJ.test(nazwa) || !ns?.jurisdiction || stary(this.ctx, ns, nazwa)) return;
    if (this.zalozony && this.sql("SELECT 1 FROM ustawienia WHERE k = 'ue'").length) return;
    const dane = await ns.get(ns.idFromName(nazwa)).oddajDoUe(nazwa);
    if (dane) {
      this.zaloz();
      for (const t of TABELE_POKOJU) wstaw(this.ctx.storage.sql, t, dane[t]);
    }
    this.wUeSprawdzony = true;
    if (this.zalozony) this.sql("INSERT OR REPLACE INTO ustawienia (k, v) VALUES ('ue', '1')");
  }

  /** Stary pokój (bez jurysdykcji) oddaje dane pokojowi w UE i czyści się. Pokój w UE nie oddaje nic.
   * `podana`: nazwa od pokoju w UE. Obiekt obudzony po samym numerze (sprzatanie.js, budzik) swojej nazwy nie zna. */
  async oddajDoUe(podana = '') {
    const nazwa = this.ctx.id?.name || podana;
    if (!stary(this.ctx, this.env?.PRZEKAZNIK, nazwa)) return null;
    const dane = tabele(this.ctx.storage.sql, TABELE_POKOJU);
    if (!dane) return null;
    // Kolejka: tylko ważne wiadomości, najnowsze w granicy rozmiaru jednego wywołania.
    const wazne = (dane.skrzynka || []).filter((w) => w.czas >= Date.now() - (w.prosba ? WAZNOSC_PROSBY_MS : WAZNOSC_MS)).sort((a, b) => b.id - a.id);
    let razem = 0;
    dane.skrzynka = wazne.filter((w) => (razem += String(w.dane).length) <= MAX_PRZENIESIENIE);
    await this.ctx.storage.deleteAll();
    this.zalozony = false;
    return dane;
  }

  /** Pokój obudzony z listy obiektów (sprzatanie.js): kasuje to, co po terminie, i nastawia budzik na resztę. Oddaje same
   * liczby i nic nikomu nie wysyła. null: to nie pokój (licznik limitów albo pokój bez danych). */
  async posprzataj() {
    if (!this.zalozony) return null;
    const ile = () => this.sql('SELECT COUNT(*) AS n FROM skrzynka')[0].n;
    const przed = ile();
    this.czyscSkrzynke();
    this.nastawBudzik();
    return { skasowane: przed - ile(), czeka: ile(), budzik: (await this.ctx.storage.getAlarm()) !== null };
  }

  /** Pokój na prośby urządzeń, których komputer jeszcze nie zna. Komputer mówi to przy połączeniu. */
  get poczekalnia() {
    return this.sql("SELECT 1 FROM ustawienia WHERE k = 'poczekalnia'").length > 0;
  }

  /** Licznik limitu w obiekcie `limity:<0-f>` (limity.js). */
  policzLimit(klucz, oknoMs, max) {
    return policz(this.ctx.storage.sql, String(klucz).slice(0, 200), oknoMs, max);
  }

  /** Skrzynka na kod jednorazowy w obiekcie `skrzynka:<id>` (skrzynka.js). */
  skrzynka(dzialanie, wpis) {
    return dzialaj(this.ctx, dzialanie, wpis);
  }

  /** Sygnał z innego programu (webhook) na adres stałego zadania: do komputera albo do skrzynki. Czy klucz pasuje do
   * zadania, sprawdza komputer; przekaźnik zadań nie zna. Pokój, do którego nie łączył się komputer, nie istnieje. */
  async zaczep(req, klucz) {
    if (!this.zalozony) return new Response('Nieznany adres.', { status: 404 });
    const s = policz(this.ctx.storage.sql, 'zaczep', DZIESIEC_MIN_MS, ZACZEPY);
    if (s) return zaDuzo('Za dużo sygnałów pod ten adres.', s);
    const tresc = await czytajDo(req, MAX_ZACZEP);
    if (tresc === null) return new Response('Za duża treść: sygnał może mieć najwyżej 64 KB.', { status: 413 });
    const dane = JSON.stringify({ klucz, tresc });
    const komputer = this.komputer();
    if (komputer) this.doKomputera(komputer, 'zaczep', dane);
    else this.odloz('komputer', 'zaczep', dane);
    const odpowiedz = komputer ? 'Przyjęte.' : ZACZEP_CZEKA;
    return new Response(odpowiedz, { status: 202, headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' } });
  }

  async fetch(req) {
    const url = new URL(req.url);
    const z = url.pathname.match(/\/zaczep\/([0-9a-f]{32})$/);
    if (z) return this.zaczep(req, z[1]);
    const rola = url.searchParams.get('rola');
    if (rola !== 'komputer' && rola !== 'telefon') return new Response('Nieznana rola.', { status: 400 });
    const para = new WebSocketPair();
    const [klient, serwer] = Object.values(para);

    if (rola === 'komputer') {
      // Pierwszy komputer zakłada pokój swoim tokenem; potem tylko ten sam token. Telefon nie podszyje się pod komputer.
      const token = url.searchParams.get('token') || '';
      if (token.length < 32) return new Response('Brak tokenu.', { status: 401 });
      if (!this.zalozony) {
        const s = await limitNowychPokoi(this.env, req);
        if (s) return zaDuzo('Z tego adresu założono ostatnio za dużo pokoi przekaźnika.', s);
      } else {
        const s = policz(this.ctx.storage.sql, 'polaczenia:komputer', DZIESIEC_MIN_MS, POLACZENIA_KOMPUTERA);
        if (s) return zaDuzo('Za dużo połączeń komputera z tym pokojem przekaźnika.', s);
      }
      this.czyscSkrzynke();
      const skrot = await sha256(token);
      const zapisany = this.sql('SELECT v FROM ustawienia WHERE k = ?', 'token')[0]?.v;
      if (!zapisany) this.sql('INSERT INTO ustawienia (k, v) VALUES (?, ?)', 'token', skrot);
      else if (zapisany !== skrot) return new Response('Zły token.', { status: 403 });
      const widziany = this.widziany(); // ostatni znak życia przed tym połączeniem: od tej chwili komputer był wyłączony
      for (const stary of this.ctx.getWebSockets('komputer')) stary.close(4000, 'nowe połączenie komputera');
      const pokoj = url.pathname.split('/').pop();
      if (POKOJ.test(pokoj)) this.sql('INSERT OR REPLACE INTO ustawienia (k, v) VALUES (?, ?)', 'pokoj', pokoj);
      if (url.searchParams.get('serwer') === '1') this.sql("INSERT OR REPLACE INTO ustawienia (k, v) VALUES ('serwer', '1')");
      else this.sql("DELETE FROM ustawienia WHERE k = 'serwer'");
      if (url.searchParams.get('poczekalnia') === '1') this.sql("INSERT OR REPLACE INTO ustawienia (k, v) VALUES ('poczekalnia', '1')");
      const umie = (url.searchParams.get('umie') || '').split(',');
      if (umie.includes('polecenia')) this.sql("INSERT OR REPLACE INTO ustawienia (k, v) VALUES ('polecenia', '1')");
      else this.sql("DELETE FROM ustawienia WHERE k = 'polecenia'");
      const zmiany = umie.includes('zmiany');
      this.ustawZmiany(zmiany);
      this.ctx.acceptWebSocket(serwer, ['komputer']);
      serwer.serializeAttachment({ od: Date.now(), potwierdza: umie.includes('potwierdzenia') });
      this.odlozWDrodze(); // stare połączenie nie potwierdzi już niczego
      this.sql('DELETE FROM wylaczony_watki'); // przy następnym wyłączeniu każdy wątek znowu dostanie informację
      if (zmiany) this.dajZmiany(serwer); // przed kolejką: prośba z niej czyta już tylko to, co w Slacku nadal jest
      this.dostarcz(serwer, 'komputer', widziany);
      this.rozeslijStan();
      return new Response(null, { status: 101, webSocket: klient });
    }

    if (rola === 'telefon') {
      const urz = url.searchParams.get('urzadzenie') || '';
      if (!URZADZENIE.test(urz)) return new Response('Nieznane urządzenie.', { status: 400 });
      // Pokój zakłada komputer; telefon łączy się z istniejącym (kod QR dostaje z komputera, który już tu jest).
      if (!this.zalozony) return odmowTelefonowi(klient, serwer, KOD_NIEZNANY_POKOJ, 'nieznany pokoj');
      const s = this.poczekalnia
        ? policz(this.ctx.storage.sql, `polaczenia:ip:${await sha256(adresIp(req))}`, DZIESIEC_MIN_MS, POCZEKALNIA_ADRES)
          || policz(this.ctx.storage.sql, 'polaczenia:telefon', DZIESIEC_MIN_MS, POCZEKALNIA_RAZEM)
        : policz(this.ctx.storage.sql, 'polaczenia:telefon', DZIESIEC_MIN_MS, POLACZENIA_TELEFONU);
      if (s) return odmowTelefonowi(klient, serwer, KOD_LIMIT, String(s));
      this.czyscSkrzynke();
      this.ctx.acceptWebSocket(serwer, ['telefon', `t:${urz}`]);
      serwer.send(JSON.stringify(this.stan()));
      this.dostarcz(serwer, urz);
      return new Response(null, { status: 101, webSocket: klient });
    }
  }

  async webSocketMessage(ws, wiadomosc) {
    // Jedna za duża (albo nietekstowa) wiadomość jest odrzucona z wyjaśnieniem; połączenie zostaje, reszta działa dalej.
    if (typeof wiadomosc !== 'string') return odrzuc(ws, 'nie_tekst');
    if (wiadomosc.length > MAX_WIADOMOSC) return odrzuc(ws, 'za_duza');
    let m;
    try {
      m = JSON.parse(wiadomosc);
    } catch {
      return;
    }
    const tagi = this.ctx.getTags(ws);
    if (m.typ === 'stan') return ws.send(JSON.stringify(this.stan()));
    if (m.typ === 'odebrane' && tagi.includes('komputer')) {
      this.zyje(ws);
      return this.odebrane([m.nr].flat());
    }
    if (m.typ === 'slack_zmiany' && tagi.includes('komputer')) {
      this.zyje(ws);
      if (!Number.isInteger(m.do)) return this.dajZmiany(ws); // komputer nie ma pewności, że słyszał wszystko
      return this.sql('DELETE FROM slack_zmiany WHERE id <= ?', m.do);
    }
    if (typeof m.dane !== 'string') return;

    if (tagi.includes('komputer')) {
      this.zyje(ws);
      if (m.typ === 'slack_token') return this.zapiszTokenSlacka(ws, m);
      if (m.typ === 'slack_trasa') return this.sprawdzTrase(ws); // komputer może zapytać jeszcze raz (zmiany i tak dostaje od razu)
      if (['kamil', 'katalog', 'pula'].includes(m.typ)) return this.doKamili(ws, m);
      if (m.typ === 'teams') return this.wyslijDoTeams(ws, m);
      if (m.typ === 'teams_odpowiedz') return this.klikniecia.get(String(m.id || ''))?.gotowe(m.dane);
      if (!URZADZENIE.test(m.do || '')) return;
      const telefony = this.ctx.getWebSockets(`t:${m.do}`);
      const tresc = JSON.stringify({ typ: 'wiadomosc', od: 'komputer', dane: m.dane });
      if (telefony.length) telefony.forEach((t) => t.send(tresc));
      // `tylko_teraz`: co Kamil robi w tej chwili. Po obudzeniu telefonu nikomu się nie przyda, a zajęłoby miejsce wynikom.
      else if (m.tylko_teraz !== true) this.odloz(m.do, 'komputer', m.dane);
      return;
    }

    const urz = tagi.find((t) => t.startsWith('t:'))?.slice(2);
    if (!urz) return;
    const komputer = this.komputer();
    if (this.poczekalnia && (!komputer || m.dane.length > POCZEKALNIA_WIADOMOSC)) return;
    const czeka = () => ws.send(JSON.stringify({ ...this.stan(), zakolejkowane: true }));
    if (komputer) {
      this.doKomputera(komputer, urz, m.dane, { pilnuj: !this.poczekalnia, gdyNiema: czeka });
    } else {
      this.odloz('komputer', urz, m.dane);
      czeka();
    }
  }

  /** Zdarzenie do włączonego komputera. Aplikacja, która potwierdza odbiór, dostaje je z numerem, a my pamiętamy je, aż go
   * odeśle. Bez potwierdzenia trafia do kolejki: po ODBIOR_MS, przy zamknięciu połączenia albo przy nowym.
   * `pilnuj`: false dla tego, co przy wyłączonym komputerze też by nie czekało.
   * `gdyNiema`: co powiedzieć nadawcy, gdy po ZYWY_MS zdarzenie nadal czeka, a komputera nie ma.
   * `odmowa`: polecenie, które nie czeka w kolejce (slack.js): nadawca słyszy, że Kamil go nie przyjął. */
  doKomputera(ws, od, dane, { watek = '', pilnuj = true, gdyNiema = null, odmowa = null } = {}) {
    const tresc = { typ: 'wiadomosc', od, dane };
    const wpis = { od, dane, watek, gdyNiema, odmowa, czas: Date.now() };
    const zNumerem = pilnuj && this.potwierdza(ws);
    const nr = zNumerem ? crypto.randomUUID() : null;
    try {
      ws.send(JSON.stringify(zNumerem ? { ...tresc, nr } : tresc));
    } catch {
      if (pilnuj) this.bezOdbioru(nr, wpis); // połączenie właśnie się zamknęło
      return;
    }
    if (!zNumerem) return;
    let znakow = dane.length;
    for (const w of this.wDrodze.values()) znakow += w.dane.length;
    if (this.wDrodze.size >= MAX_W_DRODZE || znakow > MAX_W_DRODZE_ZNAKOW) return this.bezOdbioru(nr, wpis);
    wpis.budzik = setTimeout(() => this.zDrogi(nr), ODBIOR_MS);
    this.wDrodze.set(nr, wpis);
  }

  potwierdza(ws) {
    return ws.deserializeAttachment()?.potwierdza === true;
  }

  /** Znak życia od komputera na tym połączeniu. */
  zyje(ws) {
    ws.serializeAttachment({ ...ws.deserializeAttachment(), od: Date.now() });
  }

  /** Komputer zapisał u siebie zdarzenia o tych numerach: tu już nie są potrzebne. */
  odebrane(numery) {
    let zKolejki = false;
    for (const nr of numery.slice(0, MAX_PROSB + MAX_W_SKRZYNCE)) {
      if (typeof nr !== 'string' || !nr) continue;
      const klik = this.klikniecia.get(nr);
      if (klik) klik.odebrane = true;
      if (this.wDrodze.has(nr)) {
        clearTimeout(this.wDrodze.get(nr).budzik);
        this.wDrodze.delete(nr);
      } else {
        zKolejki = this.sql("DELETE FROM skrzynka WHERE do_kogo = 'komputer' AND nr = ? RETURNING id", nr).length > 0 || zKolejki;
      }
    }
    if (zKolejki && !this.stan().czeka) this.rozeslijStan(); // telefon widzi, że nic już nie czeka
  }

  zDrogi(nr) {
    const w = this.wDrodze.get(nr);
    if (!w) return;
    clearTimeout(w.budzik);
    this.wDrodze.delete(nr);
    this.bezOdbioru(nr, w);
  }

  /** Wszystko, czego komputer nie potwierdził, w kolejności wysłania. */
  odlozWDrodze() {
    for (const nr of [...this.wDrodze.keys()]) this.zDrogi(nr);
  }

  /** Komputer nie potwierdził odbioru. Zdarzenie czeka dalej tak samo, jak gdyby komputer był wyłączony. */
  bezOdbioru(nr, w) {
    if (w.odmowa?.okno) return this.odmow(w.odmowa); // okno w Slacku otwiera się w 3 s albo wcale
    const numer = nr || crypto.randomUUID();
    this.odloz('komputer', w.od, w.dane, w.watek, { nr: numer, czas: w.czas });
    if (!w.gdyNiema && !w.odmowa) return;
    // Zwykle aplikacja zauważa zerwane połączenie sama i wraca przed upływem tego czasu.
    setTimeout(() => this.nadalCzeka(numer, w), Math.max(0, w.czas + ZYWY_MS + 1000 - Date.now()));
  }

  async nadalCzeka(nr, w) {
    try {
      if (this.komputer() || !this.sql('SELECT 1 FROM skrzynka WHERE nr = ?', nr).length) return;
      if (!w.odmowa) return await w.gdyNiema();
      this.sql('DELETE FROM skrzynka WHERE nr = ?', nr);
      await this.odmow(w.odmowa);
    } catch {
      /* grzeczność: zdarzenie i tak czeka w kolejce */
    }
  }

  /** `/kamil`, menu wiadomości albo skrót, których komputer nie odebrał: to samo zdanie co przy wyłączonym komputerze. */
  async odmow({ zespol, osoba, adres, zMenu }) {
    const text = tekstOdmowy(this.naSerwerze(), zMenu);
    if (adres) await odpowiedzKlikajacemu({ response_url: adres }, text);
    else await this.napiszOsobie(zespol, osoba, text); // skrót nie niesie adresu odpowiedzi
  }

  /** Kamil–Kamil od komputera tego pokoju: opis puli, katalog zespołu albo wiadomość do Kamila innej osoby. */
  async doKamili(ws, m) {
    if (!this.env?.SLACK_REJESTR || !this.env?.PRZEKAZNIK) return;
    const pokoj = this.sql("SELECT v FROM ustawienia WHERE k = 'pokoj'")[0]?.v;
    const zespol = String(m.zespol || '');
    const osoba = String(m.osoba || '');
    if (!pokoj || !ZESPOL.test(zespol) || !OSOBA.test(osoba)) return;
    const rej = rejestr(this.env);
    // Komputer mówi tylko za osobę, którą rejestr zapisał przy „Dodaj do Slacka” z tego właśnie pokoju.
    if ((await rej.pobierzOsobe(zespol, osoba)) !== pokoj) return;
    if (m.typ === 'pula') return rej.ustawPule(zespol, osoba, m.nazwa, m.opis);
    const inni = (await rej.osobyZespolu(zespol)).filter((o) => o.pokoj !== pokoj && o.osoba !== osoba);
    if (m.typ === 'katalog') {
      const osoby = [];
      for (const o of inni) {
        osoby.push({ osoba: o.osoba, nazwa: o.nazwa, opis: o.opis, online: await pokojKomputera(this.env, o.pokoj).czyOnline() });
      }
      return ws.send(JSON.stringify({ typ: 'katalog', id: String(m.id || '').slice(0, 32), osoby }));
    }
    const doKogo = String(m.do || '');
    const tresc = JSON.stringify({ od_zespol: zespol, od_osoba: osoba, dane: m.dane });
    // Pytanie do wszystkich idzie tylko do włączonych komputerów (po godzinie nikt nie czeka na odpowiedź);
    // prośba do jednej osoby czeka w skrzynce, gdy jej komputer śpi.
    const cele = doKogo === '*' ? inni : inni.filter((o) => o.osoba === doKogo);
    for (const p of new Set(cele.map((o) => o.pokoj))) await pokojKomputera(this.env, p).odKamila(tresc, doKogo === '*');
  }

  /** Wiadomość od Kamila innej osoby z zespołu (nadawcę wpisał przekaźnik nadawcy) dla komputera tego pokoju. */
  odKamila(dane, tylkoOnline = false) {
    if (typeof dane !== 'string' || dane.length > MAX_WIADOMOSC) return false;
    const komputer = this.komputer();
    if (komputer) this.doKomputera(komputer, 'kamil', dane, { pilnuj: !tylkoOnline });
    else if (!tylkoOnline) this.odloz('komputer', 'kamil', dane);
    return Boolean(komputer) || !tylkoOnline;
  }

  czyOnline() {
    return Boolean(this.komputer());
  }

  /** Czy aplikacja z ostatniego połączenia zna `/kamil`, menu wiadomości i skrót. Starsza ich nie zna i nic nie odpowie. */
  znaPolecenia() {
    return this.sql("SELECT 1 FROM ustawienia WHERE k = 'polecenia'").length > 0;
  }

  /** Wiadomość ze Slacka (od Workera, po sprawdzeniu podpisu Slacka) dla komputera tego pokoju.
   * `prosba`: skrót wiadomości od osoby (slack.js prosbaZeSlacka) albo null dla innych zdarzeń.
   * `rozmowaLudzi`: zdarzenie to wiadomość (też bota, edycja, wzmianka z app_mention), nie zdarzenie techniczne.
   * `odmowa`: przy poleceniu, które nie czeka na wyłączony komputer: gdzie i komu powiedzieć, że nie doszło. */
  async odSlacka(dane, prosba = null, rozmowaLudzi = false, odmowa = null) {
    if (typeof dane !== 'string') return false;
    const komputer = this.komputer();
    const slack = this.tokenSlacka();
    const doKamila = Boolean(prosba) && this.prosbaDoKamila(prosba, slack?.bot || prosba.bot);
    if (dane.length > MAX_WIADOMOSC) {
      // Za duże dla przekaźnika: nie znika po cichu. Ślad w logu, a osoba, która pisze do Kamila, dostaje wyjaśnienie.
      console.log(JSON.stringify({ slack_za_duze: prosba?.zespol || '', bajty: dane.length, max: MAX_WIADOMOSC }));
      if (doKamila && slack && slack.zespol === prosba.zespol) await this.zaDuzaSlack(slack, prosba);
      return false;
    }
    // Czeka tylko to, co wymaga komputera: prośby do Kamila (każdy wątek osobno) i zdarzenia techniczne (instalacja,
    // odinstalowanie). Rozmowy ludzi, w których nikt Kamila nie woła, nie zajmują kolejki.
    const czeka = doKamila || !(prosba || rozmowaLudzi);
    const watek = doKamila ? `slack:${prosba.prywatna ? prosba.kanal : `${prosba.kanal}:${prosba.watek}`}` : '';
    const powiedz = async () => {
      this.zapiszWylaczony(prosba.zespol, Boolean(slack && slack.zespol === prosba.zespol));
      if (slack && slack.zespol === prosba.zespol) await this.wylaczonySlack(slack, prosba);
    };
    if (komputer) {
      this.doKomputera(komputer, 'slack', dane, { watek, pilnuj: czeka, gdyNiema: doKamila ? powiedz : null, odmowa });
      return true;
    }
    if (!czeka) return true;
    this.odloz('komputer', 'slack', dane, watek);
    if (doKamila) await powiedz();
    return true;
  }

  /** Czy aplikacja tego komputera przerabia znaczniki zmian. Gdy zaczyna, każemy jej zapomnieć to, co już ma: o zmianach
   * sprzed tej chwili nikt tu nie wie. */
  ustawZmiany(zna) {
    if (zna === this.znaZmiany()) return;
    this.sql('DELETE FROM slack_zmiany');
    if (!zna) return this.sql("DELETE FROM ustawienia WHERE k = 'zmiany'");
    this.sql("INSERT INTO ustawienia (k, v) VALUES ('zmiany', '1')");
    this.zapiszZmiane({ co: 'wszystko' });
  }

  znaZmiany() {
    return this.sql("SELECT 1 FROM ustawienia WHERE k = 'zmiany'").length > 0;
  }

  /** Coś, co komputer mógł zapamiętać, w Slacku już nie istnieje albo wygląda inaczej (slack.js zmianaZeSlacka).
   * Znacznik czeka na potwierdzenie także przy włączonym komputerze: mógł zasnąć przed chwilą. */
  zmianaSlacka(z, nowa = null) {
    this.poprawKolejke(z, nowa);
    if (!this.znaZmiany()) return;
    // Kamil poprawia własną wiadomość co chwilę, póki pracuje: włączony komputer usłyszy to bez zapisywania tutaj.
    const id = z.odKamila && this.komputer() ? 0 : this.zapiszZmiane(z);
    const wiadomosc = JSON.stringify({ typ: 'slack_zmiany', zmiany: [[z.co, z.zespol, z.kanal, z.ts]], do: id });
    for (const ws of this.ctx.getWebSockets('komputer')) {
      try {
        if (ws.readyState === WebSocket.OPEN) ws.send(wiadomosc);
      } catch {
        /* połączenie właśnie się zamknęło; znacznik czeka */
      }
    }
  }

  zapiszZmiane({ co, zespol = '', kanal = '', ts = '' }) {
    if (this.sql('SELECT COUNT(*) AS n FROM slack_zmiany')[0].n >= MAX_ZMIAN) {
      this.sql("DELETE FROM slack_zmiany WHERE co <> 'koniec'");
      this.zapiszZmiane({ co: 'wszystko' });
    }
    const w = this.sql(
      'INSERT OR REPLACE INTO slack_zmiany (zespol, co, kanal, ts, czas) VALUES (?, ?, ?, ?, ?) RETURNING id',
      zespol,
      co,
      kanal,
      ts,
      Date.now(),
    );
    this.nastawBudzik();
    return w[0].id;
  }

  /** Wszystkie czekające znaczniki naraz; pusta lista mówi komputerowi, że nic go nie ominęło. */
  dajZmiany(ws) {
    const w = this.sql('SELECT id, co, zespol, kanal, ts FROM slack_zmiany WHERE czas >= ? ORDER BY id', Date.now() - WAZNOSC_ZMIAN_MS);
    ws.send(JSON.stringify({ typ: 'slack_zmiany', zmiany: w.map((x) => [x.co, x.zespol, x.kanal, x.ts]), do: w.at(-1)?.id || 0, wszystkie: true }));
  }

  /** Prośba, która jeszcze czeka na komputer: usunięta w Slacku znika też stąd, a zmieniona czeka już w nowej wersji. */
  poprawKolejke(z, nowa) {
    if (!z.ts) return;
    const klucz = `slack:${z.kanal}`;
    const wWatku = (w) => w.od === 'slack' && (w.watek === klucz || w.watek.startsWith(`${klucz}:`));
    for (const w of this.czekajace(wWatku)) {
      try {
        const d = JSON.parse(w.dane);
        const c = JSON.parse(d.cialo);
        const e = c.event;
        if (e?.ts !== z.ts || c.team_id !== z.zespol) continue;
        if (z.co === 'usuniete') {
          w.usun();
        } else if (nowa) {
          const { edited, ...tresc } = nowa;
          c.event = { ...tresc, type: e.type, subtype: e.subtype, files: nowa.files || e.files, channel: e.channel, channel_type: e.channel_type, event_ts: e.event_ts };
          const dane = JSON.stringify({ ...d, cialo: JSON.stringify(c) });
          if (dane.length <= MAX_WIADOMOSC) w.zmien(dane);
        }
      } catch {
        /* to nie zdarzenie Slacka */
      }
    }
  }

  /** Prośby, których komputer jeszcze nie ma na pewno: z kolejki i te w drodze, które mogły nie dojść. */
  czekajace(pasuje) {
    const zKolejki = this.sql("SELECT id, od, dane, watek FROM skrzynka WHERE do_kogo = 'komputer' AND prosba = 1").map((w) => ({
      ...w,
      usun: () => this.sql('DELETE FROM skrzynka WHERE id = ?', w.id),
      zmien: (dane) => this.sql('UPDATE skrzynka SET dane = ? WHERE id = ?', dane, w.id),
    }));
    const zDrogi = [...this.wDrodze].map(([nr, w]) => ({
      od: w.od,
      dane: w.dane,
      watek: w.watek,
      usun: () => this.odebrane([nr]),
      zmien: (dane) => {
        w.dane = dane;
      },
    }));
    return [...zKolejki, ...zDrogi].filter(pasuje);
  }

  /** Wiadomość do Kamila za duża na przekaźnik: osoba słyszy, co zrobić, zamiast milczenia. */
  async zaDuzaSlack(slack, p) {
    try {
      const text = wJezyku(await jezykZeSlacka(slack.token, p), ZA_DUZA, ZA_DUZA_EN);
      await doSlacka(slack.token, 'chat.postMessage', { channel: p.kanal, thread_ts: p.watek, text });
    } catch {
      /* grzeczność */
    }
  }

  /** Krótka wiadomość prywatna od bota do osoby, gdy Slack nie dał adresu odpowiedzi (skrót „Zleć Kamilowi”). */
  async napiszOsobie(zespol, osoba, text) {
    const slack = this.tokenSlacka();
    if (!slack || slack.zespol !== zespol || !OSOBA.test(osoba || '')) return;
    try {
      await doSlacka(slack.token, 'chat.postMessage', { channel: osoba, text });
    } catch {
      /* grzeczność */
    }
  }

  /** Ślad w logu Workera (wrangler tail), gdy prośba do Kamila trafia do pokoju bez żywego komputera: który pokój
   * (początek identyfikatora), od ilu sekund komputer milczy i czy jakieś połączenie jest jeszcze otwarte. Tak widać,
   * czy komputer naprawdę śpi, czy zdarzenia trafiają do pokoju, z którym nikt się już nie łączy. Bez treści i tokenów. */
  zapiszWylaczony(zespol, maToken) {
    const pokoj = String(this.sql("SELECT v FROM ustawienia WHERE k = 'pokoj'")[0]?.v || '');
    const widziany = this.widziany();
    console.log(
      JSON.stringify({
        slack_wylaczony: zespol,
        pokoj: pokoj.slice(0, 8),
        milczy_s: widziany ? Math.round((Date.now() - widziany) / 1000) : null,
        otwarte: this.ctx.getWebSockets('komputer').filter((w) => w.readyState === WebSocket.OPEN).length,
        token: maToken,
      }),
    );
  }

  /** Czy Kamil wziąłby tę wiadomość do pracy (zasady jak w rdzeniu rozmowy na komputerze). Zapamiętuje, kto zlecił w wątku. */
  prosbaDoKamila(p, bot) {
    if (!OSOBA.test(p.osoba || '') || p.osoba === bot) return false;
    if (p.prywatna) return true;
    const klucz = `${p.kanal}:${p.watek}`;
    const teraz = Date.now();
    if (bot && Array.isArray(p.wzmianki) && p.wzmianki.includes(bot)) {
      this.sql(
        'INSERT INTO slack_watki (klucz, osoba, czas) VALUES (?, ?, ?) ON CONFLICT(klucz) DO UPDATE SET czas = excluded.czas',
        klucz,
        p.osoba,
        teraz,
      );
      this.sql('DELETE FROM slack_watki WHERE czas < ?', teraz - PAMIEC_WATKOW_MS);
      this.sql('DELETE FROM slack_watki WHERE klucz NOT IN (SELECT klucz FROM slack_watki ORDER BY czas DESC LIMIT ?)', MAX_WATKOW);
      return true;
    }
    if (!p.w_watku) return false;
    const w = this.sql('SELECT osoba, czas FROM slack_watki WHERE klucz = ?', klucz)[0];
    return Boolean(w && w.osoba === p.osoba && teraz - w.czas < PAMIEC_WATKOW_MS);
  }

  /** „Kamil jest teraz wyłączony…” w wątku Slacka, raz na wątek (rozmowa prywatna: raz na całą rozmowę). */
  async wylaczonySlack(slack, p) {
    if (!this.pierwszyRaz(p.prywatna ? `slack:${p.kanal}` : `slack:${p.kanal}:${p.watek}`)) return;
    try {
      const kolega = Boolean(slack.osoba) && slack.osoba !== p.osoba; // starsze komputery nie mówią, czyje są
      const [pl, en] = this.naSerwerze()
        ? [WYLACZONY_SERWER, WYLACZONY_SERWER_EN]
        : kolega
          ? [WYLACZONY_KOLEGA, WYLACZONY_KOLEGA_EN]
          : [WYLACZONY_SLACK, WYLACZONY_SLACK_EN];
      const text = wJezyku(await jezykZeSlacka(slack.token, p), pl, en);
      const o = await doSlacka(slack.token, 'chat.postMessage', { channel: p.kanal, thread_ts: p.watek, text });
      if (ZLY_TOKEN_SLACKA.includes(o?.error)) this.sql("DELETE FROM ustawienia WHERE k = 'slack_token'");
    } catch {
      /* grzeczność; wiadomość i tak czeka w kolejce */
    }
  }

  /** Kamil tego pokoju działa na serwerze (ostatnie połączenie z `serwer=1`): inne zdania niż o wyłączonym komputerze. */
  naSerwerze() {
    return this.sql("SELECT 1 FROM ustawienia WHERE k = 'serwer'").length > 0;
  }

  /** Czy w tym wątku jeszcze nie mówiliśmy, że komputer jest wyłączony (i zapamiętanie, że już mówimy). */
  pierwszyRaz(klucz) {
    const teraz = Date.now();
    this.sql('DELETE FROM wylaczony_watki WHERE czas < ?', teraz - PAMIEC_WYLACZONY_MS);
    if (this.sql('SELECT 1 FROM wylaczony_watki WHERE klucz = ?', klucz).length) return false;
    this.sql('INSERT INTO wylaczony_watki (klucz, czas) VALUES (?, ?)', klucz, teraz);
    this.sql('DELETE FROM wylaczony_watki WHERE klucz NOT IN (SELECT klucz FROM wylaczony_watki ORDER BY czas DESC LIMIT ?)', MAX_WYLACZONY);
    return true;
  }

  /** Token bota Slacka od komputera tego pokoju (tylko do informacji „Kamil jest teraz wyłączony”). Pusty: zapomnij.
   * Komputer daje go po każdym połączeniu, więc to też chwila na sprawdzenie, czy zdarzenia trafiają do tego pokoju. */
  async zapiszTokenSlacka(ws, m) {
    if (!m.dane) return this.sql("DELETE FROM ustawienia WHERE k = 'slack_token'");
    const zespol = String(m.zespol || '');
    if (!TOKEN_SLACKA.test(m.dane) || !ZESPOL.test(zespol)) return;
    const bot = OSOBA.test(String(m.bot || '')) ? String(m.bot) : '';
    const osoba = OSOBA.test(String(m.osoba || '')) ? String(m.osoba) : ''; // właściciel komputera (starsze wersje: brak)
    this.sql('INSERT OR REPLACE INTO ustawienia (k, v) VALUES (?, ?)', 'slack_token', JSON.stringify({ zespol, bot, osoba, token: m.dane }));
    await this.sprawdzTrase(ws);
  }

  /** Zgoda w Slacku („Zezwól” po „Dodaj do Slacka” z tego pokoju, /slack/oauth): który workspace i która osoba. Tylko
   * z nią pokój może sam odzyskać trasę tej osoby (sprawdzTrase); token bota mają też koledzy, więc on tu nie wystarcza. */
  zapiszZgodeSlacka(zespol, osoba, tryb) {
    if (!ZESPOL.test(String(zespol || '')) || !OSOBA.test(String(osoba || ''))) return null;
    const zgoda = { zespol, osoba, tryb: tryb === 'zespol' ? 'zespol' : 'osoba' };
    this.sql('INSERT OR REPLACE INTO ustawienia (k, v) VALUES (?, ?)', 'slack_zgoda', JSON.stringify(zgoda));
    return zgoda;
  }

  zgodaSlacka() {
    try {
      return JSON.parse(this.sql("SELECT v FROM ustawienia WHERE k = 'slack_zgoda'")[0]?.v || 'null');
    } catch {
      return null;
    }
  }

  /** Czy wiadomości właściciela tego komputera (i zespołu) ze Slacka trafiają do tego pokoju. Wynik idzie do komputera
   * (`slack_trasa`), żeby aplikacja nie pokazywała Slacka jako działającego, gdy zdarzenia idą gdzie indziej.
   * Sama naprawia tylko pewny przypadek: trasa tej osoby prowadzi do pokoju bez włączonego komputera (np. po
   * reinstalacji albo próbnym podłączeniu z innego katalogu danych), a ten pokój ma zgodę w Slacku od tej samej osoby.
   * Trasę zespołu zabiera tylko razem z trasą właściciela, gdy obie prowadziły do tego samego pokoju. */
  async sprawdzTrase(ws) {
    const t = this.tokenSlacka();
    const pokoj = this.sql("SELECT v FROM ustawienia WHERE k = 'pokoj'")[0]?.v;
    if (!t || !POKOJ.test(pokoj || '') || !this.env?.SLACK_REJESTR || !this.env?.PRZEKAZNIK) return;
    const rej = rejestr(this.env);
    const { zespol } = t;
    const osoba = OSOBA.test(t.osoba || '') ? t.osoba : '';
    let zespolu = await rej.pobierz(zespol);
    let osoby = osoba ? await rej.pobierzOsobe(zespol, osoba) : null;
    let zgoda = this.zgodaSlacka();
    // Instalacja sprzed zapisu zgody: rejestr, który zapisuje tylko /slack/oauth, już potwierdza ten pokój.
    if (osoba && osoby === pokoj && !(zgoda?.zespol === zespol && zgoda?.osoba === osoba)) {
      zgoda = this.zapiszZgodeSlacka(zespol, osoba, zespolu === pokoj ? 'zespol' : 'osoba');
    }
    let przejeto = false;
    const moja = Boolean(osoba) && zgoda?.zespol === zespol && zgoda?.osoba === osoba;
    if (moja && osoby && osoby !== pokoj && !(await pokojKomputera(this.env, osoby).czyOnline())) {
      const stary = osoby;
      await rej.ustawOsobe(zespol, osoba, pokoj);
      osoby = pokoj;
      if (zgoda.tryb === 'zespol' && zespolu === stary) {
        await rej.ustaw(zespol, pokoj);
        zespolu = pokoj;
      }
      przejeto = true;
      console.log(JSON.stringify({ slack_trasa_przejeta: zespol, z: stary.slice(0, 8), do: pokoj.slice(0, 8) }));
    }
    const wynik = {
      typ: 'slack_trasa',
      zespol,
      // Wiadomości właściciela: jego własna trasa, a bez niej trasa zespołu.
      tutaj: (osoby || zespolu) === pokoj,
      zespol_tutaj: zespolu === pokoj,
      przejeto,
    };
    try {
      ws?.send(JSON.stringify(wynik));
    } catch {
      /* komputer właśnie się rozłączył; sprawdzi przy następnym połączeniu */
    }
    return wynik;
  }

  /** Inny pokój przejął trasę tego (zgoda w Slacku z innego komputera): włączony komputer od razu się o tym dowie. */
  async trasaZmieniona() {
    const ws = this.komputer();
    if (ws) await this.sprawdzTrase(ws);
  }

  /** Kamil usunięty z workspace'u: token przestał działać, więc go nie trzymamy. */
  zapomnijSlacka(zespol) {
    if (this.tokenSlacka()?.zespol === zespol) this.sql("DELETE FROM ustawienia WHERE k = 'slack_token'");
  }

  tokenSlacka() {
    try {
      const t = JSON.parse(this.sql("SELECT v FROM ustawienia WHERE k = 'slack_token'")[0]?.v || 'null');
      return t && TOKEN_SLACKA.test(t.token || '') ? t : null;
    } catch {
      return null;
    }
  }

  /** Aktywność z Teams (token Microsoftu sprawdzony w teams.js) dla komputera tego pokoju.
   * `prosba`: wiadomość do Kamila (teams.js prosbaZTeams) albo null.
   * `zmiana`: zmieniona wiadomość (teams.js zmianaZTeams) albo null. */
  async odTeams(dane, serviceUrl, rozmowa, prosba = null, rozmowaLudzi = false, zmiana = null) {
    if (typeof dane !== 'string') return false;
    this.zapamietajRozmowe(serviceUrl, rozmowa);
    if (dane.length > MAX_WIADOMOSC) {
      console.log(JSON.stringify({ teams_za_duze: true, bajty: dane.length, max: MAX_WIADOMOSC }));
      if (prosba?.rozmowa && bazaRozmowy(prosba.rozmowa) === rozmowa) {
        try {
          const text = wJezyku(prosba.jezyk, ZA_DUZA, ZA_DUZA_EN);
          await doTeams(this.env, serviceUrl, prosba.rozmowa, 'POST', { type: 'message', textFormat: 'markdown', text });
        } catch {
          /* grzeczność */
        }
      }
      return false;
    }
    const komputer = this.komputer();
    // Wiadomość, w której nikt nie woła Kamila, nie zajmuje kolejki; jej zmiana też nie.
    const czeka = zmiana ? this.zmianaWTeams(zmiana) : Boolean(prosba) || !rozmowaLudzi;
    const watek = zmiana ? `teams:${zmiana.klucz}` : prosba ? `teams:${prosba.klucz}` : '';
    const powiedz = async () => {
      if (!prosba?.rozmowa || bazaRozmowy(prosba.rozmowa) !== rozmowa || !this.pierwszyRaz(`teams:${prosba.klucz}`)) return;
      try {
        const [pl, en] = this.naSerwerze() ? [WYLACZONY_SERWER, WYLACZONY_SERWER_EN] : [WYLACZONY_TEAMS, WYLACZONY_TEAMS_EN];
        const text = wJezyku(prosba.jezyk, pl, en);
        await doTeams(this.env, serviceUrl, prosba.rozmowa, 'POST', { type: 'message', textFormat: 'markdown', text });
      } catch {
        /* grzeczność; aktywność i tak czeka w kolejce */
      }
    };
    if (komputer) {
      this.doKomputera(komputer, 'teams', dane, { watek, pilnuj: czeka, gdyNiema: powiedz });
      return true;
    }
    if (!czeka) return true;
    this.odloz('komputer', 'teams', dane, watek);
    await powiedz();
    return true;
  }

  /** Czy zmieniona wiadomość ma czekać na komputer: tylko wtedy, gdy jest do Kamila albo poprawia prośbę, która jeszcze tu
   * leży. Czeka tak długo jak prośba i tylko w ostatniej wersji. Cudza rozmowa nie zostawia treści. */
  zmianaWTeams(zmiana) {
    const watek = `teams:${zmiana.klucz}`;
    let czekaProsba = false;
    for (const w of this.czekajace((x) => x.od === 'teams' && x.watek === watek)) {
      try {
        const a = JSON.parse(w.dane).aktywnosc;
        if (!zmiana.id || String(a?.id || '') !== zmiana.id) continue;
        if (a.type === 'messageUpdate') w.usun();
        else czekaProsba = true;
      } catch {
        /* to nie wiadomość z Teams */
      }
    }
    return Boolean(zmiana.doKamila || czekaProsba);
  }

  /** Kliknięcie w karcie: czeka na odpowiedź komputera (nowa karta albo komunikat). null: komputer odebrał je, ale nie
   * zdążył odpowiedzieć. Nie idzie do kolejki: Teams pokazuje odpowiedź od razu, więc gdy komputer nie potwierdził
   * odbioru, osoba słyszy, żeby kliknąć jeszcze raz. */
  async odTeamsInvoke(dane, serviceUrl, rozmowa, czasMs, jezyk = 'pl') {
    if (typeof dane !== 'string' || dane.length > MAX_WIADOMOSC) return null;
    this.zapamietajRozmowe(serviceUrl, rozmowa);
    const komputer = this.komputer();
    const nieDoszlo = () => {
      const [pl, en] = this.naSerwerze() ? [KLIK_SERWER, KLIK_SERWER_EN] : [KLIK_WYLACZONY, KLIK_WYLACZONY_EN];
      return { statusCode: 200, type: 'application/vnd.microsoft.activity.message', value: wJezyku(jezyk, pl, en) };
    };
    if (!komputer) return nieDoszlo();
    const id = crypto.randomUUID();
    const zNumerem = this.potwierdza(komputer);
    const klik = { odebrane: !zNumerem }; // starsza aplikacja nie potwierdza, więc nie wiemy, czy doszło
    const odpowiedz = new Promise((gotowe) => {
      const czas = setTimeout(() => gotowe(null), czasMs);
      klik.gotowe = (d) => {
        clearTimeout(czas);
        klik.odebrane = true;
        try {
          const o = JSON.parse(d);
          gotowe(o && typeof o === 'object' ? o : null);
        } catch {
          gotowe(null);
        }
      };
      this.klikniecia.set(id, klik);
    });
    try {
      komputer.send(JSON.stringify({ typ: 'wiadomosc', od: 'teams', dane, id, ...(zNumerem ? { nr: id } : {}) }));
      return (await odpowiedz) ?? (klik.odebrane ? null : nieDoszlo());
    } catch {
      return nieDoszlo(); // połączenie właśnie się zamknęło
    } finally {
      this.klikniecia.delete(id);
    }
  }

  zapamietajRozmowe(serviceUrl, rozmowa) {
    if (!serviceUrl || !rozmowa) return;
    this.sql(
      'INSERT INTO teams_rozmowy (rozmowa, service_url, czas) VALUES (?, ?, ?) ON CONFLICT(rozmowa) DO UPDATE SET service_url = excluded.service_url, czas = excluded.czas',
      String(rozmowa).slice(0, 300),
      String(serviceUrl).slice(0, 300),
      Date.now(),
    );
    this.sql('DELETE FROM teams_rozmowy WHERE rozmowa NOT IN (SELECT rozmowa FROM teams_rozmowy ORDER BY czas DESC LIMIT ?)', MAX_ROZMOW_TEAMS);
  }

  /** Odpowiedź komputera do Teams: tylko do rozmowy, z której ten pokój dostał aktywność, na jej serviceUrl. */
  async wyslijDoTeams(ws, m) {
    const id = String(m.id || '').slice(0, 32);
    const wynik = (w) => ws.send(JSON.stringify({ typ: 'teams_wynik', id, ...w }));
    let d;
    try {
      d = JSON.parse(m.dane);
    } catch {
      return wynik({ ok: false, kod: 400 });
    }
    const rozmowa = String(d?.rozmowa || '');
    const znana = this.sql('SELECT service_url FROM teams_rozmowy WHERE rozmowa = ?', bazaRozmowy(rozmowa))[0];
    if (!znana) return wynik({ ok: false, kod: 403 });
    if (d.metoda === 'obcy') {
      const obcy = await obcyWTeams(this.env, znana.service_url, bazaRozmowy(rozmowa), String(d.nr || '')).catch(() => true);
      return wynik({ ok: true, kod: 200, nr: obcy ? 'tak' : 'nie' });
    }
    const metoda = d.metoda === 'zmien' ? 'PUT' : 'POST';
    if (!d.aktywnosc || typeof d.aktywnosc !== 'object' || (metoda === 'PUT' && !d.nr)) return wynik({ ok: false, kod: 400 });
    try {
      const r = await doTeams(this.env, znana.service_url, rozmowa, metoda, d.aktywnosc, d.nr ? String(d.nr) : null);
      return wynik({ ok: r.ok, kod: r.kod, nr: r.id });
    } catch {
      return wynik({ ok: false, kod: 502 });
    }
  }

  async webSocketClose(ws) {
    if (!this.ctx.getTags(ws).includes('komputer')) return;
    const ostatnio = this.ostatnio(ws);
    if (ostatnio > this.widzianyZapisany()) this.sql('INSERT OR REPLACE INTO ustawienia (k, v) VALUES (?, ?)', 'widziany', String(ostatnio));
    if (!this.komputer(ws)) this.odlozWDrodze(); // nowego połączenia nie ma: potwierdzenie już nie przyjdzie
    this.rozeslijStan(ws);
  }

  async webSocketError(ws) {
    await this.webSocketClose(ws);
  }

  /** Połączenie komputera, jeśli naprawdę żyje (świeży ping albo wiadomość). */
  komputer(pomin = null) {
    // Zamykane połączenie jeszcze jest na liście: pomijamy je.
    const ws = this.ctx.getWebSockets('komputer').find((w) => w !== pomin && w.readyState === WebSocket.OPEN);
    if (!ws) return null;
    return Date.now() - this.ostatnio(ws) < ZYWY_MS ? ws : null;
  }

  /** Ostatni znak życia komputera na tym połączeniu: odpowiedź na „ping” albo wiadomość (ms). */
  ostatnio(ws) {
    try {
      const ping = this.ctx.getWebSocketAutoResponseTimestamp(ws)?.getTime() || 0;
      return Math.max(ping, ws.deserializeAttachment()?.od || 0);
    } catch {
      return 0;
    }
  }

  /** Ostatni znak życia komputera: z otwartych połączeń albo zapisany przy zamknięciu (ms, 0: nie wiadomo). */
  widziany() {
    let t = this.widzianyZapisany();
    for (const ws of this.ctx.getWebSockets('komputer')) t = Math.max(t, this.ostatnio(ws));
    return t;
  }

  widzianyZapisany() {
    return Number(this.sql("SELECT v FROM ustawienia WHERE k = 'widziany'")[0]?.v) || 0;
  }

  stan(pomin = null) {
    const czeka = this.sql("SELECT COUNT(*) AS n FROM skrzynka WHERE do_kogo = 'komputer'")[0]?.n || 0;
    return { typ: 'stan', komputer: this.komputer(pomin) ? 'online' : 'offline', czeka };
  }

  rozeslijStan(pomin = null) {
    const s = JSON.stringify(this.stan(pomin));
    for (const t of this.ctx.getWebSockets('telefon')) {
      try {
        t.send(s);
      } catch {
        /* telefon właśnie się rozłączył */
      }
    }
  }

  /** `watek`: klucz wątku prośby do Kamila (Slack, Teams). Z nim wiadomość trafia do osobnej puli próśb: limit na wątek
   * i ogólny, a nie ten sam co dla reszty. Bez niego (telefon, Kamil–Kamil, zdarzenia techniczne): do MAX_W_SKRZYNCE.
   * `wyslane`: numer i chwila przyjęcia zdarzenia, które już raz poszło do komputera, a nie zostało potwierdzone. */
  odloz(doKogo, od, dane, watek = '', wyslane = null) {
    if (doKogo === 'komputer' && !wyslane) this.odlozWDrodze(); // wcześniejsze zdarzenia przed tym
    const prosba = watek ? 1 : 0;
    this.sql(
      'INSERT INTO skrzynka (do_kogo, od, dane, czas, prosba, watek, nr) VALUES (?, ?, ?, ?, ?, ?, ?)',
      doKogo,
      od,
      dane,
      wyslane?.czas || Date.now(),
      prosba,
      watek,
      wyslane?.nr || null,
    );
    this.nastawBudzik();
    const najnowsze = (gdzie, limit, ...p) =>
      this.sql(
        `DELETE FROM skrzynka WHERE do_kogo = ? AND ${gdzie} AND id NOT IN (SELECT id FROM skrzynka WHERE do_kogo = ? AND ${gdzie} ORDER BY id DESC LIMIT ?)`,
        doKogo,
        ...p,
        doKogo,
        ...p,
        limit,
      );
    if (!prosba) return najnowsze('prosba = 0', MAX_W_SKRZYNCE);
    najnowsze('prosba = 1 AND watek = ?', MAX_PROSB_W_WATKU, watek);
    najnowsze('prosba = 1', MAX_PROSB);
  }

  /** Przeterminowane wiadomości znikają; prośby do Kamila wcześniej niż reszta nie (WAZNOSC_PROSBY_MS). */
  czyscSkrzynke() {
    const teraz = Date.now();
    this.sql('DELETE FROM skrzynka WHERE (prosba = 0 AND czas < ?) OR (prosba = 1 AND czas < ?)', teraz - WAZNOSC_MS, teraz - WAZNOSC_PROSBY_MS);
    this.sql('DELETE FROM slack_zmiany WHERE czas < ?', teraz - WAZNOSC_ZMIAN_MS);
  }

  /** Budzik na chwilę, w której wygaśnie najstarsza czekająca rzecz. */
  nastawBudzik() {
    const kiedy = this.sql(
      'SELECT MIN(k) AS k FROM (SELECT MIN(czas + CASE prosba WHEN 1 THEN ? ELSE ? END) AS k FROM skrzynka UNION ALL SELECT MIN(czas) + ? FROM slack_zmiany)',
      WAZNOSC_PROSBY_MS,
      WAZNOSC_MS,
      WAZNOSC_ZMIAN_MS,
    )[0]?.k;
    if (kiedy) this.ctx.storage.setAlarm?.(kiedy + 1000);
  }

  /** Budzik: co wygasło, znika, także gdy komputer tego pokoju już nigdy się nie połączy. Obiekt skrzynki na kod
   * (skrzynka.js) nie jest pokojem i po terminie znika cały. */
  async alarm() {
    if (!this.zalozony) {
      const kod = this.ctx.storage.sql.exec("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'kod'").toArray().length > 0;
      if (kod) await this.ctx.storage.deleteAll();
      return;
    }
    this.czyscSkrzynke();
    this.nastawBudzik();
  }

  /** Skrzynka odbiorcy. `wylaczonyOd`: od kiedy komputer był wyłączony (ms), dla dopisku „odpowiedź spóźniona”.
   * Komputer, który potwierdza odbiór, dostaje każde zdarzenie raz na połączenie i dopiero wtedy znika ono stąd. */
  dostarcz(ws, doKogo, wylaczonyOd = 0) {
    const zNumerem = doKogo === 'komputer' && this.potwierdza(ws);
    if (zNumerem) {
      for (const { id } of this.sql("SELECT id FROM skrzynka WHERE do_kogo = 'komputer' AND nr IS NULL")) {
        this.sql('UPDATE skrzynka SET nr = ? WHERE id = ?', crypto.randomUUID(), id);
      }
    }
    const wiersze = this.sql('SELECT id, od, dane, nr FROM skrzynka WHERE do_kogo = ? ORDER BY id', doKogo);
    const dodatek = wylaczonyOd > 0 ? { wylaczony_od: wylaczonyOd } : {};
    // `z_kolejki`: wiadomość czekała w przekaźniku, więc komputer nie odrzuca jej jako starej (może mieć kilka dni).
    for (const w of wiersze) {
      ws.send(JSON.stringify({ typ: 'wiadomosc', od: w.od, dane: w.dane, z_kolejki: true, ...dodatek, ...(zNumerem ? { nr: w.nr } : {}) }));
    }
    if (wiersze.length && !zNumerem) this.sql('DELETE FROM skrzynka WHERE do_kogo = ? AND id <= ?', doKogo, wiersze[wiersze.length - 1].id);
  }

  sql(zapytanie, ...parametry) {
    this.zaloz(); // pierwszy zapis zakłada pokój (komputer po limicie albo zdarzenie do pokoju z rejestru)
    return this.ctx.storage.sql.exec(zapytanie, ...parametry).toArray();
  }
}
