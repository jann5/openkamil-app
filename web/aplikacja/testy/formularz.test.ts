import assert from 'node:assert/strict';
import { test } from 'node:test';
import { doWyslania, koniec, naStart, przelacz, zFormularzami } from '../src/app/formularzLogika.ts';
import { bezWiadomosci, doMiejsca, zWiadomoscia } from '../src/app/menuTresci.ts';

const pole = (o: object) => ({ nazwa: 'Pole', rodzaj: 'tekst', opcje: [] as string[], propozycja: '', na_zewnatrz: false, odpowiedz: null as string | null, ...o });

test('pola startują z tym, co Kamil już wie, a dzień z godziną w zapisie pola w oknie', () => {
  assert.deepEqual(naStart([pole({ propozycja: '1200 zł', rodzaj: 'kwota' }), pole({ rodzaj: 'data_godzina', propozycja: '2026-12-31 14:30' }), pole({})]), ['1200 zł', '2026-12-31T14:30', '']);
});

test('wybór: jedna odpowiedź się zastępuje, kilka zbiera, ponowny klik odznacza', () => {
  const jeden = pole({ rodzaj: 'wybor', opcje: ['A', 'B'] });
  assert.equal(przelacz(jeden, '', 'A'), 'A');
  assert.equal(przelacz(jeden, 'A', 'B'), 'B');
  assert.equal(przelacz(jeden, 'B', 'B'), '');
  const kilka = pole({ rodzaj: 'wybor_kilka', opcje: ['A', 'B', 'C'] });
  assert.equal(przelacz(kilka, 'C', 'A'), 'A; C');
  assert.equal(przelacz(kilka, 'A; C', 'A'), 'C');
});

test('puste pola nie jadą, numery zostają', () => {
  assert.deepEqual(doWyslania([' ', ' Ola ', '']), { 1: 'Ola' });
});

test('po wypełnieniu widać, kto zdecydował', () => {
  const f = (stan: 'czeka' | 'gotowe' | 'wygaslo', odpowiedz: string | null = null, zdaniem = false) => koniec({ stan, zdaniem, pola: [pole({ odpowiedz })] });
  assert.equal(f('czeka'), null);
  assert.equal(f('gotowe', 'Ola'), 'wypelnione');
  assert.equal(f('gotowe'), 'kamil');
  assert.equal(f('gotowe', null, true), 'zdaniem');
  assert.equal(f('wygaslo'), 'wygaslo');
  assert.equal(koniec({ stan: 'gotowe', zdaniem: false, pola: [pole({ rodzaj: 'tajne' })] }), 'bezHasla');
  assert.equal(koniec({ stan: 'gotowe', zdaniem: false, pola: [pole({ rodzaj: 'tajne', aplikacja: 'crm' })] }), 'bezKlucza');
});

test('formularz w trakcie pracy staje pod „pracuje” i znika, gdy Kamil go wycofa', () => {
  const msgs = [{ id: 1, kto: 'ty' }, { id: 2, kto: 'pracuje' }] as { id: number; kto: string; formularze?: string[] }[];
  assert.equal(zFormularzami(msgs, []), null);
  const z = zFormularzami(msgs, ['f1'])!;
  assert.deepEqual(z[1].formularze, ['f1']);
  assert.equal(zFormularzami(z, ['f1']), null);
  assert.equal(zFormularzami(z, [])![1].formularze, undefined);
  assert.equal(zFormularzami([{ id: 1, kto: 'kamil' }], ['f1']), null);
});

test('usunięta prośba zabiera formularz pod odpowiedzią, „Cofnij” oddaje, kopia rozmowy go nie ma', () => {
  const r = { tytul: 'T', status: 'czeka', msgs: [{ id: 1, kto: 'ty', tekst: 'Zrób umowę' }, { id: 2, kto: 'kamil', tekst: 'Potrzebuję danych', formularze: ['f1'] }] };
  const zmiana = bezWiadomosci(r, 1, (t) => t, 'Nowa');
  assert.equal((zmiana.msgs![0] as { formularze?: string[] }).formularze, undefined);
  const wraca = zWiadomoscia({ ...r, ...zmiana }, r, zmiana, 1);
  assert.deepEqual((wraca.msgs![1] as { formularze?: string[] }).formularze, ['f1']);
  assert.equal('formularze' in doMiejsca(r.msgs, 2, () => 9)[1], false);
});
