/* Logowanie z telefonu: stan strony u Kamila i jedna zaszyfrowana wysyłka hasła albo kodu. Bez Reacta.
   Druga strona: src/openkamil/przegladarka/logowanie_z_telefonu.py. */
import { nowaPara, publiczny } from '../onboarding/pomoc.ts';
import { b64, zB64 } from '../onboarding/telefonProtokol.ts';
import { BladPrzejecia, ZerwanePolaczenie } from './przejecieZdalnie.ts';

export type StanLogowania = {
  krok: 'haslo' | 'kod' | 'potwierdz' | 'czekam' | 'strona' | 'zalogowano';
  /** Adres prawdziwej karty przeglądarki (https://…) i sama nazwa strony. */
  adres: string;
  host: string;
  /** Strona pyta o login. Nie: pokazuje już konto (`loginNaStronie`) i chce samego hasła. */
  poleLoginu?: boolean;
  loginNaStronie?: string;
  mozeZapisac?: boolean;
  odrzucone?: boolean;
  niewpisane?: boolean;
  nowyAdres?: boolean;
  /** Stronę można otworzyć na komputerze człowieka i udostępnić gotowe zalogowanie (zalogujTutaj.ts). */
  tutaj?: boolean;
  /** Strona nie przyjęła udostępnionego zalogowania. */
  nieprzyjete?: boolean;
  /** Co powiedziała strona, np. „Błędne hasło”. */
  komunikat?: string;
  numer?: string;
  kod?: { ile: number; cyfry: boolean; skad: 'sms' | 'mail' | 'aplikacja' | '' };
  powod?: 'zagadka' | 'inna';
  zapisano?: boolean;
  /** Numer ostatniej przyjętej wysyłki: po zerwanym połączeniu telefon wie, czy doszła. */
  ostatni?: string;
  /** Kamil sam wrócił do zadania. */
  koniec?: boolean;
};
export type Tresc = { login: string; haslo?: string; kod?: string; zapisz: boolean };
/** `czesc` z `czesci`: zalogowanie bywa większe niż jedna wiadomość. */
export type Wysylka = { bilet: string; nr: string; klucz: string; dane: string; czesc?: number; czesci?: number };
export type Powod = 'pozno' | 'trwa' | 'zle_dane' | 'inny_adres' | 'inny_krok';

export type KanalLogowania = {
  stan: (bilet: string) => Promise<StanLogowania>;
  /** Pełny adres strony, na której stoi Kamil. Pusty: tej strony nie da się otworzyć tutaj. */
  strona: (bilet: string) => Promise<{ strona: string; adres?: string }>;
  klucz: (bilet: string, adres: string, krok: string) => Promise<{ nr: string; klucz: string }>;
  wyslij: (w: Wysylka) => Promise<{ ok: boolean; powod?: Powod }>;
  para: () => { pokoj: string; urz: string };
};

const utf8 = (t: string) => new TextEncoder().encode(t);

/** Szyfruje kluczem, który istnieje tylko dla tej jednej wysyłki. Adres i krok są podpisane razem z treścią. */
export async function zaszyfruj(p: { pokoj: string; urz: string }, bilet: string, ich: { nr: string; klucz: string }, adres: string, krok: string, tresc: Tresc): Promise<Wysylka> {
  const moja = await nowaPara();
  const obcy = await crypto.subtle.importKey('raw', zB64(ich.klucz), { name: 'ECDH', namedCurve: 'P-256' }, false, []);
  const sekret = await crypto.subtle.deriveBits({ name: 'ECDH', public: obcy }, moja.privateKey, 256);
  const hkdf = await crypto.subtle.importKey('raw', sekret, 'HKDF', false, ['deriveKey']);
  const info = utf8(`openkamil-logowanie|${p.pokoj}|${p.urz}|${bilet}`);
  const klucz = await crypto.subtle.deriveKey({ name: 'HKDF', hash: 'SHA-256', salt: utf8(ich.nr), info }, hkdf, { name: 'AES-GCM', length: 256 }, false, ['encrypt']);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const zakryte = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: utf8(`${ich.nr}|${adres}|${krok}`) }, klucz, utf8(JSON.stringify(tresc))));
  const dane = new Uint8Array(iv.length + zakryte.length);
  dane.set(iv);
  dane.set(zakryte, iv.length);
  return { bilet, nr: ich.nr, klucz: await publiczny(moja), dane: b64(dane) };
}

export type Wynik = { ok: true } | { ok: false; powod: Powod | 'nie_doszlo' };
const czekaj = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
const PROB_KLUCZA = 3;

/**
 * Jedna wysyłka. Najpierw prosi o klucz: gdy komputer jest niedostępny, kończy się to błędem, zanim cokolwiek wyjdzie.
 * `wychodzi`: klucz jest, dane właśnie wychodzą (od tej chwili pola są puste). Niczego nie ponawia: gdy odpowiedź
 * przepadła, pyta tylko, czy tamta wysyłka doszła. `zyje`: człowiek nadal patrzy na kartę.
 */
export async function zaloguj(
  kanal: KanalLogowania,
  bilet: string,
  s: { adres: string; krok: string },
  tresc: Tresc,
  { wychodzi = () => {}, sprawdzam = () => {}, zyje = () => true, coMs = 2000 }: { wychodzi?: () => void; sprawdzam?: () => void; zyje?: () => boolean; coMs?: number } = {},
): Promise<Wynik> {
  let ich: { nr: string; klucz: string } | undefined;
  for (let proba = 1; !ich; proba++) {
    try {
      ich = await kanal.klucz(bilet, s.adres, s.krok);
    } catch (e) {
      // Prośba o klucz nic nie zawiera, więc po zerwaniu można ją powtórzyć. Człowiek nie klika drugi raz.
      if (!(e instanceof ZerwanePolaczenie) || proba >= PROB_KLUCZA || !zyje()) throw e;
    }
  }
  const w = await zaszyfruj(kanal.para(), bilet, ich, s.adres, s.krok, tresc);
  wychodzi();
  try {
    const o = await kanal.wyslij(w);
    return o.ok || o.powod === 'trwa' ? { ok: true } : { ok: false, powod: o.powod ?? 'nie_doszlo' };
  } catch (e) {
    if (e instanceof BladPrzejecia && e.koniec) throw e;
  }
  sprawdzam();
  let brak = 0;
  while (zyje()) {
    try {
      const teraz = await kanal.stan(bilet);
      if (teraz.ostatni === w.nr || teraz.krok === 'zalogowano') return { ok: true };
      // Wysyłka sprzed zerwania może jeszcze być w drodze, więc „nie doszło” mówimy dopiero po drugim pytaniu.
      if (++brak >= 2) return { ok: false, powod: 'nie_doszlo' };
    } catch (e) {
      if (e instanceof BladPrzejecia && e.koniec) throw e;
    }
    await czekaj(coMs);
  }
  return { ok: false, powod: 'nie_doszlo' };
}
