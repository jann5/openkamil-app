import assert from 'node:assert/strict';
import { test } from 'node:test';

import { CZAS_NA_COFNIECIE, doZapisu, kanon, odtworz } from '../src/app/historiaRozmow.ts';
import { SynchronizacjaRozmow, type SerwerRozmow } from '../src/app/synchronizacjaRozmow.ts';
import type { ZmianaRozmowy } from '../src/onboarding/naZywo.ts';

type M = { id: number; kto: string; tekst: string; dokoncz?: boolean };
type W = { id: string; tytul: string; status: string; msgs: M[]; pilot?: string; kolejka?: unknown[]; przypiete?: boolean; usuniete?: number[] };
const m = (id: number, kto: string, tekst = `${kto}${id}`): M => ({ id, kto, tekst });
const watek = (id: string, ...msgs: M[]): W => ({ id, tytul: id, status: msgs.some((x) => x.kto === 'pracuje') ? 'w-toku' : 'gotowe', msgs });

/** To samo co `opisz` w openkamil/zmiany_rozmow.py. */
function roznica(stare: Record<string, unknown>, nowe: Record<string, unknown>): Partial<ZmianaRozmowy> {
  const [a, b] = [stare.msgs as M[], nowe.msgs as M[]];
  const [ida, idb] = [a.map((x) => x.id), b.map((x) => x.id)];
  const poKolei = [...ida.filter((id) => idb.includes(id)), ...idb.filter((id) => !ida.includes(id))];
  const pola = [...new Set([...Object.keys(stare), ...Object.keys(nowe)])].filter((k) => k !== 'msgs' && kanon(stare[k]) !== kanon(nowe[k]));
  return structuredClone({
    pola: Object.fromEntries(pola.map((k) => [k, nowe[k] ?? null])),
    wiadomosci: b.filter((x) => kanon(a.find((y) => y.id === x.id)) !== kanon(x)),
    usuniete: ida.filter((id) => !idb.includes(id)),
    ...(kanon(poKolei) === kanon(idb) ? {} : { kolejnosc: idb }),
    ile: b.length,
  });
}

/** Ta sama umowa co openkamil/rozmowy_aplikacji.py. */
class Baza implements SerwerRozmow {
  watki = new Map<string, { wersja: number; dane: Record<string, unknown> }>();
  pracuje = new Set<string>();
  licznik = 0;
  zapisy: { id: string; dane: Record<string, unknown> }[] = [];
  tresci: string[][] = [];
  naOdpowiedz = 100;
  awaria = false;
  private stoi() {
    if (this.awaria) throw new Error('brak połączenia');
  }
  naZmiane: ((z: ZmianaRozmowy) => void) | null = null;
  wpisz(id: string, dane: object) {
    const [byl, nowe] = [this.watki.get(id), JSON.parse(JSON.stringify(dane))];
    this.watki.set(id, { wersja: ++this.licznik, dane: nowe });
    this.naZmiane?.({ rozmowa: id, przed: byl ? String(byl.wersja) : null, po: String(this.licznik), epoka: this.znak(), ...(byl ? roznica(byl.dane, nowe) : {}) });
  }
  protected znak = () => '';
  async spis(stan: string, ile: number) {
    this.stoi();
    const nowy = `${this.watki.size}-${this.licznik}-${[...this.pracuje]}`;
    const lista = [...this.watki].reverse();
    if (stan === nowy) return { stan: nowy, bez_zmian: true, razem: lista.length, rozmowy: [] };
    return { stan: nowy, bez_zmian: false, razem: lista.length, rozmowy: lista.slice(0, ile).map(([id, w]) => ({ id, wersja: String(w.wersja), pracuje: this.pracuje.has(id) })) };
  }
  async tresc(ids: string[]) {
    this.stoi();
    this.tresci.push(ids);
    const sa = ids.filter((id) => this.watki.has(id));
    return { rozmowy: sa.slice(0, this.naOdpowiedz).map((id) => ({ id, wersja: String(this.watki.get(id)!.wersja), dane: structuredClone(this.watki.get(id)!.dane) })), dalej: sa.slice(this.naOdpowiedz) };
  }
  async zapisz(rozmowy: { id: string; dane: Record<string, unknown>; wersja: string | null }[]) {
    this.stoi();
    const w = { zapisane: 0, pominiete: [] as string[], komunikat: null, wersje: {} as Record<string, string>, nowsze: [] as string[] };
    for (const r of rozmowy) {
      const stary = this.watki.get(r.id);
      if ((stary && r.wersja !== String(stary.wersja)) || (!stary && !r.dane.msgs)) {
        w.nowsze.push(r.id);
        continue;
      }
      this.zapisy.push({ id: r.id, dane: r.dane });
      const calosc = r.dane.msgs ? r.dane : Object.fromEntries(Object.entries({ ...stary!.dane, ...r.dane }).filter(([, v]) => v !== null));
      this.wpisz(r.id, calosc);
      w.wersje[r.id] = String(this.licznik);
      w.zapisane++;
    }
    return w;
  }
  async usun(id: string) {
    this.stoi();
    const byl = this.watki.get(id);
    this.watki.delete(id);
    this.licznik++;
    if (byl) this.naZmiane?.({ rozmowa: id, przed: String(byl.wersja), po: null, epoka: this.znak() });
  }
}

