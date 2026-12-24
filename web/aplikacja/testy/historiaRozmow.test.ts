import assert from 'node:assert/strict';
import { test } from 'node:test';

import { doZapisu, mozeDokonczyc, odtworz, scal, szkiceWWatkach, wstaw, type DaneWatku } from '../src/app/historiaRozmow.ts';

const PRZERWANE = 'Ta praca urwała się.';
const watek = (id: string, status: string, ...kto: string[]) => ({ id, tytul: id, status, msgs: kto.map((k, i) => ({ id: i + 1, kto: k, tekst: k })) });

test('do bazy idzie sama rozmowa: bez kolejki, kroku pracy i stanu wysyłki z telefonu, niezależnie od kolejności pól', () => {
  const a = watek('z1', 'w-toku', 'ty', 'pracuje');
  assert.equal(doZapisu({ ...a, kolejka: [{ tekst: 'potem' }] }).json, doZapisu(a).json);
  const krok = { ...a, msgs: [a.msgs[0], { ...a.msgs[1], tekst: 'Czytam fakturę 3', kroki: ['a', 'b'] }] };
  assert.equal(doZapisu(krok).json, doZapisu(a).json);
  const spi = { ...a, pilot: 'z1.2', msgs: [a.msgs[0], { id: 2, kto: 'kamil', tekst: 'Komputer śpi…' }] };
  assert.equal(doZapisu(spi).json, doZapisu(a).json);
  const { msgs, id, ...reszta } = a;
  assert.equal(doZapisu({ msgs, ...reszta, id, uwaga: undefined }).json, doZapisu(a).json);
});

test('praca przerwana zamknięciem okna wraca jako wiadomość Kamila, nie wieczne „pracuje”', () => {
  const w = odtworz({ ...watek('z1', 'w-toku', 'ty', 'pracuje'), kolejka: [{ tekst: 'jeszcze' }] }, PRZERWANE);
  assert.equal(w.status, 'czeka');
  assert.deepEqual(w.msgs[1], { id: 2, kto: 'kamil', tekst: PRZERWANE, dokoncz: true });
  assert.equal(w.kolejka, undefined);
  assert.equal(odtworz(watek('z2', 'gotowe', 'ty', 'kamil'), PRZERWANE).status, 'gotowe');
  assert.equal(odtworz(watek('z3', 'w-toku', 'ty', 'kamil'), PRZERWANE).status, 'gotowe');
});

type W = ReturnType<typeof watek> & { pilot?: string; kolejka?: unknown[]; przypiete?: boolean; msgs: { id: number; kto: string; tekst: string }[] };
const m = (id: number, kto: string, tekst = kto) => ({ id, kto, tekst });
const dane = (w: object) => doZapisu(w as W).dane as DaneWatku;

test('zmiany z dwóch urządzeń zostają obie, a wiadomości nie zmieniają kolejności', () => {
  const baza: W = { ...watek('z1', 'gotowe'), msgs: [m(1, 'ty'), m(2, 'kamil')] };
  const moje = { ...baza, tytul: 'Faktury', msgs: [...baza.msgs, m(9, 'ty', 'moja')] };
  const ich = dane({ ...baza, przypiete: true, msgs: [...baza.msgs, m(5, 'ty', 'ich'), m(6, 'pracuje')] });
  const w = scal(dane(baza), moje, ich);
  assert.deepEqual([w.tytul, w.przypiete, w.status], ['Faktury', true, 'w-toku']);
  assert.deepEqual(w.msgs.map((x) => x.id), [1, 2, 5, 6, 9]);
  // Usunięte pole i usunięta wiadomość nie wracają.
  const bez = scal(dane({ ...baza, przypiete: true }), { ...baza, msgs: [m(1, 'ty')] }, dane({ ...baza, przypiete: true }));
  assert.deepEqual([bez.przypiete, bez.msgs.length], [undefined, 1]);
});

test('telefon: odpowiedź z komputera zastępuje „Komputer śpi…”, a dopisek zostaje przed nią', () => {
  const moje: W = { ...watek('z1', 'w-toku'), pilot: 'z1.4', kolejka: [{ tekst: 'potem' }], msgs: [m(3, 'ty'), m(7, 'ty', 'dopisek'), m(4, 'kamil', 'Komputer śpi…')] };
  const trwa = scal(undefined, moje, dane({ ...moje, pilot: undefined, msgs: [m(3, 'ty'), m(4, 'pracuje')] }));
  assert.deepEqual([trwa.pilot, trwa.status, trwa.msgs.map((x) => x.tekst)], ['z1.4', 'w-toku', ['ty', 'dopisek', 'Komputer śpi…']]);
  const koniec = scal(dane({ ...moje, msgs: [m(3, 'ty'), m(4, 'pracuje')] }), moje, dane({ ...moje, pilot: undefined, status: 'czeka', msgs: [m(3, 'ty'), m(4, 'kamil', 'Gotowe')] }));
  assert.deepEqual([koniec.pilot, koniec.status, koniec.msgs.map((x) => x.tekst), koniec.kolejka], [undefined, 'czeka', ['ty', 'dopisek', 'Gotowe'], [{ tekst: 'potem' }]]);
});

