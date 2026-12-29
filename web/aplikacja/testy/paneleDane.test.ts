import assert from 'node:assert/strict';
import { test } from 'node:test';

import { chwila, czemu, glownaKolumna, kolumnaTytulu, liczba, miejsc, ocena, okresSlowem, okresy, podpisy, podpisyOsi, podzialka, pole, porownanie, tabela } from '../src/app/paneleDane.ts';

const bez = (s: string) => s.replace(/[\u00a0\u202f]/g, ' ');

test('liczby: cała kolumna z groszami albo bez, procent bez odstępu', () => {
  assert.equal(miejsc([1, 2.5]), 1);
  assert.equal(miejsc([1, 2.5], 'zł'), 2);
  assert.equal(miejsc([1, 200], 'zł'), 2);
  assert.equal(miejsc([1.25, null]), 2);
  assert.equal(bez(liczba(8610, 0, 'zł')), '8 610 zł');
  assert.equal(liczba(12.5, 1, '%'), '12,5%');
  assert.equal(liczba(null), 'brak danych');
});

test('oś: okrągłe wartości z zerem i jedna skala podpisów', () => {
  assert.deepEqual(podzialka(0, 118400), [0, 30000, 60000, 90000, 120000]);
  assert.deepEqual(podzialka(0, 3, true), [0, 1, 2, 3]);
  assert.deepEqual(podzialka(0, 0), [0, 0.25, 0.5, 0.75, 1]);
  assert.ok(podzialka(-20, 100)[0] < 0 && podzialka(-20, 100).includes(0));
  assert.deepEqual(podpisyOsi([0, 40000, 80000]).map(bez), ['0', '40 tys.', '80 tys.']);
  assert.deepEqual(podpisyOsi([0, 0.5, 1]), ['0', '0,5', '1,0']);
});

test('daty z danych: jak pisze człowiek, a rok na osi tylko gdy potrzebny', () => {
  assert.equal(pole('2026-11-24'), '24 lis 2026');
  assert.equal(pole('2026-11-24 14:05'), '24 lis 2026, 14:05');
  assert.equal(pole('2026-11-24T00:00:00'), '24 lis 2026');
  assert.equal(pole('2026-12'), 'gru 2026');
  assert.equal(pole('FV 118/11/2026'), 'FV 118/11/2026');
  assert.equal(pole(true), 'tak');
  assert.deepEqual(podpisy(['2026-12-01', '2026-12-02']), ['1 gru', '2 gru']);
  assert.deepEqual(podpisy(['2026-12-31', '2027-01-01']), ['31 gru 2026', '1 sty 2027']);
  assert.deepEqual(podpisy(['2026-07-01', '2026-08-01 00:00']), ['lip', 'sie']); // miesiąc po miesiącu
  assert.deepEqual(podpisy(['2026-12-01', '2027-01-01']), ['gru 2026', 'sty 2027']);
  assert.deepEqual(podpisy(['2026-12-01']), ['1 gru']);
});

test('chwila odczytu: dziś, wczoraj, jutro albo data', () => {
  const teraz = new Date(2026, 11, 15, 9, 30);
  const o = (d: number, m = 11, r = 2026) => chwila(new Date(r, m, d, 7, 0).toISOString(), teraz);
  assert.equal(o(15), 'dziś o 7:00');
  assert.equal(o(14), 'wczoraj o 7:00');
  assert.equal(o(16), 'jutro o 7:00');
  assert.equal(o(24, 10), '24 lis o 7:00');
  assert.equal(o(24, 10, 2025), '24 lis 2025 o 7:00');
});

test('okresy do wyboru: bieżący na początku, potem coraz starsze', () => {
  const m = okresy({ rodzaj: 'miesiac', od: '2026-12-01', do: '2027-01-01', trwa: true });
  assert.equal(m.length, 13);
  assert.deepEqual(m[0], { dzien: '', nazwa: 'Grudzień 2026' });
  assert.deepEqual(m[12], { dzien: '2025-12-01', nazwa: 'Grudzień 2025' });
  const teraz = new Date(2026, 11, 16);
  const t = okresy({ rodzaj: 'tydzien', od: '2026-12-07', do: '2026-12-14', trwa: false }, teraz);
  assert.deepEqual(t.slice(0, 2).map((x) => x.dzien), ['', '2026-12-07']);
  assert.equal(t[0].nazwa, '14 gru – 20 gru 2026');
  const stary = okresy({ rodzaj: 'rok', od: '2015-01-01', do: '2016-01-01', trwa: false }, teraz);
  assert.deepEqual(stary.at(-1), { dzien: '2015-01-01', nazwa: '2015' });
  assert.equal(okresSlowem('kwartal', '2026-10-01'), 'IV kwartał 2026');
  assert.equal(okresSlowem('tydzien', '2026-12-28'), '28 gru 2026 – 3 sty 2027');
});