class Urzadzenie {
  watki: W[] = [];
  zegar = 1_000_000;
  s: SynchronizacjaRozmow<W>;
  wyczyszczone: [number, string[]][] = [];
  constructor(baza: SerwerRozmow, telefon = false, watki: W[] = [], ile = telefon ? 60 : 5000) {
    this.watki = watki;
    this.s = new SynchronizacjaRozmow<W>({
      serwer: baza,
      czytaj: () => this.watki,
      zmien: (f) => void (this.watki = f(this.watki)),
      ile,
      naRaz: 40,
      maksZapis: 100_000,
      czekaNaPrzyjecie: telefon,
      pokaz: telefon ? undefined : (w, przerwany) => (przerwany ? odtworz(w, 'Przerwane') : w),
      przerwane: 'Przerwane',
      poWyczyszczeniu: (kiedy, ids) => void this.wyczyszczone.push([kiedy, ids]),
      teraz: () => this.zegar,
    });
  }
  zmien(id: string, f: (w: W) => Partial<W>) {
    this.watki = this.watki.map((w) => (w.id === id ? { ...w, ...f(w) } : w));
  }
  usun(id: string) {
    this.watki = this.watki.filter((w) => w.id !== id);
    this.s.usun(id);
  }
  watek = (id: string) => this.watki.find((w) => w.id === id);
  /** Strona zamknięta i otwarta od nowa: zostaje tylko to, co telefon zapamiętał. */
  zamknijIOtworz(baza: SerwerRozmow) {
    const [watki, pamiec] = JSON.parse(JSON.stringify([this.watki, this.s.pamiec(this.watki)]));
    const u = new Urzadzenie(baza, true, watki);
    u.zegar = this.zegar;
    u.s.przywroc(pamiec, u.watki);
    return u;
  }
}

type Epoka = { znak: string; koniec: number | null };
/** Baza z epokami (openkamil/epoka_rozmow.py). Wersje to czas, więc po powrocie do kopii `licznik` się nie cofa. */
class BazaZEpoka extends Baza {
  epoki: Epoka[] = [];
  najwyzsza = 0;
  czysta: { nr: number; wersja: number; kiedy: number } | null = null;
  starsza = false; // cofnięta aktualizacja: ta sama baza, aplikacja bez epok
  private ile = 0;
  constructor() {
    super();
    this.start();
  }
  private ostatnia = () => Math.max(this.najwyzsza, 0, ...[...this.watki.values()].map((w) => w.wersja));
  start() {
    const e = this.epoki.at(-1);
    if (e) e.koniec = this.ostatnia();
    this.epoki.push({ znak: `e${++this.ile}`, koniec: null });
    this.pracuje.clear();
  }
  kopia = () => structuredClone({ watki: this.watki, epoki: this.epoki, najwyzsza: this.najwyzsza, czysta: this.czysta });
  wroc(k: ReturnType<BazaZEpoka['kopia']>) {
    Object.assign(this, structuredClone(k));
    this.start();
  }
  usunDane(kiedy: number) {
    this.najwyzsza = ++this.licznik;
    this.watki.clear();
    this.start();
    this.czysta = { nr: this.epoki.length - 1, wersja: this.licznik, kiedy };
  }
  protected override znak = () => this.epoki.at(-1)!.znak;
  private ocen(epoka: string, widziane: number) {
    const nr = this.epoki.findIndex((e) => e.znak === epoka);
    if (this.czysta && (nr >= 0 ? nr < this.czysta.nr : widziane > 0 && widziane <= this.czysta.wersja)) return { wyczyszczono: this.czysta.kiedy };
    if (nr >= 0) return { inna_epoka: this.epoki[nr].koniec !== null && widziane > this.epoki[nr].koniec };
    return { inna_epoka: !!epoka || widziane > this.ostatnia() };
  }
  override async spis(stan: string, ile: number, epoka = '', widziane = '0') {
    if (this.starsza) return super.spis(stan, ile);
    const teraz = this.epoki.at(-1)!.znak;
    const s = await super.spis(stan.replace(/-e\d+$/, (x) => (x === `-${teraz}` ? '' : x)), ile);
    return { ...s, stan: `${s.stan}-${teraz}`, epoka: teraz, ...(s.bez_zmian ? {} : this.ocen(epoka, Number(widziane))) };
  }
  override async zapisz(rozmowy: Parameters<Baza['zapisz']>[0], epoka?: string) {
    if (!this.starsza && epoka !== undefined && epoka !== this.epoki.at(-1)!.znak) return { zapisane: 0, pominiete: [], komunikat: null, wersje: {}, nowsze: [], inna_epoka: true };
    return super.zapisz(rozmowy);
  }
  override async usun(id: string) {
    this.najwyzsza = this.ostatnia();
    return super.usun(id);
  }
}
const teksty = (w?: { msgs?: unknown }) => ((w?.msgs ?? []) as M[]).map((x) => x.tekst);