test('odpowiedź zapisana na komputerze wygrywa ze skróconą z telefonu, a „pracuje” nigdy nie zastępuje odpowiedzi', () => {
  const baza: W = { ...watek('z1', 'w-toku'), msgs: [m(1, 'ty'), m(2, 'pracuje')] };
  const krotka = { ...baza, status: 'gotowe', msgs: [m(1, 'ty'), m(2, 'kamil', 'krótka')] };
  const pelna = dane({ ...baza, status: 'czeka', msgs: [m(1, 'ty'), m(2, 'kamil', 'pełna')] });
  for (const b of [dane(baza), undefined]) assert.deepEqual([scal(b, krotka, pelna).status, scal(b, krotka, pelna).msgs[1].tekst], ['czeka', 'pełna']);
  for (const b of [dane(baza), undefined]) assert.equal(scal(b, krotka, dane(baza)).msgs[1].tekst, 'krótka');
  assert.equal(scal(dane(baza), krotka, dane(baza)).status, 'gotowe');
});

test('nowe rozmowy z komputera stają w miejscu z jego listy, a te stąd zostają na górze', () => {
  const nowe = new Map(['a', 'c', 'd'].map((id) => [id, { id }]));
  assert.deepEqual(wstaw([{ id: 'tu' }, { id: 'b' }], nowe, ['a', 'b', 'c', 'd']).map((w) => w.id), ['tu', 'a', 'b', 'c', 'd']);
  assert.deepEqual(wstaw([], nowe, ['d', 'a', 'c']).map((w) => w.id), ['d', 'a', 'c']);
});

test('szkice z wątków wracają do kart', () => {
  assert.deepEqual(szkiceWWatkach([{ msgs: [{ szkice: [3, 4] }, {}] }, { msgs: [{ szkice: [4, 7] }] }]), [3, 4, 7]);
});

test('„Dokończ” jest tylko pod ostatnią, przerwaną pracą wątku, który nie pracuje i nie ma nic w kolejce', () => {
  const w = odtworz(watek('z1', 'w-toku', 'ty', 'pracuje'), PRZERWANE);
  assert.equal(mozeDokonczyc(w, 2), true);
  assert.equal(mozeDokonczyc(w, 1), false);
  assert.equal(mozeDokonczyc({ ...w, kolejka: [{ tekst: 'potem' }] }, 2), false);
  // Po kliknięciu (nowa wiadomość i praca) przycisk znika, a po gotowej odpowiedzi nie wraca.
  const dalej = { ...w, status: 'w-toku', msgs: [...w.msgs, { id: 3, kto: 'ty', tekst: 'Dokończ' }, { id: 4, kto: 'pracuje', tekst: '' }] };
  assert.equal(mozeDokonczyc(dalej, 2), false);
  const gotowe = { ...w, status: 'gotowe', msgs: [...w.msgs, { id: 3, kto: 'ty', tekst: 'Dokończ' }, { id: 4, kto: 'kamil', tekst: 'Zrobione' }] };
  assert.equal(mozeDokonczyc(gotowe, 2), false);
  assert.equal(mozeDokonczyc(gotowe, 4), false);
});

test('usunięta wiadomość znika na obu urządzeniach, także zmieniona w tym czasie na drugim, a „Cofnij” ją przywraca', () => {
  const m = (id: number, tekst: string) => ({ id, kto: id % 2 ? 'ty' : 'kamil', tekst });
  const baza = { id: 'z', msgs: [m(1, 'hasło'), m(2, 'ok')] } as unknown as DaneWatku;
  const bez = { id: 'z', msgs: [m(2, 'ok')], usuniete: [1] } as unknown as DaneWatku;
  const zmieniona = { id: 'z', msgs: [m(1, 'hasło, poprawione'), m(2, 'ok'), m(3, 'dalej')] } as unknown as DaneWatku;
  for (const po of [scal(baza, bez, zmieniona), scal(baza, zmieniona, bez)]) {
    assert.deepEqual((po.msgs as { id: number }[]).map((x) => x.id), [2, 3]);
    assert.deepEqual(po.usuniete, [1]);
  }
  const cofniete = scal(bez, { ...baza }, bez);
  assert.deepEqual((cofniete.msgs as { id: number }[]).map((x) => x.id).sort(), [1, 2]);
  assert.equal(cofniete.usuniete, undefined);
});
