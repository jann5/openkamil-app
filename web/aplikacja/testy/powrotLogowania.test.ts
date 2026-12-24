import assert from 'node:assert/strict';
import { test } from 'node:test';
import { czytajPowrot } from '../src/onboarding/czytajPowrot.ts';

test('powrót z logowania czyta kod i wydawcę', () => {
  assert.deepEqual(czytajPowrot('?code=abc&state=s1&iss=https%3A%2F%2Fprzyklad.test'), {
    state: 's1',
    code: 'abc',
    iss: 'https://przyklad.test',
    error: undefined,
  });
});

test('odmowa zgody też jest powrotem', () => {
  assert.equal(czytajPowrot('?state=s1&error=access_denied')?.error, 'access_denied');
});

test('zwykłe wejście na stronę nie jest powrotem', () => {
  for (const s of ['', '?lang=en', '?code=abc', '?state=s1', '?state=&code=abc']) assert.equal(czytajPowrot(s), null);
});