test('nowa rozmowa z okna jest na telefonie, a zmiana na telefonie wraca do okna i wysyła tylko to, co się zmieniło', async () => {
  const b = new Baza();
  const [okno, tel] = [new Urzadzenie(b), new Urzadzenie(b, true)];
  await okno.s.uzgodnij();
  okno.watki = [watek('z1', m(1, 'ty'), m(2, 'kamil'))];
  await okno.s.zapisz();
  await tel.s.uzgodnij();
  assert.deepEqual(tel.watek('z1')?.msgs.length, 2);
  tel.zmien('z1', () => ({ tytul: 'Faktury', przypiete: true }));
  await tel.s.zapisz();
  assert.deepEqual(b.zapisy.at(-1), { id: 'z1', dane: { tytul: 'Faktury', przypiete: true } });
  await okno.s.uzgodnij();
  assert.deepEqual([okno.watek('z1')?.tytul, okno.watek('z1')?.przypiete], ['Faktury', true]);
  tel.zmien('z1', () => ({ przypiete: undefined }));
  await tel.s.zapisz();
  await okno.s.uzgodnij();
  assert.equal(okno.watek('z1')?.przypiete, undefined);
  // Bez zmian nikt nic nie pobiera ani nie wysyła.
  const [z, t] = [b.zapisy.length, b.tresci.length];
  for (const u of [okno, tel, okno, tel]) await u.s.uzgodnij();
  assert.deepEqual([b.zapisy.length, b.tresci.length], [z, t]);
});

test('krok pracy i „Komputer śpi…” nie idą do bazy, a wątku z nieprzyjętym zleceniem telefon nie wysyła', async () => {
  const b = new Baza();
  const tel = new Urzadzenie(b, true, [{ ...watek('z5', m(1, 'ty'), m(2, 'kamil', 'Komputer śpi…')), status: 'w-toku', pilot: 'z5.2' }]);
  await tel.s.uzgodnij();
  assert.equal(b.watki.size, 0);
  assert.equal(tel.watek('z5')?.pilot, 'z5.2');
  // Komputer przyjął zlecenie i sam zapisał rozmowę; dopisek z telefonu dochodzi do niej w trakcie pracy.
  b.wpisz('z5', watek('z5', m(1, 'ty'), m(2, 'pracuje', '')));
  tel.zmien('z5', (w) => ({ msgs: [w.msgs[0], m(3, 'ty', 'dopisek'), m(2, 'pracuje', 'Czytam')] }));
  await tel.s.uzgodnij();
  assert.deepEqual((b.watki.get('z5')!.dane.msgs as M[]).map((x) => [x.id, x.tekst]), [[1, 'ty1'], [3, 'dopisek'], [2, '']]);
  assert.equal(tel.watek('z5')?.msgs[2].tekst, 'Czytam');
});

test('okno po starcie zamienia przerwaną pracę na „Dokończ”, ale nie tę, którą Kamil właśnie robi', async () => {
  const b = new Baza();
  b.wpisz('z1', watek('z1', m(1, 'ty'), m(2, 'pracuje', '')));
  b.wpisz('z2', watek('z2', m(1, 'ty'), m(2, 'pracuje', '')));
  b.pracuje.add('z2');
  const okno = new Urzadzenie(b);
  await okno.s.uzgodnij();
  assert.deepEqual(okno.watki.map((w) => [w.id, w.status, w.msgs[1].kto]), [['z2', 'w-toku', 'pracuje'], ['z1', 'czeka', 'kamil']]);
  assert.equal((b.watki.get('z1')!.dane.msgs as M[])[1].tekst, 'Przerwane');
  // Praca, która zaczyna się później na telefonie, też nie jest „przerwana”.
  b.wpisz('z3', watek('z3', m(1, 'ty'), m(2, 'pracuje', '')));
  await okno.s.uzgodnij();
  assert.equal(okno.watek('z3')?.status, 'w-toku');
});

