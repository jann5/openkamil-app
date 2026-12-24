import assert from 'node:assert/strict';
import { test } from 'node:test';

import { CZAS_NA_COFNIECIE, doZapisu, kanon, odtworz } from '../src/app/historiaRozmow.ts';
import { SynchronizacjaRozmow, type SerwerRozmow } from '../src/app/synchronizacjaRozmow.ts';

type M = { id: number; kto: string; tekst: string; dokoncz?: boolean };
type W = { id: string; tytul: string; status: string; msgs: M[]; pilot?: string; kolejka?: unknown[]; przypiete?: boolean };
const m = (id: number, kto: string, tekst = `${kto}${id}`): M => ({ id, kto, tekst });
const watek = (id: string, ...msgs: M[]): W => ({ id, tytul: id, status: msgs.some((x) => x.kto === 'pracuje') ? 'w-toku' : 'gotowe', msgs });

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
  wpisz(id: string, dane: object) {
    this.watki.set(id, { wersja: ++this.licznik, dane: JSON.parse(JSON.stringify(dane)) });
  }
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
    this.watki.delete(id);
    this.licznik++;
  }
}

class Urzadzenie {
  watki: W[] = [];
  zegar = 1_000_000;
  s: SynchronizacjaRozmow<W>;
  constructor(baza: Baza, telefon = false, watki: W[] = [], ile = telefon ? 60 : 5000) {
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
}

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
