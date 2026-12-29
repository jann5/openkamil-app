/*
 * Kamil na serwerze: czysta logika ekranów zakupu i „Twój serwer” (Serwer.tsx, TwojSerwer.tsx).
 * Rozmawia z centralą pod /serwery/…. Wszystko, co przychodzi z sieci, sprawdzamy pole po polu,
 * a ceny są tylko z oferty: żadnej kwoty nie ma w kodzie. Bez Reacta i bez sieci (testy/serwery.test.ts).
 */
import { LOKALIZACJA, T } from '../i18n/index.ts';

/* ---------- oferta ---------- */

export type Sprzedaz = 'wylaczona' | 'test' | 'zywa';
export type Okres = 'miesiac' | 'rok';
export type Plan = { id: string; nazwa: string; /** W najmniejszej jednostce waluty (grosze, centy). Czy to kwota końcowa, mówi Oferta.vat. */ cenaNetto: number; waluta: string; okres: Okres; /** Dzień następnej płatności po zakupie teraz. null = liczymy sami. */ nastepna: string | null };
/** Zależy od sprzedawcy: `zwolniony` = cena jest końcowa, `doliczany` = Stripe dolicza VAT do ceny netto. */
export type Vat = 'zwolniony' | 'doliczany';
export type Oferta = {
  sprzedaz: Sprzedaz;
  /** Przyjmujemy nowe zamówienia: jest wolna maszyna i nie zatrzymał nas limit sprzedaży. */
  wolne: boolean;
  /** Dlaczego nie da się teraz kupić, zdaniem z centrali. */
  powod: string | null;
  /** Co oddajemy przy odstąpieniu od umowy, zdaniem z centrali. */
  zwrot: string | null;
  vat: Vat;
  /** Sprzedajemy na razie tylko kupującym z Polski: mówimy to przed zakupem, nie po. */
  tylkoPolska: boolean;
  /** Adresy tekstów prawnych, do linków przy zgodach. */
  regulamin: string | null;
  polityka: string | null;
  /** null = centrala ich jeszcze nie podaje, ekran ma zdania robocze. */
  zgody: TrescZgod | null;
  /** Co człowiek dostaje. null = centrala tego nie podaje, wtedy ekran o tym milczy. */
  serwer: Sprzet | null;
  /** Przy zamówieniu trzeba dołożyć dowód, że zamawia człowiek (Czlowiek.tsx). null = nie trzeba. */
  sprawdzenie: Sprawdzenie | null;
  plany: Plan[];
};
/** Klucz jest publiczny, `czynnosc` centrala porównuje z wynikiem. */
export type Sprawdzenie = { klucz: string; czynnosc: string | null };
/** Maszyna w ofercie i ta kupiona. */
export type Sprzet = { ramGb: number; vcpu: number; dyskGb: number; dyskRodzaj: string; miasto: string; /** Tylko gdy powie to centrala. Brak = nic o tym nie piszemy. */ rdzenie?: 'wspoldzielone' | 'wlasne' };

export const OFERTA_WYLACZONA: Oferta = { sprzedaz: 'wylaczona', wolne: false, powod: null, zwrot: null, vat: 'zwolniony', tylkoPolska: false, regulamin: null, polityka: null, zgody: null, serwer: null, sprawdzenie: null, plany: [] };

const obiekt = (d: unknown): Record<string, unknown> | null => (d && typeof d === 'object' && !Array.isArray(d) ? (d as Record<string, unknown>) : null);
const strona = (v: unknown): string | null => (typeof v === 'string' && /^https:\/\/[^\s]+$/.test(v) ? v : null);
const tekst = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v.trim() : null);
/** Data z sieci: tylko taka, którą da się pokazać. */
const data = (v: unknown): string | null => (typeof v === 'string' && !Number.isNaN(Date.parse(v)) ? v : null);

function czytajPlan(d: unknown): Plan | null {
  const o = obiekt(d);
  const id = tekst(o?.id);
  const nazwa = tekst(o?.nazwa);
  const waluta = tekst(o?.waluta)?.toUpperCase();
  const cena = o?.cena_netto;
  if (!o || !id || !nazwa || !waluta || !/^[A-Z]{3}$/.test(waluta)) return null;
  if (typeof cena !== 'number' || !Number.isInteger(cena) || cena <= 0) return null;
  if (o.okres !== 'miesiac' && o.okres !== 'rok') return null;
  return { id, nazwa, cenaNetto: cena, waluta, okres: o.okres, nastepna: data(o.nastepna_platnosc) };
}

function czytajSprawdzenie(d: unknown): Sprawdzenie | null {
  const o = obiekt(d);
  const klucz = tekst(o?.klucz);
  return klucz ? { klucz, czynnosc: tekst(o?.czynnosc) } : null;
}

