import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { JEZYKI, slownikNaWindows } from '../src/i18n/index.ts';
import { en } from '../src/i18n/en/index.ts';
import { pl } from '../src/i18n/pl/index.ts';
import { naWindows as naWindowsEn } from '../src/i18n/en/naWindows.ts';
import { naWindows as naWindowsPl } from '../src/i18n/pl/naWindows.ts';
import { jestMac, jestWindows, maKlawiszCmd } from '../src/ui/system.ts';

const SLOWNIKI = { pl, en };
const WINDOWS = { userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/142.0 Electron/39.0', platform: 'Win32' };
const MAC = { userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/142.0', platform: 'MacIntel' };
const LINUX = { userAgent: 'Mozilla/5.0 (X11; Linux x86_64) Chrome/142.0', platform: 'Linux x86_64' };

/** Wszystkie zdania słownika z drogą do nich; funkcje dostają przykładowe wartości. */
function zdania(w: unknown, droga = ''): [string, string][] {
  if (typeof w === 'string') return [[droga, w]];
  if (typeof w === 'function') {
    try {
      const x = (w as (...a: unknown[]) => unknown)('1', '2', '3', '4');
      return typeof x === 'string' ? [[droga, x]] : [];
    } catch {
      return [];
    }
  }
  if (!w || typeof w !== 'object') return [];
  return Object.entries(w).flatMap(([k, v]) => zdania(v, droga ? `${droga}.${k}` : k));
}
const zMaca = /\bMac\b|\bMaca\b|\bMacu\b|macOS|Finder|⌘|\/Users\/|Ustawienia(ch)? systemow|System Settings|pasku menu|menu bar/;
/** Tu nazwa Maca jest potrzebna: wybór wersji aplikacji, wybór komputera na własny serwer i zgody, które pokazuje tylko Mac. */
const oWersjach = /^(start\.|serwer\.wybor\.komputerTylkoMac$|kreator\.lokalnie\.|polaczKonto\.maca$|wlasnySerwer\.|dostepMaca\.|ustawienia\.nav\.pozycje\.dostep\.)/;

test('system okna rozpoznajemy po przeglądarce, a bez niej nic nie pęka', () => {
  assert.deepEqual([jestWindows(WINDOWS), jestMac(WINDOWS), maKlawiszCmd(WINDOWS)], [true, false, false]);
  assert.deepEqual([jestWindows(MAC), jestMac(MAC), maKlawiszCmd(MAC)], [false, true, true]);
  assert.deepEqual([jestWindows(LINUX), jestMac(LINUX), maKlawiszCmd(LINUX)], [false, false, false]);
  assert.deepEqual([jestWindows(undefined), jestMac(undefined), maKlawiszCmd(undefined)], [false, false, false]);
});

test('na Windowsie nie ma zdań o Macu, po polsku i po angielsku', () => {
  for (const j of JEZYKI) {
    const zle = zdania(slownikNaWindows(j)).filter(([d, z]) => zMaca.test(z) && !oWersjach.test(d));
    assert.deepEqual(zle, [], j);
  }
});

test('zdania dla Windowsa podmieniają istniejące miejsca, a reszta i słownik Maca zostają', () => {
  const pary = { pl: naWindowsPl, en: naWindowsEn };
  assert.deepEqual(zdania(naWindowsPl).map(([d]) => d), zdania(naWindowsEn).map(([d]) => d));
  for (const j of JEZYKI) {
    const mac = new Map(zdania(SLOWNIKI[j]));
    const win = new Map(zdania(slownikNaWindows(j)));
    assert.deepEqual([...win.keys()], [...mac.keys()], 'te same klucze');
    const nadpisane = new Map(zdania(pary[j]));
    for (const [d, z] of win) assert.equal(z, nadpisane.get(d) ?? mac.get(d), d);
    for (const d of nadpisane.keys()) assert.notEqual(win.get(d), mac.get(d), d);
  }
  assert.equal(SLOWNIKI.pl.menuElementow.plik.pokaz, 'Pokaż w Finderze');
  assert.equal(slownikNaWindows('pl').menuElementow.plik.pokaz, 'Pokaż w Eksploratorze');
  assert.doesNotMatch(zdania(naWindowsEn).map(([, z]) => z).join(' '), /[ąćęłńóśźż]/i);
});

test('instalacja na Windowsie: kroki przez ostrzeżenie i nic o wyłączaniu ochrony systemu', () => {
  const tekst = (j: 'pl' | 'en') => zdania(SLOWNIKI[j].start.naWindows).map(([, z]) => z).join(' ');
  assert.match(tekst('pl'), /„Więcej informacji”, a potem „Uruchom mimo to”/);
  assert.match(tekst('en'), /“More info”, then “Run anyway”/);
  assert.match(tekst('pl'), /Zostaw ją włączoną/);
  assert.match(tekst('en'), /Leave it on/);
  assert.doesNotMatch(tekst('pl'), /wyłącz(?!on)|Defender/i);
  assert.doesNotMatch(tekst('en'), /turn (it )?off|disable|Defender/i);
});

test('wersja na Windows czeka na próbę: strona jej jeszcze nie proponuje', () => {
  const zrodlo = readFileSync(new URL('../src/onboarding/kamilLokalnie.tsx', import.meta.url), 'utf8');
  assert.match(zrodlo, /WINDOWS_GOTOWY = false;/);
});

test('okno na Windowsie samo bierze właściwe zdania i skróty, okno na Macu zostaje po staremu', () => {
  const wOknie = (n: object) =>
    execFileSync(
      process.execPath,
      [
        '--input-type=module',
        '-e',
        `Object.defineProperty(globalThis,'navigator',{value:${JSON.stringify({ ...n, language: 'pl-PL', languages: ['pl-PL'] })},configurable:true});
         globalThis.window=globalThis; globalThis.location={search:'',hostname:'127.0.0.1'}; globalThis.localStorage={getItem:()=>null,setItem(){}};
         const {T}=await import(${JSON.stringify(new URL('../src/i18n/index.ts', import.meta.url).href)});
         const {skrot}=await import(${JSON.stringify(new URL('../src/ui/klawiatura.ts', import.meta.url).href)});
         const {menuPliku}=await import(${JSON.stringify(new URL('../src/app/menuElementow.ts', import.meta.url).href)});
         console.log(JSON.stringify([T.menuElementow.plik.pokaz, menuPliku({nazwa:'a.pdf'},{pokaz(){}}).find((p)=>p.id==='pokaz').nazwa, skrot('⇧','O')]));`,
      ],
      { encoding: 'utf8' },
    ).trim();
  assert.equal(wOknie(WINDOWS), '["Pokaż w Eksploratorze","Pokaż w Eksploratorze","Ctrl+Shift+O"]');
  assert.equal(wOknie(MAC), '["Pokaż w Finderze","Pokaż w Finderze","⌘⇧O"]');
  assert.match(wOknie(LINUX), /"Ctrl\+Shift\+O"/);
});
