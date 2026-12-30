import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { kontoKamila as en } from '../src/i18n/en/kontoKamila.ts';
import { kontoKamila as pl } from '../src/i18n/pl/kontoKamila.ts';
import { cyfryProsby, czystyKod, ekranNaStart, gdzieZmiana, minuty, mozePozniej, PROBY_CYFR, stanZmiany, wyjscieZLogowania, type KodBledu } from '../src/konto/typy.ts';
import { kawalki } from '../src/konto/warunki.ts';
import { wezZostawione, zostawNaPotem } from '../src/konto/poZmianieJezyka.ts';

test('kod z maila: spacje, myślnik i małe litery nie przeszkadzają, nadmiar odpada', () => {
  assert.equal(czystyKod(' k7m2-xr4t '), 'K7M2XR4T');
  assert.equal(czystyKod('K7M2 XR4T 99'), 'K7M2XR4T');
  assert.equal(czystyKod('k7'), 'K7');
});

test('cyfry prośby: tylko cztery cyfry', () => {
  assert.equal(cyfryProsby(' 48-27 '), '4827');
  assert.equal(cyfryProsby('a4b8c2d7e9'), '4827');
  assert.equal(cyfryProsby('brak'), '');
});

test('po pomyłce widać, ile prób zostało, w poprawnej formie', () => {
  assert.equal(PROBY_CYFR, 3);
  assert.match(pl.nowe.zle(2), /Zostały jeszcze 2 próby\.$/);
  assert.match(pl.nowe.zle(1), /Została jeszcze 1 próba\.$/);
  assert.match(en.nowe.zle(2), /2 tries left\.$/);
  assert.match(en.nowe.zle(1), /1 try left\.$/);
});

test('odliczanie kodu QR: minuty i sekundy', () => {
  assert.equal(minuty(112), '1:52');
  assert.equal(minuty(60), '1:00');
  assert.equal(minuty(5), '0:05');
});

test('podgląd na zmyślonych danych nie wchodzi do aplikacji', () => {
  const zrodlo = (p: string) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');
  assert.doesNotMatch(zrodlo('index.html') + zrodlo('src/main.tsx') + zrodlo('vite.config.ts'), /podglad/);
});

test('konto na starcie jest obowiązkowe: „Dokończ później” zostaje tylko na awarię', () => {
  const blad = (kod: KodBledu) => ({ kod, tekst: '' });
  assert.equal(mozePozniej(null), false, 'na wejściu nie ma obejścia');
  assert.equal(mozePozniej(null, 1, 0), false, 'pierwszy kod jest w drodze');
  assert.equal(mozePozniej(null, 2, 30), false);
  assert.equal(mozePozniej(null, 2, 0), true, 'drugi mail też nie doszedł');
  for (const kod of ['zly', 'wygasl', 'proby'] as const) assert.equal(mozePozniej(blad(kod), 2, 0), false, kod);
  for (const kod of ['siec', 'poczta', 'awaria', 'limit'] as const) assert.equal(mozePozniej(blad(kod)), true, kod);
});

test('okno innego komputera zawsze ma drogę do własnych rozmów, a pierwszy start dalej tylko na awarię', () => {
  const awaria = { kod: 'awaria' as const, tekst: '' };
  const zly = { kod: 'zly' as const, tekst: '' };
  for (const [blad, wyslane, nowyZa] of [[null, 0, 0], [null, 1, 60], [zly, 1, 0], [awaria, 0, 0]] as const)
    assert.equal(wyjscieZLogowania({ tutaj: true, pozniej: true }, blad, wyslane, nowyZa), 'tutaj');
  assert.equal(wyjscieZLogowania({ tutaj: false, pozniej: true }), null);
  assert.equal(wyjscieZLogowania({ tutaj: false, pozniej: true }, zly), null);
  assert.equal(wyjscieZLogowania({ tutaj: false, pozniej: true }, awaria), 'pozniej');
  assert.equal(wyjscieZLogowania({ tutaj: false, pozniej: false }, awaria), null, 'nad aplikacją wystarcza strzałka wstecz');
});