function czytajZgody(d: unknown): TrescZgod | null {
  const o = obiekt(d);
  const wersja = tekst(o?.wersja);
  const regulamin = tekst(o?.regulamin);
  const od_razu = tekst(o?.od_razu);
  return wersja && regulamin && od_razu ? { wersja, regulamin, od_razu } : null;
}

/** Wszystko albo nic: połowa danych o maszynie wyglądałaby jak usterka. */
function czytajSprzet(d: unknown): Sprzet | null {
  const o = obiekt(d);
  const liczba = (v: unknown): number | null => (typeof v === 'number' && Number.isInteger(v) && v > 0 ? v : null);
  const ramGb = liczba(o?.ram_gb);
  const vcpu = liczba(o?.vcpu);
  const dyskGb = liczba(o?.dysk_gb);
  const dyskRodzaj = tekst(o?.dysk_rodzaj);
  const miasto = tekst(o?.miasto);
  const rdzenie = o?.rdzenie === 'wspoldzielone' || o?.rdzenie === 'wlasne' ? { rdzenie: o.rdzenie as 'wspoldzielone' | 'wlasne' } : {};
  return ramGb && vcpu && dyskGb && dyskRodzaj && miasto ? { ramGb, vcpu, dyskGb, dyskRodzaj, miasto, ...rdzenie } : null;
}

/** Cokolwiek niejasnego znaczy „sprzedaż wyłączona”: wtedy zostaje dzisiejszy zapis na listę. */
export function czytajOferte(d: unknown): Oferta {
  const o = obiekt(d);
  // Zgody są potrzebne także przy wyłączonej sprzedaży: kto ma już serwer, może go wznowić.
  if (!o || (o.sprzedaz !== 'test' && o.sprzedaz !== 'zywa')) return { ...OFERTA_WYLACZONA, zgody: czytajZgody(o?.zgody) };
  // Cena bez wiadomości o podatku mogłaby wprowadzić w błąd, więc jej nie pokazujemy.
  if (o.vat !== 'zwolniony' && o.vat !== 'doliczany') return OFERTA_WYLACZONA;
  const plany = (Array.isArray(o.plany) ? o.plany : []).map(czytajPlan).filter((p): p is Plan => p !== null);
  if (!plany.length) return OFERTA_WYLACZONA;
  const dokumenty = obiekt(o.dokumenty);
  return {
    sprzedaz: o.sprzedaz,
    wolne: o.wolne !== false,
    powod: tekst(o.powod),
    zwrot: tekst(o.zwrot),
    vat: o.vat,
    tylkoPolska: Array.isArray(o.kraje) && o.kraje.length === 1 && o.kraje[0] === 'PL',
    regulamin: strona(dokumenty?.regulamin),
    polityka: strona(dokumenty?.polityka),
    zgody: czytajZgody(o.zgody),
    serwer: czytajSprzet(o.serwer),
    sprawdzenie: czytajSprawdzenie(o.sprawdzenie),
    plany,
  };
}

/** Sprzedaż na próbę widzi tylko ten, kto wszedł z ?proba=1. Dla wszystkich innych strona wygląda tak, jakby sprzedaży nie było. */
export const ofertaDla = (o: Oferta, naProbe: boolean): Oferta => (o.sprzedaz === 'test' && !naProbe ? OFERTA_WYLACZONA : o);
/** ?proba=1 włącza, ?proba=0 wyłącza, brak znaczy „tak jak było”. */
export const czytajProbe = (szukaj: string): boolean | null => {
  const p = new URLSearchParams(szukaj).get('proba');
  return p === '1' ? true : p === '0' ? false : null;
};

/* ---------- zamówienie ---------- */

/** Zgody na ekranie planu, w tej kolejności. `od_razu` = start przed upływem 14 dni na odstąpienie. */
export const ZGODY = ['regulamin', 'od_razu'] as const;
export type NazwaZgody = (typeof ZGODY)[number];
export type ZaznaczoneZgody = Record<NazwaZgody, boolean>;
export const BEZ_ZGOD: ZaznaczoneZgody = { regulamin: false, od_razu: false };
/** Zdania zgód z centrali razem z wersją dokumentów, której dotyczą. */
export type TrescZgod = Record<NazwaZgody, string> & { wersja: string };

/** Których zgód brakuje do zamówienia, w kolejności z ekranu. */
export const brakujaceZgody = (zgody: ZaznaczoneZgody): NazwaZgody[] => ZGODY.filter((z) => !zgody[z]);