test('usunięta rozmowa znika wszędzie dopiero po czasie na „Cofnij” i nie wraca', async () => {
  const b = new Baza();
  for (const id of ['z1', 'z2']) b.wpisz(id, watek(id, m(1, 'ty')));
  const [okno, tel] = [new Urzadzenie(b), new Urzadzenie(b, true)];
  await okno.s.uzgodnij();
  await tel.s.uzgodnij();
  const z1 = tel.watek('z1')!;
  tel.usun('z1');
  await tel.s.uzgodnij();
  assert.equal(tel.watek('z1'), undefined);
  assert.ok(b.watki.has('z1'));
  tel.s.cofnij('z1');
  tel.watki = [...tel.watki, z1];
  tel.zegar += CZAS_NA_COFNIECIE;
  await tel.s.uzgodnij();
  assert.ok(b.watki.has('z1') && tel.watek('z1'));
  tel.usun('z1');
  // Strona na telefonie zamknięta przed czasem: usunięcie dokończy się po ponownym otwarciu.
  const pamiec = JSON.parse(JSON.stringify(tel.s.pamiec(tel.watki)));
  const znowu = new Urzadzenie(b, true, tel.watki);
  znowu.zegar = tel.zegar + CZAS_NA_COFNIECIE;
  znowu.s.przywroc(pamiec, znowu.watki);
  await znowu.s.uzgodnij();
  assert.ok(!b.watki.has('z1') && !znowu.watek('z1'));
  await okno.s.uzgodnij();
  assert.deepEqual(okno.watki.map((w) => w.id), ['z2']);
});

test('telefon trzyma najnowsze rozmowy, starsze zostają na komputerze i nic ich nie usuwa', async () => {
  const b = new Baza();
  for (let i = 0; i < 5; i++) b.wpisz(`z${i}`, watek(`z${i}`, m(1, 'ty')));
  const tel = new Urzadzenie(b, true, [], 3);
  b.naOdpowiedz = 1; // odpowiedź mieści jeden wątek: reszta przychodzi w następnych
  await tel.s.uzgodnij();
  assert.deepEqual([tel.watki.map((w) => w.id), tel.s.razem], [['z4', 'z3', 'z2'], 5]);
  b.wpisz('z5', watek('z5', m(1, 'ty')));
  tel.zmien('z2', () => ({ tytul: 'zmieniony bez zasięgu' }));
  await tel.s.uzgodnij();
  await tel.s.uzgodnij();
  assert.deepEqual(tel.watki.map((w) => w.id).slice(0, 3), ['z5', 'z4', 'z3']);
  assert.equal(b.watki.size, 6);
  assert.equal(b.watki.get('z2')!.dane.tytul, 'zmieniony bez zasięgu');
});

test('rozmowy z telefonu sprzed wspólnych rozmów trafiają na komputer, a zmiany bez zasięgu łączą się po powrocie', async () => {
  const b = new Baza();
  const tel = new Urzadzenie(b, true, [watek('stara', m(1, 'ty'), m(2, 'kamil'))]);
  await tel.s.uzgodnij();
  assert.ok(b.watki.has('stara'));
  const okno = new Urzadzenie(b);
  await okno.s.uzgodnij();
  tel.zmien('stara', () => ({ tytul: 'z telefonu' }));
  b.awaria = true;
  await assert.rejects(tel.s.uzgodnij());
  const pamiec = JSON.parse(JSON.stringify(tel.s.pamiec(tel.watki)));
  b.awaria = false;
  okno.zmien('stara', (w) => ({ przypiete: true, msgs: [...w.msgs, m(8, 'ty')] }));
  await okno.s.zapisz();
  const znowu = new Urzadzenie(b, true, JSON.parse(JSON.stringify(tel.watki)));
  znowu.s.przywroc(pamiec, znowu.watki);
  await znowu.s.uzgodnij();
  await okno.s.uzgodnij();
  for (const u of [okno, znowu]) assert.deepEqual([u.watek('stara')?.tytul, u.watek('stara')?.przypiete, u.watek('stara')?.msgs.length], ['z telefonu', true, 3]);
});

test('za długa rozmowa nie blokuje pozostałych i nie jest wysyłana w kółko', async () => {
  const b = new Baza();
  const tel = new Urzadzenie(b, true, [watek('dluga', m(1, 'ty', 'x'.repeat(150_000))), ...Array.from({ length: 6 }, (_, i) => watek(`s${i}`, m(1, 'ty', 'x'.repeat(40_000))))]);
  await tel.s.uzgodnij();
  assert.deepEqual([...b.watki.keys()].sort(), ['s0', 's1', 's2', 's3', 's4', 's5']);
});

