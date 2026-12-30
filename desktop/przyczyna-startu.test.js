'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const net = require('node:net');
const p = require('./przyczyna-startu');
const { SLOWNIKI } = require('./teksty-aplikacji');

test('przyczyna jest pewna dopiero, gdy się powtórzy, a zwykła awaria nią nie jest', () => {
  const s = p.dziennikStartow();
  s.koniec(74);
  s.koniec(74);
  assert.equal(s.pewna(), null);
  s.koniec(74);
  assert.equal(s.pewna(), 'zajety_port');
  s.koniec(72); // inna przyczyna liczy się od nowa
  assert.equal(s.pewna(), null);
  for (let i = 0; i < 5; i++) s.koniec(1);
  assert.equal(s.pewna(), null);
  for (let i = 0; i < 5; i++) s.koniec(null); // zamknięty sygnałem
  assert.equal(s.pewna(), null);
  for (let i = 0; i < 3; i++) s.koniec(71);
  assert.equal(s.pewna(), 'nowsze_dane');
  s.odNowa();
  assert.equal(s.pewna(), null);
});

test('okienko: każda przyczyna ma własne zdanie po polsku i angielsku, pierwszy przycisk pomaga', () => {
  for (const [jezyk, s] of Object.entries(SLOWNIKI)) {
    const widziane = new Set();
    for (const klucz of [null, ...Object.keys(p.KODY)]) {
      const o = p.okienko(klucz, { t: s.start });
      widziane.add(o.opcje.message);
      assert.ok(o.opcje.detail && o.opcje.buttons.every(Boolean), `${jezyk} ${klucz}`);
      assert.equal(o.opcje.buttons.length, o.akcje.length);
      assert.equal(o.akcje[o.opcje.defaultId], klucz === 'nowsze_dane' ? 'aktualizuj' : 'ponow');
      assert.equal(o.akcje[o.opcje.cancelId], 'zamknij');
      if (jezyk === 'en') assert.doesNotMatch(JSON.stringify(o.opcje), /[ąćęłńóśźż]/i);
    }
    assert.equal(widziane.size, 7);
  }
  assert.match(p.okienko('nowsze_dane', { blad: 'Brak sieci.' }).opcje.detail, /^Brak sieci\.\n\n/);
});

test('nieudana migracja: po kilku próbach koniec ponawiania, a inne przyczyny próbują dalej', () => {
  const s = p.dziennikStartow();
  for (let i = 1; i <= 3; i++) {
    s.koniec(p.KODY.migracja);
    assert.equal(s.dosc(), i === 3);
  }
  s.odNowa(); // „Spróbuj ponownie”
  assert.equal(s.dosc(), false);
  for (const kod of [null, 1, 71, 72, 73, 74, 75]) {
    for (let i = 0; i < 5; i++) s.koniec(kod);
    assert.equal(s.dosc(), false, `kod ${kod}`);
  }
});

test('nieudana migracja: powrót jednym kliknięciem tylko wtedy, gdy poprzednia wersja jest na dysku', () => {
  for (const s of Object.values(SLOWNIKI)) {
    const z = p.okienko('migracja', { poprzednia: true, t: s.start });
    assert.deepEqual(z.akcje, ['wroc', 'ponow', 'raport', 'zamknij']);
    assert.ok(z.opcje.detail.includes(s.start.wroc));
    const bez = p.okienko('migracja', { t: s.start });
    assert.deepEqual(bez.akcje, ['ponow', 'aktualizuj', 'raport', 'zamknij']);
    assert.ok(!bez.opcje.detail.includes(s.start.wroc) && bez.opcje.detail.includes(s.start.zaktualizuj));
    for (const o of [z, bez]) {
      assert.ok(o.opcje.detail.includes(s.start.raport));
      assert.ok(o.opcje.buttons.every(Boolean));
      assert.equal(o.akcje[o.opcje.cancelId], 'zamknij');
    }
  }
});