/** Dzień następnej płatności po zakupie dzisiaj. Jak w Stripe: gdy miesiąc nie ma takiego dnia, bierze ostatni. */
export function nastepnaPoZakupie(okres: Okres, dzis: Date): Date {
  const miesiac = dzis.getMonth() + (okres === 'rok' ? 12 : 1);
  const ostatni = new Date(dzis.getFullYear(), miesiac + 1, 0).getDate();
  return new Date(dzis.getFullYear(), miesiac, Math.min(dzis.getDate(), ostatni));
}

/** Zdanie zgody na kawałki. Jedyny znacznik to [tekst](https://adres), na próbę także z localhost; wszystko inne zostaje zwykłym tekstem. */
export function kawalkiZdania(zdanie: string): { tekst: string; adres?: string }[] {
  const wynik: { tekst: string; adres?: string }[] = [];
  let od = 0;
  for (const m of zdanie.matchAll(/\[([^\]]+)\]\(((?:https:\/\/|http:\/\/(?:[\w-]+\.)?localhost[:/])[^\s)]+)\)/g)) {
    if (m.index > od) wynik.push({ tekst: zdanie.slice(od, m.index) });
    wynik.push({ tekst: m[1], adres: m[2] });
    od = m.index + m[0].length;
  }
  if (od < zdanie.length) wynik.push({ tekst: zdanie.slice(od) });
  return wynik;
}

/* ---------- stany ---------- */

export const STANY = ['czeka_na_platnosc', 'oplacone', 'uruchamianie', 'dziala', 'zalegla_platnosc', 'wstrzymany', 'do_usuniecia', 'usuniety', 'blad'] as const;
export type StanSerwera = (typeof STANY)[number];
export type CoPolecenie = 'uruchom_ponownie' | 'zrob_kopie' | 'usun';
export type Polecenie = { co: CoPolecenie; stan: 'czeka' | 'zrobione' | 'blad' };
export const PRZYCISKI = ['uruchom_ponownie', 'zrob_kopie', 'pobierz_dane', 'usun_dane'] as const;
export type Przycisk = (typeof PRZYCISKI)[number];
export type Serwer = {
  id: string;
  stan: StanSerwera;
  wersja: string | null;
  ostatniPuls: string | null;
  ostatniaKopia: string | null;
  oplaconyDo: string | null;
  konczySie: string | null;
  /** Kiedy i ile Stripe pobierze następnym razem. null = nie pobierze albo centrala jeszcze nie wie. */
  nastepna: (Kwota & { data: string }) | null;
  /** Ile brakuje przy zaległej płatności. */
  doZaplaty: Kwota | null;
  /** Przygotowanie trwa wyraźnie dłużej niż zwykle. Próg zna centrala, ekran nie zgaduje. */
  dluzej: boolean;
  /** Do kiedy można odstąpić od umowy. */
  odstapienieDo: string | null;
  /** Ile wróci, gdy człowiek odstąpi teraz. null = centrala nie podaje kwoty. */
  odstapienieZwrot: Kwota | null;
  /** Kiedy przyjęliśmy odstąpienie od umowy. */
  odstapiono: string | null;
  /** Do kiedy oddajemy pieniądze po odstąpieniu. */
  zwrotDo: string | null;
  /** Czy „Opłać i wznów” zadziała. Fałsz po końcu umowy, gdy pieniądze wracają. */
  wznowienie: boolean;
  /** Ile oddajemy i czy pieniądze już wyszły. null = nic albo decyduje bank. */
  zwrot: (Kwota & { stan: 'oddajemy' | 'oddano' }) | null;
  /** Ile wróci, gdy człowiek zrezygnuje teraz. null = nic, serwer działa do końca opłaconego okresu. */
  rezygnacjaZwrot: Kwota | null;
  /** Od tego dnia sami oddamy pieniądze za serwer, który nie ruszył. null = centrala nie podała terminu. */
  zwrotSamOd: string | null;
  /** Zwrot po odstąpieniu już poszedł. */
  zwrotZlecony: boolean;
  /** Spór o tę płatność w banku: póki trwa, pieniądze wracają tylko tamtą drogą. `bank`: skończył się zwrotem z banku. */
  spor: 'trwa' | 'bank' | null;
  sprzet: Sprzet | null;
  polecenie: Polecenie | null;
  /** Co ten serwer ma za sobą, także w poprzedniej umowie. Mówi to centrala: kopia i ostatnie zgłoszenie o tym nie świadczą. */
  historia: { dzialal: boolean; /** Ta umowa to powrót do dawnych danych. */ wznowienie: boolean; /** W tej umowie już wystartował. */ ruszyl: boolean };
  /** Na serwerze są dane człowieka. `do` = kiedy je usuniemy, null = umowa trwa. */
  dane: { do: string | null } | null;
  /** Czynności, które centrala w tej chwili przyjmie. Innych nie pokazujemy. */
  przyciski: Przycisk[];
  /** Adres podany przy płatności, dopóki da się go tu poprawić: w przeglądarce zakupu, zanim ktoś wejdzie linkiem z maila. */
  adresDoPoprawy: string | null;
};
/** W najmniejszej jednostce waluty, jak w ofercie. */
export type Kwota = { kwota: number; waluta: string };

