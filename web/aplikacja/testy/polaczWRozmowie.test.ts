import assert from 'node:assert/strict';
import { test } from 'node:test';

import type { ProsbaApi } from '../src/onboarding/apiAi.ts';
import { doDokonczenia, doSprawdzenia, zProsba } from '../src/app/polaczWRozmowie.ts';

const prosba = (id: string, x: Partial<ProsbaApi> = {}): ProsbaApi => ({ id, tytul: 'Poczta', opis: '', stan: 'czeka', usluga: 'poczta', ...x });
const kamil = (id: number, x: object = {}) => ({ id, kto: 'kamil', ...x });

test('sprawdzamy prośby o usługę, które czekają albo są już podłączone, a Kamil jeszcze nie ruszył', () => {
  const prosby = [
    prosba('a'),
    prosba('b', { stan: 'zrobione' }),
    prosba('c', { stan: 'zrobione', wznowiona: true }),
    prosba('d', { stan: 'anulowane' }),
    prosba('e', { usluga: '' }), // „Przejmij przeglądarkę” ma własny kafelek
  ];
  assert.deepEqual(doSprawdzenia([{ id: 'z', status: 'czeka', msgs: [kamil(1, { prosby })] }]), [
    { zid: 'z', id: 'a' },
    { zid: 'z', id: 'b' },
  ]);
});

test('rozmowa w toku i z archiwum nie rusza sama', () => {
  const msgs = [kamil(1, { prosby: [prosba('a')] })];
  assert.deepEqual(doSprawdzenia([{ id: 'z', status: 'w-toku', msgs }, { id: 'y', status: 'czeka', archiwum: true, msgs }]), []);
});

test('nowy stan prośby trafia do jej wiadomości, a znak „Kamil już ruszył” nie ginie', () => {
  const msgs = [kamil(1, { prosby: [prosba('a'), prosba('b', { stan: 'zrobione', wznowiona: true })] }), kamil(2)];
  const po = zProsba(zProsba(msgs, prosba('a', { stan: 'zrobione' })), prosba('b', { stan: 'zrobione' }));
  assert.deepEqual(po[0].prosby?.map((p) => [p.id, p.stan, !!p.wznowiona]), [['a', 'zrobione', false], ['b', 'zrobione', true]]);
  assert.equal(po[1], msgs[1]);
});

test('po połączeniu konta AI rusza to, co na nie czekało', () => {
  const bezKonta = (x: object = {}) => kamil(2, { dokoncz: true, czekaNaKonto: 100, ...x });
  const w = (id: string, m: object, x: object = {}) => ({ id, status: 'czeka', msgs: [kamil(1), m as ReturnType<typeof kamil>], ...x });
  const watki = [
    w('bez', bezKonta()),
    w('to', bezKonta({ polacz: 'claude/lokalny' })),
    w('inne', bezKonta({ polacz: 'chatgpt/firma' })),
    w('awaria', kamil(2, { dokoncz: true })), // inny powód: człowiek klika „Dokończ”
    w('dalej', bezKonta(), { kolejka: [{}] }),
    w('praca', bezKonta(), { status: 'w-toku' }),
    w('stara', bezKonta(), { archiwum: true }),
    { id: 'napisane', status: 'czeka', msgs: [bezKonta(), { id: 3, kto: 'ty' }] },
  ];
  assert.deepEqual(doDokonczenia(watki as never, 'claude/lokalny'), [{ zid: 'bez', od: 100 }, { zid: 'to', od: 100 }]);
});
