import assert from 'node:assert/strict';
import { test } from 'node:test';

import { T } from '../src/i18n/index.ts';
import { bladMikrofonu, czasNagrania, dolacz, jestDzwiek, MAX_SEKUND, mikrofony, napisCzasu, napisPrzepisywania, nazwaNagrania, poziom, typNagrania, wstawTekst } from '../src/app/dyktowanieLogika.ts';

const D = T.aplikacja.dyktowanie;

test('format nagrania: Opus w WebM, gdy jest; inaczej pierwszy, który przeglądarka nagra', () => {
  assert.equal(typNagrania(() => true), 'audio/webm;codecs=opus');
  assert.equal(typNagrania((t) => t === 'audio/mp4'), 'audio/mp4');
  assert.equal(typNagrania(() => false), undefined);
});

test('czas nagrania jak w dyktafonie', () => {
  assert.equal(czasNagrania(0), '0:00');
  assert.equal(czasNagrania(7.9), '0:07');
  assert.equal(czasNagrania(102), '1:42');
  assert.equal(czasNagrania(-3), '0:00');
});

test('przepisany tekst dochodzi do tego, co już jest w polu', () => {
  assert.equal(dolacz('', ' Wyślij fakturę '), 'Wyślij fakturę');
  assert.equal(dolacz('Sprawdź maile.', 'I odpisz Ani.'), 'Sprawdź maile. I odpisz Ani.');
  assert.equal(dolacz('Lista:\n', 'mleko'), 'Lista:\nmleko');
  assert.equal(dolacz('coś', '   '), 'coś');
});

test('słupek głośności: cisza to 0, głośno najwyżej 1', () => {
  assert.equal(poziom(new Uint8Array(64).fill(128)), 0);
  assert.equal(poziom([]), 0);
  const glosno = Uint8Array.from({ length: 64 }, (_, i) => (i % 2 ? 255 : 0));
  assert.equal(poziom(glosno), 1);
  const cicho = Uint8Array.from({ length: 64 }, (_, i) => (i % 2 ? 136 : 120));
  assert.ok(poziom(cicho) > 0.2 && poziom(cicho) < 1, 'cicha mowa też jest widoczna');
});

test('błąd mikrofonu mówi, co zrobić', () => {
  const blad = (name: string) => Object.assign(new Error('x'), { name });
  assert.equal(bladMikrofonu(blad('NotAllowedError')), D.brakZgody);
  assert.equal(bladMikrofonu({ name: 'SecurityError' }), D.brakZgody);
  assert.equal(bladMikrofonu(blad('NotFoundError')), D.brakMikrofonu);
  assert.equal(bladMikrofonu(blad('NotReadableError')), D.zajety);
  assert.equal(bladMikrofonu(new Error('coś innego')), D.nieNagrywa);
  assert.equal(bladMikrofonu(null), D.nieNagrywa);
});

test('pierwszy raz widać postęp pobierania modelu mowy', () => {
  assert.equal(napisPrzepisywania(null), D.przepisuje);
  assert.equal(napisPrzepisywania({ gotowe: true, pobieranie: null }), D.przepisuje);
  assert.equal(napisPrzepisywania({ gotowe: false, pobieranie: 42 }), D.pobiera(42, true));
  assert.equal(napisPrzepisywania({ gotowe: false, pobieranie: 42 }, false), D.pobiera(42, false));
  assert.match(D.pobiera(42), /42%/);
  assert.equal(napisPrzepisywania({ gotowe: false, pobieranie: 99 }), D.uruchamia);
});

test('w ostatniej minucie pasek mówi, ile zostało', () => {
  assert.equal(napisCzasu(65), '1:05');
  assert.equal(napisCzasu(MAX_SEKUND - 40), D.zostalo('0:40'));
  assert.equal(napisCzasu(MAX_SEKUND + 1), D.zostalo('0:00'));
});

test('nagranie dołączone jako plik ma datę i końcówkę, którą Kamil zna', () => {
  const kiedy = new Date(2026, 11, 2, 5, 7);
  assert.equal(nazwaNagrania('audio/webm;codecs=opus', kiedy), `${D.nagranie} 2026-12-02 05.07.webm`);
  assert.match(nazwaNagrania('audio/mp4', kiedy), /\.m4a$/);
  assert.match(nazwaNagrania('audio/ogg;codecs=opus', kiedy), /\.ogg$/);
});

test('głuchy mikrofon: wiadomo który i jakie są inne, bez powtórzonego domyślnego', () => {
  assert.equal(jestDzwiek(0), false);
  assert.equal(jestDzwiek(poziom(Uint8Array.from({ length: 64 }, (_, i) => (i % 2 ? 129 : 128)))), true);
  const u = (deviceId: string, label: string, kind: MediaDeviceKind = 'audioinput') => ({ deviceId, label, kind });
  const lista = [u('default', 'Default - Słuchawki'), u('a', 'Słuchawki'), u('b', 'Mikrofon w Macu'), u('c', 'Głośniki', 'audiooutput'), u('d', '')];
  assert.deepEqual(mikrofony(lista, 'Default - Słuchawki'), { teraz: 'Słuchawki', inne: [{ id: 'b', nazwa: 'Mikrofon w Macu' }] });
  assert.deepEqual(mikrofony([], 'Domyślny - Słuchawki'), { teraz: 'Słuchawki', inne: [] });
  assert.deepEqual(mikrofony(lista, 'Mikrofon w Macu').inne.map((m) => m.id), ['a']);
});

test('podyktowany tekst wchodzi w miejsce kursora, a zaznaczenie zastępuje', () => {
  const pole = (od: number, do_ = od, fokus = true) => {
    const el = { selectionStart: od, selectionEnd: do_, ownerDocument: { activeElement: null as unknown } };
    if (fokus) el.ownerDocument.activeElement = el;
    return el as unknown as HTMLTextAreaElement;
  };
  const tekst = 'Wyślij raport do Ani, potem zadzwoń.';
  const zAni = tekst.indexOf('Ani');
  assert.deepEqual(wstawTekst(tekst, 'Oli', pole(zAni, zAni + 3)), { tekst: 'Wyślij raport do Oli, potem zadzwoń.', kursor: zAni + 3 });
  assert.equal(wstawTekst(tekst, 'szybko', pole(6)).tekst, 'Wyślij szybko raport do Ani, potem zadzwoń.');
  assert.equal(wstawTekst('raport', 'Wyślij', pole(0)).tekst, 'Wyślij raport');
  assert.equal(wstawTekst('do [kogo]', 'Ani', pole(3, 9)).tekst, 'do Ani');
  // Kursor poza polem: na koniec, choć pole pamięta stare zaznaczenie.
  assert.equal(wstawTekst('Raport.', 'Dla Ani.', pole(0, 0, false)).tekst, 'Raport. Dla Ani.');
  assert.deepEqual(wstawTekst('Raport', '  ', pole(2)), { tekst: 'Raport', kursor: 2 });
});