/** Nieznany stan to nieudany odczyt, a nie „działa”. */
export const czytajStan = (v: unknown): StanSerwera | null => STANY.find((s) => s === v) ?? null;

function czytajPolecenie(d: unknown): Polecenie | null {
  const o = obiekt(d);
  const co = (['uruchom_ponownie', 'zrob_kopie', 'usun'] as const).find((c) => c === o?.co);
  const stan = (['czeka', 'zrobione', 'blad'] as const).find((s) => s === o?.stan);
  return co && stan ? { co, stan } : null;
}

function czytajKwote(d: unknown): Kwota | null {
  const o = obiekt(d);
  const waluta = tekst(o?.waluta)?.toUpperCase();
  const ile = o?.kwota;
  return waluta && /^[A-Z]{3}$/.test(waluta) && typeof ile === 'number' && Number.isInteger(ile) && ile > 0 ? { kwota: ile, waluta } : null;
}
function czytajZwrot(d: unknown): Serwer['zwrot'] {
  const k = czytajKwote(d);
  const stan = (['oddajemy', 'oddano'] as const).find((x) => x === obiekt(d)?.stan);
  return k && stan ? { ...k, stan } : null;
}
function czytajNastepna(d: unknown): Serwer['nastepna'] {
  const k = czytajKwote(d);
  const kiedy = data(obiekt(d)?.data);
  return k && kiedy ? { ...k, data: kiedy } : null;
}

/** Paczka „Pobierz moje dane”. Każdy błąd maszyny człowiek widzi tak samo, a powód zna operator. */
export type Paczka = { id: string; stan: 'przygotowuje' | 'pobrana' | 'wygasla' | 'blad' } | { id: string; stan: 'gotowa'; czesci: number; rozmiar: number; wygasa: string };
/** null = nikt jej jeszcze nie zamawiał, undefined = odpowiedzi nie da się odczytać. */
export function czytajPaczke(d: unknown): Paczka | null | undefined {
  if (d === null) return null;
  const o = obiekt(d);
  const id = tekst(o?.paczka_id);
  if (!o || !id) return undefined;
  const stan = (['przygotowuje', 'pobrana', 'wygasla', 'blad'] as const).find((x) => x === o.stan);
  if (stan) return { id, stan };
  const { czesci, rozmiar } = o;
  const wygasa = data(o.wygasa);
  const liczba = (v: unknown): v is number => Number.isSafeInteger(v) && (v as number) > 0;
  return o.stan === 'gotowa' && liczba(czesci) && liczba(rozmiar) && wygasa ? { id, stan: 'gotowa', czesci, rozmiar, wygasa } : undefined;
}

export function czytajSerwery(d: unknown): Serwer[] | null {
  if (!Array.isArray(d)) return null;
  const lista: Serwer[] = [];
  for (const x of d) {
    const o = obiekt(x);
    const id = tekst(o?.id);
    const stan = czytajStan(o?.stan);
    if (!o || !id || !stan) return null;
    const h = obiekt(o.historia);
    const dane = obiekt(o.dane);
    const przyciski: unknown[] = Array.isArray(o.przyciski) ? o.przyciski : [];
    lista.push({
      id,
      stan,
      wersja: tekst(o.wersja),
      ostatniPuls: data(o.ostatni_puls),
      ostatniaKopia: data(o.ostatnia_kopia),
      oplaconyDo: data(o.oplacony_do),
      konczySie: data(o.konczy_sie),
      nastepna: czytajNastepna(o.nastepna_platnosc),
      doZaplaty: czytajKwote(o.do_zaplaty),
      dluzej: o.dluzej === true,
      odstapienieDo: data(o.odstapienie_do),
      odstapienieZwrot: czytajKwote(o.odstapienie_zwrot),
      odstapiono: data(o.odstapiono),
      zwrotDo: data(o.zwrot_do),
      wznowienie: o.wznowienie === true,
      zwrot: czytajZwrot(o.zwrot),
      rezygnacjaZwrot: czytajKwote(o.rezygnacja_zwrot),
      zwrotSamOd: data(o.zwrot_sam_od),
      zwrotZlecony: o.zwrot_zlecony === true,
      spor: o.spor_w_banku === 'trwa' || o.spor_w_banku === 'bank' ? o.spor_w_banku : null,
      sprzet: czytajSprzet(o.serwer),
      polecenie: czytajPolecenie(o.polecenie),
      historia: { dzialal: h?.dzialal === true, wznowienie: h?.wznowienie === true, ruszyl: h?.ruszyl === true },
      dane: dane && { do: data(dane.do) },
      przyciski: PRZYCISKI.filter((p) => przyciski.includes(p)),
      adresDoPoprawy: o.zmiana_adresu === true ? tekst(o.email) : null,
    });
  }
  return lista;
}

