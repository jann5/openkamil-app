import assert from 'node:assert/strict';
import { test } from 'node:test';

import { doPola, nadajeSie, naStart, nazwaZTekstu, opisZTekstu, zajeta } from '../src/app/mojeZadania.ts';
import { slownik } from '../src/i18n/index.ts';

const u = (nazwa: string, x = {}) => ({ nazwa, tresc: 'Zrób to.', zakres: 'osoba', zmieniono: '2026-12-01', pliki: [], ...x });

test('nazwa bierze się z pierwszego zdania, bez powitania', () => {
  assert.equal(nazwaZTekstu('Hej Kamil, przygotuj raport ze sprzedaży. Wyślij go do Ani.'), 'Przygotuj raport ze sprzedaży');
  assert.equal(nazwaZTekstu('Cześć!\n\nProszę sprawdź faktury z tego tygodnia'), 'Sprawdź faktury z tego tygodnia');
  assert.equal(nazwaZTekstu('Zestawienie wydatków:\n- paliwo\n- biuro'), 'Zestawienie wydatków: - paliwo - biuro');
});

test('powitaniem nie jest początek zwykłego słowa', () => {
  assert.equal(nazwaZTekstu('Kamila z biura prosi o listę obecności'), 'Kamila z biura prosi o listę obecności');
  assert.equal(nazwaZTekstu('Hejt w komentarzach zbierz do tabeli'), 'Hejt w komentarzach zbierz do tabeli');
  assert.equal(slownik('en').mojeZadania.powitanie.exec('History of orders')?.[0], '');
  assert.equal('Hi Kamil, please check the invoices'.replace(slownik('en').mojeZadania.powitanie, ''), 'check the invoices');
});

test('długa nazwa i opis kończą się na całym słowie i mieszczą w polu', () => {
  const dlugi = 'Porównaj oferty dostawców papieru do drukarki i wybierz najtańszą z dostawą w tym tygodniu. '.repeat(5);
  assert.equal(nazwaZTekstu(dlugi), 'Porównaj oferty dostawców papieru do drukarki');
  assert.equal(nazwaZTekstu('Zrób raport „Kwartał” dla szefa'), 'Zrób raport Kwartał dla szefa');
  assert.ok(opisZTekstu(dlugi).length <= 160);
  assert.ok(nazwaZTekstu('x'.repeat(400)).length <= 50);
});

test('krótka odpowiedź nie jest zadaniem, za długi tekst się nie zmieści', () => {
  assert.equal(nadajeSie('  Tak, wyślij.  '), false);
  assert.equal(nadajeSie('Sprawdź faktury z tego tygodnia'), true);
  assert.equal(nadajeSie('x'.repeat(20_001)), false);
});

test('zajęta nazwa: własna do zastąpienia, gotowa Kamila do zmiany, w drugim zakresie wolna', () => {
  const wlasne = [u('Raport tygodnia')];
  assert.equal(zajeta(' raport  TYGODNIA', 'osoba', wlasne, []), wlasne[0]);
  assert.equal(zajeta('Raport tygodnia', 'zespol', wlasne, []), null);
  assert.equal(zajeta('Oferta', 'osoba', wlasne, [{ nazwa: 'Oferta' }]), 'gotowa');
});

test('na ekranie głównym najnowsze są pierwsze, a lista z serwera zostaje jak była', () => {
  const l = [u('stara'), u('nowa', { zmieniono: '2026-12-20' })];
  assert.deepEqual(naStart(l).map((x) => x.nazwa), ['nowa', 'stara']);
  assert.equal(l[0].nazwa, 'stara');
});

test('do pola: krótka prośba wprost, spisane kroki, pliki i długi tekst po nazwie', () => {
  assert.equal(doPola(u('A', { tresc: 'Sprawdź faktury.' })), 'Sprawdź faktury.');
  for (const x of [{ tresc: '1. Otwórz\n2. Policz' }, { tresc: 'Kroki:\n- raz' }, { tresc: 'x'.repeat(601) }, { pliki: [{}] }, { skrocona: true }]) assert.match(doPola(u('Raport', x)), /„Raport”/);
});
