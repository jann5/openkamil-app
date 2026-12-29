'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const r = require('./raport-problemu');
const { SLOWNIKI } = require('./teksty-aplikacji');

const DZIENNIK = `2026-12-22 08:00:00 INFO:     Uvicorn running on http://127.0.0.1:47615 (Press CTRL+C to quit)
2026-12-22 08:00:01 INFO:     127.0.0.1:5000 - "GET /ai/stan HTTP/1.1" 200 OK
2026-12-22 08:00:02 INFO:     127.0.0.1:5000 - "GET /ai/pliki/Umowa%20Kowalski?kod=abc HTTP/1.1" 500 Internal Server Error
2026-12-22 08:00:03 WARNING openkamil.kanaly.email_kanal: nie wysłałem do anna.kowalska@firma-demo.pl przez https://poczta.firma-demo.pl/u/tajne?x=1
Treść maila: proszę o przelew dla Kowalskiego
2026-12-22 08:00:04 ERROR openkamil.kolejka: zlecenie 12 "Oferta dla Nowaka" tel. 600 700 800 klucz sk-abcDEF1234567890abcdef
Traceback (most recent call last):
  File "/Users/ania/OpenKamil.app/Contents/openkamil/kolejka.py", line 63, in wykonaj
    otworz("Oferta dla Nowaka.pdf")
  File "pathlib.py", line 1013, in open
FileNotFoundError: [Errno 2] No such file or directory: '/Users/ania/Moje umowy/Nowak i syn.pdf'
[parameters: ('Nowak', 5000)]
sqlite3.OperationalError: tekst poza śladem błędu Nowak
2026-12-22 08:00:05 WARNING openkamil.dysk: nie czytam /Users/ania/Moje umowy/Nowak i syn.pdf bo zajęty
2026-12-22 08:00:06 WARNING openkamil.x: Mac-Ani nie odpowiada, konto ania
[PYI-812:ERROR] Failed to execute script 'kamil_wejscie' due to unhandled exception!
`;

test('raport: zostaje to, co pomaga znaleźć błąd, a znikają dane człowieka', () => {
  const { linie, pominiete } = r.przesiej(DZIENNIK, ['ania', 'Mac-Ani']);
  const t = linie.join('\n');
  for (const tajne of ['Kowalsk', 'Nowak', 'anna', 'ania', 'Mac-Ani', 'tajne', 'abcDEF', '600 700', 'umowy', 'przelew', 'kod=abc', '5000)']) {
    assert.ok(!t.includes(tajne), `wyciekło: ${tajne}\n${t}`);
  }
  for (const wazne of ['Uvicorn running', '" 500', 'openkamil.kolejka: zlecenie 12', 'File "openkamil/kolejka.py", line 63, in wykonaj',
    'FileNotFoundError: [Errno 2] No such file or directory', '08:00:04', 'https://poczta.firma-demo.pl/…', '[PYI-812:ERROR]']) {
    assert.ok(t.includes(wazne), `brakuje: ${wazne}\n${t}`);
  }
  assert.ok(!t.includes('/ai/stan'), 'zwykły ruch okna nie zaśmieca raportu');
  assert.equal(pominiete, 4);
});

test('raport po polsku i angielsku: dane komputera, puste pola znikają, najwyżej ostatnie linie', () => {
  const teraz = new Date('2026-12-22T07:30:00Z');
  const dlugi = Array.from({ length: 1000 }, (_, i) => `ERROR:    nr ${i}`).join('\n');
  for (const s of Object.values(SLOWNIKI)) {
    const t = r.raport({ dane: [['wersja', '1.2 (1797889070)'], ['bladAktualizacji', null], ['system', 'macOS 14']], dziennik: dlugi, teraz, t: s.raport });
    assert.match(t, /1797889070[^]*macOS 14/);
    assert.ok(t.includes('2026-12-22 07:30 UTC') && !t.includes('undefined') && !t.includes('null'));
    assert.ok(t.includes('nr 999') && !t.includes('nr 599\n') && t.includes('nr 600'));
    assert.ok(r.raport({ dane: [], dziennik: '', teraz, t: s.raport }).includes(s.raport.pusty));
  }
  assert.doesNotMatch(r.raport({ dane: [['wersja', '1']], dziennik: 'x', teraz, t: SLOWNIKI.en.raport }), /[ąćęłńóśźż]/i);
  assert.equal(r.nazwaPliku(teraz), 'OpenKamil-raport-2026-12-22.txt');
});

test('dziennik: brak pliku nie przeszkadza, po przycięciu dochodzi poprzedni plik, a awaria zostawia ślad z datą', () => {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-raport-'));
  try {
    const p = path.join(k, 'kamil.log');
    assert.equal(r.dziennik(p).trim(), '');
    fs.writeFileSync(`${p}.1`, `ERROR:    stary ${'x'.repeat(1024 * 1024)}\nERROR:    przed przycięciem\n`);
    fs.writeFileSync(p, r.liniaKonca(null, 'SIGKILL') + r.liniaKonca(72, null));
    const { linie } = r.przesiej(r.dziennik(p));
    assert.equal(linie.length, 3);
    assert.match(linie[0], /przed przycięciem/);
    assert.match(linie[1], /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d WARNING aplikacja: .*SIGKILL/);
    assert.match(linie[2], /kod 72/);
  } finally {
    fs.rmSync(k, { recursive: true });
  }
});

test('moduł jest w paczce aplikacji, a przyciski do niego prowadzą', () => {
  assert.ok(require('./package.json').build.files.includes('raport-problemu.js'));
  const main = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
  assert.equal(main.match(/zapiszRaport\(/g).length, 4); // funkcja, okienko startu, menu ikony, menu Pomoc
});
