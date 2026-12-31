import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { bezZnacznikow } from '../src/app/drobiazgi.ts';

const zrodlo = (sciezka: string) => readFileSync(new URL(sciezka, import.meta.url), 'utf8');

test('„Kopiuj” daje czysty tekst szkicu, bez gwiazdek i znaczników', () => {
  const szkic = '**Temat:** Oferta dla `Hurtowni`\n\n* pierwsza rzecz\n## Podpis\nZobacz [cennik](https://example.com/c).';
  assert.equal(bezZnacznikow(szkic), 'Temat: Oferta dla Hurtowni\n\n- pierwsza rzecz\nPodpis\nZobacz cennik (https://example.com/c).');
});

test('odpowiedź Kamila w aplikacji idzie przez TekstKamila, nie jako surowy tekst z gwiazdkami', () => {
  const app = zrodlo('../src/app/Aplikacja.tsx');
  assert.match(app, /<TekstKamila tekst=\{projektyZTekstu\(m\.tekst\)\.tekst\} \/>/);
  assert.match(app, /<KopiujOdpowiedz>/);
  // Tekst od modelu nigdy jako HTML.
  assert.doesNotMatch(zrodlo('../src/ui/TekstKamila.tsx'), /dangerouslySetInnerHTML/);
});

test('kółko limitu ma liczbę w środku i pełny tor, więc nie wygląda jak ładowanie', () => {
  assert.match(zrodlo('../src/app/Aplikacja.tsx'), /className="ka-ring-nr"/);
  assert.doesNotMatch(zrodlo('../src/app/app.css'), /\.ka-ring[^{]*\{[^}]*animation/);
});

test('Teams przyjmuje zlecenia: można go dodać i nic nie mówi, że jeszcze nie działa', () => {
  assert.match(zrodlo('../src/onboarding/data.ts'), /export const TEAMS_GOTOWY = true;/);
  assert.match(zrodlo('../src/i18n/pl/odpowiedzi.ts'), /opisTeams: 'Wybór dotyczy zleceń z Teams\.'/);
  assert.match(zrodlo('../src/i18n/en/odpowiedzi.ts'), /opisTeams: 'This applies to tasks from Teams\.'/);
  // W Teams aplikacja nazywa się „Kamil”, więc nikt nie ma tam szukać „OpenKamil”.
  for (const j of ['pl', 'en']) assert.doesNotMatch(zrodlo(`../src/i18n/${j}/komunikatory.ts`), /(wybierz|choose|Dodaj aplikację|Add the) OpenKamil/);
});

test('po wyłączeniu Teams aplikacja pokazuje „wkrótce”', () => {
  assert.match(zrodlo('../src/app/Komunikatory.tsx'), /opis=\{t\.teams\.wkrotce\}/);
  assert.match(zrodlo('../src/i18n/pl/komunikatory.ts'), /wkrotce: 'Teams wkrótce\.'/);
  assert.match(zrodlo('../src/i18n/en/komunikatory.ts'), /wkrotce: 'Teams is coming soon\.'/);
});

test('okno zapisu pliku od Kamila ma zwykły tytuł i nazwę pliku, nie adres', () => {
  const main = zrodlo('../../../desktop/main.js');
  assert.match(main, /setSaveDialogOptions\(\{\s*title: T\(\)\.pliki\.zapiszOdKamila/);
  const teksty = zrodlo('../../../desktop/teksty-aplikacji.js');
  assert.match(teksty, /zapiszOdKamila: 'Zapisz plik od Kamila'/);
  assert.match(teksty, /zapiszOdKamila: '[^']*Kamil[^']*'[\s\S]*zapiszOdKamila: 'Save/);
  assert.match(main, /defaultPath: path\.join\(app\.getPath\('downloads'\), item\.getFilename\(\)\)/);
});
