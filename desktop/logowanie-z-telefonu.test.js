// Logowanie z telefonu: kolejność kroków, adres sprawdzany przed wpisaniem i hasło, którego nikt poza stroną nie dostaje.
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const { utworz, ocen, skrypty, CZASY } = require('./logowanie-z-telefonu');

const STRONA = 'https://login.przyklad.pl';
const HASLO = 'Zażółć gęślą#1 &x';
const pusta = {
  adres: STRONA, sciezka: '/login', dokument: 1, gotowa: true, haslo: false, login: false, nowe: false, wpisane: false,
  znanyLogin: '', kod: 0, dlugosc: 0, cyfry: false, skad: '', zagadka: false, potwierdz: false, numer: '', komunikat: '', zle: false,
};

/** Udawana karta: `s.widok` to, co „widzi” skrypt, `naWyslanie` mówi, co strona robi po wysłaniu formularza. */
function karta(widok, naWyslanie = () => {}) {
  const s = { widok: { ...pusta, ...widok }, url: `${STRONA}/login`, wpisane: {}, wysylki: 0, czas: 1_000_000, trwa: true, http: null, sejf: [], uruchomione: [] };
  const deps = {
    polaJs: '/*pola*/',
    teraz: () => s.czas,
    czekaj: async (ms) => {
      s.czas += ms;
      await new Promise((r) => setImmediate(r));
    },
    adresKarty: () => (s.url ? new URL(s.url) : null),
    bezpieczna: (u) => u?.protocol === 'https:',
    laduje: () => false,
    okienko: () => s.okienko || null,
    trwa: () => s.trwa,
    http: () => s.http,
    odpowiedzHttp: (_, login, haslo) => {
      s.wpisane = { login, haslo };
      s.http = null;
      naWyslanie(s);
    },
    async uruchom(_, skrypt) {
      if (s.nieOdpowiada) throw new Error('strona nie odpowiada');
      if (skrypt.includes('performance.timeOrigin')) return { ...s.widok };
      if (skrypt.includes('return ![...pola]')) {
        if (!s.nieCzysci) s.widok.wpisane = false;
        s.wyczyszczono = (s.wyczyszczono || 0) + 1;
        s.czyszczone = skrypt;
        return !s.widok.wpisane;
      }
      if (skrypt.includes('e.select?.()')) {
        s.pole = /=== 'kod' \? p/.test(skrypt) && skrypt.includes('"kod" ===') ? 'kod' : skrypt.includes('"login" ===') ? 'login' : 'haslo';
        if (s.przedWpisaniem) s.przedWpisaniem(s);
        return { adres: new URL(s.url).origin };
      }
      return s.wpisane[s.pole] ?? null;
    },
    async klawiszami(_, t, pilnuj) {
      s.pilnuje = [...(s.pilnuje || []), [s.pole, pilnuj.includes(JSON.stringify(STRONA))]];
      s.wpisane[s.pole] = s.obetnij ? t.slice(0, 3) : t;
      if (s.pole !== 'login') s.widok.wpisane = true;
    },
    async zatwierdz() {
      s.wysylki += 1;
      naWyslanie(s);
    },
    sprawdzZalogowanie: (d) => d.zalogowanie || null,
    doOtwarcia: (u) => u.href,
    async wstawZalogowanie(_, z) {
      s.wstawione = { ...z };
    },
    odswiez: () => {
      s.odswiezono = (s.odswiezono || 0) + 1;
      s.widok.dokument += 1;
      naWyslanie(s);
    },
    przejdz: (_, adres) => {
      s.przeszlo = adres;
      s.widok.dokument += 1;
      s.naCel?.(s);
    },
    sejf: { dziala: () => true, zapisz: (_, w) => s.sejf.push(w) },
  };
  const l = utworz(deps);
  const p = { id: 'j1', karta: 'k1', do: s.czas + 600000 };
  const spokoj = async () => {
    for (let i = 0; i < 400; i += 1) await new Promise((r) => setImmediate(r));
  };
  return { s, l, p, spokoj, stan: () => l.stan(p), zaloguj: (d) => l.zaloguj(p, { adres: STRONA, ...d }) };
}
const poPauzie = async (k, ms) => {
  await k.stan();
  k.s.czas += ms;
  return k.stan();
};

