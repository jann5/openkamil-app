'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { EventEmitter } = require('node:events');
const { utworz } = require('./okienka-strony');

/** Karta z udawanym okienkiem systemowym Electrona: `systemowe` zbiera te, które zobaczyłby człowiek. */
function karta({ systemowe = true } = {}) {
  const wc = new EventEmitter();
  wc.systemowe = [];
  wc.wczytane = [];
  wc.getURL = () => 'https://sklep.example/koszyk';
  wc.loadURL = async (a) => void wc.wczytane.push(a);
  if (systemowe) wc.on('-run-dialog', (info, gotowe) => wc.systemowe.push({ tekst: info.messageText, gotowe }));
  wc.zapytaj = (dialogType, messageText, defaultPromptText = '') => {
    const w = { odp: null };
    wc.emit('-run-dialog', { dialogType, messageText, defaultPromptText, frame: { url: 'https://sklep.example/a' } }, (ok, t) => {
      assert.strictEqual(w.odp, null, 'strona dostaje jedną odpowiedź');
      w.odp = [ok, t];
    });
    return w;
  };
  wc.wychodzi = () => {
    const e = { wyszla: false, preventDefault: () => (e.wyszla = true) };
    wc.emit('will-prevent-unload', e);
    return e.wyszla;
  };
  return wc;
}

function zestaw({ czlowiek = false, przejeta = false, wyjsc = true } = {}) {
  const s = { czlowiek, przejeta, czas: 1000, prosby: new Map(), n: 0 };
  s.o = utworz({
    czlowiekPrzy: () => s.czlowiek,
    przejeta: () => s.przejeta,
    prosba: (k, okienko, odpowiedz) => {
      s.prosby.set(++s.n, { k, okienko, odpowiedz });
      return s.n;
    },
    koniecProsby: (id) => s.prosby.delete(id),
    wyjsc: () => wyjsc,
    teraz: () => s.czas,
  });
  s.wc = karta();
  s.o.podlacz('k1', s.wc);
  return s;
}

const nigdy = () => new Promise(() => {});

test('pole do wpisania: odpowiada Kamil albo człowiek w pasku, a strona po wyjściu nie wisi', async () => {
  const s = zestaw();
  const odp = [];
  const pytaj = (domyslny = '') => s.o.zapytaj('k1', { tekst: 'Nazwa', domyslny, adres: 'https://sklep.example/a' }, (t) => odp.push(t));
  const praca = s.o.wykonaj('k1', () => (pytaj('Nowy'), nigdy()));
  await assert.rejects(praca, (e) => e.kod === 423 && e.okienko.typ === 'pole' && e.okienko.domyslny === 'Nowy');
  s.o.odpowiedz('k1', s.o.otwarte('k1').id, true, 'Faktury');
  pytaj('Nowy');
  [...s.prosby.values()][0].odpowiedz(true, '');
  pytaj();
  [...s.prosby.values()][0].odpowiedz(false);
  pytaj();
  s.wc.emit('did-navigate');
  assert.deepStrictEqual(odp, ['Faktury', '', null, null]);
  assert.strictEqual(s.prosby.size, 0);
  s.czlowiek = true; // człowiek sam otworzył pole: dostaje je w pasku, a Kamil czeka
  pytaj();
  assert.strictEqual(s.prosby.size, 1);
  assert.strictEqual(s.o.przeszkoda('k1').kod, 409);
});

test('komunikat przy pracy Kamila zamyka się sam, a jego treść czeka na Kamila raz', () => {
  const s = zestaw();
  assert.deepStrictEqual(s.wc.zapytaj('alert', 'Brak w magazynie').odp, [true, '']);
  assert.strictEqual(s.o.przeszkoda('k1'), null);
  assert.deepStrictEqual(s.o.komunikaty('k1'), ['Brak w magazynie']);
  assert.deepStrictEqual(s.o.komunikaty('k1'), []);
  assert.strictEqual(s.wc.systemowe.length, 0);
});

test('pytanie przerywa polecenie, które je otworzyło, a odpowiedź idzie raz', async () => {
  const s = zestaw();
  const klik = s.o.wykonaj('k1', nigdy);
  const w = s.wc.zapytaj('confirm', 'Usunąć adres?');
  const e = await klik.catch((x) => x);
  assert.strictEqual(e.kod, 423);
  assert.deepStrictEqual(e.okienko, { id: 'o1', typ: 'pytanie', tekst: 'Usunąć adres?', domyslny: '', strona: 'sklep.example' });
  await assert.rejects(s.o.wykonaj('k1', async () => 1), { kod: 423 });
  assert.strictEqual(s.prosby.size, 1);
  assert.deepStrictEqual(s.o.odpowiedz('k1', 'o9', true), { jest: false, powtorz: false });
  assert.strictEqual(w.odp, null);
  assert.deepStrictEqual(s.o.odpowiedz('k1', 'o1', true), { jest: true, powtorz: false });
  assert.deepStrictEqual(w.odp, [true, '']);
  assert.strictEqual(s.prosby.size, 0);
  assert.strictEqual(await s.o.wykonaj('k1', async () => 7), 7);
});

test('pole w okienku: wpisany tekst, a człowiek może odpowiedzieć w pasku', () => {
  const s = zestaw();
  const a = s.wc.zapytaj('prompt', 'Powód zwrotu', 'inny');
  assert.strictEqual(s.o.otwarte('k1').domyslny, 'inny');
  s.o.odpowiedz('k1', 'o1', true, 'zły rozmiar');
  assert.deepStrictEqual(a.odp, [true, 'zły rozmiar']);
  const b = s.wc.zapytaj('confirm', 'Na pewno?');
  [...s.prosby.values()][0].odpowiedz(false);
  assert.strictEqual(b.odp[0], false);
  assert.strictEqual(s.o.przeszkoda('k1'), null);
});

