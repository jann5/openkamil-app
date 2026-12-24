import assert from 'node:assert/strict';
import { test } from 'node:test';

import { naHtml, naTekst, type Wezel } from '../src/app/doSchowka.ts';

const w = (tag: string, ...dzieci: Wezel[]): Wezel => ({ tag, dzieci });
const tabela = w('table', w('thead', w('tr', w('th', 'Dostawca'), { tag: 'th', dzieci: ['Cena'], prawa: true })), w('tbody', w('tr', w('td', w('strong', 'Ala')), { tag: 'td', dzieci: ['1 200 zł'], prawa: true })));

test('tabela idzie do Worda i poczty jako tabela, a do zwykłego pola z tabulatorami', () => {
  const html = naHtml([tabela]);
  assert.match(html, /^<table style="border-collapse:collapse"><thead><tr><th style="[^"]*text-align:left">Dostawca<\/th>/);
  assert.match(html, /<td style="[^"]*text-align:right">1 200 zł<\/td><\/tr><\/tbody><\/table>$/);
  assert.equal(naTekst([w('p', 'Ceny:'), tabela]), 'Ceny:\n\nDostawca\tCena\nAla\t1 200 zł');
});

test('szkic maila zostaje taki, jak na ekranie: akapity, łamanie linii i link z adresem', () => {
  const szkic = [w('p', w('strong', 'Temat:'), ' Oferta'), w('p', 'Dzień dobry,\nproszę o ofertę.'), w('p', 'Zobacz ', { tag: 'a', dzieci: ['cennik'], href: 'https://example.com/c' })];
  assert.equal(naTekst(szkic), 'Temat: Oferta\n\nDzień dobry,\nproszę o ofertę.\n\nZobacz cennik (https://example.com/c)');
  assert.equal(naHtml(szkic), '<p><strong>Temat:</strong> Oferta</p><p>Dzień dobry,<br>proszę o ofertę.</p><p>Zobacz <a href="https://example.com/c">cennik</a></p>');
});

test('listy z numerami i listą w środku, zaraz pod zdaniem, które je zapowiada', () => {
  const lista: Wezel = { tag: 'ol', start: 3, dzieci: [w('li', w('p', 'Zadzwoń'), w('ul', w('li', w('p', 'do Ali')))), w('li', w('p', 'Zapisz'))] };
  assert.equal(naTekst([w('p', 'Kroki:'), lista]), 'Kroki:\n3. Zadzwoń\n   - do Ali\n4. Zapisz');
  assert.equal(naHtml([lista]), '<ol start="3"><li>Zadzwoń<ul><li>do Ali</li></ul></li><li>Zapisz</li></ol>');
});

test('tekst od modelu nigdy nie staje się znacznikiem ani obcym adresem', () => {
  assert.equal(naHtml([w('p', '<img src=x onerror=a()> & "b"')]), '<p>&lt;img src=x onerror=a()&gt; &amp; &quot;b&quot;</p>');
  assert.equal(naHtml([{ tag: 'a', dzieci: ['klik'], href: 'javascript:a()' }]), 'klik');
});

test('puste resztki zaznaczenia znikają, a pusta komórka zostaje na swoim miejscu', () => {
  assert.equal(naHtml([w('p', 'A'), w('ul', w('li'))]), '<p>A</p>');
  assert.equal(naTekst([w('p', 'A'), w('ul', w('li'))]), 'A');
  assert.equal(naTekst([w('table', w('tr', w('td', 'a'), w('td'), w('td', 'c')))]), 'a\t\tc');
});

test('kod zachowuje wcięcia', () => {
  assert.equal(naTekst([w('pre', w('code', 'a:\n  b'))]), 'a:\n  b');
  assert.equal(naHtml([w('pre', w('code', 'a:\n  b'))]), '<pre><code>a:\n  b</code></pre>');
});

test('tabela w wiadomości do Kamila ma kreski, a nagłówek tylko wtedy, gdy ktoś go zaznaczył', () => {
  assert.equal(naTekst([w('p', 'Ceny:'), tabela], true), 'Ceny:\n\n| Dostawca | Cena |\n| --- | --- |\n| Ala | 1 200 zł |');
  assert.equal(naTekst([w('table', w('tr', w('td', 'a|b'), w('td'), w('td', 'c')))], true), '| a\\|b |  | c |');
});
