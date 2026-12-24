/**
 * Te same rozmowy w oknie aplikacji i na sparowanym telefonie. Prawdą jest baza na komputerze: każde urządzenie pyta ją
 * o spis wersji, pobiera zmienione wątki, łączy je ze swoimi (historiaRozmow.ts) i odsyła swoje zmiany. Wszystko idzie
 * po kolei, jedną kolejką, więc zapis nigdy nie wyprzedza odczytu. Bez Reacta, żeby dało się to sprawdzić testem.
 */
import { CZAS_NA_COFNIECIE, doZapisu, kanon, scal, wstaw, type DaneWatku, type WatekZapisu } from './historiaRozmow.ts';

export type SpisRozmow = { stan: string; bez_zmian: boolean; razem: number; rozmowy: { id: string; wersja: string; pracuje: boolean }[] };
export type TrescRozmow = { rozmowy: { id: string; wersja: string; dane: Record<string, unknown> }[]; dalej: string[] };
export type RozmowaDoZapisu = { id: string; dane: Record<string, unknown>; wersja: string | null };
export type WynikZapisuRozmow = { zapisane: number; pominiete: string[]; komunikat: string | null; wersje: Record<string, string>; nowsze: string[] };

export interface SerwerRozmow {
  spis(stan: string, ile: number): Promise<SpisRozmow>;
  tresc(ids: string[]): Promise<TrescRozmow>;
  zapisz(rozmowy: RozmowaDoZapisu[]): Promise<WynikZapisuRozmow>;
  usun(id: string): Promise<unknown>;
}

/** Stan, który przeżywa zamknięcie strony na telefonie. `null` zamiast danych: wspólna wersja jest taka jak zapamiętany wątek. */
export type PamiecSynchronizacji = { wersje: Record<string, [string, DaneWatku | null]>; usuwane: Record<string, number> };

type Opcje<W> = {
  serwer: SerwerRozmow;
  /** Wątki na ekranie i ich zmiana. `zmien` kończy się dopiero, gdy `czytaj` widzi nowy stan. */
  czytaj: () => W[];
  zmien: (f: (all: W[]) => W[]) => void;
  /** Ile najnowszych wątków trzyma to urządzenie. */
  ile: number;
  /** Ile wątków na jedno pytanie i ile znaków w jednym zapisie. */
  naRaz: number;
  maksZapis: number;
  /** Zlecenie z tego urządzenia zapisuje w bazie komputer, gdy je przyjmie; do tej chwili wątku nie wysyłamy. */
  czekaNaPrzyjecie: boolean;
  /** Wątek z bazy przed pokazaniem; `przerwany`: Kamil już przy nim nie pracuje, a wątek wciąż mówi „pracuje”. */
  pokaz?: (w: W, przerwany: boolean) => W;
  poPobraniu?: (watki: DaneWatku[]) => void;
  komunikat?: (tekst: string) => void;
  teraz?: () => number;
};

export class SynchronizacjaRozmow<W extends WatekZapisu> {
  /** Ile wszystkich rozmów jest na komputerze (telefon pokazuje tylko najnowsze). */
  razem = 0;
  private baza = new Map<string, { wersja: string; dane: DaneWatku; json: string }>();
  private usuwane = new Map<string, number>();
  private odrzucone = new Map<string, string>(); // wątek, którego baza nie przyjęła: ponawiamy dopiero po zmianie
  private stan = '';
  private pierwszy = true;
  private kolejka: Promise<unknown> = Promise.resolve();
  private readonly o: Opcje<W>;

  constructor(o: Opcje<W>) {
    this.o = o;
  }

  private teraz = () => (this.o.teraz ?? Date.now)();

  private poKolei<T>(f: () => Promise<T>): Promise<T> {
    const w = this.kolejka.then(f);
    this.kolejka = w.catch(() => undefined);
    return w;
  }

  /** Zmiany z komputera, potem swoje. Błąd (brak połączenia) wraca do wołającego; następna próba zaczyna od nowa. */
  uzgodnij = () =>
    this.poKolei(async () => {
      await this.pobierz();
      await this.wyslij();
      await this.usunOdlozone();
    });

