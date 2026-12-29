import assert from 'node:assert/strict';
import { test } from 'node:test';

import { bezTresci, dniDo, doBiblioteki, folderFiltra, folderyPlikow, kiedy, nazwaFolderu, pasujeDoFiltra, poKliknieciu, toObraz, widoczneFiltry, wyslijPliki, zUwagami } from '../src/app/plikiZlecenia.ts';

const plik = (nazwa: string, tresc = 'numer,brutto\nF1,10.00\n') => new File([tresc], nazwa);

test('każdy plik idzie na serwer do tego samego zlecenia, z treścią', async () => {
  const wyslane: { zlecenie: string; nazwa: string; tresc: string }[] = [];
  const uwagi = await wyslijPliki('z123', [{ nazwa: 'faktury.csv', rozmiar: 23, plik: plik('faktury.csv') }, { nazwa: 'opis.txt', rozmiar: 3, plik: plik('opis.txt', 'abc') }], async (z, f) => {
    wyslane.push({ zlecenie: z, nazwa: f.name, tresc: await f.text() });
  });
  assert.deepEqual(uwagi, []);
  assert.deepEqual(wyslane, [
    { zlecenie: 'z123', nazwa: 'faktury.csv', tresc: 'numer,brutto\nF1,10.00\n' },
    { zlecenie: 'z123', nazwa: 'opis.txt', tresc: 'abc' },
  ]);
});

test('odrzucony plik daje uwagę po ludzku, a reszta idzie dalej', async () => {
  const wyslane: string[] = [];
  const uwagi = await wyslijPliki('z1', [{ nazwa: 'film.mov', rozmiar: 2, plik: plik('film.mov') }, { nazwa: 'a.csv', rozmiar: 2, plik: plik('a.csv') }], async (_, f) => {
    if (f.name.endsWith('.mov')) throw new Error('Plik film.mov ma ponad 100 MB.');
    wyslane.push(f.name);
  });
  assert.deepEqual(wyslane, ['a.csv']);
  assert.deepEqual(uwagi, ['Plik film.mov ma ponad 100 MB.']);
  assert.equal(zUwagami('Gotowe.', uwagi), 'Gotowe.\n\nUwaga: Plik film.mov ma ponad 100 MB.');
  assert.equal(zUwagami('Gotowe.', []), 'Gotowe.');
});

test('plik, który dotarł, dostaje klucz do otwarcia; pominięty nie, a numery się nie przesuwają', async () => {
  const klucze: [number, string][] = [];
  const pliki = ['a.png', 'film.mov', 'a.png'].map((n) => ({ nazwa: n, rozmiar: 2, plik: plik(n) }));
  let nr = 0;
  const dolacz = async (_: string, f: File) => {
    nr += 1;
    if (f.name === 'film.mov') throw new Error('Plik film.mov ma ponad 100 MB.');
    return { klucz: `okno/z1/wejscie/${nr}` };
  };
  await wyslijPliki('z1', pliki, dolacz, (i, k) => klucze.push([i, k]));
  assert.deepEqual(klucze, [[0, 'okno/z1/wejscie/1'], [2, 'okno/z1/wejscie/3']]);
});

test('plik, który leży już na komputerze, idzie do zlecenia z treścią, a gdy go nie ma, zostaje uwaga', async () => {
  const wyslane: [string, string][] = [];
  const klucze: [number, string][] = [];
  const uwagi = await wyslijPliki(
    'z2',
    [{ nazwa: 'stary.csv', rozmiar: 3, klucz: 'pliki/x/stary.csv' }, { nazwa: 'znikl.pdf', rozmiar: 3, klucz: 'pliki/x/znikl.pdf' }, { nazwa: 'sama-nazwa.txt', rozmiar: 1 }],
    async (z, f) => {
      wyslane.push([f.name, await f.text()]);
      return { klucz: `${z}/${f.name}` };
    },
    (i, k) => klucze.push([i, k]),
    async (klucz, nazwa) => {
      if (klucz.endsWith('.pdf')) throw new Error(`Pliku ${nazwa} nie ma już na tym komputerze.`);
      return plik(nazwa, 'abc');
    },
  );
  assert.deepEqual(wyslane, [['stary.csv', 'abc']]);
  assert.deepEqual(klucze, [[0, 'z2/stary.csv']]);
  assert.deepEqual(uwagi, ['Pliku znikl.pdf nie ma już na tym komputerze.']);
});

test('miniaturę mają obrazy, które serwer umie pokazać', () => {
  assert.deepEqual(['a.PNG', 'b.jpeg', 'c.heic', 'd.svg', 'e.pdf', 'png'].filter(toObraz), ['a.PNG', 'b.jpeg', 'c.heic']);
});

test('błąd bez nazwy pliku dostaje nazwę z przodu', async () => {
  const uwagi = await wyslijPliki('z1', [{ nazwa: 'a.csv', rozmiar: 2, plik: plik('a.csv') }], async () => {
    throw new Error('Serwer Kamila nie odpowiada.');
  });
  assert.deepEqual(uwagi, ['a.csv: Serwer Kamila nie odpowiada.']);
});

