'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const p = require('./przypiete');

const katalog = () => fs.mkdtempSync(path.join(os.tmpdir(), 'przypiete-test-'));
const PNG = Buffer.from('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63f8ffff3f0005fe02fea7d6a8f20000000049454e44ae426082', 'hex');
const pngData = `data:image/png;base64,${PNG.toString('base64')}`;

test('adres: dopisuje https, tylko http(s), bez kotwicy i bez loginu w adresie', () => {
  assert.strictEqual(p.adres('mail.google.com'), 'https://mail.google.com/');
  assert.strictEqual(p.adres(' https://www.olx.pl/konto#oferty '), 'https://www.olx.pl/konto');
  assert.strictEqual(p.adres('http://localhost:8080/x'), 'http://localhost:8080/x');
  for (const zle of ['', 'olx', 'javascript:alert(1)', 'file:///etc/passwd', 'ftp://olx.pl', 'ol x.pl', 'data:text/html,hej', 'https://ja:haslo@olx.pl/']) {
    assert.strictEqual(p.adres(zle), '', zle);
  }
});

test('klucz: www i końcowy ukośnik nie robią różnicy, ścieżka i zapytanie tak', () => {
  assert.strictEqual(p.klucz('https://www.olx.pl/'), p.klucz('olx.pl'));
  assert.strictEqual(p.klucz('olx.pl/konto/'), p.klucz('https://olx.pl/konto#x'));
  assert.notStrictEqual(p.klucz('olx.pl/konto'), p.klucz('olx.pl'));
  assert.notStrictEqual(p.klucz('olx.pl/?q=1'), p.klucz('olx.pl/?q=2'));
});

test('nazwa: przycięta, z hostem, gdy pusta', () => {
  assert.strictEqual(p.nazwa('  Poczta   Gmail ', 'https://mail.google.com/'), 'Poczta Gmail');
  assert.strictEqual(p.nazwa('', 'https://www.olx.pl/'), 'olx.pl');
  assert.ok(p.nazwa('x'.repeat(100), 'https://olx.pl/').length <= 40);
});

test('krotkaNazwa: nazwa serwisu z tytułu karty, bez adresów e-mail', () => {
  assert.strictEqual(p.krotkaNazwa('Odebrane (3) - ania@example.com - Gmail', 'https://mail.google.com/mail/u/0/'), 'Gmail');
  assert.strictEqual(p.krotkaNazwa('Wikipedia, wolna encyklopedia', 'https://pl.wikipedia.org/'), 'Wikipedia');
  assert.strictEqual(p.krotkaNazwa('Laptopy | Allegro', 'https://allegro.pl/kategoria/laptopy'), 'Allegro');
  assert.strictEqual(p.krotkaNazwa('ania@example.com', 'https://poczta.example.pl/'), 'poczta.example.pl');
  assert.strictEqual(p.krotkaNazwa('', 'https://www.olx.pl/'), 'olx.pl');
  assert.strictEqual(p.krotkaNazwa('Bardzo długi tytuł strony bez żadnego separatora w środku', 'https://olx.pl/'), 'olx.pl');
});

test('znanaIkona i ikonyZHtml: skąd brać ikonę, gdy nie ma /favicon.ico', () => {
  assert.strictEqual(p.znanaIkona('https://calendar.google.com/calendar/u/0/r'), 'https://calendar.google.com/googlecalendar/images/favicons_2020q4/calendar_31.ico');
  assert.strictEqual(p.znanaIkona('https://mail.google.com/'), null);
  assert.strictEqual(p.znanaIkona('zly adres'), null);
  const html = `<head><link rel="stylesheet" href="/a.css"><link href='/ikona.png?v=1&amp;x=2' rel='shortcut icon'>
    <LINK REL="apple-touch-icon" HREF="https://cdn.example.com/duza.png"><link rel=icon href=data:image/png;base64,AAA>
    <link rel="icon" href="javascript:alert(1)"><link rel="mask-icon" href="/maska.svg"></head>`;
  assert.deepStrictEqual(p.ikonyZHtml(html, 'https://example.com/strona/'), ['https://cdn.example.com/duza.png', 'https://example.com/ikona.png?v=1&x=2']);
  assert.deepStrictEqual(p.ikonyZHtml('', 'https://example.com/'), []);
});