/** Serwer zgłasza się co minutę. Dopiero kilka brakujących zgłoszeń z rzędu to kłopot, nie jedno spóźnione. */
export const CISZA_MS = 5 * 60_000;
export function nieOdpowiada(s: Serwer, teraz: number): boolean {
  if (s.stan !== 'dziala' && s.stan !== 'zalegla_platnosc') return false;
  return !s.ostatniPuls || teraz - Date.parse(s.ostatniPuls) > CISZA_MS;
}

/** Co mówi panel. `glowny` to jedyny wyróżniony przycisk na ekranie. */
export type Opis =
  | 'dziala' | 'czeka_na_ai' | 'konczy' | 'cisza' | 'cisza_tutaj' | 'cisza_po_restarcie' | 'zalega' | 'wstrzymany' | 'do_usuniecia' | 'odstapiono' | 'odstapiono_bez_danych' | 'usuniety' | 'zakonczona' | 'konczymy' | 'konczymy_zwrot' | 'nie_ruszyl' | 'potwierdzamy' | 'usuwanie' | 'restart' | 'szykujemy' | 'szykujemy_dluzej' | 'wznawiamy' | 'wznawiamy_dluzej' | 'nieoplacone' | 'blad' | 'blad_wznowienie' | 'stoi';
export type Glowny = 'otworz' | 'ai' | 'platnosci' | 'wznow' | 'uruchom' | 'napisz' | 'kup' | null;
export type OpisSerwera = { opis: Opis; ton: 'dobrze' | 'uwaga' | 'zle' | 'czeka'; glowny: Glowny };

/** Działający serwer, z którym od dłuższej chwili nie ma kontaktu. To co innego niż serwer, który jeszcze nie ruszył. */
export const stoi = (s: Serwer): boolean => s.stan === 'blad' && s.historia.ruszyl && !s.odstapiono;
export const moze = (s: Serwer, co: Przycisk): boolean => s.przyciski.includes(co);

/** Powrót do dawnych danych jest opłacony, a serwer jeszcze nie wstał. */
export const wraca = (s: Serwer): boolean => s.historia.wznowienie && !s.historia.ruszyl;
/** Kopię robi serwer, który odpowiada. Przy milczącym czekałaby bez końca. */
export const zrobiKopie = (s: Serwer, teraz: number): boolean => moze(s, 'zrob_kopie') && s.stan !== 'blad' && !nieOdpowiada(s, teraz);

