import assert from 'node:assert/strict';
import { test } from 'node:test';
import { czytajUklad, DOMYSLNY, pokaz, przesun, sasiad, ukryj, ulozMiejsca, zmieniony, zmiesc, type Uklad } from '../src/app/ukladPaska.ts';

const start = () => czytajUklad(null);
const WSZYSTKIE = [...DOMYSLNY.gora, ...DOMYSLNY.dol];
const zapisIOdczyt = (u: Uklad) => czytajUklad(JSON.stringify(u));

test('bez zapisu pasek jest domyślny i nie ma czego przywracać', () => {
  assert.deepEqual(start(), DOMYSLNY);
  assert.equal(zmieniony(start()), false);
});

test('kolejność: o jedną ikonę, tylko w swojej grupie', () => {
  const u = przesun(start(), 'pliki', -1, WSZYSTKIE);
  assert.deepEqual(u.gora.slice(0, 4), ['zlecenia', 'zaplanowane', 'pliki', 'panele']);
  assert.deepEqual(u.dol, DOMYSLNY.dol);
  assert.ok(zmieniony(u));
  assert.equal(zmieniony(przesun(u, 'pliki', 1, WSZYSTKIE)), false);
  // Koniec grupy: nie ma dokąd, więc nie ma też pozycji w menu.
  assert.equal(sasiad(u, 'zlecenia', -1, WSZYSTKIE), undefined);
  assert.equal(sasiad(u, 'hasla', 1, WSZYSTKIE), undefined);
  assert.equal(sasiad(u, 'slack', -1, WSZYSTKIE), undefined);
  assert.equal(przesun(u, 'slack', -1, WSZYSTKIE), u);
});

test('przesunięcie przeskakuje miejsca, których nie widać', () => {
  // Teams jeszcze nie ma, a Telegram jest ukryty: Discord ma od razu stanąć nad Slackiem.
  const u = przesun(ukryj(start(), 'telegram'), 'discord', -1, ['slack', 'discord', 'telefon']);
  assert.equal(u.dol.indexOf('discord'), u.dol.indexOf('slack') - 1);
  const w = przesun(u, 'discord', 1, ['slack', 'discord', 'telefon']);
  assert.ok(w.dol.indexOf('discord') > w.dol.indexOf('slack'));
});

test('ukrycie zdejmuje ikonę i pamięta jej miejsce', () => {
  const u = ukryj(ukryj(start(), 'pliki'), 'pliki');
  assert.deepEqual(u.ukryte, ['pliki']);
  assert.ok(zmieniony(u));
  assert.deepEqual(zapisIOdczyt(u), u);
  assert.deepEqual(pokaz(u, 'pliki'), start());
});

test('uszkodzony zapis wraca do domyślnego', () => {
  for (const zly of ['', '{', 'null', '7', '"slack"', '[]', '{}', '{"gora":[],"dol":[]}', '{"gora":"zlecenia","dol":[],"ukryte":[]}', '{"gora":[1],"dol":[],"ukryte":[]}', '{"gora":[],"dol":[],"ukryte":{"slack":true}}'])
    assert.deepEqual(czytajUklad(zly), DOMYSLNY, zly);
});

test('odczyt nie rusza wzoru: zmiana układu nie psuje domyślnego', () => {
  start().gora.push('x');
  assert.equal(DOMYSLNY.gora.includes('x'), false);
});

test('powtórzone i wpisane do złej grupy nie dublują ikon', () => {
  const u = czytajUklad(JSON.stringify({ gora: ['wiedza', 'wiedza', 'slack'], dol: ['telefon', 'zlecenia'], ukryte: ['slack', 'slack'] }));
  assert.deepEqual([...u.gora].sort(), [...DOMYSLNY.gora].sort());
  assert.deepEqual([...u.dol].sort(), [...DOMYSLNY.dol].sort());
  assert.deepEqual(u.ukryte, ['slack']);
});

test('nowe miejsce z przyszłej wersji widać od razu, obok swojego sąsiada', () => {
  const stary = JSON.stringify({ gora: ['pliki', 'zlecenia', 'zaplanowane', 'wiedza', 'okno', 'hasla'], dol: DOMYSLNY.dol, ukryte: ['wiedza'] });
  const nowsza = { ...DOMYSLNY, gora: ['kokpit', 'zlecenia', 'zaplanowane', 'kalendarz', 'pliki', 'wiedza', 'okno', 'hasla'] };
  const u = czytajUklad(stary, nowsza);
  assert.deepEqual(u.gora, ['kokpit', 'pliki', 'zlecenia', 'zaplanowane', 'kalendarz', 'wiedza', 'okno', 'hasla']);
  assert.deepEqual(u.ukryte, ['wiedza']);
});

test('powrót do starszej wersji nie gubi ustawień nowszej', () => {
  const u = czytajUklad(JSON.stringify({ gora: ['kalendarz', ...DOMYSLNY.gora], dol: DOMYSLNY.dol, ukryte: ['kalendarz'] }));
  assert.ok(u.gora.includes('kalendarz') && u.ukryte.includes('kalendarz'));
  assert.equal(zmieniony(u), false); // tu tej ikony nie ma, więc nie ma czego przywracać
});

test('miejsce spoza układu staje na końcu, nie ginie', () => {
  assert.deepEqual(ulozMiejsca([{ id: 'nowe' }, { id: 'pliki' }, { id: 'zlecenia' }], DOMYSLNY.gora).map((m) => m.id), ['zlecenia', 'pliki', 'nowe']);
});

test('niskie okno: najpierw schodzą najmniej potrzebne, od końca', () => {
  const ikony = [
    { id: 'zlecenia', waga: 0 },
    { id: 'pliki', waga: 0 },
    { id: 'slack', waga: 0 },
    { id: 'telegram', waga: 3 },
    { id: 'discord', waga: 3 },
    { id: 'telefon', waga: 2 },
  ];
  assert.equal(zmiesc(ikony, 9).length, 6);
  assert.deepEqual(zmiesc(ikony, 5), ['zlecenia', 'pliki', 'slack', 'telegram', 'telefon']);
  assert.deepEqual(zmiesc(ikony, 3), ['zlecenia', 'pliki', 'slack']);
  assert.deepEqual(zmiesc(ikony, 1), ['zlecenia']);
  assert.deepEqual(zmiesc(ikony, -2), []);
});
