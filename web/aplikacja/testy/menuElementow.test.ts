import assert from 'node:assert/strict';
import { test } from 'node:test';
import { daSieNaPdf, menuFaktu, menuListy, menuPliku, menuPolaczenia, menuUmiejetnosci, menuWiersza, menuZadania } from '../src/app/menuElementow.ts';
import { ulozMenu, WIDOCZNYCH, type ListaMenu, type PozycjaMenu } from '../src/app/menuLogika.ts';

const nic = () => {};
const uloz = (l: ListaMenu) => ulozMenu(l, 'Więcej').filter((x): x is PozycjaMenu => x !== '-');
const ids = (l: ListaMenu) => uloz(l).map((x) => x.id).join(' ');
const zadanie = { uruchom: nic, przelacz: nic, pora: nic, wyniki: nic, kopia: nic, usun: nic };
const plik = { otworz: nic, pokaz: nic, daj: nic, pdf: nic, pobierz: nic, folder: nic, zachowaj: nic, usun: nic };

test('usuwanie i odłączanie na dole i na czerwono, najwyżej osiem pozycji', () => {
  const fakt = { popraw: nic, przypnij: nic, przenies: nic, historia: nic, zapomnij: nic, przywroc: nic };
  for (const m of [
    menuPliku({ nazwa: 'a.docx' }, plik),
    menuZadania({ on: true, naZywo: { ostatnio: 'x', kopiowalne: true } }, zadanie),
    menuFaktu({ aktualny: true, zakres: 'osoba', lekcja: false }, fakt),
    menuUmiejetnosci({ uzyj: nic, popraw: nic, podglad: nic, wersje: nic, pobierz: nic, wylacz: nic, usun: nic }),
    menuListy({ otworz: nic, dodaj: nic, przypomnij: nic, excel: nic, usun: nic }),
    menuWiersza({ popraw: nic, przypomnij: nic, dodaj: nic, usun: nic }),
    menuPolaczenia({ otworz: nic, sprawdz: nic, ponownie: nic, domyslne: nic, odlacz: nic }),
  ]) {
    const u = uloz(m);
    assert.ok(u.length <= WIDOCZNYCH);
    assert.deepEqual(u.filter((x) => x.niebezpieczne), [u.at(-1)]);
  }
});

test('czego ekran nie umie, tego nie ma w menu', () => {
  assert.equal(ids(menuPliku({ nazwa: 'a.docx' }, { otworz: nic })), 'otworz');
  assert.equal(ids(menuPolaczenia({ otworz: nic })), 'otworz');
  assert.equal(ids(menuListy({ otworz: nic, dodaj: nic, przypomnij: nic, excel: false, usun: nic })), 'otworz dodaj przypomnij usun');
});

test('PDF tylko z Worda, Excela i prezentacji', () => {
  for (const n of ['a.docx', 'A.XLSX', 'b.pptx', 'c.odt']) assert.ok(daSieNaPdf(n), n);
  for (const n of ['a.pdf', 'a.png', 'docx', 'a.docx.zip']) assert.ok(!daSieNaPdf(n), n);
});

test('plik trafia do rozmowy ze zdaniem, a „Dołącz” bez zdania', () => {
  const zdania: (string | undefined)[] = [];
  const m = uloz(menuPliku({ nazwa: 'a.pdf' }, { daj: (z) => zdania.push(z) }));
  m.forEach((x) => x.onClick!());
  assert.deepEqual(m.map((x) => x.id), ['podsumuj', 'popraw', 'dolacz', 'wyslij']);
  assert.ok(zdania[0] && zdania[1] && zdania[3]);
  assert.equal(zdania[2], undefined);
});

test('zadanie: menu zależy od tego, czym ono jest', () => {
  assert.equal(ids(menuZadania({ on: true, naZywo: { ostatnio: 'x', kopiowalne: true } }, zadanie)), 'uruchom wstrzymaj pora wyniki kopia usun');
  assert.equal(ids(menuZadania({ on: false, naZywo: {} }, zadanie)), 'uruchom wznow pora usun');
  assert.equal(ids(menuZadania({ on: true, naZywo: { przypomnienie: true, kopiowalne: true } }, zadanie)), 'wstrzymaj pora kopia usun');
  assert.equal(ids(menuZadania({ on: true, naZywo: { program: 'zbieranie', ostatnio: 'x' } }, zadanie)), 'wstrzymaj usun');
  assert.equal(ids(menuZadania({ on: true, naZywo: { program: 'wysylka' } }, zadanie)), 'wstrzymaj pora usun');
  assert.equal(ids(menuZadania({ on: false, naZywo: { zrobione: true, ostatnio: 'x' } }, zadanie)), 'wyniki usun');
});

test('pamięć: kto to widzi, a zapomniane da się tylko przywrócić', () => {
  const gdzie: string[] = [];
  const c = { popraw: nic, przenies: (g: string) => void gdzie.push(g), historia: nic, zapomnij: nic, przywroc: nic };
  for (const zakres of ['osoba', 'zespol']) uloz(menuFaktu({ aktualny: true, zakres, lekcja: false }, c)).find((x) => x.id === 'widzi')!.onClick!();
  assert.deepEqual(gdzie, ['zespol', 'osoba']);
  assert.equal(ids(menuFaktu({ aktualny: true, zakres: 'osoba', lekcja: true }, c)), 'popraw historia zapomnij');
  assert.equal(ids(menuFaktu({ aktualny: true, zakres: 'osoba', lekcja: true, przypiety: true }, { ...c, przypnij: nic })), 'popraw odepnij historia zapomnij');
  assert.equal(ids(menuFaktu({ aktualny: false, zakres: 'osoba', lekcja: false }, { ...c, przypnij: nic })), 'historia przywroc');
  assert.equal(ids(menuFaktu({ aktualny: false, zakres: 'osoba', lekcja: false }, c)), 'historia przywroc');
});
