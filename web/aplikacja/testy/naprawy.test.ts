import assert from 'node:assert/strict';
import { test } from 'node:test';

import { czekajacaNaprawa, miejsceNaprawy, obserwujNaprawe, rozbijCel, wezNaprawe, zacznijNaprawe } from '../src/app/naprawy.ts';

test('każda rozłączona rzecz ma swoje miejsce w oknie', () => {
  assert.deepEqual(miejsceNaprawy('ai:claude/default'), { gdzie: 'ai', konto: 'claude/default' });
  assert.deepEqual(miejsceNaprawy('ai'), { gdzie: 'ai', konto: null });
  for (const id of ['slack', 'teams', 'telegram', 'discord']) assert.deepEqual(miejsceNaprawy(id), { gdzie: 'komunikator', id });
  assert.deepEqual(miejsceNaprawy('poczta:ab12'), { gdzie: 'ustawienia', strona: 'poczta' });
  assert.deepEqual(miejsceNaprawy('aplikacja'), { gdzie: 'ustawienia', strona: 'aplikacje' }); // skrócony przycisk z Telegrama
  assert.deepEqual(miejsceNaprawy('notion'), { gdzie: 'ustawienia', strona: 'wiedza' });
  assert.equal(miejsceNaprawy('cos-nowego:1'), null);
});

test('id może mieć w sobie dwukropek', () => assert.deepEqual(rozbijCel('aplikacja:moja:2'), ['aplikacja', 'moja:2']));

test('naprawę bierze jedna, właściwa strona i tylko raz', () => {
  let ile = 0;
  const koniec = obserwujNaprawe(() => (ile += 1));
  zacznijNaprawe('poczta:ab12');
  assert.equal(ile, 1);
  assert.equal(wezNaprawe(['aplikacja']), null);
  assert.equal(czekajacaNaprawa(), 'poczta:ab12');
  assert.deepEqual(wezNaprawe(['poczta']), ['poczta', 'ab12']);
  assert.equal(wezNaprawe(['poczta']), null);
  koniec();
  zacznijNaprawe('slack');
  assert.equal(ile, 2); // wzięcie też budzi strony, a po wypisaniu już nic
  zacznijNaprawe(null);
});