export function opisSerwera(s: Serwer, teraz: number): OpisSerwera {
  if (s.stan === 'usuniety') return { opis: s.odstapiono ? 'odstapiono_bez_danych' : 'usuniety', ton: 'czeka', glowny: 'kup' };
  if (s.polecenie?.co === 'usun' && s.polecenie.stan === 'czeka') return { opis: 'usuwanie', ton: 'czeka', glowny: null };
  // Odstąpienie przyjęte, a koniec umowy jeszcze do nas nie wrócił ze Stripe: człowiek od razu widzi, że to już załatwione.
  if (s.odstapiono && s.stan !== 'do_usuniecia') return { opis: coZeZwrotem(s) === 'czeka' || coZeZwrotem(s) === 'zlecony' ? 'konczymy_zwrot' : 'konczymy', ton: 'czeka', glowny: null };
  const restart = s.polecenie?.co === 'uruchom_ponownie' ? s.polecenie.stan : null;
  if (restart === 'czeka' && (s.stan === 'dziala' || stoi(s))) return { opis: 'restart', ton: 'czeka', glowny: null };
  // „Uruchom ponownie” już poszło, a serwer dalej milczy: drugi taki sam klik nic nie da, prowadzimy do człowieka.
  const milczy = (opis: Opis): OpisSerwera =>
    restart === 'blad' ? { opis: 'cisza_po_restarcie', ton: 'zle', glowny: 'napisz' } : { opis, ton: 'zle', glowny: moze(s, 'uruchom_ponownie') ? 'uruchom' : 'napisz' };
  switch (s.stan) {
    case 'czeka_na_platnosc':
      return { opis: 'nieoplacone', ton: 'uwaga', glowny: 'kup' };
    case 'oplacone':
    case 'uruchamianie':
      // Pracował już w tej umowie: wstaje po awarii, więc nie mówimy ani o zakupie, ani o płatności.
      if (s.historia.ruszyl) return { opis: 'restart', ton: 'czeka', glowny: null };
      if (s.historia.wznowienie) return s.dluzej ? { opis: 'wznawiamy_dluzej', ton: 'uwaga', glowny: 'napisz' } : { opis: 'wznawiamy', ton: 'czeka', glowny: null };
      return s.dluzej ? { opis: 'szykujemy_dluzej', ton: 'uwaga', glowny: 'napisz' } : { opis: 'szykujemy', ton: 'czeka', glowny: null };
    case 'blad':
      return stoi(s) ? milczy('stoi') : { opis: s.historia.wznowienie ? 'blad_wznowienie' : 'blad', ton: 'zle', glowny: 'napisz' };
    case 'wstrzymany':
      return { opis: 'wstrzymany', ton: 'zle', glowny: s.wznowienie ? 'wznow' : 'napisz' };
    case 'do_usuniecia':
      if (s.wznowienie) return s.odstapiono ? { opis: 'odstapiono', ton: 'czeka', glowny: 'wznow' } : { opis: s.historia.ruszyl ? 'do_usuniecia' : 'nie_ruszyl', ton: 'zle', glowny: 'wznow' };
      return { opis: !s.odstapiono ? 'zakonczona' : maDaneNaSerwerze(s) ? 'odstapiono' : 'odstapiono_bez_danych', ton: 'czeka', glowny: 'kup' };
    case 'zalegla_platnosc':
      return { opis: 'zalega', ton: 'uwaga', glowny: 'platnosci' };
  }
  if (nieOdpowiada(s, teraz)) return milczy('cisza');
  return { opis: s.konczySie ? 'konczy' : 'dziala', ton: s.konczySie ? 'uwaga' : 'dobrze', glowny: 'otworz' };
}

/**
 * Centrala wie tylko, że serwer się zgłasza. Połączona przeglądarka wie więcej: czy Kamil jej odpowiada i czy ma konto AI.
 * null = jeszcze nie wiadomo, wtedy zostaje to, co mówi centrala.
 */
export function opisTutaj(o: OpisSerwera, t: { odpowiada: boolean | null; ai: boolean | null; poRestarcie: boolean }): OpisSerwera {
  if (o.glowny !== 'otworz') return o;
  if (t.odpowiada === false) return t.poRestarcie ? { opis: 'cisza_po_restarcie', ton: 'zle', glowny: 'napisz' } : { opis: 'cisza_tutaj', ton: 'zle', glowny: 'uruchom' };
  if (t.ai === false) return { ...(o.opis === 'dziala' ? { opis: 'czeka_na_ai', ton: 'uwaga' } : o), glowny: 'ai' };
  return o;
}
/** Serwer, który może odpowiedzieć na ekranie łączenia AI. Po końcu umowy albo po usunięciu nie ma na co czekać. */
export const mozeOdpowiedziec = (s: Serwer): boolean => s.stan === 'dziala' || s.stan === 'zalegla_platnosc';

/** Umowa się skończyła i tego serwera nie da się już uruchomić. */
export const poUmowie = (s: Serwer): boolean => s.stan === 'usuniety' || (s.stan === 'do_usuniecia' && !s.wznowienie);
/** Serwer, który ani razu nie ruszył, nie ma czego pobrać ani usunąć. */
export const maDaneNaSerwerze = (s: Serwer): boolean => !!s.dane;

/** Dane zostają jeszcze tyle dni po końcu opłaconego okresu (umowa: do_usuniecia). */
export const DNI_NA_POWROT = 14;
export const dodajDni = (iso: string, dni: number): string => new Date(Date.parse(iso) + dni * 86_400_000).toISOString();

/** Co z pieniędzmi po końcu umowy, jednym słowem. Spór w banku jest ważniejszy niż nasz zwrot, bo pieniądze wracają tylko jedną drogą. */
export const coZeZwrotem = (s: Serwer): 'spor' | 'bank' | 'oddano' | 'zlecony' | 'czeka' | null =>
  s.spor === 'trwa' ? 'spor' : s.spor === 'bank' ? 'bank' : !s.zwrot ? null : s.zwrot.stan === 'oddano' ? 'oddano' : s.zwrotZlecony ? 'zlecony' : 'czeka';
/** Co obiecujemy przy rezygnacji: zwrot, opłacony czas do końca albo tylko to, że płatności się kończą. O zwrocie mówi wyłącznie centrala. */
export const wRezygnacji = (s: Serwer): 'zwrot' | 'doKonca' | 'bezOplat' =>
  s.rezygnacjaZwrot ? 'zwrot' : s.stan === 'dziala' || s.stan === 'oplacone' || s.stan === 'uruchamianie' ? 'doKonca' : 'bezOplat';
