'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { utworz, partycja, GLOWNA, KOLORY, NAJWIECEJ, NAZWA_MAX } = require('./przegladarki');

function katalog(t) {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'przegladarki-'));
  t.after(() => fs.rmSync(k, { recursive: true, force: true }));
  return k;
}
const daneNaDysku = (k, id) => {
  const p = path.join(k, 'Partitions', `kamil-przegladarka-${id}`);
  fs.mkdirSync(p, { recursive: true });
  fs.writeFileSync(path.join(p, 'Cookies'), 'x');
  return p;
};

test('na początku jest jedna przeglądarka na dotychczasowej sesji, więc nikt nie loguje się od nowa', (t) => {
  const p = utworz({ katalog: katalog(t) });
  assert.deepStrictEqual(p.lista(), [{ id: GLOWNA, nazwa: 'Główna', kolor: 'niebieski' }]);
  assert.strictEqual(partycja(GLOWNA), 'persist:kamil-przegladarka');
});

test('każda dodana ma własne losowe id, własną sesję i kolor, którego jest najmniej', (t) => {
  const k = katalog(t);
  const a = utworz({ katalog: k }).dodaj({ nazwa: '  Firma   A ' });
  const b = utworz({ katalog: k }).dodaj({ nazwa: 'Firma B', kolor: 'rozowy' });
  assert.match(a.id, /^[0-9a-f]{32}$/);
  assert.strictEqual(a.nazwa, 'Firma A');
  assert.strictEqual(a.kolor, KOLORY[1]);
  assert.strictEqual(b.kolor, 'rozowy');
  assert.strictEqual(new Set([GLOWNA, a.id, b.id].map(partycja)).size, 3);
  assert.deepStrictEqual(utworz({ katalog: k }).lista().map((w) => w.nazwa), ['Główna', 'Firma A', 'Firma B']);
});

test('zmiana nazwy nie rusza sesji', (t) => {
  const p = utworz({ katalog: katalog(t) });
  const a = p.dodaj({ nazwa: 'Firma A' });
  const po = p.zmien(a.id, { nazwa: 'Kowalski sp. z o.o.', kolor: 'szary' });
  assert.strictEqual(po.id, a.id);
  assert.deepStrictEqual(p.znajdz(a.id), { id: a.id, nazwa: 'Kowalski sp. z o.o.', kolor: 'szary' });
  assert.strictEqual(p.zmien(GLOWNA, { nazwa: 'Prywatne' }).id, GLOWNA);
});

test('prywatna zostaje prywatna po restarcie, a zmiana nazwy jej nie udostępnia', (t) => {
  const k = katalog(t);
  const a = utworz({ katalog: k }).dodaj({ nazwa: 'Prywatne', prywatna: true });
  assert.strictEqual(utworz({ katalog: k }).zmien(a.id, { nazwa: 'Dom' }).prywatna, true);
  assert.strictEqual(utworz({ katalog: k }).znajdz(a.id).prywatna, true);
  utworz({ katalog: k }).zmien(a.id, { prywatna: false });
  assert.ok(!('prywatna' in utworz({ katalog: k }).znajdz(a.id)));
});

test('dwie przeglądarki nie mogą nazywać się tak samo, a zła nazwa albo kolor mówi, co poprawić', (t) => {
  const p = utworz({ katalog: katalog(t) });
  const a = p.dodaj({ nazwa: 'Żółw' });
  assert.throws(() => p.dodaj({ nazwa: 'żółw ' }), /„Żółw” już jest/);
  assert.throws(() => p.zmien(a.id, { nazwa: 'GŁÓWNA' }), /już jest/);
  assert.doesNotThrow(() => p.zmien(a.id, { nazwa: 'ŻÓŁW' }));
  assert.throws(() => p.dodaj({ nazwa: ' \u200b\n' }), /podaj nazwę/);
  assert.throws(() => p.dodaj({ nazwa: 'x'.repeat(NAZWA_MAX + 1) }), /najwyżej 40/);
  assert.throws(() => p.dodaj({ nazwa: 'C', kolor: '#ff0000' }), /niebieski/);
  for (let i = p.lista().length; i < NAJWIECEJ; i++) p.dodaj({ nazwa: `N${i}` });
  assert.throws(() => p.dodaj({ nazwa: 'jeszcze' }), /najwyżej 20/);
});

test('nieznana albo usunięta przeglądarka to błąd z listą dostępnych, nigdy inna sesja', (t) => {
  const p = utworz({ katalog: katalog(t) });
  const a = p.dodaj({ nazwa: 'Firma A' });
  p.usun(a.id);
  for (const id of [a.id, '../x', '', undefined, null]) assert.throws(() => p.znajdz(id), /Są: „Główna”/);
  for (const id of ['../x', '', undefined, 'A'.repeat(32)]) assert.throws(() => partycja(id), /identyfikator/);
  assert.throws(() => p.usun(GLOWNA), /nie da się usunąć/);
});

test('dane usuniętej przeglądarki znikają z dysku przy następnym starcie, pozostałych zostają', (t) => {
  const k = katalog(t);
  const p = utworz({ katalog: k });
  const [a, b] = [p.dodaj({ nazwa: 'A' }), p.dodaj({ nazwa: 'B' })];
  const [da, db] = [daneNaDysku(k, a.id), daneNaDysku(k, b.id)];
  p.usun(a.id);
  assert.ok(p.wszystkieId().includes(a.id));
  utworz({ katalog: k }).posprzataj();
  assert.ok(!fs.existsSync(da) && fs.existsSync(db));
  assert.deepStrictEqual(utworz({ katalog: k }).wszystkieId(), [GLOWNA, b.id]);
});

test('uszkodzona albo zgubiona lista: logowania wracają, nic nie jest kasowane', (t) => {
  const k = katalog(t);
  const a = utworz({ katalog: k }).dodaj({ nazwa: 'Firma A' });
  const dysk = daneNaDysku(k, a.id);
  fs.writeFileSync(path.join(k, 'przegladarki.json'), '{"przegl');
  const p = utworz({ katalog: k }); // następny start aplikacji
  p.posprzataj();
  assert.deepStrictEqual(p.lista().map((w) => [w.id, w.nazwa]), [[GLOWNA, 'Główna'], [a.id, 'Odzyskana 1']]);
  p.zmien(a.id, { nazwa: 'Firma A' });
  p.posprzataj();
  assert.ok(fs.existsSync(dysk));
  assert.strictEqual(p.znajdz(a.id).nazwa, 'Firma A');
});

test('„Usuń moje dane”: zostaje sama pierwsza, bez nazw firm, a reszta idzie do skasowania', (t) => {
  const k = katalog(t);
  const p = utworz({ katalog: k });
  p.zmien(GLOWNA, { nazwa: 'Kancelaria' });
  const a = p.dodaj({ nazwa: 'Firma A' });
  const dysk = daneNaDysku(k, a.id);
  p.wyzeruj();
  assert.deepStrictEqual(p.lista(), [{ id: GLOWNA, nazwa: 'Główna', kolor: 'niebieski' }]);
  assert.doesNotMatch(fs.readFileSync(path.join(k, 'przegladarki.json'), 'utf8'), /Firma|Kancelaria/);
  p.posprzataj();
  assert.ok(!fs.existsSync(dysk));
});
