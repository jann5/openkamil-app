import assert from 'node:assert/strict';
import { test } from 'node:test';
import { odStrony, projektyZTekstu, zZabezpieczeniem } from '../src/app/podgladLogika.ts';

const LINK = '[Otwórz: Plan stołów](http://127.0.0.1:47624/projekt/stoly-a1b2#podglad-stoly.png)';

test('link do strony Kamila zamienia się w kartę i znika z tekstu', () => {
  assert.deepEqual(projektyZTekstu(`Gotowe, wpisz gości.\n\n${LINK}`), {
    tekst: 'Gotowe, wpisz gości.',
    projekty: [{ id: 'stoly-a1b2', tytul: 'Plan stołów', adres: 'http://127.0.0.1:47624/projekt/stoly-a1b2', obraz: 'podglad-stoly.png' }],
  });
});

test('ten sam projekt dwa razy to jedna karta, a link w zdaniu zostaje', () => {
  const { tekst, projekty } = projektyZTekstu(`Zajrzyj tu: ${LINK}.\n${LINK}`);
  assert.equal(projekty.length, 1);
  assert.equal(tekst, `Zajrzyj tu: ${LINK}.`);
});

test('obcy adres z /projekt/ i zwykły tekst zostają bez zmian', () => {
  for (const t of ['[Otwórz: x](https://przyklad.pl/projekt/x)', 'Bez linków.\n', '[x](http://127.0.0.1:1/inne)']) assert.deepEqual(projektyZTekstu(t), { tekst: t, projekty: [] });
});

test('zabezpieczenie stoi przed każdym skryptem strony', () => {
  for (const strona of ['<!DOCTYPE html><script>a</script><head></head>', '<script>a</script>', '\n <!doctype html>\n<html><head><script>a</script></head></html>']) {
    const html = zZabezpieczeniem(strona);
    assert.ok(html.startsWith('<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy"'));
    assert.equal(html.match(/<!doctype/gi)?.length, 1);
    assert.ok(html.indexOf('Content-Security-Policy') < html.indexOf('<script>'));
  }
});

test('od strony przyjmujemy tylko dwie umówione wiadomości', () => {
  assert.deepEqual(odStrony({ typ: 'gotowa', dane: 1 }), { typ: 'gotowa' });
  assert.deepEqual(odStrony({ typ: 'blad', tekst: 'x'.repeat(2000) }), { typ: 'blad', tekst: 'x'.repeat(1500) });
  for (const d of [null, 'blad', { typ: 'blad' }, { typ: 'blad', tekst: 1 }, { typ: 'zatwierdz', id: 3 }]) assert.equal(odStrony(d), null);
});
