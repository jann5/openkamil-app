import assert from 'node:assert/strict';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, sep } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { kamilNaSerwerze, kamilNaWlasnym, slownik, slownikNaSerwerze, wybierzJezyk } from '../src/i18n/index.ts';
import { naSerwerze as serwerEn } from '../src/i18n/en/naSerwerze.ts';
import { naSerwerze as serwerPl } from '../src/i18n/pl/naSerwerze.ts';
import { naWlasnym as wlasnyEn } from '../src/i18n/en/naWlasnym.ts';
import { naWlasnym as wlasnyPl } from '../src/i18n/pl/naWlasnym.ts';

test('język: ?lang ze strony, potem wybór z Ustawień, potem system; polski tylko dla polskiego systemu', () => {
  const j = (szukaj: string, zapisany: string | null, ...systemowe: string[]) => wybierzJezyk({ szukaj, zapisany, systemowe });
  assert.equal(j('?lang=en', 'pl', 'pl-PL'), 'en');
  assert.equal(j('?lang=pl', 'en', 'en-US'), 'pl');
  assert.equal(j('?lang=xx', 'en', 'pl-PL'), 'en');
  assert.equal(j('', 'pl', 'en-US'), 'pl');
  assert.equal(j('', null, 'pl-PL'), 'pl');
  assert.equal(j('', null, 'de-DE', 'pl'), 'pl');
  assert.equal(j('', null, 'en-GB'), 'en');
  assert.equal(j('', null, 'de-DE'), 'en');
  assert.equal(j('', null), 'en');
});

/** Kształt słownika: te same klucze, te same typy, funkcje z tą samą liczbą argumentów. */
function porownaj(a: unknown, b: unknown, sciezka: string, bledy: string[]) {
  if (typeof a !== typeof b || Array.isArray(a) !== Array.isArray(b)) {
    bledy.push(`${sciezka}: inny typ`);
    return;
  }
  if (typeof a === 'function' && (a as (...x: unknown[]) => unknown).length !== (b as (...x: unknown[]) => unknown).length)
    bledy.push(`${sciezka}: inna liczba argumentów`);
  if (typeof a === 'string' && (!a.trim() || !(b as string).trim())) bledy.push(`${sciezka}: pusty tekst`);
  if (a && typeof a === 'object' && !Array.isArray(a)) {
    const ka = Object.keys(a).sort();
    const kb = Object.keys(b as object).sort();
    for (const k of ka) if (!kb.includes(k)) bledy.push(`${sciezka}.${k}: brak po angielsku`);
    for (const k of kb) if (!ka.includes(k)) bledy.push(`${sciezka}.${k}: brak po polsku`);
    for (const k of ka) if (kb.includes(k)) porownaj((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k], `${sciezka}.${k}`, bledy);
  }
}

test('słowniki pl i en mają ten sam kształt i nie mają pustych tekstów', () => {
  const bledy: string[] = [];
  porownaj(slownik('pl'), slownik('en'), 'T', bledy);
  assert.deepEqual(bledy, []);
});

/** Wszystkie teksty słownika (funkcje wywołane z przykładowymi argumentami). */
function teksty(w: unknown, sciezka = 'T'): [string, string][] {
  if (typeof w === 'string') return [[sciezka, w]];
  if (typeof w === 'function') {
    const f = w as (...x: unknown[]) => unknown;
    try {
      return teksty(f(...Array.from({ length: f.length }, () => 2)), `${sciezka}()`);
    } catch {
      return [];
    }
  }
  if (w && typeof w === 'object') return Object.entries(w).flatMap(([k, v]) => teksty(v, `${sciezka}.${k}`));
  return [];
}

const POLSKIE = /[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]/;
// Polskie nazwy własne, które zostają w angielskiej wersji (osoby i firmy z danych pokazowych dopisuj tutaj).
const NAZWY_WLASNE = /Dysk Google|Kraków|Łódź|Gdańsk|Poznań|Wrocław|Śląsk|Jędrzej|Michał|Łukasz|Paweł|Wojciech|Gałązka|Wiśniewski|Zieliński/g;

test('polski słownik nie zgaduje płci („obiecał(a)”, „kliknąłeś”)', () => {
  // Pola „…Polecenie” idą do Kamila, a o nim piszemy „zrobiłeś”.
  const zle = teksty(slownik('pl')).filter(([k, t]) => !k.endsWith('Polecenie') && /ł\(a\)|(łeś|łaś|łbyś|łabyś)(?![a-ząćęłńóśźż])/i.test(t));
  assert.deepEqual(zle, []);
});

test('angielski słownik nie ma polskich liter (poza nazwami własnymi)', () => {
  const zle = teksty(slownik('en')).filter(([, t]) => POLSKIE.test(t.replace(NAZWY_WLASNE, '')));
  assert.deepEqual(zle.map(([s, t]) => `${s}: ${t}`), []);
});