test('ikony: rozpoznanie po bajtach, limit rozmiaru, tylko obrazki', () => {
  assert.strictEqual(p.typObrazka(PNG), 'image/png');
  assert.strictEqual(p.typObrazka(Buffer.from([0, 0, 1, 0, 1, 0, 16, 16, 0, 0])), 'image/x-icon');
  assert.strictEqual(p.typObrazka(Buffer.from('<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg"></svg>')), 'image/svg+xml');
  assert.strictEqual(p.typObrazka(Buffer.from('<html><body>404</body></html>')), '');
  assert.strictEqual(p.ikonaZBajtow(PNG), pngData);
  assert.strictEqual(p.ikonaZBajtow(Buffer.concat([PNG, Buffer.alloc(p.IKONA_MAX)])), null);
  assert.ok(p.ikonaOk(pngData));
  assert.ok(!p.ikonaOk('data:image/png;base64,PGh0bWw+'), 'treść niezgodna z typem');
  assert.ok(!p.ikonaOk(`data:text/html;base64,${PNG.toString('base64')}`));
  assert.ok(!p.ikonaOk('https://zlo.example/ikona.png'));
});

test('dodaj, bez duplikatów, kolejność, odpinanie, nazwa, ikona; zapis przetrwa ponowne otwarcie', () => {
  const k = katalog();
  const pp = p.utworz({ katalog: k });
  assert.deepStrictEqual(pp.lista(), []);
  const a = pp.dodaj({ adres: 'mail.google.com', nazwa: 'Gmail' });
  const b = pp.dodaj({ adres: 'https://app.slack.com/client', nazwa: '' });
  const c = pp.dodaj({ adres: 'olx.pl', ikona: pngData });
  assert.strictEqual(b.nazwa, 'app.slack.com');
  assert.strictEqual(c.ikona, pngData);
  assert.strictEqual(pp.dodaj({ adres: 'https://www.olx.pl/' }).id, c.id, 'ta sama strona drugi raz');
  assert.strictEqual(pp.lista().length, 3);
  assert.ok(pp.czyPrzypieta('https://olx.pl'));
  assert.throws(() => pp.dodaj({ adres: 'javascript:alert(1)' }), /adres/);

  assert.deepStrictEqual(pp.kolejnosc([c.id, a.id, 'nie-ma']).map((s) => s.id), [c.id, a.id, b.id]);
  assert.strictEqual(pp.zmienNazwe(b.id, 'Slack').nazwa, 'Slack');
  assert.deepStrictEqual(pp.bezIkonyDla('https://mail.google.com/mail/u/0/').map((s) => s.id), [a.id]);
  assert.ok(pp.ustawIkone(a.id, pngData));
  assert.ok(!pp.ustawIkone(a.id, 'data:image/png;base64,AAAA'));
  assert.deepStrictEqual(pp.bezIkonyDla('https://mail.google.com/'), []);

  const znowu = p.utworz({ katalog: k });
  assert.deepStrictEqual(znowu.lista().map((s) => [s.nazwa, s.adres]), [
    ['olx.pl', 'https://olx.pl/'],
    ['Gmail', 'https://mail.google.com/'],
    ['Slack', 'https://app.slack.com/client'],
  ]);
  assert.ok(znowu.usunAdres('https://www.olx.pl'));
  assert.ok(znowu.usun(b.id));
  assert.ok(!znowu.usun(b.id));
  assert.deepStrictEqual(znowu.lista().map((s) => s.id), [a.id]);
  if (process.platform !== 'win32') assert.strictEqual((fs.statSync(path.join(k, 'przypiete.json')).mode & 0o777).toString(8), '600');
});

test('limit liczby stron i odporność na zepsuty plik', () => {
  const k = katalog();
  const pp = p.utworz({ katalog: k });
  for (let i = 0; i < p.NAJWIECEJ; i++) pp.dodaj({ adres: `strona${i}.pl` });
  assert.throws(() => pp.dodaj({ adres: 'jeszcze.pl' }), /najwyżej/);
  fs.writeFileSync(path.join(k, 'przypiete.json'), '{zepsute');
  assert.deepStrictEqual(pp.lista(), []);
  fs.writeFileSync(
    path.join(k, 'przypiete.json'),
    JSON.stringify({ strony: [{ id: 'x', adres: 'javascript:alert(1)', nazwa: 'zło' }, { id: 'y', adres: 'https://olx.pl/', nazwa: 'OLX', ikona: 'https://zlo/a.png' }] }),
  );
  assert.deepStrictEqual(pp.lista(), [{ id: 'y', adres: 'https://olx.pl/', nazwa: 'OLX', ikona: null }]);
});