/** Po końcu umowy zostaje zwrot i rachunki. Taki serwer nie zasłania żywego, chyba że człowiek sam go wybrał. */
export function pokazywanySerwer(lista: Serwer[], wybrany: string | null, domyslny: string | null): Serwer | null {
  return lista.find((x) => x.id === wybrany) ?? lista.find((x) => x.id === domyslny && !poUmowie(x)) ?? lista.find((x) => !poUmowie(x)) ?? lista.find((x) => x.id === domyslny) ?? lista[0] ?? null;
}
/** Zrezygnować można zawsze, dopóki płatność się odnawia, także wtedy, gdy ostatnia nie przeszła. */
export const mozeZrezygnowac = (s: Serwer): boolean =>
  !s.odstapiono && (s.stan === 'dziala' || stoi(s) ? !s.konczySie : ['oplacone', 'uruchamianie', 'zalegla_platnosc', 'wstrzymany', 'blad'].includes(s.stan));

/** Człowiek zrezygnował na stronie Stripe, a centrala jeszcze o tym nie wie. */
export const czekaNaRezygnacje = (s: Serwer) => !s.konczySie && mozeZrezygnowac(s);

/** Strona płatności działa pół godziny. Doliczamy chwilę na potwierdzenie, które mogło jeszcze nie dojść. */
export const STRONA_PLATNOSCI_MS = 33 * 60_000;
export const minalCzasNaZaplate = (kiedy: number | undefined, teraz: number): boolean => kiedy !== undefined && teraz - kiedy > STRONA_PLATNOSCI_MS;

/* ---------- napisy z danych ---------- */

/** Kwota tak, jak pisze ją język okna. Liczba groszy zależy od waluty, więc pytamy przeglądarkę, a nie dzielimy przez 100. */
export function kwota(jednostki: number, waluta: string, lokalizacja: string = LOKALIZACJA): string {
  const f = new Intl.NumberFormat(lokalizacja, { style: 'currency', currency: waluta });
  const miejsca = f.resolvedOptions().maximumFractionDigits ?? 2;
  const wartosc = jednostki / 10 ** miejsca;
  return Number.isInteger(wartosc) ? new Intl.NumberFormat(lokalizacja, { style: 'currency', currency: waluta, minimumFractionDigits: 0, maximumFractionDigits: 0 }).format(wartosc) : f.format(wartosc);
}

export const dataSlownie = (iso: string, lokalizacja: string = LOKALIZACJA): string =>
  new Date(iso).toLocaleDateString(lokalizacja, { day: 'numeric', month: 'long', year: 'numeric' });
/** Najbliższy rok jest oczywisty przy płatności co miesiąc, przy rocznej już nie. */
export const dzienPlatnosci = (d: Date, okres: Okres, lokalizacja: string = LOKALIZACJA): string =>
  d.toLocaleDateString(lokalizacja, { day: 'numeric', month: 'long', ...(okres === 'rok' ? { year: 'numeric' } : {}) }).replace(' ', '\u00a0');
/** „16 GB RAM, 6 vCPU…”: te skróty są takie same w obu językach. */
export const opisSprzetu = (s: Sprzet): string => [`${s.ramGb}\u00a0GB RAM`, `${s.vcpu}\u00a0vCPU${s.rdzenie === 'wspoldzielone' ? `, ${T.serwer.plan.sprzet.wspoldzielone}` : ''}`, `${s.dyskGb}\u00a0GB ${s.dyskRodzaj}`, s.miasto].join(', ');
export const dataZGodzina = (iso: string, lokalizacja: string = LOKALIZACJA): string =>
  new Date(iso).toLocaleString(lokalizacja, { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });

/* ---------- adresy ---------- */

const LOKALNIE = /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/;

/** Kupuje się na stronie w internecie. Aplikacja i podgląd na localhost tylko czytają ofertę i otwierają stronę. */
export const mozeKupowac = (wAplikacji: boolean, origin: string): boolean => !wAplikacji && !LOKALNIE.test(origin);
export const adresSerwerow = (wAplikacji: boolean, origin: string): string =>
  mozeKupowac(wAplikacji, origin) ? `${origin}/serwery` : 'https://openkamil.com/serwery';

/** Płacimy tylko na stronach Stripe. Inny adres z odpowiedzi serwera odrzucamy, zamiast tam prowadzić. */
export function adresStripe(adres: unknown): string | null {
  if (typeof adres !== 'string') return null;
  try {
    const u = new URL(adres);
    return u.protocol === 'https:' && u.hostname.endsWith('.stripe.com') && !u.username && !u.password && !u.port ? u.href : null;
  } catch {
    return null;
  }
}

