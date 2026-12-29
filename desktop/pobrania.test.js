'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { EventEmitter } = require('node:events');
const p = require('./pobrania');

const katalog = () => fs.mkdtempSync(path.join(os.tmpdir(), 'pobrania-test-'));

/** Udawany DownloadItem Electrona: zapisuje bajty pod ścieżką z setSavePath, gdy test woła `skoncz`. */
function plik({ nazwa = 'faktura.pdf', typ = 'application/pdf', adres = 'https://firma.pl/f.pdf', rozmiar = 3 } = {}) {
  const e = new EventEmitter();
  let sciezka = '';
  let odebrano = 0;
  Object.assign(e, {
    anulowane: false,
    getFilename: () => nazwa,
    getMimeType: () => typ,
    getURL: () => adres,
    getTotalBytes: () => rozmiar,
    getReceivedBytes: () => odebrano,
    setSavePath: (s) => {
      sciezka = s;
    },
    sciezka: () => sciezka,
    isPaused: () => false,
    resume: () => {},
    cancel: () => {
      e.anulowane = true;
      e.emit('done', {}, 'cancelled');
    },
    skoncz: (dane = Buffer.from('abc')) => {
      odebrano = dane.length;
      fs.writeFileSync(sciezka, dane);
      e.emit('updated');
      e.emit('done', {}, 'completed');
    },
  });
  return e;
}

test('pobranie rusza bez pytania i kończy się notatką z pełną ścieżką', () => {
  const k = katalog();
  const m = p.utworz({ katalog: k, zegary: false });
  const it = plik();
  m.przyjmij(it, 'k1', 'https://firma.pl/faktury');
  assert.strictEqual(it.anulowane, false);
  assert.deepStrictEqual(m.trwajace('k1').map((d) => d.nazwa), ['faktura.pdf']);
  it.skoncz();
  const [n] = m.notatki();
  assert.strictEqual(n.stan, 'zapisano');
  assert.strictEqual(n.plik, path.join(k, 'faktura.pdf'));
  assert.strictEqual(n.strona, 'firma.pl');
  assert.strictEqual(fs.readFileSync(n.plik, 'utf8'), 'abc');
  assert.deepStrictEqual(m.notatki(), [], 'notatki zabiera się raz');
});

test('ta sama nazwa nie nadpisuje pliku, a blob bez nazwy dostaje rozszerzenie z typu', () => {
  const k = katalog();
  fs.writeFileSync(path.join(k, 'faktura.pdf'), 'stara');
  const m = p.utworz({ katalog: k, zegary: false });
  const a = plik();
  m.przyjmij(a, 'k1', 'https://firma.pl/');
  a.skoncz();
  const b = plik({ nazwa: 'download', typ: 'application/pdf', adres: 'blob:https://firma.pl/x' });
  m.przyjmij(b, 'k1', 'https://firma.pl/');
  b.skoncz();
  const [n1, n2] = m.notatki();
  assert.strictEqual(path.basename(n1.plik), 'faktura (1).pdf');
  assert.strictEqual(path.basename(n2.plik), 'download.pdf');
  assert.strictEqual(fs.readFileSync(path.join(k, 'faktura.pdf'), 'utf8'), 'stara');
});

test('za duży plik i zbyt wiele naraz: odrzucone z powodem i drogą dalej', () => {
  const m = p.utworz({ katalog: katalog(), zegary: false });
  const duzy = plik({ rozmiar: p.NAJWIEKSZY + 1 });
  m.przyjmij(duzy, 'k1', 'https://firma.pl/');
  assert.ok(duzy.anulowane);
  const trwajace = Array.from({ length: p.NAJWIECEJ_NARAZ }, () => plik());
  for (const it of trwajace) m.przyjmij(it, 'k1', 'https://firma.pl/');
  const nadmiar = plik();
  m.przyjmij(nadmiar, 'k1', 'https://firma.pl/');
  const [n1, n2] = m.notatki();
  assert.strictEqual(n1.stan, 'odrzucono');
  assert.match(n1.powod, /większy niż 2,0 GB/);
  assert.strictEqual(n2.stan, 'odrzucono');
  assert.match(n2.powod, /poczekaj/);
});

test('strona zapisująca plik za plikiem: po limicie na minutę odrzucone, po minucie znowu działa', () => {
  let t = 1000;
  const m = p.utworz({ katalog: katalog(), teraz: () => t, zegary: false });
  for (let i = 0; i < p.NA_MINUTE; i += 1) {
    const it = plik({ nazwa: `p${i}.pdf` });
    m.przyjmij(it, 'k1', 'https://firma.pl/');
    it.skoncz();
  }
  m.notatki();
  const nadmiar = plik();
  m.przyjmij(nadmiar, 'k1', 'https://firma.pl/');
  assert.ok(nadmiar.anulowane);
  assert.match(m.notatki()[0].powod, /w minutę/);
  t += 61000;
  const znowu = plik();
  m.przyjmij(znowu, 'k1', 'https://firma.pl/');
  assert.strictEqual(znowu.anulowane, false);
});

