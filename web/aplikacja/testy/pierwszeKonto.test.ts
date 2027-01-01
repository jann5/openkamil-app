import assert from 'node:assert/strict';
import { test } from 'node:test';

import { DOSTAWCY_PODGLADU, KROKI_APLIKACJI, dostawcyDoWyboru, kontaNaStart, krokiAplikacji, napisModelu, powodPrzerwania, przyciskiKont, pytajONazwe, trzebaPolaczyc } from '../src/app/pierwszeKonto.ts';

test('aplikacja zaczyna od „Połącz swoje konto”, potem Slack albo Teams i od razu praca, bez ekranu „Gotowe”', () => {
  assert.deepEqual([...KROKI_APLIKACJI], ['ai', 'chat']);
  assert.deepEqual(krokiAplikacji(false), ['ai', 'chat']);
  assert.deepEqual(krokiAplikacji(true), ['ai', 'chat', 'dostep']); // na Macu jeszcze zgody systemu
});

test('kto zaczął w Teams, najpierw potwierdza połączenie, a potem i tak trafia na wybór konta AI', () => {
  assert.deepEqual(krokiAplikacji(false, true), ['chat', 'ai']);
  assert.deepEqual(krokiAplikacji(true, true), ['chat', 'ai', 'dostep']);
});

test('prawdziwy Kamil nie startuje z udawanym kontem „Claude · Firmowe”', () => {
  const przyklad = { id: 'k1', nazwa: 'Firmowe' };
  assert.deepEqual(kontaNaStart(true, przyklad), []);
  assert.deepEqual(kontaNaStart(false, przyklad), [przyklad]); // podgląd na stronie zostaje z przykładem
});

test('ekran „Połącz swoje konto” tylko, gdy serwer potwierdził brak połączonego konta', () => {
  assert.equal(trzebaPolaczyc(true, false, []), false); // jeszcze nie wiemy: bez mrugania ekranem
  assert.equal(trzebaPolaczyc(true, true, []), true);
  assert.equal(trzebaPolaczyc(true, true, [{ id: 'claude/glowne', kontoId: 'glowne' }]), false);
  assert.equal(trzebaPolaczyc(false, true, [{ id: 'k1' }]), false); // podgląd
});

test('jeden przycisk na dostawcę: konto z komputera nie robi drugiej pozycji, a kolejność się nie zmienia', () => {
  const claude = { dostawca: 'claude' as const, tozsamosc: 'ania@firma.pl' };
  const chatgpt = { dostawca: 'chatgpt' as const, tozsamosc: null };
  const gemini = { dostawca: 'gemini' as const, tozsamosc: 'g' };
  assert.deepEqual(przyciskiKont(['chatgpt', 'claude'], []), [
    { dostawca: 'claude', lokalne: null },
    { dostawca: 'chatgpt', lokalne: null },
  ]);
  assert.deepEqual(przyciskiKont(['claude', 'chatgpt'], [gemini, chatgpt, claude, { ...claude, tozsamosc: 'drugie' }]), [
    { dostawca: 'claude', lokalne: claude },
    { dostawca: 'chatgpt', lokalne: chatgpt }, // Gemini z komputera nie wraca, gdy serwer go nie daje
  ]);
});

test('logowanie skończyło się bez konta: inaczej, gdy minął czas, inaczej, gdy ktoś je przerwał', () => {
  assert.equal(powodPrzerwania(40_000, 600), 'przerwane');
  assert.equal(powodPrzerwania(599_000, 600), 'za_dlugo');
});

test('„Nazwa konta” nie pojawia się przy pierwszym koncie ani przy ponownym logowaniu', () => {
  assert.equal(pytajONazwe([], false), false);
  assert.equal(pytajONazwe([{ id: 'claude/glowne', kontoId: 'glowne' }], false), true);
  assert.equal(pytajONazwe([{ id: 'claude/glowne', kontoId: 'glowne' }], true), false);
});

test('lista modeli jeszcze się wczytuje: przycisk mówi „Model z planu”, a nie „Wczytuję modele…”', () => {
  assert.equal(napisModelu(null), 'Model z planu');
  assert.equal(napisModelu({ nazwa: 'Opus 4.5' }), 'Opus 4.5');
});

test('dostawcy AI do wyboru przychodzą z serwera: wyłączonego Gemini nie ma w oknie', () => {
  assert.deepEqual(dostawcyDoWyboru([{ dostawca: 'claude' }, { dostawca: 'chatgpt' }]), ['claude', 'chatgpt']);
  assert.deepEqual(dostawcyDoWyboru([{ dostawca: 'chatgpt' }, { dostawca: 'chatgpt' }, { dostawca: 'nieznany' }]), ['chatgpt']);
  assert.deepEqual(dostawcyDoWyboru(null), DOSTAWCY_PODGLADU); // podgląd bez serwera
  assert.ok(!DOSTAWCY_PODGLADU.includes('gemini'));
});

for (const nowy of ['copilot', 'grok'] as const) {
  test(`${nowy} jest w oknie dopiero, gdy serwer go daje, i zawsze pod Claude i ChatGPT`, () => {
    assert.ok(!DOSTAWCY_PODGLADU.includes(nowy));
    assert.ok(!dostawcyDoWyboru([{ dostawca: 'claude' }, { dostawca: 'chatgpt' }]).includes(nowy));
    const dostawcy = dostawcyDoWyboru([{ dostawca: nowy }, { dostawca: 'chatgpt' }, { dostawca: 'claude' }]);
    assert.deepEqual(przyciskiKont(dostawcy, []).map((p) => p.dostawca), ['claude', 'chatgpt', nowy]);
  });
}

test('model na komputerze nie jest dostawcą z logowaniem: nie trafia na listę kont do zalogowania', () => {
  assert.deepEqual(dostawcyDoWyboru([{ dostawca: 'claude' }, { dostawca: 'lokalny' }, { dostawca: 'chatgpt' }]), ['claude', 'chatgpt']);
});