/** Co mówi adres strony: powrót z płatności, „Twój serwer”, link z maila albo „Zamów serwer” z aplikacji. Powrót niczego nie potwierdza. */
export type WejscieSerwera = { powrot: 'zaplacono' | 'anulowano' | null; moj: boolean; kod: string | null; /** Klucz kliknięcia w aplikacji. */ klik: string | null };
export function czytajWejscie(szukaj: string, hasz: string): WejscieSerwera {
  const q = new URLSearchParams(szukaj);
  const p = q.get('powrot');
  return {
    powrot: p === 'zaplacono' || p === 'anulowano' ? p : null,
    moj: q.get('widok') === 'moj',
    kod: hasz.match(/^#wejscie=([A-Za-z0-9_-]{16,200})$/)?.[1] ?? null,
    klik: hasz.match(/^#zamow=([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$/)?.[1] ?? null,
  };
}

/** Jeden krok konfiguracji serwera otwarty z ustawień: konto AI (np. gdy wygasło) albo Slack i Teams. */
export type DoPolaczenia = 'ai' | 'czat';
export const adresPolaczenia = (co: DoPolaczenia) => `?sciezka=serwer&polacz=${co}`;
export function czytajPolaczenie(szukaj: string): DoPolaczenia | null {
  const p = new URLSearchParams(szukaj).get('polacz');
  return p === 'ai' || p === 'czat' ? p : null;
}

/** Dane parowania po odszyfrowaniu: dokładnie to, co w kodzie QR po „#para=”. */
export const poprawnaPara = (t: string): boolean => /^[0-9a-f]{32}\.[0-9a-f]{16}\.[A-Za-z0-9_-]{43}$/.test(t);

/**
 * „Kup” spotkało zamówienie z tym samym kluczem. „od-nowa”: tamtemu minął czas, bierzemy nowy klucz.
 * „sprawdz”: zaczęło się z innymi danymi, nowy klucz dopiero, gdy tamto nie jest opłacone. null: zwykły błąd.
 */
export const poOdmowieZakupu = (powod: string | null): 'od-nowa' | 'sprawdz' | null => (powod === 'wygaslo' ? 'od-nowa' : powod === 'idem_inne' ? 'sprawdz' : null);

/** „Odczekaj kilka minut” pasuje do zwykłego limitu. Odmowa z inną nazwą (np. wspólna sieć) mówi własnym zdaniem, ile czekać. */
export const czyKilkaMinut = (status: number, powod: string | null): boolean => powod === 'za_duzo_prob' || (status === 429 && !powod);

const STRONA_STARTU = 'https://openkamil.com/start/';
/** Aplikacja prowadzi prosto do zapłaty. Klucz stoi za „#”, więc nie trafia do logów ani do Stripe. */
export const adresZakupu = (klik: string, plan: string, jezyk: string, proba: boolean): string =>
  `${STRONA_STARTU}?sciezka=serwer&plan=${encodeURIComponent(plan)}&lang=${jezyk}${proba ? '&proba=1' : ''}#zamow=${klik}`;
export const adresMojegoSerwera = (jezyk: string): string => `${STRONA_STARTU}?sciezka=serwer&widok=moj&lang=${jezyk}`;

/** Zakup zaczęty w aplikacji i dokańczany w przeglądarce. */
export type ZakupZAplikacji = { klik: string; plan: string; kiedy: number; /** Co było na ekranie przy „Zamów serwer”. */ sprzet: Sprzet | null; oplacone?: boolean };
/** Tyle czekamy na zapłatę, zanim ekran serwera znów zacznie się od planu. */
export const CZEKAMY_NA_ZAPLATE_MS = 2 * 3600_000;
/** Co aplikacja ma pokazać po odpowiedzi centrali. `stan` null = w przeglądarce nikt jeszcze nie zamówił. */
export function krokZakupu(z: ZakupZAplikacji, o: { stan: StanSerwera; dluzej: boolean } | null, teraz: number): 'placi' | 'szykujemy' | 'klopot' | 'moj' | 'od_nowa' {
  if (!o || o.stan === 'czeka_na_platnosc') return z.oplacone || teraz - z.kiedy > CZEKAMY_NA_ZAPLATE_MS ? 'od_nowa' : 'placi';
  if (o.stan === 'usuniety') return 'od_nowa';
  if (o.stan === 'blad') return 'klopot';
  if (o.stan === 'oplacone' || o.stan === 'uruchamianie') return o.dluzej ? 'klopot' : 'szykujemy';
  return 'moj';
}