test('dowolne zmiany na dwóch urządzeniach kończą się tą samą treścią i żadna wiadomość nie ginie', async () => {
  for (let ziarno = 1; ziarno <= 150; ziarno++) {
    let x = ziarno * 7919;
    const los = (n: number) => (x = (x * 48271) % 2147483647) % n;
    const b = new Baza();
    const urz = [new Urzadzenie(b), new Urzadzenie(b, true)];
    for (const u of urz) await u.s.uzgodnij();
    const wyslane = new Set<number>();
    let id = 1;
    for (let krok = 0; krok < 40; krok++) {
      const u = urz[los(2)];
      const w = u.watki[los(Math.max(1, u.watki.length))];
      const co = los(7);
      if (co === 0 || !w) u.watki = [watek(`z${id++}`, m(id, 'ty')), ...u.watki], wyslane.add(id++);
      else if (co <= 2) u.zmien(w.id, (y) => ({ msgs: [...y.msgs, m(id, los(2) ? 'ty' : 'kamil')] })), wyslane.add(id++);
      else if (co === 3) u.zmien(w.id, () => ({ tytul: `t${id++}` }));
      else if (co === 4) u.zmien(w.id, (y) => ({ przypiete: y.przypiete ? undefined : true }));
      else if (co === 5) await u.s.zapisz();
      else await u.s.uzgodnij();
      b.awaria = false;
    }
    for (let i = 0; i < 3; i++) for (const u of urz) await u.s.uzgodnij();
    const obraz = (u: Urzadzenie) => kanon(Object.fromEntries(u.watki.map((w) => [w.id, doZapisu(w).dane])));
    assert.equal(obraz(urz[0]), obraz(urz[1]), `ziarno ${ziarno}`);
    assert.equal(obraz(urz[0]), kanon(Object.fromEntries([...b.watki].map(([k, w]) => [k, w.dane]))), `ziarno ${ziarno}`);
    assert.deepEqual(new Set(urz[0].watki.flatMap((w) => w.msgs.map((y) => y.id))), wyslane, `ziarno ${ziarno}`);
  }
});

test('komputer wrócił do starszej kopii: rozmowa i wiadomości, które ma tylko telefon, wracają na komputer i do okna', async () => {
  const b = new BazaZEpoka();
  b.wpisz('z1', watek('z1', m(1, 'ty')));
  b.wpisz('z2', watek('z2', m(1, 'ty')));
  const tel = new Urzadzenie(b, true);
  await tel.s.uzgodnij();
  const kopia = b.kopia();
  b.wpisz('z1', watek('z1', m(1, 'ty'), m(2, 'kamil'), m(3, 'ty')));
  b.wpisz('z3', watek('z3', m(1, 'ty'), m(2, 'kamil')));
  await tel.s.uzgodnij();
  // Bez zasięgu: niewysłana wiadomość w rozmowie, której kopia nie ma, i w tej, którą ma starszą.
  tel.zmien('z3', (w) => ({ msgs: [...w.msgs, m(9, 'ty', 'niewysłana')] }));
  tel.zmien('z1', (w) => ({ tytul: 'nowa nazwa', msgs: [...w.msgs, m(8, 'ty', 'też niewysłana')] }));
  b.wroc(kopia);
  const okno = new Urzadzenie(b);
  await okno.s.uzgodnij();
  okno.watki = [watek('z4', m(1, 'ty', 'po powrocie do kopii')), ...okno.watki];
  okno.zmien('z2', (w) => ({ msgs: [...w.msgs, m(5, 'ty', 'z okna')] }));
  await okno.s.zapisz(); // wersja późniejsza niż wszystko, co widział telefon
  const znowu = tel.zamknijIOtworz(b);
  await znowu.s.uzgodnij();
  await okno.s.uzgodnij();
  for (const u of [znowu, okno]) {
    assert.deepEqual(u.watki.map((w) => w.id).sort(), ['z1', 'z2', 'z3', 'z4']);
    assert.deepEqual(teksty(u.watek('z1')), ['ty1', 'kamil2', 'ty3', 'też niewysłana']);
    assert.equal(u.watek('z1')?.tytul, 'nowa nazwa');
    assert.deepEqual(teksty(u.watek('z2')), ['ty1', 'z okna']);
    assert.deepEqual(teksty(u.watek('z3')), ['ty1', 'kamil2', 'niewysłana']);
  }
  // Od teraz zwykłe zasady: usunięta w oknie znika z telefonu i nie wraca.
  okno.usun('z3');
  okno.zegar += CZAS_NA_COFNIECIE;
  await okno.s.uzgodnij();
  await znowu.s.uzgodnij();
  assert.ok(!znowu.watek('z3') && !b.watki.has('z3'));
});