test('do wiadomości idzie tylko nazwa i rozmiar', () => {
  assert.deepEqual(bezTresci([{ nazwa: 'a.csv', rozmiar: 2, plik: plik('a.csv') }]), [{ nazwa: 'a.csv', rozmiar: 2 }]);
  // Plik dołączony drugi raz leży już u Kamila: dalej da się go otworzyć z rozmowy.
  assert.deepEqual(bezTresci([{ nazwa: 'a.csv', rozmiar: 2, klucz: 'k' }]), [{ nazwa: 'a.csv', rozmiar: 2, klucz: 'k' }]);
});

test('ekran Pliki: tylko pliki z dysku, z tytułem zlecenia, gdy jest w aplikacji', () => {
  const teraz = new Date(2026, 11, 16, 15, 0);
  const s = (d: Date) => d.getTime() / 1000;
  const dysk = [
    { klucz: 'pliki/a/Zestawienie.xlsx', nazwa: 'Zestawienie.xlsx', rozmiar: 10, zmieniono: s(new Date(2026, 11, 16, 14, 5)), od: 'kamil' as const, zlecenie: null },
    { klucz: 'zlecenia-aplikacji/z1/wejscie/faktury.csv', nazwa: 'faktury.csv', rozmiar: 5, zmieniono: s(new Date(2026, 11, 15, 9)), od: 'ty' as const, zlecenie: 'z1' },
    { klucz: 'pliki/b/raport.pdf', nazwa: 'raport.pdf', rozmiar: 7, zmieniono: s(new Date(2025, 11, 3)), od: 'kamil' as const, zlecenie: null },
  ];
  const w = doBiblioteki(dysk, [{ id: 'z1', tytul: 'Faktury z listopada', klucze: ['pliki/a/Zestawienie.xlsx'] }], teraz);
  assert.deepEqual(
    w.map((p) => [p.nazwa, p.skad, p.kiedy, p.od, p.zlecenie]),
    [
      ['Zestawienie.xlsx', 'Faktury z listopada', 'dziś, 14:05', 'kamil', 'z1'],
      ['faktury.csv', 'Faktury z listopada', 'wczoraj', 'ty', 'z1'],
      ['raport.pdf', 'Zrobione przez Kamila', '3 grudnia 2025', 'kamil', undefined],
    ],
  );
  assert.deepEqual(doBiblioteki([], []), []);
  assert.equal(kiedy(s(new Date(2026, 10, 3)), teraz), '3 listopada');
});

test('panel Plików: bez plików tylko „Wszystkie”, bez zera', () => {
  assert.deepEqual(widoczneFiltry([], 'wszystkie'), [{ id: 'wszystkie', ile: null }]);
});

test('panel Plików: widać tylko filtry, w których coś jest, z liczbą', () => {
  const pliki = [
    { nazwa: 'raport.xlsx', od: 'kamil' as const },
    { nazwa: 'umowa.pdf', od: 'kamil' as const },
  ];
  assert.deepEqual(widoczneFiltry(pliki, 'wszystkie'), [
    { id: 'wszystkie', ile: 2 },
    { id: 'kamil', ile: 2 },
    { id: 'arkusze', ile: 1 },
    { id: 'pdf', ile: 1 },
  ]);
  // Wybrany filtr zostaje w panelu, nawet gdy jest pusty (bez liczby).
  assert.deepEqual(widoczneFiltry(pliki, 'ty').map((f) => f.id), ['wszystkie', 'kamil', 'ty', 'arkusze', 'pdf']);
  assert.equal(pasujeDoFiltra({ nazwa: 'Notatki.MD', od: 'ty' }, 'dokumenty'), true);
  assert.equal(pasujeDoFiltra({ nazwa: 'zrzut.PNG', od: 'ty' }, 'obrazy'), true);
});

test('„Ostatnio usunięte” są na końcu panelu i tylko wtedy, gdy coś w nich jest', () => {
  const pliki = [{ nazwa: 'umowa.pdf', od: 'kamil' as const }];
  assert.equal(widoczneFiltry(pliki, 'wszystkie').some((f) => f.id === 'usuniete'), false);
  assert.deepEqual(widoczneFiltry(pliki, 'wszystkie', 3).at(-1), { id: 'usuniete', ile: 3 });
  // Po przywróceniu ostatniego ekran nie znika spod ręki.
  assert.deepEqual(widoczneFiltry(pliki, 'usuniete', 0).at(-1), { id: 'usuniete', ile: null });
});

test('zaznaczanie: kliknięcie dodaje i zdejmuje, Shift bierze wszystko pomiędzy w obie strony', () => {
  const ids = ['a', 'b', 'c', 'd', 'e'];
  const jeden = poKliknieciu(ids, new Set(), 3, null, false);
  assert.deepEqual([...jeden], ['d']);
  assert.deepEqual([...poKliknieciu(ids, jeden, 1, 3, true)].sort(), ['b', 'c', 'd']);
  assert.deepEqual([...poKliknieciu(ids, jeden, 3, 3, false)], []);
  // Lista się skróciła (szukanie): Shift bez punktu zaczepienia działa jak zwykłe kliknięcie.
  assert.deepEqual([...poKliknieciu(['x'], new Set(), 0, 4, true)], ['x']);
});