  /** Same swoje zmiany, chwilę po zmianie na ekranie. Przed pierwszym odczytem nic nie wysyłamy. */
  zapisz = () =>
    this.poKolei(async () => {
      if (this.pierwszy) return;
      await this.wyslij();
      await this.usunOdlozone();
    });

  /** Wątek usunięty tutaj: z komputera znika po czasie na „Cofnij”. */
  usun(id: string) {
    this.usuwane.set(id, this.teraz());
  }
  cofnij(id: string) {
    this.usuwane.delete(id);
  }

  /** „Usuń moje dane”: baza jest już pusta. */
  zapomnij() {
    this.baza.clear();
    this.usuwane.clear();
    this.odrzucone.clear();
    this.stan = '';
  }

  pamiec(watki: W[]): PamiecSynchronizacji {
    const wersje: PamiecSynchronizacji['wersje'] = {};
    for (const w of watki) {
      const b = this.baza.get(w.id);
      if (b) wersje[w.id] = [b.wersja, b.json === doZapisu(w).json ? null : b.dane];
    }
    return { wersje, usuwane: Object.fromEntries(this.usuwane) };
  }
  przywroc(p: PamiecSynchronizacji | null, watki: W[]) {
    for (const w of watki) {
      const z = p?.wersje?.[w.id];
      if (z) this.ustawBaze(w.id, z[0], z[1] ?? doZapisu(w).dane);
    }
    for (const [id, kiedy] of Object.entries(p?.usuwane ?? {})) this.usuwane.set(id, kiedy);
  }

  private ustawBaze(id: string, wersja: string, dane: DaneWatku) {
    this.baza.set(id, { wersja, dane, json: kanon(dane) });
  }

  private async pobierz() {
    const s = await this.o.serwer.spis(this.stan, this.o.ile);
    this.razem = s.razem;
    if (s.bez_zmian) return;
    const zmienione = s.rozmowy.filter((r) => this.baza.get(r.id)?.wersja !== r.wersja && !this.usuwane.has(r.id));
    await this.dociagnij(
      zmienione.map((r) => r.id),
      s.rozmowy.map((r) => r.id),
      new Map(s.rozmowy.filter((r) => !r.pracuje).map((r) => [r.id, r.wersja])),
    );
    // Nie ma go już na liście: usunięty gdzie indziej (albo na telefonie zszedł z najnowszych). Zmieniony tutaj wraca do bazy.
    const sa = new Set(s.rozmowy.map((r) => r.id));
    const znikly = new Set([...this.baza.keys()].filter((id) => !sa.has(id)));
    if (znikly.size) {
      const bezZmian = new Set(this.o.czytaj().filter((w) => znikly.has(w.id) && doZapisu(w).json === this.baza.get(w.id)?.json).map((w) => w.id));
      if (bezZmian.size) this.o.zmien((all) => all.filter((w) => !bezZmian.has(w.id)));
      for (const id of znikly) if (!this.usuwane.has(id)) this.baza.delete(id);
    }
    this.stan = s.stan;
    this.pierwszy = false;
  }

  /** Pobiera wątki i łączy je z tymi na ekranie. `bezPracy`: wersje wątków, przy których Kamil w chwili spisu nie pracował. */
  private async dociagnij(ids: string[], kolejnosc: string[], bezPracy: ReadonlyMap<string, string> = new Map()) {
    let reszta = ids;
    const jest = new Set<string>();
    while (reszta.length) {
      const teraz = reszta.slice(0, this.o.naRaz);
      const t = await this.o.serwer.tresc(teraz);
      const zBazy = t.rozmowy.map((r) => ({ ...r, dane: { ...r.dane, id: r.id } as unknown as DaneWatku })).filter((r) => Array.isArray(r.dane.msgs));
      const stare = new Map(zBazy.map((r) => [r.id, this.baza.get(r.id)?.dane]));
      const pokaz = (r: (typeof zBazy)[number]) => {
        const w = r.dane as unknown as W;
        const przerwany = this.pierwszy && bezPracy.get(r.id) === r.wersja && r.dane.msgs.some((m) => m.kto === 'pracuje');
        return this.o.pokaz ? this.o.pokaz(w, przerwany) : w;
      };
      this.o.zmien((all) => {
        const wgId = new Map(zBazy.map((r) => [r.id, r]));
        const tu = all.map((w) => {
          const r = wgId.get(w.id);
          return r ? scal(stare.get(w.id), w, r.dane) : w;
        });
        return wstaw(tu, new Map(zBazy.map((r) => [r.id, pokaz(r)])), kolejnosc);
      });
      for (const r of zBazy) {
        this.ustawBaze(r.id, r.wersja, doZapisu(r.dane as WatekZapisu).dane);
        jest.add(r.id);
      }
      if (zBazy.length) this.o.poPobraniu?.(zBazy.map((r) => r.dane));
      const dalej = new Set(t.dalej);
      reszta = [...teraz.filter((id) => dalej.has(id)), ...reszta.slice(this.o.naRaz)];
      if (!t.rozmowy.length && dalej.size === teraz.length) break; // nic nie przyszło: następna próba później
    }
    return jest;
  }

