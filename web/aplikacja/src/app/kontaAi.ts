/*
 * Prawdziwe konta AI z serwera Kamila (GET /ai/konta) jako konta aplikacji.
 * Bez serwera (np. publiczny podgląd) funkcja zwraca null, a aplikacja zostaje przy koncie przykładowym.
 */
import { apiAi, type KontoAi, type LimitKonta, type ModelAi, type OknoLimitu } from '../onboarding/apiAi';
import type { KontoAI } from './Ustawienia';
import { T } from '../i18n';
import { ustalWybor as ustalWyborModelu } from './drobiazgi';

/** Identyfikator konta w aplikacji: stabilny po odświeżeniu strony (dostawca/konto na serwerze). */
export const idKonta = (dostawca: string, konto: string) => `${dostawca}/${konto}`;

const PROGRAMY: Record<string, string> = { ollama: 'Ollama', lmstudio: 'LM Studio' };
/** Nazwa programu z modelem na komputerze (konto to klucz programu na serwerze). */
export const nazwaProgramu = (konto: string | null | undefined) => PROGRAMY[konto ?? ''] ?? T.konta.lokalny.nazwa;

export function naKontoAplikacji(k: KontoAi): KontoAI {
  if (k.dostawca === 'lokalny') {
    const dziala = k.zalogowany && !k.wskazowka; // dodany, ale wyłączony program nie „działa”
    return {
      id: idKonta(k.dostawca, k.konto),
      kontoId: k.konto,
      dostawca: k.dostawca,
      nazwa: nazwaProgramu(k.konto),
      login: dziala ? T.konta.lokalny.dziala : k.wskazowka || T.konta.lokalny.wylaczony,
      plan: dziala ? T.konta.lokalny.bezPlanu : T.konta.polaczPonownie,
      limit: -1,
      okna: [],
    };
  }
  return {
    id: idKonta(k.dostawca, k.konto),
    kontoId: k.konto,
    dostawca: k.dostawca,
    nazwa: k.etykieta || T.konta.glowne,
    login: k.zalogowany ? k.tozsamosc || T.konta.polaczone : T.konta.niezalogowano,
    plan: k.zalogowany ? T.konta.subskrypcja : T.konta.polaczPonownie,
    ...zLimitu(k.limit),
  };
}

/* ---------- limit subskrypcji (GET /ai/limity): ChatGPT i Claude podają zużycie okna 5 godzin i tygodnia ---------- */

/** Pola limitu konta aplikacji. Kółko pokazuje wyższe z okien, bo to ono zatrzyma Kamila pierwsze.
 * `sprawdzone`: odpowiedź z GET /ai/limity bez danych daje puste okna (wiemy, że dostawca nic nie podał). */
export function zLimitu(l: LimitKonta | null | undefined, sprawdzone = false): { limit: number; okna?: OknoLimitu[] } {
  if (!l || !l.okna.length) return sprawdzone ? { limit: -1, okna: [] } : { limit: -1 };
  return { limit: Math.max(...l.okna.map((o) => o.procent)), okna: l.okna };
}

export const okno = (k: { okna?: OknoLimitu[] }, nazwa: string) => k.okna?.find((o) => o.nazwa === nazwa);

export const nazwaOkna = (n: string) => T.konta.okna[n] ?? n;

/** „dziś o 17:40”, „jutro o 9:05”, „w poniedziałek o 8:00”, dalej data. */
export function kiedyOdnowi(reset: number | null | undefined, teraz = new Date()): string {
  const O = T.konta.odnowi;
  if (!reset) return O.wkrotce;
  const d = new Date(reset * 1000);
  const godz = `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`;
  const dzien = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const roznica = Math.round((dzien(d) - dzien(teraz)) / 86_400_000);
  if (roznica <= 0) return O.dzis(godz);
  if (roznica === 1) return O.jutro(godz);
  if (roznica < 7) return O.wDzien(O.dni[d.getDay()], godz);
  return O.data(d.getDate(), String(d.getMonth() + 1).padStart(2, '0'), godz);
}