test('wiadomość usunięta przez człowieka nie wraca z kopii, nawet gdy ktoś już dopisał coś w tej rozmowie', async () => {
  const b = new BazaZEpoka();
  b.wpisz('z1', watek('z1', m(1, 'ty'), m(2, 'ty', 'do usunięcia'), m(3, 'kamil')));
  const tel = new Urzadzenie(b, true);
  const kopia = b.kopia();
  await tel.s.uzgodnij();
  tel.zmien('z1', (w) => ({ msgs: [w.msgs[0], w.msgs[2], m(4, 'ty')], usuniete: [2] }));
  await tel.s.uzgodnij();
  b.wroc(kopia);
  const okno = new Urzadzenie(b);
  await okno.s.uzgodnij();
  okno.zmien('z1', (w) => ({ msgs: [...w.msgs, m(5, 'ty', 'z okna')] }));
  await okno.s.zapisz();
  await tel.s.uzgodnij();
  await okno.s.uzgodnij();
  for (const u of [tel, okno]) assert.deepEqual(teksty(u.watek('z1')).sort(), ['kamil3', 'ty1', 'ty4', 'z okna']);
});

test('połączenie zerwane w połowie powrotu do kopii: następna próba i tak niczego nie gubi', async () => {
  for (const gdzie of ['tresc', 'zapisz'] as const) {
    const b = new BazaZEpoka();
    b.wpisz('z1', watek('z1', m(1, 'ty')));
    const kopia = b.kopia();
    b.wpisz('z1', watek('z1', m(1, 'ty'), m(2, 'kamil')));
    b.wpisz('z2', watek('z2', m(1, 'ty')));
    let tel = new Urzadzenie(b, true);
    await tel.s.uzgodnij();
    b.wroc(kopia);
    const droga = b[gdzie].bind(b);
    Object.assign(b, { [gdzie]: () => Promise.reject(new Error('zerwane')) });
    await assert.rejects(tel.s.uzgodnij());
    tel = tel.zamknijIOtworz(b);
    Object.assign(b, { [gdzie]: droga });
    await tel.s.uzgodnij();
    assert.deepEqual([teksty(b.watki.get('z1')?.dane), teksty(b.watki.get('z2')?.dane)], [['ty1', 'kamil2'], ['ty1']], gdzie);
  }
});

test('po powrocie do kopii przyjęta praca jest przerwana, a nieprzyjęte zlecenie dalej czeka na wysłanie', async () => {
  const b = new BazaZEpoka();
  const kopia = b.kopia();
  b.wpisz('z1', watek('z1', m(1, 'ty'), m(2, 'pracuje', '')));
  b.pracuje.add('z1');
  const tel = new Urzadzenie(b, true);
  await tel.s.uzgodnij();
  tel.watki = [{ ...watek('z2', m(3, 'ty'), m(4, 'pracuje', '')), pilot: 'z2.4' }, ...tel.watki];
  b.wroc(kopia);
  await tel.s.uzgodnij();
  assert.deepEqual([tel.watek('z1')?.msgs[1].kto, teksty(b.watki.get('z1')?.dane)[1]], ['kamil', 'Przerwane']);
  assert.deepEqual([tel.watek('z2')?.msgs[1].kto, tel.watek('z2')?.pilot, b.watki.has('z2')], ['pracuje', 'z2.4', false]);
});

test('zwykły restart Kamila: usunięta gdzie indziej znika z telefonu, a zapis ze starą epoką dochodzi po nowym spisie', async () => {
  const b = new BazaZEpoka();
  for (const id of ['z1', 'z2']) b.wpisz(id, watek(id, m(1, 'ty')));
  const tel = new Urzadzenie(b, true);
  await tel.s.uzgodnij();
  await b.usun('z2'); // najnowsza: z samych rozmów komputer wyglądałby na starszy niż telefon
  b.start();
  tel.zmien('z1', () => ({ tytul: 'po restarcie' }));
  await tel.s.zapisz();
  assert.deepEqual(tel.watki.map((w) => w.id), ['z1']);
  assert.deepEqual([...b.watki].map(([id, w]) => [id, w.dane.tytul]), [['z1', 'po restarcie']]);
});

test('„Usuń moje dane” na komputerze czyści śpiący telefon i drugie okno, a rozmowa zaczęta później zostaje', async () => {
  const b = new BazaZEpoka();
  b.wpisz('z1', { ...watek('z1', m(1, 'ty')), powstalo: 100 });
  let tel = new Urzadzenie(b, true);
  const okno = new Urzadzenie(b);
  await tel.s.uzgodnij();
  await okno.s.uzgodnij();
  tel.zmien('z1', (w) => ({ msgs: [...w.msgs, m(2, 'ty', 'niewysłana')] }));
  tel.watki = [{ ...watek('z2', m(3, 'ty')), powstalo: 400 } as W, ...tel.watki];
  b.usunDane(500);
  b.start();
  tel.watki = [{ ...watek('z3', m(4, 'ty')), powstalo: 600 } as W, ...tel.watki];
  okno.zmien('z1', () => ({ tytul: 'zapis w ostatniej chwili' }));
  await okno.s.zapisz();
  assert.deepEqual([okno.watki.length, b.watki.size], [0, 0]);
  tel = tel.zamknijIOtworz(b);
  await tel.s.uzgodnij();
  assert.deepEqual(tel.wyczyszczone, [[500, ['z2', 'z1']]]);
  assert.deepEqual([tel.watki.map((w) => w.id), [...b.watki.keys()]], [['z3'], ['z3']]);
  await tel.s.uzgodnij();
  assert.equal(tel.wyczyszczone.length, 1);
});

