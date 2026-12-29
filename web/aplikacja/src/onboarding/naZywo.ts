/**
 * Zmiany w rozmowach od razu po zapisie na komputerze (zmiany_rozmow.py). Tu tylko kto i kiedy słucha, bez Reacta i bez
 * sieci, żeby dało się to sprawdzić testem; samą zmianę nakłada synchronizacjaRozmow.ts.
 *
 * Zmiana może przepaść po drodze (przekaźnik jej nie odkłada), dlatego telefon liczy numery w serii. Każda luka, nowa
 * seria i ponowne połączenie kończą się tak samo: zwykłym pytaniem o spis (`niepewne`).
 */

/** Bez `wiadomosci`: rozmowę trzeba pobrać. Pusta `rozmowa`: zmieniło się wszystko. `po` null: rozmowa usunięta. */
export type ZmianaRozmowy = {
  rozmowa: string;
  przed: string | null;
  po: string | null;
  epoka: string;
  /** Zmienione pola rozmowy; null: pole znikło. */
  pola?: Record<string, unknown>;
  /** Całe zmienione wiadomości: znane stają na swoim miejscu, nowe na końcu. */
  wiadomosci?: { id: number; kto: string }[];
  usuniete?: number[];
  /** Podana tylko wtedy, gdy układ jest inny niż „nowe na końcu”. */
  kolejnosc?: number[];
  /** Ile wiadomości ma rozmowa po zmianie. */
  ile?: number;
};

/** Co Kamil robi teraz w otwartej rozmowie: ostatni krok i czynność, nie kawałek odpowiedzi. */
export type PiszeTeraz = { rozmowa: string; wiadomosc: number | null; tekst: string; teraz: { pl: string; en: string; szczegol?: string } | null };

export const ODNOW_CO_MS = 60_000;
const BEZ_ODPOWIEDZI = 2; // tyle odnowień bez odpowiedzi komputera i wracamy do zwykłego pytania

type OpcjeNasluchu = {
  /** Ta karta przeglądarki; to samo urządzenie może mieć ich kilka. */
  karta: string;
  wyslij: (tresc: Record<string, unknown>) => void;
  zmiana: (z: ZmianaRozmowy) => void;
  pisze: (p: PiszeTeraz) => void;
  /** Coś mogło przepaść: pora na zwykły spis. */
  niepewne: () => void;
  stan: (naZywo: boolean) => void;
};

/** Telefon: mówi komputerowi, że słucha, i pilnuje, czy nic nie zginęło. */
export class Nasluch {
  naZywo = false;
  private umie = false;
  private widac = true;
  private rozmowa: string | null = null;
  private seria = '';
  private nr = 0;
  private bezOdpowiedzi = 0;
  private readonly o: OpcjeNasluchu;

  constructor(o: OpcjeNasluchu) {
    this.o = o;
  }

  /** Komputer odpowiedział na ping. Starsza aplikacja nie umie wysyłać zmian, więc zostaje pytanie co chwilę. */
  polaczony(umie: boolean) {
    this.umie = umie;
    if (!umie) this.rozlaczony();
    else if (!this.naZywo) this.slucham();
  }
  rozlaczony() {
    this.seria = '';
    this.bezOdpowiedzi = 0;
    this.ustaw(false);
  }
  /** Rozmowa na ekranie: tylko z niej przychodzi to, co Kamil robi teraz. */
  otwarta(rozmowa: string | null) {
    if (this.rozmowa === rozmowa) return;
    this.rozmowa = rozmowa;
    if (this.naZywo) this.slucham();
  }
  widoczna(widac: boolean) {
    if (this.widac === widac) return;
    this.widac = widac;
    if (widac) return this.slucham();
    if (this.umie) this.o.wyslij({ typ: 'slucham', karta: this.o.karta, koniec: true });
    this.rozlaczony();
  }
  /** Co ODNOW_CO_MS: bez odnowienia komputer przestaje wysyłać. */
  odnow() {
    if (++this.bezOdpowiedzi > BEZ_ODPOWIEDZI) this.ustaw(false);
    this.slucham();
  }

  /** Wiadomość od komputera; false: to nie jest wiadomość dla nasłuchu. */
  odbierz(t: Record<string, unknown>): boolean {
    if (t.typ === 'pisze') {
      if (this.naZywo && t.rozmowa === this.rozmowa) this.o.pisze(t as unknown as PiszeTeraz);
      return true;
    }
    if (t.typ !== 'slucham' && t.typ !== 'zmiana') return false;
    if (!this.umie || !this.widac) return true;
    const [seria, nr] = [String(t.seria ?? ''), Number(t.nr)];
    if (t.typ === 'slucham') {
      this.bezOdpowiedzi = 0;
      const ciagle = this.naZywo && seria === this.seria && nr === this.nr;
      this.seria = seria;
      this.nr = nr;
      this.ustaw(true);
      if (!ciagle) this.o.niepewne();
      return true;
    }
    if (!this.naZywo || (seria === this.seria && nr <= this.nr)) return true; // sprzed odpowiedzi albo powtórzona
    const ciagle = seria === this.seria && nr === this.nr + 1;
    this.seria = seria;
    this.nr = nr;
    if (ciagle) this.o.zmiana(t as unknown as ZmianaRozmowy);
    else this.o.niepewne();
    return true;
  }

  private slucham() {
    if (this.umie && this.widac) this.o.wyslij({ typ: 'slucham', karta: this.o.karta, rozmowa: this.rozmowa });
  }
  private ustaw(naZywo: boolean) {
    if (this.naZywo === naZywo) return;
    this.naZywo = naZywo;
    this.o.stan(naZywo);
  }
}

const SZYBKO = 1000;
const MAKS_PAUZA = 10_000;

type OpcjeOkna = {
  /** Odpowiada po zmianie (inny numer) albo po chwili bez zmian (ten sam). */
  czekaj: (nr: string) => Promise<{ nr: string }>;
  /** Pyta o spis; false: nie udało się. */
  odswiez: () => Promise<boolean>;
  stan: (naZywo: boolean) => void;
  pauza: (ms: number) => Promise<void>;
  zyje: () => boolean;
};

/** Okno na tym samym komputerze: czeka na znak, że coś się zmieniło, i pyta wtedy o zwykły spis. */
export async function sluchajOkna(o: OpcjeOkna) {
  let nr = '';
  let puste = 0; // odpowiedzi z rzędu, po których nic nie wiemy: szybkie bez zmian (Kamil się zamyka) i nieudane
  const odpocznij = (od: number) => o.pauza(Math.min(MAKS_PAUZA, od * 2 ** puste++));
  while (o.zyje()) {
    const start = Date.now();
    try {
      const nowy = (await o.czekaj(nr)).nr;
      if (!o.zyje()) return;
      o.stan(true);
      if (nowy === nr) {
        if (Date.now() - start < SZYBKO) await odpocznij(500);
        else puste = 0;
      } else if (await o.odswiez()) {
        nr = nowy;
        puste = 0;
      } else await odpocznij(2000);
    } catch (e) {
      if (!o.zyje()) return;
      o.stan(false);
      if ((e as { kod?: number }).kod === 404) return; // Kamil bez tej drogi: zostaje pytanie co chwilę
      await odpocznij(2000);
    }
  }
}
