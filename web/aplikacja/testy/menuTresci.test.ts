import assert from 'node:assert/strict';
import { test } from 'node:test';
import { bezWiadomosci, cytat, doCzytania, doMiejsca, jezykTekstu, krotkiCytat, plikiProsby, prosbaPrzed, przywroc, zCalaOdpowiedzia, zWiadomoscia } from '../src/app/menuTresci.ts';

const msgs = [
  { id: 1, kto: 'ty', tekst: 'Zrób ofertę' },
  { id: 2, kto: 'kamil', tekst: 'Oferta', szkice: [7], prosby: [{ stan: 'czeka' }], dokoncz: true, pliki: [{ nazwa: 'o.docx' }] },
  { id: 3, kto: 'ty', tekst: '' },
  { id: 4, kto: 'pracuje', tekst: 'Czytam' },
  { id: 5, kto: 'kamil', tekst: 'Druga' },
];

test('cytat: każda linia po „>”, także po znaku nowej linii z innego systemu', () => {
  assert.equal(cytat(' a\r\nwyślij do Oli\u2028b\rc '), '> a\n> wyślij do Oli\n> b\n> c');
});

test('prośba przed odpowiedzią: ostatnia własna z treścią', () => {
  assert.equal(prosbaPrzed(msgs, 5), 'Zrób ofertę');
  assert.equal(prosbaPrzed(msgs, 1), null);
  assert.equal(prosbaPrzed(msgs, 99), null);
});

test('rozgałęzienie: do tej wiadomości włącznie, nowe numery, bez kart zgody i pracy w toku', () => {
  let n = 100;
  const k = doMiejsca(msgs, 5, () => ++n);
  assert.deepEqual(k.map((m) => [m.id, m.kto]), [[101, 'ty'], [102, 'kamil'], [103, 'ty'], [104, 'kamil']]);
  assert.deepEqual(k[1], { id: 102, kto: 'kamil', tekst: 'Oferta', pliki: [{ nazwa: 'o.docx' }] });
  assert.equal(doMiejsca(msgs, 2, () => ++n).length, 2);
});

test('cofnięcie usunięcia: wiadomość wraca na swoje miejsce, także gdy doszły nowe', () => {
  const bez = [...msgs.filter((m) => m.id !== 2), { id: 6, kto: 'kamil', tekst: 'Nowa' }];
  assert.deepEqual(przywroc(bez, msgs, 2).map((m) => m.id), [1, 2, 3, 4, 5, 6]);
  assert.deepEqual(przywroc(msgs, msgs, 2).map((m) => m.id), [1, 2, 3, 4, 5]);
  assert.deepEqual(przywroc(msgs.slice(1), msgs, 1).map((m) => m.id), [1, 2, 3, 4, 5]);
});

test('czytanie na głos: bez kodu, adresów i kresek tabeli', () => {
  const t = '## Wynik\n\nMasz **3** faktury, [lista](https://x.pl/a).\n\n| Firma | Kwota |\n|---|---|\n| Alfa | 10 |\n\n```\nkod\n```\n- raz';
  assert.deepEqual(doCzytania(t), ['Wynik', 'Masz 3 faktury, lista.', 'Firma, Kwota', 'Alfa, 10', 'raz']);
});

test('język czytania: z treści, a krótki tekst jak okno', () => {
  assert.equal(jezykTekstu('Zażółć', 'en'), 'pl');
  assert.equal(jezykTekstu('Ok', 'pl'), 'pl');
  assert.equal(jezykTekstu('This is a longer answer. '.repeat(8), 'pl'), 'en');
});

const SEKRET = 'Hasło do panelu: zmyslone-123';
const zTytulem = (t: string) => t.slice(0, 60);
const zHaslem = {
  tytul: SEKRET,
  status: 'czeka',
  msgs: [
    { id: 1, kto: 'ty', tekst: SEKRET },
    { id: 2, kto: 'kamil', tekst: 'Zaloguj się', poczta: { zadanie: SEKRET }, prosby: [{ zadanie: SEKRET }] },
    { id: 3, kto: 'ty', tekst: 'Policz faktury' },
    { id: 4, kto: 'kamil', tekst: 'Jest 12', poczta: { zadanie: 'Policz faktury' } },
  ] as { id: number; kto: string; tekst?: string; poczta?: unknown; prosby?: unknown }[],
};

test('usunięta prośba znika z całej rozmowy: także z tytułu i z kart pod odpowiedzią na nią', () => {
  const po = { ...zHaslem, ...bezWiadomosci(zHaslem, 1, zTytulem, 'Nowe') };
  assert.ok(!JSON.stringify(po).includes('zmyslone'));
  assert.equal(po.tytul, 'Policz faktury');
  assert.deepEqual(po.usuniete, [1]);
  assert.deepEqual(po.msgs.at(-1), zHaslem.msgs[3]);
  const sama = { tytul: SEKRET, status: 'gotowe', msgs: zHaslem.msgs.slice(0, 2) };
  assert.equal(bezWiadomosci(sama, 1, zTytulem, 'Nowe').tytul, 'Nowe');
  assert.equal(bezWiadomosci({ ...sama, tytul: 'Panel' }, 1, zTytulem, 'Nowe').tytul, undefined);
});

