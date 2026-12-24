import assert from 'node:assert/strict';
import { test } from 'node:test';
import { bloki } from '../src/ui/bloki.ts';

const a = (tekst: string) => ({ typ: 'akapit', tekst });

test('lista pod akapitem bez pustej linii jest listą', () => {
  assert.deepEqual(bloki('Źródła:\n- [A](https://a.pl)\n- B\nKoniec'), [
    a('Źródła:'),
    { typ: 'lista', od: null, punkty: [[a('[A](https://a.pl)')], [a('B')]] },
    a('Koniec'),
  ]);
});

test('punkty w punktach i numeracja przez puste linie', () => {
  assert.deepEqual(bloki('1. Raz\n   - pod\n\n2. Dwa\n   dalej'), [
    { typ: 'lista', od: 1, punkty: [[a('Raz'), { typ: 'lista', od: null, punkty: [[a('pod')]] }], [a('Dwa\ndalej')]] },
  ]);
  assert.equal((bloki('3. Trzy')[0] as { od: number }).od, 3);
});

test('data w zdaniu nie robi się listą', () => {
  assert.deepEqual(bloki('Termin mija\n12. grudnia'), [a('Termin mija\n12. grudnia')]);
});

test('tabela: kwoty do prawej, brakujące komórki puste, kreska w komórce', () => {
  assert.deepEqual(bloki('Zestawienie:\n| Klient | Kwota |\n|---|---|\n| ABC \\| Syn | 1 230,00 zł |\n| **Razem** | **5** |\n| XYZ |\n\nDalej'), [
    a('Zestawienie:'),
    {
      typ: 'tabela',
      naglowki: ['Klient', 'Kwota'],
      wiersze: [['ABC | Syn', '1 230,00 zł'], ['**Razem**', '**5**'], ['XYZ', '']],
      doPrawej: [false, true],
    },
    a('Dalej'),
  ]);
});

test('kreska w zwykłym zdaniu to nie tabela, a niedokończony kod się pokazuje', () => {
  assert.deepEqual(bloki('Cena | opis\ndalej'), [a('Cena | opis\ndalej')]);
  assert.deepEqual(bloki('```js\nlet x = 1\n'), [{ typ: 'kod', tekst: 'let x = 1\n' }]);
});

test('nagłówek przed tekstem, linia i zwykłe akapity z enterami', () => {
  assert.deepEqual(bloki('## Wynik\nOk\ndruga\n\n---\n\nTrzeci'), [{ typ: 'naglowek', tekst: 'Wynik' }, a('Ok\ndruga'), { typ: 'linia' }, a('Trzeci')]);
  assert.deepEqual(bloki(''), []);
});