test('porównanie: procent tylko tam, gdzie coś mówi', () => {
  const zl = { jednostka: 'zł', porownanie: 'w listopadzie do tego dnia' };
  assert.deepEqual(porownanie(zl, 62840, 55900).map(bez), ['O 12% więcej', 'niż w listopadzie do tego dnia (55 900,00 zł)']);
  assert.deepEqual(porownanie(zl, 100, 0).map(bez), ['', 'W listopadzie do tego dnia: 0,00 zł']);
  assert.deepEqual(porownanie(zl, 5, 5).map(bez), ['Tyle samo', 'co w listopadzie do tego dnia (5,00 zł)']);
  assert.deepEqual(porownanie({ jednostka: '%', porownanie: '' }, 12.5, 10).map(bez), ['O 2,5 pkt proc. więcej', 'niż poprzednio (10%)']);
  assert.equal(porownanie(zl, 1001, 1000)[0], 'O <1% więcej');
  assert.equal(ocena('mniej', 5, 10), 'dobrze');
  assert.equal(ocena('wiecej', 5, 10), 'zle');
  assert.equal(ocena(null, 5, 10), null);
});

test('nieudany odczyt: co nie zadziałało i z kiedy są dane', () => {
  const teraz = new Date(2026, 11, 15, 9, 30);
  const kiedy = new Date(2026, 11, 14, 7, 0).toISOString();
  assert.equal(czemu({ blad: { rodzaj: 'baza', co: 'Sklep', kiedy }, kiedy, dane: {} }, teraz), 'Baza „Sklep” nie odpowiedziała. Ostatnie dane: wczoraj o 7:00.');
  assert.equal(czemu({ blad: { rodzaj: 'odczyt', co: 'Formularz nie działa', kiedy }, kiedy: null, dane: null }, teraz), 'Formularz nie działa. Brak danych.');
  assert.equal(czemu({ blad: null, kiedy, dane: {} }), '');
});

test('tabela: liczby, suma i kolumna, która zostaje po prawej na telefonie', () => {
  const t = tabela(
    {
      kolumny: [
        { nazwa: 'Klient', typ: 'tekst' },
        { nazwa: 'Dni', typ: 'liczba' },
        { nazwa: 'Kwota', typ: 'kwota' },
        { nazwa: 'Termin', typ: 'data' },
      ],
      wiersze: [
        ['Studio Linia', 4, 2214.5, '2026-12-11'],
        ['Meble', 21, null, null],
      ],
      suma: { Kwota: 2214.5 },
    },
    'zł',
  );
  assert.deepEqual(t.wiersze.map((w) => w.map(bez)), [
    ['Studio Linia', '4', '2 214,50 zł', '11 gru 2026'],
    ['Meble', '21', 'brak danych', ''],
  ]);
  assert.deepEqual(t.suma?.map(bez), ['Razem', '', '2 214,50 zł', '']);
  assert.equal(glownaKolumna(t.kolumny), 2);
});

test('tabela: waluta przy kwocie tylko wtedy, gdy nie ma jej w nazwie i to jest waluta', () => {
  const jedna = (nazwa: string, jednostka: string) => bez(tabela({ kolumny: [{ nazwa, typ: 'kwota' }], wiersze: [[1445.5]] }, jednostka).wiersze[0][0]);
  assert.equal(jedna('Wartość', 'zł'), '1 445,50 zł');
  assert.equal(jedna('Wartość zł', 'zł'), '1 445,50');
  assert.equal(jedna('Cena', 'szt.'), '1 445,50');
});

test('spis na telefonie: tytułem jest to, co rozróżnia wiersze', () => {
  const kolumny = ['Etap', 'Imię', 'Od', 'Oczekiwania'].map((nazwa, nr) => ({ nazwa, liczbowa: nr === 3, kwota: false }));
  const typy = ['tekst', 'tekst', 'data', 'liczba'];
  const wiersze = ['Ala', 'Ola', 'Ela', 'Iza'].map((x, nr) => ['rozmowa', x, `${nr + 1} gru`, `${nr}`]);
  assert.equal(kolumnaTytulu(kolumny, typy, wiersze), 1);
  assert.equal(kolumnaTytulu(kolumny, typy, wiersze.slice(0, 3)), 0); // za mało wierszy, żeby zgadywać
  assert.equal(kolumnaTytulu(kolumny, typy, wiersze.map((w) => ['rozmowa', 'Ala', ...w.slice(2)])), 0);
  assert.equal(kolumnaTytulu(kolumny, typy, wiersze.map((w, nr) => [`${nr}`, ...w.slice(1)])), 0);
});