test('cofnięta aktualizacja: starsza aplikacja bez epok działa dalej, a po powrocie do nowej nic nie ginie', async () => {
  const b = new BazaZEpoka();
  b.wpisz('z1', watek('z1', m(1, 'ty')));
  const tel = new Urzadzenie(b, true);
  await tel.s.uzgodnij();
  const kopia = b.kopia();
  b.wpisz('z2', watek('z2', m(1, 'ty')));
  await tel.s.uzgodnij();
  b.wroc(kopia); // cofnięcie aktualizacji przywraca też dane sprzed niej
  b.starsza = true;
  await tel.s.uzgodnij();
  assert.deepEqual([...b.watki.keys()].sort(), ['z1', 'z2']);
  tel.zmien('z1', () => ({ tytul: 'ze starszą' }));
  await tel.s.zapisz();
  b.starsza = false;
  b.start();
  await tel.s.uzgodnij();
  assert.deepEqual(tel.watki.map((w) => [w.id, w.tytul]).sort(), [['z1', 'ze starszą'], ['z2', 'z2']]);
  assert.equal(b.watki.get('z1')!.dane.tytul, 'ze starszą');
});

test('dowolne zmiany, restarty i powroty do kopii: żadna wiadomość, którą ma choć jedno urządzenie, nie ginie', async () => {
  for (let ziarno = 1; ziarno <= 150; ziarno++) {
    let x = ziarno * 6101;
    const los = (n: number) => (x = (x * 48271) % 2147483647) % n;
    const b = new BazaZEpoka();
    let urz = [new Urzadzenie(b), new Urzadzenie(b, true)];
    for (const u of urz) await u.s.uzgodnij();
    let kopia = b.kopia();
    let id = 1;
    for (let krok = 0; krok < 50; krok++) {
      const u = urz[los(2)];
      const w = u.watki[los(Math.max(1, u.watki.length))];
      const co = los(12);
      if (co <= 1 || !w) u.watki = [watek(`z${id++}`, m(id++, 'ty')), ...u.watki];
      else if (co <= 4) u.zmien(w.id, (y) => ({ msgs: [...y.msgs, m(id++, 'ty')] }));
      else if (co <= 6) await u.s.zapisz();
      else if (co <= 8) await u.s.uzgodnij();
      else if (co === 9) kopia = b.kopia();
      else if (co === 10) b.start();
      else b.wroc(kopia);
      if (los(9) === 0) urz = [urz[0], urz[1].zamknijIOtworz(b)];
    }
    const mialy = new Set([...urz.flatMap((u) => u.watki), ...[...b.watki.values()].map((w) => w.dane as unknown as W)].flatMap((w) => w.msgs.map((y) => y.id)));
    for (let i = 0; i < 3; i++) for (const u of urz) await u.s.uzgodnij();
    const obraz = (u: Urzadzenie) => kanon(Object.fromEntries(u.watki.map((w) => [w.id, doZapisu(w).dane])));
    assert.equal(obraz(urz[0]), obraz(urz[1]), `ziarno ${ziarno}`);
    assert.equal(obraz(urz[0]), kanon(Object.fromEntries([...b.watki].map(([k, w]) => [k, w.dane]))), `ziarno ${ziarno}`);
    assert.deepEqual(new Set(urz[0].watki.flatMap((w) => w.msgs.map((y) => y.id))), mialy, `ziarno ${ziarno}`);
  }
});

test('zmiana z komputera staje na ekranie bez żadnego pytania, a własne zmiany w tej rozmowie zostają', async () => {
  const b = new BazaZEpoka();
  b.wpisz('z1', { ...watek('z1', m(1, 'ty'), m(2, 'pracuje')), przypiete: true });
  const tel = new Urzadzenie(b, true);
  await tel.s.uzgodnij();
  const zmiany: ZmianaRozmowy[] = [];
  b.naZmiane = (z) => void zmiany.push(z);
  tel.zmien('z1', (w) => ({ tytul: 'Moja nazwa', msgs: [...w.msgs, m(3, 'ty')] }));
  b.wpisz('z1', watek('z1', m(1, 'ty'), m(4, 'ty'), m(2, 'kamil', 'Gotowe')));
  b.tresci = [];
  const spis = b.spis;
  b.spis = () => assert.fail('nie ma o co pytać');
  await tel.s.przyjmij(zmiany[0]);
  await tel.s.przyjmij(zmiany[0]);
  const w = tel.watek('z1')!;
  assert.deepEqual([teksty(w), w.tytul, w.przypiete, w.status], [['ty1', 'ty4', 'Gotowe', 'ty3'], 'Moja nazwa', undefined, 'gotowe']);
  b.spis = spis;
  await tel.s.zapisz();
  await tel.s.przyjmij(zmiany[1]);
  assert.deepEqual(teksty(b.watki.get('z1')!.dane), ['ty1', 'ty4', 'Gotowe', 'ty3']);
  assert.deepEqual([zmiany.length, b.tresci], [2, []]);
});