test('login i hasło razem: wpisane raz, strona wpuszcza, hasło nie wraca w żadnej odpowiedzi', async () => {
  const k = karta({ haslo: true, login: true }, (s) => Object.assign(s, { widok: { ...pusta, dokument: 2, sciezka: '/' }, url: `${STRONA}/` }));
  const przed = await k.stan();
  assert.deepEqual([przed.krok, przed.adres, przed.host, przed.pola], ['haslo', STRONA, 'login.przyklad.pl', { login: true, haslo: true }]);
  const r = await k.zaloguj({ login: 'jan', haslo: HASLO });
  assert.deepEqual(r, { ok: true });
  await k.spokoj();
  assert.deepEqual(k.s.wpisane, { login: 'jan', haslo: HASLO });
  assert.deepEqual(k.s.pilnuje, [['login', true], ['haslo', true]], 'adres sprawdzany przy każdym znaku, także loginu');
  assert.equal(k.s.wysylki, 1);
  assert.equal((await k.stan()).krok, 'czekam');
  const po = await poPauzie(k, CZASY.spokojMs);
  assert.equal(po.krok, 'zalogowano');
  assert.ok(!JSON.stringify([przed, r, po]).includes(HASLO));
  assert.deepEqual(k.s.sejf, [], 'bez zgody człowieka nic nie zapisujemy');
});

test('inny adres niż na telefonie: nic nie wpisujemy, także gdy zmienił się tuż przed wpisaniem', async () => {
  const k = karta({ haslo: true, login: true });
  assert.deepEqual(await k.l.zaloguj(k.p, { adres: 'https://login.przyklad.com', login: 'jan', haslo: HASLO }), { ok: false, powod: 'inny_adres' });
  k.s.przedWpisaniem = (s) => {
    s.url = 'https://oszust.example/login';
  };
  assert.deepEqual(await k.zaloguj({ login: 'jan', haslo: HASLO }), { ok: true });
  await k.spokoj();
  assert.deepEqual(k.s.wpisane, {});
  assert.equal(k.s.wysylki, 0);
});

test('bez https nie prosimy o hasło', async () => {
  const k = karta({ haslo: true });
  k.s.url = 'http://login.przyklad.pl/login';
  assert.equal((await k.stan()).krok, 'strona');
  assert.equal((await k.zaloguj({ login: 'jan', haslo: HASLO })).powod, 'inny_adres');
});

test('najpierw mail, potem hasło: człowiek podaje oba raz', async () => {
  const k = karta({ login: true }, (s) => {
    s.widok = s.wysylki === 1 ? { ...pusta, haslo: true, znanyLogin: 'jan' } : { ...pusta, dokument: 2, sciezka: '/konto' };
  });
  assert.deepEqual((await k.stan()).pola, { login: true, haslo: true });
  await k.zaloguj({ login: 'jan', haslo: HASLO, zapisz: true });
  await k.spokoj();
  assert.deepEqual(k.s.wpisane, { login: 'jan', haslo: HASLO });
  assert.equal(k.s.wysylki, 2);
  const po = await poPauzie(k, CZASY.spokojMs);
  assert.equal(po.krok, 'zalogowano');
  assert.deepEqual(k.s.sejf, [{ host: 'login.przyklad.pl', login: 'jan', haslo: HASLO }]);
  assert.equal(po.zapisano, true);
});

test('drugi krok na innej stronie: hasło nie idzie tam samo, pytamy od nowa z nowym adresem', async () => {
  const k = karta({ login: true }, (s) => {
    s.widok = { ...pusta, adres: 'https://sso.inna.pl', dokument: 2, haslo: true };
    s.url = 'https://sso.inna.pl/';
  });
  await k.zaloguj({ login: 'jan', haslo: HASLO });
  await k.spokoj();
  assert.equal(k.s.wpisane.haslo, undefined);
  const po = await k.stan();
  assert.deepEqual([po.krok, po.adres, po.nowyAdres, po.odrzucone], ['haslo', 'https://sso.inna.pl', true, undefined]);
});

