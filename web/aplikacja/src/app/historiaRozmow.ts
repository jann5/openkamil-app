/**
 * Rozmowy z listy w oknie aplikacji przeżywają zamknięcie okna, restart i aktualizację: okno zapisuje zmienione wątki
 * w bazie Kamila na tym komputerze (/ai/rozmowy), a na starcie je odczytuje. Te same rozmowy ma sparowany telefon;
 * kto i kiedy co wysyła, pilnuje synchronizacjaRozmow.ts. Tu tylko czyste funkcje (bez Reacta), żeby dało się je
 * sprawdzić testem.
 */

import type { ZmianaRozmowy } from '../onboarding/naZywo.ts';

/** Zdarzenie okna po „Usuń moje dane”: rozmowy w bazie już usunięte, okno zapomina swoje bez zapisu. */
export const ROZMOWY_USUNIETE = 'ok-rozmowy-usuniete';

/** Usunięty wątek znika z bazy dopiero po czasie na „Cofnij” w komunikacie (6 s), żeby cofnięcie nie zmieniało kolejności. */
export const CZAS_NA_COFNIECIE = 7000;

type MsgZapisu = { id: number; kto: string };
export type WatekZapisu = { id: string; status: string; msgs: MsgZapisu[]; kolejka?: unknown; uwaga?: string; pilot?: string };
/** Wątek w kształcie z bazy: bez tego, co zna tylko to urządzenie. */
export type DaneWatku = Record<string, unknown> & { id: string; status: string; msgs: MsgZapisu[] };

/** JSON niezależny od kolejności pól: baza i okno układają je różnie, a to ta sama treść. */
export const kanon = (v: unknown): string =>
  JSON.stringify(v, (_, x: unknown) =>
    x && typeof x === 'object' && !Array.isArray(x) ? Object.fromEntries(Object.entries(x).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))) : x,
  );

/** Id wiadomości „pracuje” zapisane w id zlecenia w przekaźniku (`<zlecenie>.<wiadomość>`). */
export const msgZPilota = (mid: string) => Number(mid.slice(mid.lastIndexOf('.') + 1));

/** „Kamil pracuje…” bez bieżącego kroku: krok zmienia się co chwilę i każde urządzenie pyta o niego samo. */
const naPracuje = (id: number): MsgZapisu => ({ id, kto: 'pracuje', tekst: '' }) as MsgZapisu;

const zapamietane = new WeakMap<object, { dane: DaneWatku; json: string }>();
/**
 * Wątek do zapisu: bez kolejki (wiadomości czekające na wysłanie nie przeżyją restartu) i bez stanu wysyłki z telefonu
 * (`pilot`, „Komputer śpi…”), który znaczy coś tylko na tym telefonie.
 */
export function doZapisu(w: WatekZapisu): { dane: DaneWatku; json: string } {
  const gotowe = zapamietane.get(w);
  if (gotowe) return gotowe;
  const { kolejka: _k, pilot, ...reszta } = w;
  const naKomputerze = pilot ? msgZPilota(pilot) : null;
  const msgs = w.msgs.map((m) => (m.kto === 'pracuje' || m.id === naKomputerze ? naPracuje(m.id) : m));
  const dane = JSON.parse(kanon({ ...reszta, msgs })) as DaneWatku;
  const wynik = { dane, json: JSON.stringify(dane) };
  zapamietane.set(w, wynik);
  return wynik;
}

/**
 * Ten sam wątek zmieniony na dwóch urządzeniach: `baza` to ostatnia wspólna wersja (brak: urządzenia jeszcze jej nie
 * uzgodniły), `moje` to wątek tutaj, `ich` przyszedł z komputera. Zostają zmiany z obu stron, a przy zmianie tego
 * samego odpowiedź Kamila wygrywa z „pracuje”.
 */
