import assert from 'node:assert/strict';
import { test } from 'node:test';

import { T } from '../src/i18n/index.ts';
import { bladLogowania, bladZmiany, komputeryKonta, koniecDrogi, opisUrzadzenia, opisZmiany, polaczListy } from '../src/konto/dane.ts';
import { stanOkna } from '../src/konto/typy.ts';

const pl = T.kontoKamila;
const TERAZ = Date.parse('2026-12-26T12:00:00Z');
const naKomputerze = { id: 'a1', nazwa: 'iPhone', dodano: '2026-12-26T10:00:00Z', ostatnio: null, zaufane: true, wstrzymane: false, prosi: false, klucz_czeka: null, konto: 'k1' };
const naKoncie = { id: 'k1', nazwa: 'iPhone', rodzaj: 'telefon', ostatnio: '2026-12-26T11:00:00Z', zalogowane: true, wejscie: 'mail' };

test('błąd logowania: okno i telefon podają kod inaczej, zdanie jest to samo', () => {
  assert.deepEqual(bladLogowania({ krok: 'zly' }, 'kod'), { kod: 'zly', tekst: pl.kod.zly });
  assert.deepEqual(bladLogowania({ kod: 'zly' }, 'kod'), { kod: 'zly', tekst: pl.kod.zly });
  assert.equal(bladLogowania({ kod: 'proba' }, 'kod').kod, 'wygasl');
  assert.equal(bladLogowania(Object.assign(new Error('Spróbuj za 12 minut.'), { kod: 'za_duzo_prob' }), 'mail').tekst, 'Spróbuj za 12 minut.');
  assert.deepEqual(bladLogowania(new Error('boom'), 'mail'), { kod: 'awaria', tekst: pl.bledy.awaria });
});

test('każdy powód końca ma własne zdanie i tytuł', () => {
  const powody = ['odrzucona', 'pomylki', 'limit', 'cisza', 'wersja', 'pelno', 'konto', 'zmiana', 'obcy', 'wygasla', 'kod'] as const;
  for (const p of powody)
    for (const droga of ['qr', 'cyfry'] as const) {
      const k = koniecDrogi(p, droga);
      assert.ok(k.tytul && k.opis, `${droga}/${p}`);
    }
});

test('okno prośby mówi to, co komputer, także gdy zdecydowało inne urządzenie', () => {
  assert.equal(stanOkna({ stan: 'czeka', powod: '' }), 'pytanie');
  assert.equal(stanOkna({ stan: 'przerwana', powod: 'anulowana' }), 'przerwana');
  assert.equal(stanOkna({ stan: 'wpuszczone', powod: '' }), 'wpuszczone');
  assert.equal(stanOkna({ stan: 'koniec', powod: 'pomylki' }), 'pomylki');
  assert.equal(stanOkna({ stan: 'koniec', powod: 'odrzucona' }), 'odrzucone');
  assert.equal(stanOkna({ stan: 'koniec', powod: 'wygasla' }), 'wygasla');
  assert.equal(stanOkna(undefined), 'wygasla');
});

test('nazwa urządzenia: iPad nie udaje Maca', () => {
  const mac = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.0 Safari/605.1.15';
  assert.equal(opisUrzadzenia(mac, 5).nazwa, pl.nazwy.ipad);
  assert.equal(opisUrzadzenia(mac, 0).rodzaj, 'przegladarka');
  assert.equal(opisUrzadzenia('Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)', 5).rodzaj, 'telefon');
});

test('to samo urządzenie jest na liście raz, a wylogowane z konta nie wraca', () => {
  const obce = { ...naKoncie, id: 'k2', nazwa: 'Chrome', rodzaj: 'przegladarka' };
  const lista = polaczListy([naKomputerze], [naKoncie, obce, { ...naKoncie, id: 'k3', zalogowane: false }], { konto: 'k2' }, TERAZ);
  assert.deepEqual(lista.map((u) => [u.id, u.konto, u.wejscie, u.ten]), [['a1', 'k1', 'mail', false], [null, 'k2', 'mail', true]]);
  assert.ok(lista[0].ostatnio, 'czas z konta, gdy komputer go nie zna');
});

test('klucz do potwierdzenia ma tylko niezaufane urządzenie', () => {
  assert.equal(polaczListy([{ ...naKomputerze, klucz_czeka: 'K' }], [])[0].klucz, null);
  assert.equal(polaczListy([{ ...naKomputerze, zaufane: false, klucz_czeka: 'K' }], [])[0].klucz, 'K');
});

test('komputery konta: odłączonych nie ma, a dawno niewidziany nie jest włączony', () => {
  const k = { id: '1', nazwa: 'Mac', ostatnio: '2026-12-26T11:58:00Z', ten: false, serwer: false, odlaczony: false };
  const lista = komputeryKonta([k, { ...k, id: '2', ostatnio: '2026-12-20T11:58:00Z' }, { ...k, id: '3', odlaczony: true }], TERAZ);
  assert.deepEqual(lista.map((x) => [x.id, x.wlaczony]), [['1', true], ['2', false]]);
});

test('komputer, który jest oknem tego Kamila, stoi na liście jako komputer', () => {
  const [u] = polaczListy([{ ...naKomputerze, konto: 'mb' }], [], {}, TERAZ, [{ id: 'mb', ostatnio: null }]);
  assert.deepEqual([u.rodzaj, u.wejscie], ['komputer', 'mail']);
});

test('zmiana konta: nieważny kod prosi o nowy, a zdanie konta przechodzi bez zmian', () => {
  assert.deepEqual(bladZmiany({ krok: 'zly' }), { martwy: false, tekst: pl.kod.zly });
  assert.deepEqual(bladZmiany({ kod: 'proby' }), { martwy: true, tekst: pl.kod.proby });
  assert.deepEqual(bladZmiany({ kod: 'proba' }), { martwy: true, tekst: pl.kod.wygasl });
  assert.deepEqual(bladZmiany({ kod: 'poczta' }), { martwy: false, tekst: pl.bledy.poczta });
  assert.equal(bladZmiany(Object.assign(new Error('Ten mail ma już konto.'), { kod: 'zajety' })).tekst, 'Ten mail ma już konto.');
});

test('zmiana, która czeka: dzień zawsze z konta, a po znaku od tamtego komputera dnia już nie ma', () => {
  const u = pl.ustawienia;
  assert.deepEqual(opisZmiany({ co: 'mail', kiedy: '2027-01-03T12:00:00Z' }), { tytul: u.trwa.mail('3 stycznia'), opis: u.trwaOpis.mail });
  assert.deepEqual(opisZmiany({ co: 'usun', kiedy: '2027-01-17T12:00:00Z', komputer: 'Mac Studio' }), { tytul: u.trwa.usun('17 stycznia'), opis: u.trwaCiszaOpis('Mac Studio') });
  assert.deepEqual(opisZmiany({ co: 'usun', kiedy: null, komputer: 'Mac Studio', odezwal: true }), { tytul: u.trwaPotwierdz, opis: u.trwaPotwierdzOpis('Mac Studio') });
});