test('zmiana języka: otwarte logowanie i mail wracają raz', () => {
  const m = new Map<string, string>();
  const s = { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) };
  assert.equal(wezZostawione(s), null);
  zostawNaPotem({ mail: 'ola@example.com', nad: true }, s);
  assert.deepEqual(wezZostawione(s), { mail: 'ola@example.com', nad: true });
  assert.equal(wezZostawione(s), null, 'następne odświeżenie nie otwiera logowania');
  m.set('ok-logowanie-jezyk', '{');
  assert.equal(wezZostawione(s), null);
  const pelna = { ...s, setItem: () => { throw new Error('pełna'); } };
  assert.doesNotThrow(() => zostawNaPotem({ mail: '', nad: false }, pelna));
  assert.equal(wezZostawione(), null, 'bez pamięci okna też się otworzy');
});

test('ekran konta na starcie widzi tylko nowa instalacja', () => {
  assert.equal(ekranNaStart({ wlaczone: true }, false), 'pyta');
  assert.equal(ekranNaStart({ wlaczone: true }, true), 'nic', 'kto już używał Kamila, pracuje dalej');
  assert.equal(ekranNaStart({ wlaczone: true, konto: 'a@b.pl' }, false), 'nic');
  assert.equal(ekranNaStart({ wlaczone: false }, false), 'nic', 'konto wyłączone');
});

test('zmiana maila i usunięcie konta: potwierdza komputer, telefon tylko mówi gdzie', () => {
  const mac = { id: 'm', nazwa: 'Mac Studio', ten: true };
  assert.equal(gdzieZmiana({ potwierdza: mac }), 'tu');
  assert.equal(gdzieZmiana({ potwierdza: { ...mac, ten: false } }), 'gdzieindziej');
  assert.equal(gdzieZmiana({ potwierdza: null }), 'czeka');
  assert.equal(gdzieZmiana({ potwierdza: mac, zmiana: { co: 'usun' } }), 'tu', 'prośba złodzieja nie zabiera przycisków właścicielowi');
  assert.equal(gdzieZmiana({ potwierdza: { ...mac, ten: false }, zmiana: { co: 'usun' } }), 'trwa');
  assert.equal(gdzieZmiana({ potwierdza: null, zmiana: { co: 'usun' } }), 'trwa');
  assert.equal(gdzieZmiana({}), 'nic', 'starsze konto o tym nie mówi');
  assert.equal(gdzieZmiana(null), 'nic');
});

test('usunięcie bez komputera, który założył konto: sam dzień wystarczy tylko, dopóki tamten milczy', () => {
  assert.equal(stanZmiany({}), 'data', 'konto bez takiego komputera');
  assert.equal(stanZmiany({ komputer: null, odezwal: false }), 'data');
  assert.equal(stanZmiany({ komputer: 'Mac Studio', odezwal: false }), 'cisza');
  assert.equal(stanZmiany({ komputer: 'Mac Studio', odezwal: true }), 'potwierdz');
});

test('ekrany o zmianie konta nie odsyłają z mailem do nas', () => {
  for (const j of [pl, en]) {
    const u = j.ustawienia;
    assert.doesNotMatch([u.gdzieIndziejOpis('Mac'), u.usunBezTamtego('Mac'), u.usunStad('Mac'), u.trwaCiszaOpis('Mac'), u.trwaPotwierdzOpis('Mac')].join(' '), /contact@/);
    assert.match(u.usunBezTamtego('Mac'), /\b7\b.*\b21\b/s, 'oba warunki naraz');
  }
});

test('warunki konta pod „Wyślij kod”: dwa linki w swoim języku, reszta to zwykłe zdanie', () => {
  const adresy = (t: string) => kawalki(t).flatMap((k) => k.adres ?? []);
  assert.deepEqual(adresy(pl.mail.warunki), ['https://openkamil.com/pl/warunki-konta/', 'https://openkamil.com/pl/prywatnosc/']);
  assert.deepEqual(adresy(en.mail.warunki), ['https://openkamil.com/account-terms/', 'https://openkamil.com/privacy/']);
  const tekst = (t: string) => kawalki(t).map((k) => k.tekst).join('');
  assert.equal(tekst(pl.mail.warunki), 'Wysyłając kod, przyjmujesz warunki konta. Jak dbamy o dane, mówi polityka prywatności.');
  assert.equal(tekst(en.mail.warunki), 'By sending the code, you accept the account terms. The privacy policy explains how we handle your data.');
});