test('main.js: po trzeciej nieudanej migracji nie ma kolejnego startu, a po innej awarii jest', () => {
  const kod = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
  const obsluga = kod.match(/kamil\.on\('exit', (\(kod, sygnal\) => \{[\s\S]*?\n {2}\})\);/)[1];
  const poddaj = kod.match(/function poddajSie\(\) \{[\s\S]*?\n}\n/)[0];
  const kat = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-migracja-'));
  const plik = path.join(kat, 'dane', p.TRWA);
  fs.mkdirSync(path.dirname(plik));
  const wTrakcie = () => fs.writeFileSync(plik, '');
  const proba = (kody, czas, jestOkno, trwa = () => {}) => {
    const w = { starty: 0, oddane: 0, powiadomienia: 0 };
    class Notification {
      static isSupported() { return true; }
      on() {}
      show() { w.powiadomienia++; }
    }
    const koniec = new Function(
      'fs', 'w', 'starty', 'ratunek', 'Notification', 'T', 'okno', 'przyczynaStartu', 'path', 'KAT',
      `let kamil, konczymy = false, stanKamila, restarty = 0, ponownyStart, nieWstal = false, czasNaPowrot = 0;
       const log = 0, logi = () => '', dane = () => KAT, odswiezMenu = () => {}, pokazOkno = () => {}, console = { error() {} };
       const raportProblemu = { liniaKonca: () => '', pilnujPowiadomienia: (n) => n }, uruchomKamila = () => { w.starty++; }, setTimeout = (f) => f();
       ${poddaj}; return ${obsluga};`,
    )({ closeSync() {}, appendFileSync() {} }, w, p.dziennikStartow(), { oddaj: () => (w.oddane++, czas) }, Notification, () => SLOWNIKI.pl, jestOkno ? {} : null, p, path, kat);
    for (const k of kody) {
      trwa();
      if (typeof k === 'string') koniec(null, k);
      else koniec(k, null);
    }
    return w;
  };
  assert.deepEqual(proba([76, 76, 76], 0, true), { starty: 2, oddane: 1, powiadomienia: 0 });
  assert.deepEqual(proba([76, 76, 76], 0, false), { starty: 2, oddane: 1, powiadomienia: 1 });
  assert.deepEqual(proba([76, 76, 76], 15000, false), { starty: 2, oddane: 1, powiadomienia: 0 }); // wraca poprzednia
  assert.deepEqual(proba([1, 1, 1, 1], 0, false), { starty: 4, oddane: 0, powiadomienia: 0 });
  // Migracja zabija cały proces, więc serwer nie zdąży podać powodu: ta sama droga po trzecim razie.
  const stoi = { starty: 2, oddane: 1, powiadomienia: 1 };
  assert.deepEqual(proba(['SIGKILL', 'SIGSEGV', 'SIGABRT'], 0, false, wTrakcie), stoi);
  assert.deepEqual(proba([1, 76, 'SIGKILL'], 0, false, wTrakcie), stoi);
  // Poza migracją albo gdy zamyka człowiek lub system, Kamil wstaje dalej.
  const dalej = { starty: 4, oddane: 0, powiadomienia: 0 };
  assert.deepEqual(proba(Array(4).fill('SIGKILL'), 0, false), dalej);
  for (const s of ['SIGTERM', 'SIGINT', 'SIGHUP']) assert.deepEqual(proba(Array(4).fill(s), 0, false, wTrakcie), dalej);
  assert.deepEqual(proba(Array(4).fill(0), 0, false, wTrakcie), dalej);
  assert.deepEqual(proba(Array(4).fill(72), 0, false, wTrakcie), dalej); // znany powód ma pierwszeństwo
  // Ślad po zaniku prądu liczy się najwyżej raz: następny koniec opisuje tylko następny start.
  wTrakcie();
  assert.deepEqual(proba([1, 1, 1, 1], 0, false), dalej);
  fs.rmSync(kat, { recursive: true });
});

test('aktualizacja z okienka: instaluje się albo mówi, czemu nie', async () => {
  const t = SLOWNIKI.pl;
  const a = (nowe, udane, po) => ({ sprawdz: async () => ({ nowe }), udane: () => udane, aktualizuj: async () => po });
  assert.equal(await p.zaktualizuj(a(5, true, { faza: 'instaluje' }), t), null);
  assert.equal(await p.zaktualizuj(a(5, true, { faza: 'blad', blad: 'Brak miejsca' }), t), 'Brak miejsca');
  assert.equal(await p.zaktualizuj(a(5, true, { faza: 'dostepna', blad: null }), t), ''); // człowiek kliknął „Anuluj”
  assert.equal(await p.zaktualizuj(a(null, true), t), t.start.brakNowszej);
  assert.equal(await p.zaktualizuj(a(null, false), t), t.aktualizacje.bladSprawdzania);
});

