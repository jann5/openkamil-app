import assert from 'node:assert/strict';
import test from 'node:test';
import type { OsobaPytania } from '../src/onboarding/apiAi.ts';
import { glosy, poKolei, stanPytania } from '../src/app/pytanieDane.ts';

const os = (imie: string, stan: OsobaPytania['stan'], wybor: string | null = null): OsobaPytania => ({ imie, stan, wybor, slowa: '', kiedy: null, powod: null });
const runda = (stan: 'zbiera' | 'wysyla' | 'wyslane' | 'nieudane') => ({ id: 1, poczatek: '', termin: '', stan });

test('odpowiedzi są na górze, a w grupie zostaje kolejność z pytania', () => {
  const lista = [os('Ola', 'odmowa'), os('Jan', 'czeka'), os('Ewa', 'odpowiedz'), os('Bob', 'nie_doszlo'), os('Ala', 'odpowiedz')];
  assert.deepEqual(poKolei(lista).map((o) => o.imie), ['Ewa', 'Ala', 'Jan', 'Bob', 'Ola']);
  assert.equal(lista[0].imie, 'Ola'); // lista z serwera bez zmian
});

test('głosy liczą tylko odpowiedzi, także opcję bez głosów', () => {
  const osoby = [os('Ewa', 'odpowiedz', 'Tak'), os('Jan', 'odmowa', 'Tak'), os('Ala', 'odpowiedz')];
  assert.deepEqual(glosy({ opcje: ['Tak', 'Nie'], osoby }), [
    { opcja: 'Tak', kto: ['Ewa'] },
    { opcja: 'Nie', kto: [] },
  ]);
});

test('wstrzymane pytanie nie obiecuje podsumowania, a wysłane zostaje wysłane', () => {
  assert.equal(stanPytania(null, true), 'zaplanowane');
  assert.equal(stanPytania(null, false), 'wstrzymane');
  assert.equal(stanPytania(runda('zbiera'), true), 'zbiera');
  assert.equal(stanPytania(runda('zbiera'), false), 'stoi');
  assert.equal(stanPytania(runda('wysyla'), false), 'stoi');
  assert.equal(stanPytania(runda('wyslane'), false), 'wyslane');
  assert.equal(stanPytania(runda('nieudane'), false), 'nieudane');
});
