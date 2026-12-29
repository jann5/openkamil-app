/* Zdanie „Ustawienia › X” ma prowadzić na ekran, który naprawdę jest w menu. Sprawdzamy wszystkie teksty: serwera,
   aplikacji i programu na komputer. Zmiana nazwy w menu bez poprawienia zdań wywala ten test. */
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { sep } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { en } from '../src/i18n/en/index.ts';
import { pl } from '../src/i18n/pl/index.ts';

const REPO = fileURLToPath(new URL('../../../', import.meta.url));
const GDZIE: [katalog: string, pliki: RegExp, wGlab: boolean][] = [
  ['src/openkamil', /\.(py|html|js)$/, true],
  ['web/aplikacja/src', /\.tsx?$/, true],
  ['desktop', /\.js(on)?$/, false],
];
const DROGA = /(?<!System |Windows )(Ustawie\p{L}+|Settings|Wiedz(?:a|y|ę|ą|ie)|Knowledge)\s*[›→]\s*/gu;
/** Ekrany cudzych stron, do których też odsyłamy. */
const OBCE = ['Developer settings'];
/** Działy ustawień samego Windowsa. „Aplikacji” i „Kont” tu nie ma, bo mylą się z ekranami Kamila: przy nich trzeba
    napisać wprost „Ustawienia Windows › Aplikacje”, „Windows Settings › Apps”. */
const WINDOWS = {
  U: ['System', 'Bluetooth i urządzenia', 'Sieć', 'Sieć i internet', 'Sieć i Internet', 'Personalizacja', 'Czas i język', 'Ułatwienia dostępu', 'Prywatność i zabezpieczenia', 'Windows Update'],
  S: ['System', 'Bluetooth & devices', 'Network & internet', 'Personalization', 'Time & language', 'Accessibility', 'Privacy & security', 'Windows Update'],
  W: [],
  K: [],
};

const nazwy = (s: Record<string, { nazwa: string }>) => Object.values(s).map((x) => x.nazwa);
const MENU = {
  U: nazwy(pl.ustawienia.nav.pozycje),
  S: nazwy(en.ustawienia.nav.pozycje),
  W: nazwy(pl.wiedzaKamila.sekcja.strony),
  K: nazwy(en.wiedzaKamila.sekcja.strony),
};

/** Drogi z tekstu, których nie ma w menu. */
function zle(tekst: string): string[] {
  const wynik: string[] = [];
  for (const m of tekst.matchAll(DROGA)) {
    const dalej = tekst.slice(m.index + m[0].length);
    if (/^[{$<…'"`]/.test(dalej)) continue; // nazwa wstawiana w trakcie działania
    const dzial = m[1][0] as keyof typeof MENU;
    const jest = [...MENU[dzial], ...WINDOWS[dzial], ...OBCE].some((n) => dalej.startsWith(n) && !/^(?:[\p{L}\p{N}]| AI)/u.test(dalej.slice(n.length)));
    if (!jest) wynik.push(tekst.slice(m.index, m.index + 60).split('\n')[0]);
  }
  return wynik;
}

test('każde „Ustawienia › …” i „Wiedza › …” w tekstach to prawdziwa pozycja menu', () => {
  const bledne: string[] = [];
  let plikow = 0;
  for (const [katalog, pliki, wGlab] of GDZIE)
    for (const p of readdirSync(REPO + katalog, { recursive: wGlab }) as string[]) {
      if (!pliki.test(p)) continue;
      plikow++;
      for (const z of zle(readFileSync(`${REPO}${katalog}/${p}`, 'utf8'))) bledne.push(`${katalog}/${p.split(sep).join('/')}: ${z}`);
    }
  assert.ok(plikow > 200, `za mało plików: ${plikow}`);
  assert.deepEqual(bledne, []);
});

test('zła nazwa i zły dział są wyłapywane', () => {
  assert.equal(zle('Otwórz Ustawienia → Konto AI.').length, 1);
  assert.equal(zle('Otwórz Ustawienia › Pamięć.').length, 1);
  assert.equal(zle('Open Settings › Apps, then retry.').length, 1);
  assert.deepEqual(zle('Otwórz Ustawienia › Aplikacje i poczta i podłącz skrzynkę. Open Knowledge › Memory.'), []);
});

test('ustawienia samego Windowsa to nie ekrany Kamila', () => {
  assert.deepEqual(zle('Ustawienia › System › Powiadomienia. (Ustawienia → Sieć → Serwer proxy) Settings › Network & internet › Proxy.'), []);
  assert.deepEqual(zle('Ustawienia Windows › Aplikacje › Autostart. Windows Settings › Apps › Startup.'), []);
  // Bez dopisku o Windowsie to nadal zła nazwa ekranu Kamila, a „Wiedza” działów Windowsa nie ma.
  assert.equal(zle('Ustawienia › Aplikacje › Autostart. Settings › Apps › Startup. Ustawienia › Systemowe. Wiedza › System.').length, 4);
  for (const d of ['U', 'S'] as const) assert.deepEqual(WINDOWS[d].filter((n) => MENU[d].includes(n)), []);
});
