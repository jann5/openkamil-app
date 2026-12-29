import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import {
  coZLinkiem,
  dopiszOdlaczona,
  etapBezPotwierdzenia,
  idPary,
  KOD_LIMIT,
  KOD_NIEZNANY_POKOJ,
  MAX_ODLACZONYCH,
  nastepnaPrzerwa,
  opisStanu,
  poZamknieciu,
  TEKST_ETAPU,
} from '../src/onboarding/telefonStan.ts';

test('pasek telefonu: łączę, połączono, komputer wyłączony, brak internetu', () => {
  assert.equal(opisStanu({ siec: 'laczy', komputer: 'nie-wiem', proby: 0 }).krotko, 'Łączę…');
  assert.equal(opisStanu({ siec: 'jest', komputer: 'nie-wiem', proby: 0 }).krotko, 'Łączę…');
  const ok = opisStanu({ siec: 'jest', komputer: 'online', proby: 0 });
  assert.deepEqual([ok.krotko, ok.klasa, ok.plany], ['Połączono', 'is-ok', false]);
  const off = opisStanu({ siec: 'jest', komputer: 'offline', proby: 0 });
  assert.deepEqual([off.krotko, off.klasa, off.plany], ['Komputer wyłączony', 'is-off', true]);
  const brak = opisStanu({ siec: 'brak', komputer: 'online', proby: 2 });
  assert.deepEqual([brak.krotko, brak.plany], ['Brak internetu', false]);
});

test('pokój, z którym komputer nigdy się nie połączył: mówimy, co włączyć, a nie „brak internetu”', () => {
  const o = opisStanu({ siec: 'jest', komputer: 'nieznany', proby: 1 });
  assert.equal(o.krotko, 'Komputer wyłączony');
  assert.match(o.dlugo, /aplikację OpenKamil/);
  assert.equal(o.plany, true);
});

test('długie łączenie: po kilku próbach mówimy, że trwa dłużej, ale dalej próbujemy sami', () => {
  assert.doesNotMatch(opisStanu({ siec: 'laczy', komputer: 'nie-wiem', proby: 1 }).dlugo, /dłużej/);
  assert.match(opisStanu({ siec: 'laczy', komputer: 'nie-wiem', proby: 3 }).dlugo, /dłużej niż zwykle/);
});

test('zamknięcie połączenia: w sieci to „łączę”, bez sieci „brak internetu”, przerwa rośnie do 30 s', () => {
  assert.deepEqual(poZamknieciu(1006, '', 2000, true), { siec: 'laczy', zaMs: 2000 });
  assert.deepEqual(poZamknieciu(1006, '', 2000, false), { siec: 'brak', zaMs: 2000 });
  assert.equal(nastepnaPrzerwa(1000), 2000);
  assert.equal(nastepnaPrzerwa(20_000), 30_000);
  assert.equal(nastepnaPrzerwa(30_000), 30_000);
  assert.equal(nastepnaPrzerwa(0), 2000);
});

test('kody przekaźnika: nieznany pokój i limit połączeń', () => {
  assert.deepEqual(poZamknieciu(KOD_NIEZNANY_POKOJ, '', 1000, true), { siec: 'jest', komputer: 'nieznany', zaMs: 5000 });
  assert.deepEqual(poZamknieciu(KOD_LIMIT, '90', 1000, true), { siec: 'laczy', zaMs: 90_000 });
  assert.equal(poZamknieciu(KOD_LIMIT, 'bzdura', 1000, true).zaMs, 60_000);
  assert.equal(poZamknieciu(KOD_LIMIT, '99999', 1000, true).zaMs, 60_000);
});

test('zlecenie bez potwierdzenia: tekst w wątku pasuje do stanu, w rozmowie nie ma zachęty do serwera', () => {
  assert.equal(etapBezPotwierdzenia({ siec: 'brak', komputer: 'online', proby: 0 }), 'brak-sieci');
  assert.equal(etapBezPotwierdzenia({ siec: 'jest', komputer: 'offline', proby: 0 }), 'offline');
  assert.equal(etapBezPotwierdzenia({ siec: 'jest', komputer: 'nieznany', proby: 0 }), 'offline');
  assert.equal(etapBezPotwierdzenia({ siec: 'laczy', komputer: 'nie-wiem', proby: 0 }), 'laczy');
  assert.equal(etapBezPotwierdzenia({ siec: 'jest', komputer: 'online', proby: 0 }), 'laczy');
  assert.doesNotMatch(TEKST_ETAPU.offline, /serwer|\]\(/);
});

test('odłączona para: ląduje na początku listy, bez dubli, lista ma limit', () => {
  assert.deepEqual(dopiszOdlaczona([], 'a.b'), ['a.b']);
  assert.deepEqual(dopiszOdlaczona(['x.y', 'a.b'], 'a.b'), ['a.b', 'x.y']);
  const dluga = Array.from({ length: 30 }, (_, i) => `p${i}.u`);
  assert.equal(dopiszOdlaczona(dluga, 'nowa.u').length, MAX_ODLACZONYCH);
  assert.equal(dopiszOdlaczona(dluga, 'nowa.u')[0], 'nowa.u');
  assert.equal(idPary({ pokoj: 'p', urz: 'u' }), 'p.u');
});

test('stary link #para= pyta, zanim przełączy sparowany telefon na inny komputer', () => {
  const nowa = { pokoj: 'mini', urz: 'u1' };
  const t = { mam: null, odlaczone: [], ikonaIos: false };
  assert.equal(coZLinkiem(nowa, t), 'przyjmij', 'telefon bez pary paruje się jak dotąd');
  assert.equal(coZLinkiem(nowa, { ...t, mam: { pokoj: 'mini' } }), 'przyjmij', 'nowy kod z tego samego komputera');
  assert.equal(coZLinkiem(nowa, { ...t, mam: { pokoj: 'macbook' } }), 'pytaj');
  assert.equal(coZLinkiem(nowa, { mam: { pokoj: 'macbook' }, odlaczone: ['mini.u1'], ikonaIos: false }), 'stary');
  assert.equal(coZLinkiem(nowa, { ...t, mam: { pokoj: 'macbook' }, ikonaIos: true }), 'stary', 'stała ikona nie pyta przy każdym otwarciu');
  assert.equal(coZLinkiem(nowa, { ...t, ikonaIos: true }), 'przyjmij', 'świeża ikona bez pary nadal się łączy');
});

test('pytanie stoi przed konfiguracją i nie zależy od wyłącznika konta', () => {
  const main = readFileSync(new URL('../src/main.tsx', import.meta.url), 'utf8');
  assert.match(main, /const zmianaKomputera = !wOknie\(\) && innyKomputerWLinku\(\);/);
  assert.match(main, /zmianaKomputera \? <ZmianaZLinku \/> :.*<Konfiguracja \/>/);
});