test('kody są takie same w serwerze i w aplikacji', () => {
  const py = fs.readFileSync(path.join(__dirname, '..', 'src', 'openkamil', 'przyczyna_startu.py'), 'utf8');
  const kody = Object.fromEntries([...py.match(/^KODY = \{([^}]*)\}/m)[1].matchAll(/"(\w+)": (\d+)/g)].map((m) => [m[1], Number(m[2])]));
  assert.deepEqual(kody, p.KODY);
  const kopia = fs.readFileSync(path.join(__dirname, '..', 'src', 'openkamil', 'kopia_danych.py'), 'utf8');
  assert.equal(kopia.match(/^TRWA = "([\w-]+)"/m)[1], p.TRWA);
});

test('aplikacja uznaje tylko swojego Kamila, a cudzego na tym samym porcie nie', async () => {
  const kod = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8').match(/async function zdrowie\([\s\S]*?\n}\n/)[0];
  const odpowiedz = (cialo, ok = true) => async () => ({ ok, json: async () => cialo });
  const zdrowie = (pobierz) => new Function('fetch', 'ADRES', 'URUCHOMIENIE', `${kod}; return zdrowie(100);`)(pobierz, 'http://x', 'moj');
  assert.deepEqual(await zdrowie(odpowiedz({ uruchomienie: 'moj' })), { uruchomienie: 'moj' });
  assert.equal(await zdrowie(odpowiedz({ uruchomienie: 'cudzy' })), null);
  assert.equal(await zdrowie(odpowiedz({ status: 'ok' })), null); // starsza wersja na innym koncie
  assert.equal(await zdrowie(odpowiedz({}, false)), null);
  assert.equal(await zdrowie(async () => Promise.reject(new Error('fetch failed'))), null);
});

test('main.js: gdy Kamil padnie między odpowiedzią a wczytaniem strony, okno wczytuje ją jeszcze raz', async () => {
  const kod = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8').match(/async function wczytajStrone\([\s\S]*?\n}\n/)[0];
  const proba = async (bledy, { wstaje = true, limit = 1000 } = {}) => {
    let razy = 0;
    const win = { isDestroyed: () => false, loadURL: async () => { const b = bledy[razy++]; if (b) throw Object.assign(new Error(b), { code: b }); } };
    const wynik = await new Function('win', 'czekajNaKamila', 'czekaj', 'EKRAN', 'limit', `${kod}; return wczytajStrone(win, limit);`)(
      win, async () => wstaje, () => new Promise((r) => setTimeout(r, 5)), 'http://x', limit);
    return [wynik, razy];
  };
  assert.deepEqual(await proba([]), [true, 1]);
  assert.deepEqual(await proba(['ERR_CONNECTION_RESET', 'ERR_CONNECTION_REFUSED']), [true, 3]);
  assert.deepEqual(await proba(['ERR_ABORTED']), [true, 1]); // w oknie wczytuje się już coś innego
  assert.deepEqual(await proba([], { wstaje: false }), [false, 0]);
  assert.equal((await proba(Array(1000).fill('ERR_FAILED'), { limit: 40 }))[0], false); // okienko zamiast pustego okna
});

test('main.js: „Spróbuj ponownie” nie zatrzymuje Kamila, który w międzyczasie wstał sam', async () => {
  const main = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
  const kod = main.match(/async function podniesKamila\([\s\S]*?\n}\n/)[0];
  const starty = async (zdrowy) => {
    let ile = 0;
    await new Function('zdrowy', 'uruchomKamilaPonownie', `${kod}; return podniesKamila();`)(async () => zdrowy, () => ile++);
    return ile;
  };
  assert.equal(await starty(true), 0);
  assert.equal(await starty(false), 1);
  assert.equal(main.match(/uruchomKamilaPonownie\(\);/g).length, 1); // wszystkie drogi idą przez podniesKamila
});
