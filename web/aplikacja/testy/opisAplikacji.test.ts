import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { doSprawdzenia, grupyKatalogu, opisAplikacji } from '../src/app/opisAplikacji.ts';
import { en } from '../src/i18n/en/index.ts';
import { pl } from '../src/i18n/pl/index.ts';

const JAK = ['oauth', 'oauth_klient', 'klucz', 'brak'] as const;
const KROKI = ['zaloguj', 'klucz', 'dane', 'konto', 'adres', 'inaczej', 'poczekaj', null, undefined] as const;
const zla = (logowanie: (typeof JAK)[number], krok: (typeof KROKI)[number]) =>
  opisAplikacji({ logowanie, polaczona: true, wygaslo: false, zespol: false, test: { ok: false, tekst: 'HTTP 500', kiedy: null, krok } });

test('każda usterka ma zdanie po ludzku i przycisk, który da się wykonać przy tym logowaniu', () => {
  for (const jak of JAK)
    for (const krok of KROKI) {
      const o = zla(jak, krok);
      assert.equal(o.znak, 'nie');
      assert.ok(o.zdanie && !o.zdanie.includes('HTTP'), `${jak}/${krok}`);
      assert.ok(o.naprawa, `${jak}/${krok}: brak drogi dalej`);
      if (o.naprawa === 'zaloguj') assert.ok(jak.startsWith('oauth'), `${jak}/${krok}: nie ma czym się zalogować`);
      if (o.naprawa === 'klucz') assert.equal(jak, 'klucz');
    }
});

test('niedokończona, wygasła, działająca i jeszcze niesprawdzona', () => {
  const a = { logowanie: 'oauth', polaczona: false, wygaslo: false, zespol: false, test: null } as const;
  const o = (x: object, teraz?: 'loguje' | 'sprawdzam') => {
    const w = opisAplikacji({ ...a, ...x }, teraz);
    return [w.znak, w.naprawa];
  };
  assert.deepEqual(o({}), ['dokoncz', 'zaloguj']);
  assert.deepEqual(o({ logowanie: 'klucz' }), ['dokoncz', 'klucz']);
  assert.deepEqual(o({ wygaslo: true }), ['nie', 'zaloguj']);
  assert.deepEqual(o({ polaczona: true }), ['podlaczone', 'sprawdz']);
  assert.deepEqual(o({ polaczona: true, test: { ok: true, tekst: '', kiedy: null } }), ['dziala', null]);
  assert.deepEqual(o({}, 'loguje'), ['dokoncz', 'zaloguj']);
  // Wyłączona przez człowieka: nic do naprawy, nawet gdy ostatnie sprawdzenie było złe. Wygasłe logowanie jest ważniejsze.
  assert.deepEqual(o({ polaczona: true, wylaczona: true, test: { ok: false, tekst: '', kiedy: null } }), ['wylaczone', null]);
  assert.deepEqual(o({ polaczona: true, wylaczona: true, wygaslo: true }), ['nie', 'zaloguj']);
});

test('po otwarciu ekranu sprawdzamy tylko te, których stan jest stary albo zły', () => {
  const teraz = Date.parse('2026-12-21T12:00:00Z');
  const a = (kiedy: string | null, ok = true) => ({ logowanie: 'oauth', polaczona: true, wygaslo: false, zespol: false, test: { ok, tekst: '', kiedy } }) as const;
  assert.equal(doSprawdzenia(a('2026-12-21T11:30:00Z'), teraz), false);
  assert.equal(doSprawdzenia(a('2026-12-21T09:00:00Z'), teraz), true);
  assert.equal(doSprawdzenia(a('2026-12-21T11:59:00Z', false), teraz), true);
  assert.equal(doSprawdzenia({ ...a(null), polaczona: false }, teraz), false);
  assert.equal(doSprawdzenia({ ...a(null), wylaczona: true }, teraz), false);
});

/** Lista usług z serwera: id i sposób logowania. */
const katalog = [...readFileSync(new URL('../../../src/openkamil/aplikacje/katalog.py', import.meta.url), 'utf8').matchAll(/Pozycja\(\s*"(\w+)",\s*"([^"]+)",\s*"([^"]+)",\s*(\w+),/g)].map((m) => ({
  id: m[1],
  nazwa: m[2],
  adres: m[3],
  logowanie: m[4].toLowerCase() as (typeof JAK)[number],
  opis: 'polski opis z serwera',
  wskazowka: 'polska wskazówka z serwera',
  podlaczona: false,
}));

test('każda usługa z listy ma opis w obu językach, a ta z kluczem także mówi, skąd go wziąć', () => {
  assert.ok(katalog.length > 25);
  for (const slownik of [pl.aplikacjePodlaczone, en.aplikacjePodlaczone])
    for (const k of katalog) {
      assert.ok(k.id in slownik.uslugi, `${k.id}: brak opisu`);
      if (['klucz', 'oauth_klient'].includes(k.logowanie)) assert.ok(k.id in slownik.skadDane, `${k.id}: brak wskazówki`);
    }
});

test('na liście najpierw to, co działa po jednym kliknięciu, i nic nie ginie', () => {
  const g = grupyKatalogu(katalog, '');
  assert.equal(g.klik.length + g.dane.length + g.wiedza.length, katalog.length);
  assert.ok(g.klik.every((k) => k.logowanie === 'oauth'));
  const szukane = grupyKatalogu(katalog, ' NOTION ');
  assert.deepEqual([...szukane.klik, ...szukane.dane, ...szukane.wiedza].map((k) => k.id), ['notion']);
});