test('człowiek klikał sam: zwykłe okienko, Kamil czeka, a po minucie może odpowiedzieć', async () => {
  const s = zestaw({ czlowiek: true });
  const w = s.wc.zapytaj('confirm', 'Wysłać?');
  assert.strictEqual(s.wc.systemowe.length, 1);
  assert.strictEqual(s.prosby.size, 0);
  assert.strictEqual(s.o.przeszkoda('k1').kod, 409);
  let zamkniete = 0;
  s.wc.on('-cancel-dialogs', () => (zamkniete += 1));
  s.czas += 61000;
  assert.strictEqual(s.o.przeszkoda('k1').kod, 423);
  s.o.odpowiedz('k1', 'o1', false);
  assert.strictEqual(w.odp[0], false);
  assert.strictEqual(zamkniete, 1);
  s.wc.systemowe[0].gotowe(true, ''); // spóźniona odpowiedź systemowego okienka nic już nie zmienia
  assert.strictEqual(w.odp[0], false);

  const drugie = s.wc.zapytaj('confirm', 'A teraz?');
  s.wc.systemowe[1].gotowe(true, '');
  assert.strictEqual(drugie.odp[0], true);
  assert.strictEqual(s.o.przeszkoda('k1'), null);
});

test('zostawiony na ekranie komunikat człowieka nie blokuje Kamila bez końca', () => {
  const s = zestaw({ czlowiek: true });
  const w = s.wc.zapytaj('alert', 'Zapisano');
  assert.strictEqual(s.o.przeszkoda('k1').kod, 409);
  s.czas += 61000;
  assert.strictEqual(s.o.przeszkoda('k1'), null);
  assert.strictEqual(w.odp[0], true);
  assert.deepStrictEqual(s.o.komunikaty('k1'), ['Zapisano']);
});

test('karta oddana człowiekowi: Kamil nie odpowiada za niego nawet po minucie', () => {
  const s = zestaw({ przejeta: true });
  s.wc.zapytaj('confirm', 'Zapłacić 120 zł?');
  assert.strictEqual(s.prosby.size, 0);
  s.czas += 600000;
  assert.strictEqual(s.o.przeszkoda('k1').kod, 409);
  s.przejeta = false;
  assert.strictEqual(s.o.przeszkoda('k1').kod, 423);
});

test('opuszczenie strony: zostaje do odpowiedzi, a po zgodzie wchodzi pod nowy adres', async () => {
  const s = zestaw();
  const wejscie = s.o.wykonaj('k1', nigdy, 'https://inna.example/');
  assert.strictEqual(s.wc.wychodzi(), false);
  assert.strictEqual((await wejscie.catch((x) => x)).okienko.typ, 'wyjscie');
  assert.deepStrictEqual(s.o.odpowiedz('k1', 'o1', true), { jest: true, powtorz: false });
  assert.deepStrictEqual(s.wc.wczytane, ['https://inna.example/']);
  assert.strictEqual(s.wc.wychodzi(), true);
  s.wc.emit('did-navigate');
  assert.strictEqual(s.wc.wychodzi(), false, 'nowa strona pyta od nowa');
});

test('opuszczenie strony po kliknięciu linku: Kamil wie, że ma je powtórzyć', () => {
  const s = zestaw();
  s.wc.wychodzi();
  assert.deepStrictEqual(s.o.odpowiedz('k1', 'o1', true), { jest: true, powtorz: true });
  assert.deepStrictEqual(s.wc.wczytane, []);
  assert.strictEqual(s.wc.wychodzi(), true);
  s.czas += 61000;
  s.wc.wychodzi();
  s.o.odpowiedz('k1', 'o2', false);
  assert.strictEqual(s.wc.wychodzi(), false);
});

test('człowiek wychodzi ze strony: decyduje w zwykłym okienku', () => {
  for (const wyjsc of [true, false]) {
    const s = zestaw({ czlowiek: true, wyjsc });
    assert.strictEqual(s.wc.wychodzi(), wyjsc);
    assert.strictEqual(s.o.otwarte('k1'), null);
  }
});

test('strona poszła dalej albo karta znikła: okienka i paska już nie ma', () => {
  for (const koniec of [(s) => s.wc.emit('did-navigate'), (s) => s.wc.emit('-cancel-dialogs'), (s) => s.o.porzuc('k1')]) {
    const s = zestaw();
    s.wc.zapytaj('confirm', 'Na pewno?');
    koniec(s);
    assert.strictEqual(s.o.otwarte('k1'), null);
    assert.strictEqual(s.prosby.size, 0);
    assert.strictEqual(s.o.odpowiedz('k1', 'o1', true).jest, false);
  }
});

test('komunikaty w kółko: strona zwalnia, a Kamil pamięta ostatnie dziesięć', () => {
  const s = zestaw();
  const w = Array.from({ length: 12 }, (_, i) => s.wc.zapytaj('alert', `nr ${i}`));
  assert.deepStrictEqual(w[9].odp, [true, '']);
  assert.strictEqual(w[11].odp, null);
  assert.deepStrictEqual(s.o.komunikaty('k1').at(-1), 'nr 11');
});

test('bez zdarzenia Electrona okienka zostają systemowe', () => {
  const s = zestaw();
  const wc = karta({ systemowe: false });
  s.o.podlacz('k2', wc);
  assert.strictEqual(wc.listenerCount('-run-dialog'), 0);
});
