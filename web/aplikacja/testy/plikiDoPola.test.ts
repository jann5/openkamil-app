import assert from 'node:assert/strict';
import { test } from 'node:test';
import { nazwaWklejonego, plikiZPrzeniesienia, plikiZZewnatrz, wklejonePliki, zNowymi } from '../src/app/plikiDoPola.ts';

const png = { name: 'image.png', type: 'image/png' };

test('wklejenie: zrzut i plik z Findera to pliki, komórki z Excela i zwykły tekst to tekst', () => {
  assert.equal(wklejonePliki([png], ''), true);
  assert.equal(wklejonePliki([png], 'Nazwa\tKwota\nA\t10'), false);
  assert.equal(wklejonePliki([{ name: 'umowa.pdf', type: 'application/pdf' }], 'umowa.pdf'), true);
  assert.equal(wklejonePliki([png], 'image.png'), true);
  assert.equal(wklejonePliki([], 'zwykły tekst'), false);
});

test('wklejony obrazek dostaje nazwę z datą, a plik zostaje przy swojej', () => {
  const d = new Date(2026, 11, 22, 9, 5, 7);
  assert.equal(nazwaWklejonego('image.png', 'Wklejony obraz', d), 'Wklejony obraz 2026-12-22 09.05.07.png');
  assert.equal(nazwaWklejonego('umowa.pdf', 'Wklejony obraz', d), 'umowa.pdf');
});

type W = { name: string; isDirectory: boolean; file?: (ok: (f: File) => void) => void; createReader?: () => { readEntries: (ok: (w: W[]) => void) => void } };
const plik = (name: string): W => ({ name, isDirectory: false, file: (ok) => ok(new File(['x'], name)) });
const folder = (name: string, dzieci: W[]): W => ({
  name,
  isDirectory: true,
  createReader: () => {
    let od = 0;
    return { readEntries: (ok) => ok(dzieci.slice(od, (od += 100))) };
  },
});
const dt = (w: W[]) =>
  ({ files: w.map((x) => new File([''], x.name)), items: w.map((x) => ({ kind: 'file', webkitGetAsEntry: () => x })) }) as unknown as DataTransfer;

test('upuszczony folder daje pliki ze środka, także z podfolderów, bez plików systemu', async () => {
  const l = await plikiZPrzeniesienia(dt([folder('Faktury', [plik('b 10.pdf'), plik('b 2.pdf'), plik('.DS_Store'), plik('~$umowa.docx'), folder('Grudzień', [plik('c.xlsx')])]), plik('luzem.txt')]), 30);
  assert.deepEqual(l.map((f) => f.name), ['b 2.pdf', 'b 10.pdf', 'c.xlsx', 'luzem.txt']);
});

test('wielki folder: najwyżej jeden plik ponad limit, żeby było wiadomo, że coś się nie zmieściło', async () => {
  const l = await plikiZPrzeniesienia(dt([folder('Zdjęcia', Array.from({ length: 250 }, (_, i) => plik(`${i}.jpg`)))]), 30);
  assert.equal(l.length, 31);
});

test('dokładanie do listy: ta sama nazwa podmienia plik na nowy, a kolejność zostaje', () => {
  const p = (name: string, wersja: number) => ({ name, wersja });
  assert.deepEqual(zNowymi([p('wzór.docx', 1), p('cennik.xlsx', 1)], [p('wzór.docx', 2), p('lista.csv', 1)]), [p('wzór.docx', 2), p('cennik.xlsx', 1), p('lista.csv', 1)]);
  assert.deepEqual(zNowymi([], []), []);
});

test('pliki podane przez aplikację wchodzą do pola, a o reszcie mówi jedno zdanie', async () => {
  const dane = new TextEncoder().encode('abc');
  const w = plikiZZewnatrz({ pliki: [{ nazwa: 'umowa.pdf', dane }], nieWeszly: ['film.mov'], pusto: false });
  assert.deepEqual([w.pliki[0].name, await w.pliki[0].text()], ['umowa.pdf', 'abc']);
  assert.equal(w.uwaga, 'Nie udało się dołączyć: film.mov. Dodaj ten plik przez „+” › „Dodaj pliki”.');
  assert.match(plikiZZewnatrz({ pliki: [], nieWeszly: ['a', 'b', 'c', 'd', 'e'], pusto: false }).uwaga!, /: a, b, c i jeszcze 2\. Dodaj te pliki/);
  assert.equal(plikiZZewnatrz({ pliki: [], nieWeszly: [], pusto: true }).uwaga, 'W tym folderze nie ma plików.');
  assert.equal(plikiZZewnatrz({ pliki: [], nieWeszly: [], pusto: false }).uwaga, null);
});