test('złe hasło: pola jeszcze raz, ze zdaniem strony, a hasła nie zapisujemy', async () => {
  const k = karta({ haslo: true, login: true }, (s) => {
    s.widok = { ...pusta, dokument: 2, haslo: true, login: true, komunikat: 'Nieprawidłowe hasło.', zle: true };
  });
  await k.zaloguj({ login: 'jan', haslo: HASLO, zapisz: true });
  await k.spokoj();
  const po = await k.stan();
  assert.deepEqual([po.krok, po.odrzucone, po.komunikat], ['haslo', true, 'Nieprawidłowe hasło.']);
  assert.deepEqual(k.s.sejf, []);
});

test('hasło, kod z SMS-a, zły kod, dobry kod', async () => {
  const kod = { ...pusta, sciezka: '/2fa', dokument: 2, kod: 1, dlugosc: 6, cyfry: true, skad: 'sms' };
  const k = karta({ haslo: true, login: true }, (s) => {
    if (s.wysylki === 1) s.widok = { ...kod };
    if (s.wysylki === 2) s.widok = { ...kod, dokument: 3, komunikat: 'Zły kod', zle: true };
    if (s.wysylki === 3) s.widok = { ...pusta, dokument: 4, sciezka: '/' };
  });
  await k.zaloguj({ login: 'jan', haslo: HASLO });
  await k.spokoj();
  const a = await k.stan();
  assert.deepEqual([a.krok, a.kod, a.odrzucone], ['kod', { ile: 6, cyfry: true, skad: 'sms' }, undefined]);
  assert.equal((await k.zaloguj({ login: 'jan', haslo: HASLO })).powod, 'inny_krok', 'strona chce kodu, a nie hasła');
  await k.zaloguj({ kod: '111 222' });
  await k.spokoj();
  assert.equal(k.s.wpisane.kod, '111222');
  const b = await k.stan();
  assert.deepEqual([b.krok, b.odrzucone, b.komunikat], ['kod', true, 'Zły kod']);
  await k.zaloguj({ kod: '333444' });
  await k.spokoj();
  assert.equal((await poPauzie(k, CZASY.spokojMs)).krok, 'zalogowano');
});

test('okienko „login i hasło” przeglądarki: adres z okienka, powtórne pytanie znaczy odrzucone', async () => {
  const k = karta({}, (s) => {
    if (s.wpisane.haslo !== HASLO) s.http = { origin: STRONA };
  });
  k.s.http = { origin: STRONA };
  assert.equal((await k.stan()).rodzaj, 'http');
  await k.zaloguj({ login: 'jan', haslo: 'zle-haslo' });
  assert.equal((await k.stan()).odrzucone, true);
  await k.zaloguj({ login: 'jan', haslo: HASLO });
  assert.equal((await poPauzie(k, CZASY.spokojMs)).krok, 'zalogowano');
});

test('zagadka „nie jestem robotem”: pola wypełnione, niczego nie wysyłamy, człowiek dostaje obraz strony', async () => {
  const k = karta({ haslo: true, login: true, zagadka: true });
  assert.equal((await k.stan()).krok, 'haslo');
  await k.zaloguj({ login: 'jan', haslo: HASLO });
  await k.spokoj();
  assert.equal(k.s.wysylki, 0);
  const po = await k.stan();
  assert.deepEqual([po.krok, po.powod], ['strona', 'zagadka']);
});

test('dwie wiadomości naraz: wpisuje się tylko jedna', async () => {
  const k = karta({ haslo: true, login: true });
  const [a, b] = await Promise.all([k.zaloguj({ login: 'jan', haslo: HASLO }), k.zaloguj({ login: 'jan', haslo: 'inne-haslo' })]);
  assert.deepEqual([a, b], [{ ok: true }, { ok: false, powod: 'trwa' }]);
  await k.spokoj();
  assert.equal(k.s.wpisane.haslo, HASLO);
});