export function scal<W extends WatekZapisu>(baza: DaneWatku | undefined, moje: W, ich: DaneWatku): W {
  const tu = doZapisu(moje).dane;
  const rowne = (a: unknown, b: unknown) => kanon(a) === kanon(b);
  const wgId = (msgs: MsgZapisu[] | undefined) => new Map((msgs ?? []).map((m) => [m.id, m]));
  const [b, m, t] = [wgId(baza?.msgs), wgId(tu.msgs), wgId(ich.msgs)];

  const wybor = (id: number): MsgZapisu | undefined => {
    const [w0, w1, w2] = [b.get(id), m.get(id), t.get(id)];
    if (rowne(w1, w2) || rowne(w1, w0)) return w2;
    if (rowne(w2, w0)) return w1;
    if (!w1 || !w2) return w1 ?? w2; // zmienione po jednej stronie, usunięte po drugiej
    if (w2.kto === 'pracuje') return w1;
    return w0 && w0.kto !== 'pracuje' ? w1 : w2;
  };
  // Kolejność z komputera; moja dodatkowa wiadomość staje przed tą, przed którą stała tutaj, albo na końcu.
  const kolejnosc = ich.msgs.map((x) => x.id);
  for (let i = tu.msgs.length - 1; i >= 0; i--) {
    const id = tu.msgs[i].id;
    if (t.has(id)) continue;
    const nast = tu.msgs.slice(i + 1).find((x) => kolejnosc.includes(x.id));
    kolejnosc.splice(nast ? kolejnosc.indexOf(nast.id) : kolejnosc.length, 0, id);
  }
  const surowe = wgId(moje.msgs);
  // Usunięta przez człowieka znika wszędzie, także gdy drugie urządzenie w tym czasie coś w niej zmieniło. „Cofnij” zdejmuje numer.
  const numery = (d?: DaneWatku) => new Set(Array.isArray(d?.usuniete) ? (d.usuniete as number[]) : []);
  const [u0, u1, u2] = [numery(baza), numery(tu), numery(ich)];
  const usuniete = [...new Set([...u2, ...u1])].filter((id) => (u1.has(id) && u2.has(id)) || !u0.has(id));
  const msgs = kolejnosc.flatMap((id) => {
    if (usuniete.includes(id)) return [];
    const x = wybor(id);
    if (!x) return [];
    return [rowne(x, m.get(id)) ? surowe.get(id)! : x]; // bez zmian: zostaje krok pracy widoczny tutaj
  });

  const pola: Record<string, unknown> = {};
  for (const k of new Set([...Object.keys(ich), ...Object.keys(tu)])) {
    if (k === 'msgs' || k === 'id' || k === 'usuniete') continue;
    const [w0, w1, w2] = [baza?.[k], tu[k], ich[k]];
    const tuBezZmian = baza ? rowne(w1, w0) : w1 === undefined;
    const tamBezZmian = baza ? rowne(w2, w0) : w2 === undefined;
    // Zmienione po obu stronach: zostaje moje, a stan zlecenia bierzemy od komputera, bo to on wie, na co czeka.
    const w = tuBezZmian || (k === 'status' && !tamBezZmian) ? w2 : w1;
    if (w !== undefined) pola[k] = w;
  }
  if (usuniete.length) pola.usuniete = usuniete;
  // Zlecenie z tego telefonu czeka na komputer, dopóki na jego miejscu nie stoi wiadomość z komputera.
  const czeka = moje.pilot !== undefined && msgs.some((x) => x.id === msgZPilota(moje.pilot!) && x === surowe.get(x.id));
  if (czeka || msgs.some((x) => x.kto === 'pracuje')) pola.status = 'w-toku';
  else if (pola.status === 'w-toku') pola.status = ich.status !== 'w-toku' ? ich.status : tu.status;
  return { ...pola, id: moje.id, msgs, kolejka: moje.kolejka, pilot: czeka ? moje.pilot : undefined } as unknown as W;
}

/** Wspólna wersja wątku po zmianie z komputera. `null`: z tego, co przyszło, nie da się jej złożyć, trzeba pobrać wątek. */
export function naloz(d: DaneWatku, z: ZmianaRozmowy): DaneWatku | null {
  if (!z.wiadomosci) return null;
  const wgId = new Map(d.msgs.map((m) => [m.id, m]));
  for (const id of z.usuniete ?? []) wgId.delete(id);
  for (const m of z.wiadomosci) wgId.set(m.id, m); // znana zostaje na swoim miejscu, nowa staje na końcu
  const msgs = z.kolejnosc ? z.kolejnosc.flatMap((id) => wgId.get(id) ?? []) : [...wgId.values()];
  if (msgs.length !== z.ile || msgs.length !== wgId.size) return null;
  const pola = Object.fromEntries(Object.entries({ ...d, ...z.pola }).filter(([k]) => z.pola?.[k] !== null));
  return { ...pola, id: d.id, msgs } as DaneWatku;
}

/** Nowe wątki z komputera w miejscu z jego listy (`kolejnosc`), między tymi, które już tu są. */
export function wstaw<W extends { id: string }>(tu: W[], nowe: ReadonlyMap<string, W>, kolejnosc: string[]): W[] {
  const lista = [...tu];
  for (let i = kolejnosc.length - 1; i >= 0; i--) {
    const nowy = nowe.get(kolejnosc[i]);
    if (!nowy || lista.some((w) => w.id === nowy.id)) continue;
    const dalej = new Set(kolejnosc.slice(i + 1));
    const gdzie = lista.findIndex((w) => dalej.has(w.id));
    lista.splice(gdzie < 0 ? lista.length : gdzie, 0, nowy);
  }
  return lista;
}

/**
 * Wątek z bazy po ponownym uruchomieniu: praca, która trwała przy zamknięciu, urwała się razem z Kamilem, więc zamiast
 * wiecznego „Kamil pracuje…” jest wiadomość z przyciskiem „Dokończ”, a wątek czeka na człowieka.
 */
export function odtworz<W extends WatekZapisu>(w: W, przerwane: string): W {
  let urwane = false;
  const msgs = w.msgs.map((m) => {
    if (m.kto !== 'pracuje') return m;
    urwane = true;
    return { id: m.id, kto: 'kamil', tekst: przerwane, dokoncz: true };
  });
  const status = w.status === 'w-toku' ? (urwane ? 'czeka' : 'gotowe') : w.status;
  return { ...w, msgs, status, kolejka: undefined };
}

/** Szkice (karty zgody) wspomniane w wątkach: po restarcie okno pobiera ich stan z serwera. */
export const szkiceWWatkach = (watki: { msgs: object[] }[]) =>
  [...new Set(watki.flatMap((w) => w.msgs.flatMap((m) => ('szkice' in m && Array.isArray(m.szkice) ? (m.szkice as number[]) : []))))];

/**
 * „Dokończ” pod odpowiedzią Kamila: tylko pod ostatnią wiadomością wątku, który teraz nie pracuje i nie ma nic w kolejce.
 * Po nowej wiadomości przycisk znika sam, więc nie da się dokończyć dwa razy tego samego.
 */
export function mozeDokonczyc(w: { status: string; kolejka?: unknown[]; msgs: { id: number; kto: string; dokoncz?: boolean }[] }, id: number): boolean {
  const ostatnia = w.msgs[w.msgs.length - 1];
  return w.status !== 'w-toku' && !w.kolejka?.length && ostatnia?.id === id && ostatnia.kto === 'kamil' && !!ostatnia.dokoncz;
}