  private doWyslania() {
    const paczka: (RozmowaDoZapisu & { nowe: DaneWatku; json: string })[] = [];
    for (const w of this.o.czytaj()) {
      const { dane, json } = doZapisu(w);
      const b = this.baza.get(w.id);
      if (this.usuwane.has(w.id) || b?.json === json || this.odrzucone.get(w.id) === json) continue;
      if (this.o.czekaNaPrzyjecie) {
        const przyjete = new Set(b?.dane.msgs.map((m) => m.id));
        if (dane.msgs.some((m) => m.kto === 'pracuje' && !przyjete.has(m.id))) continue;
      }
      // Bez zmian w wiadomościach wysyłamy same zmienione pola: długa rozmowa nie idzie w całości przy zmianie nazwy.
      const same = b && kanon(b.dane.msgs) === kanon(dane.msgs);
      const pola = same
        ? Object.fromEntries([...new Set([...Object.keys(b.dane), ...Object.keys(dane)])].filter((k) => k !== 'msgs' && kanon(b.dane[k]) !== kanon(dane[k])).map((k) => [k, dane[k] ?? null]))
        : dane;
      paczka.push({ id: w.id, dane: pola, wersja: b?.wersja ?? null, nowe: dane, json });
    }
    return paczka;
  }

  private async wyslij() {
    for (let proba = 0; proba < 4; proba++) {
      const wszystko = this.doWyslania();
      const nowsze: string[] = [];
      while (wszystko.length) {
        const paczka: typeof wszystko = [];
        let znakow = 0;
        while (wszystko.length && paczka.length < 100) {
          const dl = new TextEncoder().encode(JSON.stringify(wszystko[0].dane)).length + 200;
          if (paczka.length && znakow + dl > this.o.maksZapis) break;
          znakow += dl;
          paczka.push(wszystko.shift()!);
        }
        if (znakow > this.o.maksZapis) {
          this.odrzucone.set(paczka[0].id, paczka[0].json); // pojedynczy wątek za długi na tę drogę
          continue;
        }
        const w = await this.o.serwer.zapisz(paczka.map(({ id, dane, wersja }) => ({ id, dane, wersja })));
        for (const x of paczka) if (w.wersje[x.id]) this.ustawBaze(x.id, w.wersje[x.id], x.nowe);
        for (const x of paczka) if (w.pominiete.includes(x.id)) this.odrzucone.set(x.id, x.json);
        nowsze.push(...w.nowsze);
        if (w.komunikat) this.o.komunikat?.(w.komunikat);
      }
      if (!nowsze.length) return;
      const jest = await this.dociagnij(nowsze, this.o.czytaj().map((w) => w.id));
      for (const id of nowsze) if (!jest.has(id)) this.baza.delete(id); // w bazie już go nie ma: wróci w całości
    }
  }

  private async usunOdlozone() {
    for (const [id, od] of [...this.usuwane]) {
      if (this.teraz() - od < CZAS_NA_COFNIECIE) continue;
      await this.o.serwer.usun(id);
      if (this.usuwane.get(id) !== od) continue;
      this.usuwane.delete(id);
      this.baza.delete(id);
      this.odrzucone.clear(); // zrobiło się miejsce
    }
  }
}