test('hasło wpisane nie w całości: pole wyczyszczone, nic nie wysłane', async () => {
  const k = karta({ haslo: true, login: true });
  k.s.obetnij = true;
  await k.zaloguj({ login: 'jan', haslo: HASLO });
  await k.spokoj();
  assert.deepEqual([k.s.wysylki, k.s.wyczyszczono], [0, 1]);
  const po = await k.stan();
  assert.deepEqual([po.krok, po.niewpisane, po.odrzucone], ['haslo', true, undefined]);
});

test('Kamil nie czyta karty od wpisania do końca prośby i zniknięcia pól', async () => {
  const k = karta({ haslo: true, login: true });
  assert.equal(k.l.blokada('k1'), null);
  const w = k.zaloguj({ login: 'jan', haslo: HASLO });
  await w;
  assert.ok(k.l.blokada('k1'));
  await k.spokoj();
  await k.l.oddajKarte('k1');
  assert.ok(k.l.blokada('k1'), 'prośba jeszcze trwa');
  k.s.trwa = false;
  k.s.nieCzysci = true;
  await k.l.oddajKarte('k1');
  assert.ok(k.l.blokada('k1'), 'hasło dalej stoi w polu');
  k.s.nieCzysci = false;
  await k.l.oddajKarte('k1');
  assert.equal(k.l.blokada('k1'), null);
  assert.ok(k.l.tajne().includes(HASLO), 'jeszcze chwilę zakrywamy hasło w odpowiedziach');
  k.s.czas += CZASY.zakrywajMs + 1;
  assert.deepEqual(k.l.tajne(), []);
});

test('człowiek anulował w trakcie czekania na pole hasła: hasło nie zostaje wpisane', async () => {
  const k = karta({ login: true }, (s) => {
    s.trwa = false;
    s.widok = { ...pusta, haslo: true };
  });
  await k.zaloguj({ login: 'jan', haslo: HASLO });
  await k.spokoj();
  assert.equal(k.s.wpisane.haslo, undefined);
  assert.equal(k.l.blokada('k1'), null);
});

test('hasło w adresie strony zakrywamy, dopóki karta tam stoi', () => {
  const k = karta({ haslo: true, login: true });
  return k.zaloguj({ login: 'jan', haslo: HASLO }).then(async () => {
    await k.spokoj();
    k.s.url = `${STRONA}/?${new URLSearchParams({ p: HASLO })}`;
    assert.ok(k.l.tajne().some((t) => k.s.url.includes(t)));
    k.s.czas += CZASY.zakrywajMs + 1;
    assert.ok(k.l.tajne().some((t) => k.s.url.includes(t)));
    k.s.url = `${STRONA}/`;
    assert.ok(k.l.tajne().length, 'adres zostaje w historii karty');
    k.s.url = null;
    assert.deepEqual(k.l.tajne(), []);
  });
});

test('ocen: nie mówi „zalogowano”, gdy tylko się domyśla', () => {
  const t = { co: 'haslo', hasloWpisane: true, wyslano: 0, adres: STRONA };
  assert.equal(ocen({ ...pusta }, t, 1000).krok, 'czekam');
  assert.equal(ocen({ ...pusta }, t, 1000 + CZASY.spokojMs).krok, 'czekam', 'adres dalej wygląda na logowanie');
  assert.deepEqual(ocen({ ...pusta }, t, 1000 + CZASY.nieznaneMs), { krok: 'strona', powod: 'inna' });
  assert.equal(ocen({ ...pusta, potwierdz: true, numer: '42' }, t, 1000).numer, '42');
  assert.equal(ocen({ ...pusta, nowe: true }, null, 1000).krok, 'strona');
});