test('ile dni zostało do zniknięcia pliku', () => {
  const teraz = new Date(2026, 11, 22, 12);
  const za = (h: number) => teraz.getTime() / 1000 + h * 3600;
  assert.deepEqual([dniDo(za(30 * 24), teraz), dniDo(za(5), teraz), dniDo(za(-5), teraz)], [30, 1, 0]);
});

test('termin zniknięcia widać dopiero w ostatnim tygodniu, a zachowany plik go nie ma', () => {
  const teraz = new Date(2026, 11, 22, 12);
  const za = (dni: number) => teraz.getTime() / 1000 + dni * 86_400;
  const p = (nazwa: string, reszta: object) => ({ klucz: `pliki/a/${nazwa}`, nazwa, rozmiar: 1, zmieniono: za(-20), od: 'kamil' as const, zlecenie: null, ...reszta });
  const w = doBiblioteki([p('a.pdf', { zniknie: za(4.5) }), p('b.pdf', { zniknie: za(8) }), p('c.pdf', { zniknie: null, zachowany: true }), p('d.pdf', { zniknie: za(-0.2) }), p('stary-serwer.pdf', {})], [], teraz);
  assert.deepEqual(w.map((x) => x.znika), [5, undefined, undefined, 0, undefined]);
  assert.deepEqual(w.map((x) => x.zachowany), [false, false, true, false, false]);
  assert.deepEqual(widoczneFiltry(w, 'wszystkie').at(-1), { id: 'znikna', ile: 2 });
  assert.equal(widoczneFiltry(w.slice(1, 3), 'wszystkie').some((f) => f.id === 'znikna'), false);
});

test('plik stałego zadania kopiuje serwer; bez tej drogi nic nie idzie, a w historii nie zostaje', async () => {
  const p = [{ nazwa: 'cennik.csv', rozmiar: 0, zadanie: '7' }];
  const klucze: [number, string][] = [];
  const kopie: string[][] = [];
  const nieTedy = async () => assert.fail('nie tędy');
  const uwagi = await wyslijPliki('z9', p, nieTedy, (i, k) => klucze.push([i, k]), nieTedy, async (...a) => {
    kopie.push(a);
    return { klucz: 'okno/z9/wejscie/cennik.csv' };
  });
  assert.deepEqual([uwagi, kopie, klucze], [[], [['z9', '7', 'cennik.csv']], [[0, 'okno/z9/wejscie/cennik.csv']]]);
  assert.deepEqual(bezTresci(p), [{ nazwa: 'cennik.csv', rozmiar: 0 }]);
  const brak = await wyslijPliki('z9', p, nieTedy, undefined, undefined, async () => {
    throw new Error('Tego pliku nie ma już w tym stałym zadaniu.');
  });
  assert.deepEqual(brak, ['cennik.csv: Tego pliku nie ma już w tym stałym zadaniu.']);
});

test('foldery: alfabetycznie, z liczbą, a filtr folderu bierze tylko jego pliki', () => {
  const pliki = doBiblioteki(
    [
      { klucz: 'a', nazwa: 'umowa.docx', rozmiar: 1, zmieniono: 1, od: 'kamil', zlecenie: null, folder: 'Umowy' },
      { klucz: 'b', nazwa: 'oferta.pdf', rozmiar: 1, zmieniono: 1, od: 'ty', zlecenie: null, folder: 'Łódź' },
      { klucz: 'c', nazwa: 'skan.pdf', rozmiar: 1, zmieniono: 1, od: 'ty', zlecenie: null, folder: 'Umowy' },
      { klucz: 'd', nazwa: 'reszta.pdf', rozmiar: 1, zmieniono: 1, od: 'ty', zlecenie: null, folder: '' },
    ],
    [],
  );
  assert.deepEqual(folderyPlikow(pliki), [{ nazwa: 'Łódź', ile: 1 }, { nazwa: 'Umowy', ile: 2 }]);
  assert.deepEqual(pliki.filter((p) => pasujeDoFiltra(p, 'folder:Umowy')).map((p) => p.klucz), ['a', 'c']);
  assert.equal(folderFiltra('folder:pdf'), 'pdf');
  assert.equal(folderFiltra('pdf'), '');
  assert.deepEqual(widoczneFiltry(pliki, 'folder:Umowy').map((f) => f.id), ['wszystkie', 'kamil', 'ty', 'dokumenty', 'pdf']);
});

test('nazwa folderu: ten sam folder mimo innej wielkości liter i odstępów', () => {
  const foldery = [{ nazwa: 'Umowy 2026', ile: 1 }];
  assert.equal(nazwaFolderu('  umowy   2026 ', foldery), 'Umowy 2026');
  assert.equal(nazwaFolderu(' Nowe  sprawy ', foldery), 'Nowe sprawy');
  assert.equal(nazwaFolderu('   ', foldery), '');
});