test('zmiana, która nie pasuje do wersji na urządzeniu, kończy się pobraniem rozmowy', async () => {
  for (const [co, zepsuj] of Object.entries<(z: ZmianaRozmowy) => ZmianaRozmowy>({
    'luka w wersjach': (z) => ({ ...z, przed: '999' }),
    'bez treści': ({ rozmowa, przed, po, epoka }) => ({ rozmowa, przed, po, epoka }),
    'inna epoka': (z) => ({ ...z, epoka: 'inna' }),
    'inna liczba wiadomości': (z) => ({ ...z, ile: 9 }),
    'nieznana wiadomość w kolejności': (z) => ({ ...z, kolejnosc: [1, 7] }),
    'zmieniło się wszystko': (z) => ({ rozmowa: '', przed: null, po: null, epoka: z.epoka }),
  })) {
    const b = new BazaZEpoka();
    b.wpisz('z1', watek('z1', m(1, 'ty')));
    const tel = new Urzadzenie(b, true);
    await tel.s.uzgodnij();
    b.naZmiane = (z) => void (b.naZmiane = null, zmiana = z);
    let zmiana: ZmianaRozmowy | undefined;
    b.wpisz('z1', watek('z1', m(1, 'ty'), m(2, 'kamil')));
    b.tresci = [];
    await tel.s.przyjmij(zepsuj(zmiana!));
    assert.deepEqual([teksty(tel.watek('z1')), b.tresci], [['ty1', 'kamil2'], [['z1']]], co);
  }
});

test('same zmiany z komputera, w kolejności i bez pytania o spis, dają na obu urządzeniach to samo co w bazie', async () => {
  let pobrane = 0;
  let nalozone = 0;
  for (let ziarno = 1; ziarno <= 150; ziarno++) {
    let x = ziarno * 5077;
    const los = (n: number) => (x = (x * 48271) % 2147483647) % n;
    const b = new BazaZEpoka();
    const urz = [new Urzadzenie(b), new Urzadzenie(b, true)];
    for (const u of urz) await u.s.uzgodnij();
    const czeka: ZmianaRozmowy[][] = [[], []];
    b.naZmiane = (z) => void czeka.forEach((k) => k.push(structuredClone(z)));
    let id = 1;
    for (let krok = 0; krok < 60; krok++) {
      const nr = los(2);
      const u = urz[nr];
      const w = u.watki[los(Math.max(1, u.watki.length))];
      const co = los(11);
      if (co === 0 || !w) u.watki = [watek(`z${id++}`, m(id++, 'ty')), ...u.watki];
      else if (co <= 2) u.zmien(w.id, (y) => ({ msgs: [...y.msgs, m(id++, los(2) ? 'ty' : 'kamil')] }));
      else if (co === 3) u.zmien(w.id, () => ({ tytul: `t${id++}` }));
      else if (co === 4) u.zmien(w.id, (y) => ({ przypiete: y.przypiete ? undefined : true }));
      else if (co === 5 && w.msgs.length > 1) u.zmien(w.id, (y) => ({ msgs: y.msgs.slice(1), usuniete: [...(y.usuniete ?? []), y.msgs[0].id] }));
      else if (co === 6 && los(3) === 0) u.usun(w.id), (u.zegar += CZAS_NA_COFNIECIE);
      else if (co <= 8) await u.s.zapisz();
      else for (let z = czeka[nr].shift(); z; z = los(3) ? czeka[nr].shift() : undefined) await u.s.przyjmij(z), nalozone++;
    }
    for (let i = 0; i < 4; i++)
      for (const [nr, u] of urz.entries()) {
        await u.s.zapisz();
        for (let z = czeka[nr].shift(); z; z = czeka[nr].shift()) await u.s.przyjmij(z);
      }
    pobrane += b.tresci.length;
    const obraz = (u: Urzadzenie) => kanon(Object.fromEntries(u.watki.map((w) => [w.id, doZapisu(w).dane])));
    const wBazie = kanon(Object.fromEntries([...b.watki].map(([k, w]) => [k, w.dane])));
    assert.equal(obraz(urz[0]), wBazie, `ziarno ${ziarno}`);
    assert.equal(obraz(urz[1]), wBazie, `ziarno ${ziarno}`);
  }
  assert.ok(pobrane < nalozone / 2, `pobrań ${pobrane}, zmian ${nalozone}`);
});