test('Kamil na serwerze: żadne ze zdań zastępczych nie odsyła do aplikacji na komputerze', () => {
  const bledy: string[] = [];
  porownaj(serwerPl, serwerEn, 'naSerwerze', bledy);
  assert.deepEqual(bledy, []);
  const zle = [...teksty(serwerPl), ...teksty(serwerEn)].filter(([k, t]) => !k.endsWith('uspionyKomputer') && /komputer|computer|telefonie nie|kod QR|QR code/i.test(t));
  assert.deepEqual(zle, []);
  assert.deepEqual(teksty(serwerEn).filter(([, t]) => POLSKIE.test(t)), []);
  // Nakładka zmienia tylko wskazane zdania, reszta słownika zostaje i ma ten sam kształt.
  for (const j of ['pl', 'en'] as const) {
    const roznice: string[] = [];
    porownaj(slownik(j), slownikNaSerwerze(j), j, roznice);
    assert.deepEqual(roznice, []);
    assert.notEqual(slownikNaSerwerze(j).telefon.laczyZlecenie, slownik(j).telefon.laczyZlecenie);
    assert.equal(slownikNaSerwerze(j).telefon.kopiujLink, slownik(j).telefon.kopiujLink);
  }
});

test('własny serwer: żadne zdanie nie odsyła do serwera, który prowadzimy my', () => {
  const bledy: string[] = [];
  porownaj(wlasnyPl, wlasnyEn, 'naWlasnym', bledy);
  assert.deepEqual(bledy, []);
  assert.deepEqual(teksty(wlasnyEn).filter(([, t]) => POLSKIE.test(t)), []);
  for (const j of ['pl', 'en'] as const) {
    const roznice: string[] = [];
    porownaj(slownik(j), slownikNaSerwerze(j, true), j, roznice);
    assert.deepEqual(roznice, []);
    // Zdania z nakładki „na serwerze”, których nakładka „na własnym” nie zastąpiła, nie mówią o panelu ani o nas.
    const klucze = new Set(teksty(j === 'pl' ? serwerPl : serwerEn).map(([k]) => k.replace(/^[^.]*\./, '')));
    const zle = teksty(slownikNaSerwerze(j, true)).filter(([k, t]) => klucze.has(k.replace(/^[^.]*\./, '')) && /[„“]Twój serwer|[„“]Your server|napisz do nas|write to us|w UE\b|in the EU/i.test(t));
    assert.deepEqual(zle, []);
  }
});

test('Telegram i Discord na serwerze: ekran podłączania i problemy nie mówią o „tym komputerze”', () => {
  for (const j of ['pl', 'en'] as const) {
    const { telegram, discord, problem } = slownikNaSerwerze(j).komunikatory;
    const zle = [telegram, discord, problem].flatMap((c) => teksty(c)).filter(([, t]) => /komputer|computer/i.test(t));
    assert.deepEqual(zle, []);
  }
});

test('zdania o serwerze tylko w przeglądarce, która rozmawia teraz z serwerem', () => {
  const z = (serwer: unknown, para: unknown) => kamilNaSerwerze({ getItem: (k) => (k === 'ok-serwer-para' ? JSON.stringify(serwer) : k === 'ok-telefon-para' ? JSON.stringify(para) : null) });
  assert.equal(z({ id: 1, pokoj: 'a' }, { pokoj: 'a' }), true);
  assert.equal(z({ id: 1, pokoj: 'a' }, { pokoj: 'b' }), false); // telefon zeskanował potem kod z komputera
  assert.equal(z({ id: 1, pokoj: 'a' }, null), false);
  assert.equal(z(null, { pokoj: 'a' }), false);
  assert.equal(kamilNaSerwerze({ getItem: () => '{zepsute' }), false);
  const w = (serwer: unknown) => kamilNaWlasnym({ getItem: (k) => JSON.stringify(k === 'ok-serwer-para' ? serwer : { pokoj: 'a' }) });
  assert.equal(w({ id: 0, pokoj: 'a', wlasny: true }), true);
  assert.equal(w({ id: 1, pokoj: 'a' }), false);
  assert.equal(w({ id: 0, pokoj: 'b', wlasny: true }), false);
});

function pliki(katalog: string): string[] {
  return readdirSync(katalog).flatMap((n) => {
    const p = join(katalog, n);
    return statSync(p).isDirectory() ? pliki(p) : /\.tsx?$/.test(n) ? [p] : [];
  });
}

/** Kod bez komentarzy (żeby polskie komentarze nie liczyły się jako teksty dla człowieka). */
const zostawLinie = (blok: string) => blok.replace(/[^\n]/g, '');
const bezKomentarzy = (kod: string) =>
  kod.replace(/\/\*[\s\S]*?\*\//g, zostawLinie).replace(/(^|[^:'"`\\])\/\/.*$/gm, '$1');

test('poza słownikami nie ma tekstów po polsku wpisanych na sztywno', () => {
  const src = fileURLToPath(new URL('../src/', import.meta.url));
  const zle: string[] = [];
  for (const p of pliki(src)) {
    const nazwa = p.slice(src.length).split(sep).join('/'); // na Windowsie ścieżki mają „\”
    if (nazwa.startsWith('i18n/')) continue;
    // Linia z komentarzem „i18n-pomin: powód” to nie tekst dla człowieka (np. wzorzec na polską odpowiedź serwera).
    const surowe = readFileSync(p, 'utf8').split('\n');
    const pomin = new Set(surowe.flatMap((l, i) => (l.includes('i18n-pomin:') ? [i, i + 1] : [])));
    bezKomentarzy(surowe.join('\n'))
      .split('\n')
      .forEach((l, i) => {
        if (POLSKIE.test(l) && !pomin.has(i)) zle.push(`${nazwa}:${i + 1}: ${l.trim().slice(0, 100)}`);
      });
  }
  assert.deepEqual(zle, []);
});