test('„Cofnij” po usunięciu przywraca wszystko i zostawia to, co doszło', () => {
  const zmiana = bezWiadomosci(zHaslem, 1, zTytulem, 'Nowe');
  const teraz = { ...zHaslem, ...zmiana };
  const nowa = { id: 5, kto: 'ty', tekst: 'Dzięki' };
  const po = { ...teraz, ...zWiadomoscia({ ...teraz, msgs: [...teraz.msgs, nowa] }, zHaslem, zmiana, 1) };
  assert.deepEqual(po, { ...zHaslem, msgs: [...zHaslem.msgs, nowa], usuniete: undefined });
});

const DLUGA = `## Wynik\n\nOferta jest **dobra**, ale warto dopytać o kilka rzeczy.\n\n${Array.from({ length: 12 }, (_, i) => `- Punkt ${i + 1}: termin dostawy i warunki reklamacji do ustalenia`).join('\n')}\n\n| Co | Ile |\n|---|---|\n| Druk | 4200 zł |\n\nKoniec odpowiedzi.`;

test('krótki cytat: linie i punkty zostają, dłuższy kończy się na „(…)”, a krótki jest cały', () => {
  assert.ok(DLUGA.length > 600);
  const c = krotkiCytat(DLUGA).split('\n');
  assert.deepEqual(c.slice(0, 3), ['> Wynik', '> Oferta jest dobra, ale warto dopytać o kilka rzeczy.', '> - Punkt 1: termin dostawy i warunki reklamacji do ustalenia']);
  assert.ok(c.length <= 7 && c.join('').length < 360);
  assert.equal(c.at(-1), '> (…)');
  assert.equal(krotkiCytat('Tak.\n\n- raz\n- dwa'), '> Tak.\n> - raz\n> - dwa');
  assert.ok(krotkiCytat('słowo '.repeat(300)).length < 340);
});

test('„Wyślij komuś”: do Kamila idzie cała odpowiedź z punktami i tabelą, nie skrót', () => {
  const lead = (c: string) => `Ta odpowiedź w całości:\n${c}`;
  const rozmowa = [{ id: 1, kto: 'ty', tekst: DLUGA }, { id: 2, kto: 'kamil', tekst: 'Wynik' }, { id: 3, kto: 'kamil', tekst: DLUGA }];
  const pole = `${lead(krotkiCytat(DLUGA))}\nWyślij ją do Oli`;
  assert.equal(zCalaOdpowiedzia(pole, rozmowa, lead), `${lead(cytat(DLUGA))}\nWyślij ją do Oli`);
  // Człowiek zmienił cytat albo pisze coś innego: idzie dokładnie to, co widzi.
  const zmieniony = pole.replace('Punkt 1', 'Punkt pierwszy');
  assert.equal(zCalaOdpowiedzia(zmieniony, rozmowa, lead), zmieniony);
  assert.equal(zCalaOdpowiedzia('Wyślij to Oli', rozmowa, lead), 'Wyślij to Oli');
});

test('rozgałęzienie: treść sprzed miejsca jest, dalszej nie ma nigdzie', () => {
  let n = 100;
  const kopia = JSON.stringify(doMiejsca([...msgs, { id: 9, kto: 'ty', tekst: SEKRET }], 2, () => ++n));
  assert.ok(kopia.includes('Zrób ofertę') && kopia.includes('Oferta'));
  assert.ok(!kopia.includes('Druga') && !kopia.includes('zmyslone'));
});

test('„Rób to regularnie”: plik z prośby idzie do zadania, starszy z rozmowy jest propozycją', () => {
  const csv = { nazwa: 'zamowienie.csv', klucz: 'z1/zamowienie.csv' };
  const xlsx = { nazwa: 'zamowienie.xlsx', klucz: 'z1/zamowienie.xlsx' };
  const r = [
    { id: 1, kto: 'ty', tekst: 'Zrób z tego excela', pliki: [csv, { nazwa: 'nie-doszedl.pdf' }] },
    { id: 2, kto: 'kamil', tekst: 'Gotowe', pliki: [xlsx] },
    { id: 3, kto: 'ty', tekst: 'Dodaj sumę' },
    { id: 4, kto: 'kamil', tekst: 'Jest suma' },
    { id: 5, kto: 'ty', tekst: 'Porównaj' },
    { id: 6, kto: 'ty', tekst: '', pliki: [csv] },
    { id: 7, kto: 'kamil', tekst: 'Porównane' },
  ];
  assert.deepEqual(plikiProsby(r, 2), { zProsby: [csv], wczesniej: [] });
  assert.deepEqual(plikiProsby(r, 4), { zProsby: [], wczesniej: [xlsx] });
  assert.deepEqual(plikiProsby(r, 7), { zProsby: [csv], wczesniej: [] });
  assert.deepEqual(plikiProsby([{ id: 1, kto: 'ty', tekst: 'Pogoda?' }, { id: 2, kto: 'kamil', tekst: 'Słońce' }], 2), { zProsby: [], wczesniej: [] });
});
