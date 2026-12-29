/*
 * Pamięć rozmów na telefonie. Mieści się w niej niewiele, ale nigdy nie wypada z niej to, czego komputer jeszcze nie ma:
 * tu może być jedyny egzemplarz. Bez Reacta i bez połączenia: testy w testy/.
 */
import { bladCzlowieka } from './bledyApi.ts';

type Magazyn = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
type Zapis = { watki: { id: string }[]; pamiec: { wersje?: Record<string, [string, unknown]>; usuwane?: Record<string, number>; epoka?: string } | null };

/** Kolejne, coraz krótsze listy do zapamiętania: `ile` najnowszych, połowa i tak dalej, zawsze z niepotwierdzonymi. */
export function* corazMniej<W>(watki: W[], ile: number, niepotwierdzona: (w: W) => boolean): Generator<W[]> {
  const zostaje = new Set(watki.filter(niepotwierdzona));
  for (let n = ile; ; n = Math.floor(n / 2)) {
    yield watki.filter((w, i) => i < n || zostaje.has(w));
    if (!n) return;
  }
}

function czytaj(m: Magazyn, klucz: string): Zapis | null {
  try {
    const v = JSON.parse(m.getItem(klucz) ?? 'null') as Zapis | { id: string }[] | null;
    if (Array.isArray(v)) return { watki: v, pamiec: null }; // zapis sprzed wspólnych rozmów z komputerem
    return v && Array.isArray(v.watki) ? v : null;
  } catch {
    return null;
  }
}

/** Czego komputer jeszcze nie dostał: rozmowy nowe albo zmienione na telefonie i usunięcia czekające na „Cofnij”. */
export function niewyslane(z: Zapis): Zapis | null {
  const wersje = z.pamiec?.wersje ?? {};
  // `null` w miejscu danych: wspólna wersja jest taka jak zapamiętany wątek (synchronizacjaRozmow.ts).
  const watki = z.watki.filter((w) => !wersje[w.id] || wersje[w.id][1] !== null);
  const usuwane = z.pamiec?.usuwane ?? {};
  if (!watki.length && !Object.keys(usuwane).length) return null;
  const ids = new Set(watki.map((w) => w.id));
  return { watki, pamiec: { wersje: Object.fromEntries(Object.entries(wersje).filter(([id]) => ids.has(id))), usuwane, epoka: z.pamiec?.epoka } };
}

/**
 * Przenosi zapis pod inny klucz. Stary znika dopiero, gdy nowy leży na miejscu. W pełnej pamięci dwa egzemplarze się nie mieszczą,
 * więc wtedy stary ustępuje, a po nieudanym zapisie wraca. Błąd znaczy: wszystko jest tak, jak było.
 */
function przenies(m: Magazyn, skad: string, dokad: string, tresc?: string) {
  const bylo = m.getItem(skad);
  if (bylo === null) return;
  const nowe = tresc ?? bylo;
  try {
    m.setItem(dokad, nowe);
  } catch {
    m.removeItem(skad);
    try {
      m.setItem(dokad, nowe);
    } catch (e) {
      m.setItem(skad, bylo);
      throw e;
    }
  }
  m.removeItem(skad);
}

/** Telefon połączony z innym komputerem: to, co było dla poprzedniego, czeka osobno, a wraca to, co czekało na ten.
 *  Gdy niewysłanych wiadomości nie da się odłożyć, zgłasza błąd i niczego nie rusza. */
export function zmienKomputer(m: Magazyn, klucz: string, stary: string, nowy: string) {
  const dotad = czytaj(m, klucz);
  const odloz = dotad && niewyslane(dotad);
  if (odloz) przenies(m, klucz, `${klucz}:${stary}`, JSON.stringify(odloz));
  else m.removeItem(klucz);
  try {
    przenies(m, `${klucz}:${nowy}`, klucz);
  } catch {
    /* czeka dalej na swoim miejscu, do następnego powrotu */
  }
}

/* Okno na komputerze pokazuje raz tutejszego Kamila, raz tego z innego komputera. Ich rozmowy leżą pod tymi samymi kluczami,
 * więc przy zmianie jedne idą na bok w całości, a drugie wracają. Nic się nie łączy. */
const naBoku = (czyje: string, klucz: string) => `ok-na-boku:${czyje}:${klucz}`;

/** Wszystko albo nic: gdy któryś zapis się nie zmieści, wracają też te już odłożone. */
export function schowaj(m: Magazyn, klucze: readonly string[], czyje: string) {
  const odlozone: string[] = [];
  try {
    for (const k of klucze) {
      if (m.getItem(k) === null) continue;
      przenies(m, k, naBoku(czyje, k));
      odlozone.push(k);
    }
  } catch (e) {
    wyjmij(m, odlozone, czyje);
    throw e;
  }
}

/** Bez schowanego zapisu to, co leży pod kluczem, zostaje: przerwana zmiana nie może niczego zgubić. */
export function wyjmij(m: Magazyn, klucze: readonly string[], czyje: string) {
  for (const k of klucze) {
    try {
      przenies(m, naBoku(czyje, k), k);
    } catch {
      /* zostaje na boku, wróci przy następnym starcie */
    }
  }
}

/** Zapisy jednego Kamila na bok, `przelacz`, zapisy drugiego na miejsce. Gdy na coś brakuje pamięci, okno zostaje przy pierwszym. */
export function wymienZapisy(m: Magazyn, stare: { klucze: readonly string[]; czyje: string }, przelacz: () => void, nowe: { klucze: readonly string[]; czyje: string }) {
  schowaj(m, stare.klucze, stare.czyje);
  try {
    przelacz();
  } catch (e) {
    wyjmij(m, stare.klucze, stare.czyje);
    throw e;
  }
  wyjmij(m, nowe.klucze, nowe.czyje);
}

/** Zmiana, która albo się mieści, albo niczego nie rusza. Przy pełnej pamięci mówi człowiekowi, co zrobić, zamiast błędu przeglądarki. */
export function zMiejscem<W>(zmiana: () => W, zdanie: string): W {
  try {
    return zmiana();
  } catch {
    throw bladCzlowieka(zdanie);
  }
}

/** Czy odłożenie się uda: te same zapisy pod dłuższymi kluczami i `zapas` na resztę. Rzuca błąd, zanim cokolwiek się zmieni. */
export function sprawdzMiejsce(m: Magazyn, klucze: readonly string[], czyje: string, zapas = 300) {
  const proba = 'ok-proba-miejsca';
  try {
    m.setItem(proba, '0'.repeat(klucze.reduce((n, k) => n + naBoku(czyje, k).length - k.length, zapas)));
  } finally {
    m.removeItem(proba);
  }
}
