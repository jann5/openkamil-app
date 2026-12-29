import assert from 'node:assert/strict';
import { test } from 'node:test';

import { Nasluch, sluchajOkna } from '../src/onboarding/naZywo.ts';

function nasluch() {
  const wyslane: Record<string, unknown>[] = [];
  const slady: string[] = [];
  const n = new Nasluch({
    karta: 'k1',
    wyslij: (t) => void wyslane.push(t),
    zmiana: (z) => void slady.push(`zmiana ${z.rozmowa}`),
    pisze: (p) => void slady.push(`pisze ${p.tekst}`),
    niepewne: () => void slady.push('spis'),
    stan: (x) => void slady.push(x ? 'na żywo' : 'zwykle'),
  });
  return { n, wyslane, slady, ostatnie: () => slady.splice(0) };
}
const zmiana = (seria: string, nr: number, rozmowa = 'z1') => ({ typ: 'zmiana', seria, nr, rozmowa, przed: '1', po: '2', epoka: 'e' });

test('zmiany idą na żywo dopiero po odpowiedzi komputera, a każda luka kończy się zwykłym spisem', () => {
  const { n, wyslane, ostatnie } = nasluch();
  n.polaczony(true);
  assert.deepEqual(wyslane, [{ typ: 'slucham', karta: 'k1', rozmowa: null }]);
  n.odbierz(zmiana('a', 4));
  assert.deepEqual(ostatnie(), [], 'sprzed odpowiedzi: zobaczy ją spis');
  n.odbierz({ typ: 'slucham', seria: 'a', nr: 4 });
  assert.deepEqual(ostatnie(), ['na żywo', 'spis']);
  n.odbierz(zmiana('a', 5));
  n.odbierz(zmiana('a', 5));
  assert.deepEqual(ostatnie(), ['zmiana z1'], 'powtórzona nic nie robi');
  n.odbierz(zmiana('a', 7));
  n.odbierz(zmiana('a', 8));
  assert.deepEqual(ostatnie(), ['spis', 'zmiana z1']);
  n.odnow();
  n.odbierz({ typ: 'slucham', seria: 'a', nr: 8 });
  assert.deepEqual(ostatnie(), []);
  n.odbierz({ typ: 'slucham', seria: 'a', nr: 9 });
  assert.deepEqual(ostatnie(), ['spis'], 'dziewiąta przepadła');
  n.odbierz(zmiana('b', 1));
  assert.deepEqual(ostatnie(), ['spis'], 'komputer wstał od nowa');
});

test('zerwane połączenie, milczący komputer i strona w tle wracają do zwykłego pytania', () => {
  const { n, wyslane, ostatnie } = nasluch();
  const gotowe = () => {
    n.polaczony(true);
    n.odbierz({ typ: 'slucham', seria: 'a', nr: 0 });
    assert.deepEqual(ostatnie(), ['na żywo', 'spis']);
  };
  gotowe();
  n.rozlaczony();
  assert.deepEqual(ostatnie(), ['zwykle']);
  gotowe();
  n.odnow();
  n.odnow();
  assert.deepEqual(ostatnie(), []);
  n.odnow();
  assert.deepEqual(ostatnie(), ['zwykle']);
  gotowe();
  n.widoczna(false);
  assert.deepEqual(ostatnie(), ['zwykle']);
  assert.deepEqual(wyslane.at(-1), { typ: 'slucham', karta: 'k1', koniec: true });
  n.odbierz({ typ: 'slucham', seria: 'a', nr: 0 });
  const ile = wyslane.length;
  n.odnow();
  assert.deepEqual([ostatnie(), wyslane.length], [[], ile], 'w tle nie słucha');
  n.widoczna(true);
  assert.equal(wyslane.length, ile + 1);
  n.polaczony(false);
  n.odnow();
  assert.equal(wyslane.length, ile + 1, 'starsza aplikacja na komputerze nie zna tej wiadomości');
});

test('to, co Kamil robi teraz, dotyczy tylko otwartej rozmowy', () => {
  const { n, wyslane, ostatnie } = nasluch();
  n.polaczony(true);
  n.odbierz({ typ: 'slucham', seria: 'a', nr: 0 });
  ostatnie();
  n.otwarta('z1');
  assert.deepEqual(wyslane.at(-1), { typ: 'slucham', karta: 'k1', rozmowa: 'z1' });
  assert.equal(n.odbierz({ typ: 'pisze', rozmowa: 'z1', wiadomosc: 2, tekst: 'Czytam', teraz: null }), true);
  n.odbierz({ typ: 'pisze', rozmowa: 'z2', wiadomosc: 2, tekst: 'Obca', teraz: null });
  assert.deepEqual(ostatnie(), ['pisze Czytam']);
  assert.equal(n.odbierz({ typ: 'wynik' }), false);
});

test('okno pyta o spis tylko po zmianie, odpoczywa po pustej odpowiedzi, a po nieudanym pytaniu próbuje jeszcze raz', async () => {
  const slady: string[] = [];
  const odpowiedzi: (string | number)[] = ['5', '5', '6', '6', 0, '6', 404];
  const spisy = [true, false, true];
  await sluchajOkna({
    czekaj: async (nr) => {
      slady.push(`czekam ${nr}`);
      const o = odpowiedzi.shift()!;
      if (typeof o === 'number') throw Object.assign(new Error('x'), { kod: o });
      return { nr: o };
    },
    odswiez: async () => (slady.push('spis'), spisy.shift()!),
    stan: (x) => void slady.push(x ? 'na żywo' : 'zwykle'),
    pauza: async () => void slady.push('pauza'),
    zyje: () => true,
  });
  assert.deepEqual(
    slady.filter((x) => x !== 'na żywo'),
    ['czekam ', 'spis', 'czekam 5', 'pauza', 'czekam 5', 'spis', 'pauza', 'czekam 5', 'spis', 'czekam 6', 'zwykle', 'pauza', 'czekam 6', 'pauza', 'czekam 6', 'zwykle'],
  );
});