test('ocen: pola zniknęły, ale strona ta sama: z „zalogowano” czekamy dłużej', () => {
  const t = { co: 'haslo', hasloWpisane: true, wyslano: 0, adres: STRONA, dokument: 1, sciezka: '/' };
  const tuSamo = { ...pusta, sciezka: '/' };
  assert.equal(ocen(tuSamo, t, 1000).krok, 'czekam');
  assert.equal(ocen(tuSamo, t, 1000 + CZASY.spokojMs).krok, 'czekam');
  assert.equal(ocen(tuSamo, t, 1000 + CZASY.spokojTejSamejMs).krok, 'zalogowano');
  const inna = { ...t, pusteOd: 0 };
  ocen({ ...tuSamo, dokument: 2 }, inna, 1000);
  assert.equal(ocen({ ...tuSamo, dokument: 2 }, inna, 1000 + CZASY.spokojMs).krok, 'zalogowano');
});

test('kod, który potwierdza płatność: obraz strony zamiast pola, kodu nie przyjmujemy i sami nie kończymy', async () => {
  const k = karta({ kod: 1, dlugosc: 6, cyfry: true, inneNizLogowanie: true });
  assert.deepEqual([(await k.stan()).krok, (await k.stan()).powod], ['strona', 'inna']);
  assert.deepEqual(await k.zaloguj({ kod: '123456' }), { ok: false, powod: 'inny_krok' });
  const t = { co: 'haslo', hasloWpisane: true, wyslano: 0, adres: STRONA, dokument: 1, sciezka: '/' };
  ocen({ ...pusta, kod: 1, inneNizLogowanie: true }, t, 1000);
  ocen({ ...pusta, dokument: 2, sciezka: '/ok' }, t, 2000);
  assert.notEqual(ocen({ ...pusta, dokument: 2, sciezka: '/ok' }, t, 60000).krok, 'zalogowano');
});

test('przy oddawaniu karty szukamy też samej treści haseł ze wszystkich prób', async () => {
  const k = karta({ haslo: true, login: true });
  for (const haslo of ['pierwsze-zle', HASLO]) {
    await k.zaloguj({ login: 'jan', haslo });
    await k.spokoj();
  }
  k.s.trwa = false;
  await k.l.oddajKarte('k1');
  assert.ok(k.s.czyszczone.includes(JSON.stringify(['pierwsze-zle', HASLO])));
});

test('hasło zakrywamy też w zapisie ze źródła strony', async () => {
  const k = karta({ haslo: true, login: true });
  await k.zaloguj({ login: 'jan', haslo: 'a&b<c"d' });
  assert.ok(['a&amp;b&lt;c"d', 'a&amp;b&lt;c&quot;d'].every((x) => k.l.tajne().includes(x)));
});

test('skrypty strony się czytają, a płatność poznajemy po słowach i kwocie, nie po samym kodzie', () => {
  const S = skrypty('');
  for (const js of [S.ROZPOZNAJ, S.USTAW('haslo'), S.PILNUJ('login', STRONA), S.WARTOSC('kod'), S.WYCZYSC([HASLO, '</script>`${1}'])]) new Function(js);
  const linia = (nazwa) => S.ROZPOZNAJ.match(new RegExp(`const ${nazwa} = (.*);`))[1];
  const inne = new Function('wokol', `const kwota = ${linia('kwota')}, oPlatnosci = ${linia('oPlatnosci')}, wprost = ${linia('wprost')}; return wprost.test(wokol) || (kwota.test(wokol) && oPlatnosci.test(wokol));`);
  for (const t of ['kwota: 149,00 pln. wpisz kod z sms', 'pay $12.50 to merchant acme', 'zatwierdź przelew kodem z sms', '3-d secure', 'kod potwierdza usunięcie konta', 'confirm your payment']) assert.equal(inne(t), true, t);
  for (const t of ['kod sms do logowania', 'wpisz kod 123456 złóż podpis pod transakcją', 'enter the 6-digit code we sent to your phone', 'twoje konto: wpisz kod z aplikacji', 'zaloguj się do płatności online']) assert.equal(inne(t), false, t);
});

const ZALOGOWANIE = { ciastka: [{ name: 'sid', value: 'tajne-zalogowanie' }], magazyn: [['t', 'tajne-zalogowanie']], cel: `${STRONA}/konto` };
const naKonto = (s) => {
  s.url = `${STRONA}/konto`;
  Object.assign(s.widok, { haslo: false, login: false, wejscie: false, sciezka: '/konto' });
};