test('pobranie na zamówienie (przegladarka_pobierz) idzie prosto do pliku zlecenia, bez notatki', () => {
  const k = katalog();
  const cel = path.join(k, '.pobieranie-1');
  const wyniki = [];
  const m = p.utworz({ katalog: path.join(k, 'Kamil'), zegary: false });
  const it = plik({ nazwa: 'raport.csv', typ: 'text/csv' });
  const zam = { cel, maks: 10, gotowe: (w) => wyniki.push(w) };
  m.przyjmij(it, 'k1', 'https://firma.pl/', zam);
  assert.strictEqual(it.sciezka(), cel);
  it.skoncz();
  assert.deepStrictEqual(wyniki, [{ stan: 'zapisano', nazwa: 'raport.csv', typ: 'text/csv', rozmiar: '1 KB' }]);
  assert.deepStrictEqual(m.notatki(), []);
  const zaDuzy = plik({ rozmiar: 11 });
  m.przyjmij(zaDuzy, 'k1', 'https://firma.pl/', { cel, maks: 10, gotowe: (w) => wyniki.push(w) });
  assert.strictEqual(wyniki[1].stan, 'odrzucono');
  assert.ok(zaDuzy.anulowane);
});

test('zawieszone pobranie przerwane po 5 minutach bez postępu', () => {
  let t = 0;
  const k = katalog();
  const m = p.utworz({ katalog: k, teraz: () => t, zegary: false });
  const it = plik();
  m.przyjmij(it, 'k1', 'https://firma.pl/');
  fs.writeFileSync(it.sciezka(), 'po');
  t += 5 * 60 * 1000 + 1;
  m.pilnuj();
  const [n] = m.notatki();
  assert.strictEqual(n.stan, 'przerwano');
  assert.match(n.powod, /brak postępu/);
});

test('wydruk strony zapisuje się jako PDF z notatką', () => {
  const k = katalog();
  const m = p.utworz({ katalog: k, zegary: false });
  const cel = m.zapiszWydruk('k1', 'https://bank.pl/potwierdzenie', 'Potwierdzenie: przelew/123', Buffer.from('%PDF'));
  assert.strictEqual(path.dirname(cel), k);
  assert.ok(cel.endsWith('.pdf'));
  assert.ok(!path.basename(cel).includes('/'));
  const [n] = m.notatki();
  assert.strictEqual(n.stan, 'wydruk');
  assert.strictEqual(n.strona, 'bank.pl');
});

test('bezpiecznaNazwa: bez ścieżek, znaków sterujących i nazw zarezerwowanych', () => {
  assert.strictEqual(p.bezpiecznaNazwa('../../etc/passwd'), '_.._etc_passwd');
  assert.strictEqual(p.bezpiecznaNazwa('CON.txt'), '_CON.txt');
  assert.strictEqual(p.bezpiecznaNazwa(''), 'plik');
  assert.strictEqual(p.bezpiecznaNazwa('a‮fdp.exe'), 'a_fdp.exe');
  assert.ok(p.bezpiecznaNazwa('x'.repeat(300) + '.pdf').length <= 120);
});

test('zerwane połączenie: kilka prób dokończenia, potem notatka z powodem zamiast ciszy', async () => {
  const m = p.utworz({ katalog: katalog(), zegary: false, wznowPoMs: 1 });
  const chwila = () => new Promise((r) => setTimeout(r, 10));
  let wznowione = 0;
  const it = plik();
  it.canResume = () => true;
  it.resume = () => wznowione++;
  m.przyjmij(it, 'k1', 'https://firma.pl/faktury');
  for (let i = 0; i < 3; i++) {
    it.emit('updated', {}, 'interrupted');
    it.emit('updated', {}, 'interrupted');
    await chwila();
  }
  assert.strictEqual(wznowione, 3);
  assert.deepStrictEqual(m.notatki(), []);
  it.emit('updated', {}, 'interrupted');
  assert.match(m.notatki()[0].powod, /zerwało się połączenie/);

  const bez = plik();
  bez.canResume = () => false;
  m.przyjmij(bez, 'k1', 'https://firma.pl/faktury');
  bez.emit('updated', {}, 'interrupted');
  assert.strictEqual(m.notatki()[0].stan, 'przerwano');
});