/** Krótki opis limitu konta do list i podpowiedzi: „tydzień 56% · 5 godzin 3%”. */
export function opisLimitu(k: { dostawca: string; limit: number; okna?: OknoLimitu[] }): string {
  if (k.okna?.length) return k.okna.map((o) => `${nazwaOkna(o.nazwa)} ${o.procent}%`).join(' · ');
  if (k.limit >= 0) return T.konta.limitTygodnia(k.limit);
  if (k.dostawca === 'lokalny') return T.konta.lokalny.bezLimitu;
  if (k.dostawca === 'gemini') return T.konta.geminiBezLimitu;
  return k.okna ? T.konta.bezLimitu : T.konta.sprawdzamLimit;
}

/** Limity kont z serwera: id konta aplikacji -> pola limitu. Null, gdy serwer nie odpowiada. */
export async function wczytajLimity(): Promise<Record<string, ReturnType<typeof zLimitu>> | null> {
  try {
    const lista = await Promise.race([apiAi.limity(), new Promise<never>((_, odrzuc) => setTimeout(() => odrzuc(new Error('czas')), 90_000))]);
    return Object.fromEntries(lista.map((l) => [idKonta(l.dostawca, l.konto), zLimitu(l.limit, true)]));
  } catch {
    return null;
  }
}

/** Konta z serwera albo null, gdy serwer nie odpowiada lub to nie jest serwer Kamila. `wybrane`: id konta, na którym Kamil
 * pracuje; zostaje na liście także wtedy, gdy człowiek właśnie loguje je ponownie. */
export async function wczytajKonta(wybrane?: string): Promise<KontoAI[] | null> {
  try {
    const lista = await Promise.race([apiAi.konta(), new Promise<never>((_, odrzuc) => setTimeout(() => odrzuc(new Error('czas')), 5000))]);
    // Logowanie, które trwa i jeszcze się nie udało, to konto w trakcie dodawania: nie pokazujemy go jeszcze.
    return lista.filter((k) => k.zalogowany || !k.logowanie_w_toku || idKonta(k.dostawca, k.konto) === wybrane).map(naKontoAplikacji);
  } catch {
    return null;
  }
}

const KLUCZ = 'ok-konto';
export const zapamietaneKonto = () => {
  try {
    return localStorage.getItem(KLUCZ);
  } catch {
    return null;
  }
};
export const zapamietajKonto = (id: string) => {
  try {
    localStorage.setItem(KLUCZ, id);
  } catch {
    /* tryb prywatny: nic nie szkodzi */
  }
};

/* ---------- model i poziom „Thinking” na koncie (z katalogu CLI dostawcy: GET /ai/{dostawca}/modele) ---------- */

/** Poziomy pod nazwami dostawców (T.pole.wysilek). Nieznany poziom pokazujemy tak, jak nazywa go CLI. */
export const nazwaWysilku = (id: string | null) => (id ? (T.pole.wysilek[id] ?? id) : T.pole.jakZwykle);

export type WyborModelu = { model: string | null; wysilek: string | null };

const KLUCZ_WYBORU = 'ok-model';
export function zapamietaneWybory(): Record<string, WyborModelu> {
  try {
    const v = localStorage.getItem(KLUCZ_WYBORU);
    return v ? (JSON.parse(v) as Record<string, WyborModelu>) : {};
  } catch {
    return {};
  }
}
export function zapamietajWybory(w: Record<string, WyborModelu>) {
  try {
    localStorage.setItem(KLUCZ_WYBORU, JSON.stringify(w));
  } catch {
    /* tryb prywatny: wybór działa do zamknięcia okna */
  }
}

/** Wybór sprawdzony z katalogiem (logika w drobiazgi.ts, sprawdzana testem): bez wyboru model domyślny i Medium. */
export const ustalWybor = (modele: ModelAi[], zapis?: WyborModelu) => ustalWyborModelu(modele, zapis);