test('zalogowanie z innego komputera: zapis, jedno wczytanie i „zalogowano” dopiero po wyjściu z logowania', async () => {
  const k = karta({ haslo: true, login: true }, naKonto);
  assert.equal((await k.stan()).tutaj, `${STRONA}/login`);
  assert.deepEqual(await k.l.przenies(k.p, { adres: STRONA, zalogowanie: { ...ZALOGOWANIE } }), { ok: true });
  assert.equal((await k.stan()).krok, 'czekam');
  assert.deepEqual(await k.l.przenies(k.p, { adres: STRONA, zalogowanie: { ...ZALOGOWANIE } }), { ok: false, powod: 'trwa' });
  await k.spokoj();
  assert.equal(k.s.wstawione.ciastka.length, 1);
  assert.equal(k.s.odswiezono, 1);
  assert.equal(k.s.przeszlo, undefined);
  const w = await poPauzie(k, 1600);
  assert.equal(w.krok, 'zalogowano');
  assert.ok(!JSON.stringify(w).includes('tajne'));
});

test('strona nie przyjęła zalogowania: wraca karta z hasłem, nigdy „zalogowano”', async () => {
  const k = karta({ haslo: true, login: true });
  await k.stan();
  await k.l.przenies(k.p, { adres: STRONA, zalogowanie: { ...ZALOGOWANIE } });
  await k.spokoj();
  assert.equal(k.s.przeszlo, `${STRONA}/konto`); // sprawdziliśmy też stronę po zalogowaniu
  const w = await k.stan();
  assert.equal(w.krok, 'haslo');
  assert.equal(w.nieprzyjete, true);
  assert.ok(!w.odrzucone);
});

test('formularz stoi także zalogowanym: wystarczy strona, na której człowiek skończył', async () => {
  const k = karta({ haslo: true, login: true });
  k.s.naCel = naKonto;
  await k.stan();
  await k.l.przenies(k.p, { adres: STRONA, zalogowanie: { ...ZALOGOWANIE } });
  await k.spokoj();
  assert.equal((await poPauzie(k, 1600)).krok, 'zalogowano');
});

test('strona logowania z samymi przyciskami „Zaloguj przez…”: sprawdzamy stronę, na której człowiek skończył', async () => {
  const k = karta({ haslo: false, login: false });
  k.s.naCel = naKonto;
  await k.stan();
  await k.l.przenies(k.p, { adres: STRONA, zalogowanie: { ...ZALOGOWANIE } });
  await k.spokoj();
  assert.equal(k.s.przeszlo, `${STRONA}/konto`);
  assert.equal((await poPauzie(k, 1600)).krok, 'zalogowano');
});

test('logowanie w okienku na stronie: samo zniknięcie pól po wczytaniu nie znaczy, że wpuściła', async () => {
  const k = karta({ haslo: true, login: true, sciezka: '/' }, (s) => Object.assign(s.widok, { haslo: false, login: false, wejscie: true }));
  await k.stan();
  await k.l.przenies(k.p, { adres: STRONA, zalogowanie: { ...ZALOGOWANIE, cel: '' } });
  await k.spokoj();
  const w = await poPauzie(k, 9000);
  assert.deepEqual([w.krok, w.nieprzyjete], ['strona', true]);
});

test('zalogowanie odpada: inna strona, zamknięta prośba, okienko, złe dane', async () => {
  const d = { adres: STRONA, zalogowanie: { ...ZALOGOWANIE } };
  const k = karta({ haslo: true, login: true });
  assert.equal((await k.l.przenies(k.p, { ...d, adres: 'https://inna.example' })).powod, 'inny_adres');
  assert.equal((await k.l.przenies(k.p, { adres: STRONA })).powod, 'zle_dane');
  k.s.trwa = false;
  assert.equal((await k.l.przenies(k.p, d)).powod, 'inny_krok');
  k.s.trwa = true;
  k.s.okienko = {};
  assert.equal((await k.l.przenies(k.p, d)).powod, 'inny_krok');
  assert.equal(k.s.wstawione, undefined);
  assert.equal(k.s.odswiezono, undefined);
});
