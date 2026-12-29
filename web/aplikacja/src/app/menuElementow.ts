/*
 * Czynności w menu plików, stałych zadań, pamięci, umiejętności, list i połączeń (samo menu: MenuElementu.tsx).
 * Każda funkcja dostaje to, co ekran naprawdę umie: brak obsługi (undefined) to brak pozycji. Bez Reacta,
 * testy w testy/menuElementow.test.ts; ikony dokłada ikonyMenu.tsx.
 */
import { T } from '../i18n/index.ts';
import type { ListaMenu, PozycjaMenu } from './menuLogika.ts';

type Czynnosc = (() => void) | false | null | undefined;
const poz = (id: string, nazwa: string, onClick: Czynnosc, reszta?: Partial<PozycjaMenu>): PozycjaMenu | false => !!onClick && { id, nazwa, onClick, ...reszta };
const usuwanie = (id: string, nazwa: string, onClick: Czynnosc) => poz(id, nazwa, onClick, { niebezpieczne: true });
const M = () => T.menuElementow;

const NA_MACU = typeof navigator !== 'undefined' && /Mac/.test(navigator.userAgent);

/** Rodzaje, z których serwer umie zrobić PDF (src/openkamil/pdf_pliku.py). */
export const daSieNaPdf = (nazwa: string): boolean => /\.(docx?|odt|rtf|xlsx?|xlsm|ods|pptx?)$/i.test(nazwa);

export function menuPliku(p: { nazwa: string; zachowany?: boolean }, c: { otworz?: Czynnosc; pokaz?: Czynnosc; daj?: ((zdanie?: string) => void) | null; pdf?: Czynnosc; pobierz?: Czynnosc; folder?: Czynnosc; zachowaj?: ((tak: boolean) => void) | null; usun?: Czynnosc }): ListaMenu {
  const { daj, zachowaj } = c;
  const t = M().plik;
  return [
    poz('otworz', M().otworz, c.otworz),
    poz('pokaz', NA_MACU ? t.pokaz : T.pliki.pokazWFolderze, c.pokaz),
    '-',
    poz('podsumuj', t.podsumuj, daj && (() => daj(t.podsumujTekst))),
    poz('popraw', t.poprawZKamilem, daj && (() => daj(t.poprawTekst))),
    poz('pdf', t.pdf, daSieNaPdf(p.nazwa) && c.pdf),
    '-',
    poz('dolacz', t.dolacz, daj && (() => daj())),
    poz('wyslij', t.wyslij, daj && (() => daj(t.wyslijTekst)), { opis: t.wyslijOpis }),
    poz('pobierz', M().pobierz, c.pobierz, { wiecej: true }),
    poz('folder', T.pliki.foldery.menu, c.folder, { wiecej: true }),
    poz('zachowaj', p.zachowany ? t.nieZachowuj : t.zachowaj, zachowaj && (() => zachowaj(!p.zachowany)), { wiecej: true }),
    usuwanie('usun', M().usun, c.usun),
  ];
}

/** Tyle z zadania potrzebuje menu; `Rutyna` z Zaplanowane.tsx pasuje wprost. */
export type ZadanieDoMenu = {
  on: boolean;
  naZywo?: { zrobione?: boolean; ostatnio?: unknown; przypomnienie?: unknown; obserwuje?: unknown; program?: string | null; kopiowalne?: boolean } | null;
};

export function menuZadania(r: ZadanieDoMenu, c: { uruchom?: Czynnosc; przelacz?: Czynnosc; pora?: Czynnosc; wyniki?: Czynnosc; kopia?: Czynnosc; usun?: Czynnosc }): ListaMenu {
  const z = r.naZywo;
  const t = M().zadanie;
  const trwa = !z?.zrobione;
  // Zbieranie odpowiedzi i zadania z listy chodzą według terminów z listy: nie mają jednej pory.
  const maPore = !z?.program || z.program === 'wysylka';
  return [
    poz('uruchom', t.uruchom, trwa && !z?.przypomnienie && !z?.obserwuje && !z?.program && c.uruchom),
    poz(r.on ? 'wstrzymaj' : 'wznow', r.on ? t.wstrzymaj : t.wznow, trwa && c.przelacz),
    poz('pora', t.pora, trwa && maPore && c.pora),
    poz('wyniki', t.wyniki, !z?.program && !!z?.ostatnio && c.wyniki),
    poz('kopia', t.kopia, !!z?.kopiowalne && c.kopia),
    usuwanie('usun', M().usun, c.usun),
  ];
}

export function menuFaktu(f: { aktualny: boolean; zakres: string; lekcja: boolean; przypiety?: boolean }, c: { popraw: Czynnosc; przypnij?: Czynnosc; przenies: (gdzie: 'zespol' | 'osoba') => void; historia: Czynnosc; zapomnij: Czynnosc; przywroc: Czynnosc }): ListaMenu {
  const t = M().fakt;
  const wspolny = f.zakres === 'zespol';
  return [
    poz('popraw', M().popraw, f.aktualny && c.popraw),
    poz(f.przypiety ? 'odepnij' : 'przypnij', f.przypiety ? t.odepnij : t.przypnij, f.aktualny && c.przypnij, f.przypiety ? undefined : { opis: t.przypnijOpis }),
    poz('widzi', wspolny ? t.tylkoDlaMnie : t.zespolowi, f.aktualny && !f.lekcja && (() => c.przenies(wspolny ? 'osoba' : 'zespol')), { opis: wspolny ? t.widziZespol : t.widziszTy }),
    poz('historia', t.skad, c.historia),
    poz('przywroc', t.przywroc, !f.aktualny && c.przywroc),
    usuwanie('zapomnij', t.zapomnij, f.aktualny && c.zapomnij),
  ];
}

export function menuUmiejetnosci(c: { uzyj?: Czynnosc; popraw: Czynnosc; podglad: Czynnosc; wersje: Czynnosc; pobierz?: Czynnosc; wlacz?: Czynnosc; wylacz?: Czynnosc; usun: Czynnosc }): ListaMenu {
  const t = M().umiejetnosc;
  return [
    poz('uzyj', t.uzyj, c.uzyj),
    poz('popraw', M().popraw, c.popraw),
    poz('otworz', t.podglad, c.podglad),
    poz('historia', t.wersje, c.wersje),
    poz('wylacz', t.wylacz, c.wylacz),
    poz('wlacz', t.wlacz, c.wlacz),
    poz('pobierz', M().pobierz, c.pobierz),
    usuwanie('usun', M().usun, c.usun),
  ];
}

export function menuListy(c: { otworz?: Czynnosc; dodaj: Czynnosc; przypomnij: Czynnosc; excel?: Czynnosc; usun: Czynnosc }): ListaMenu {
  const t = M().lista;
  return [
    poz('otworz', M().otworz, c.otworz),
    poz('dodaj', t.dodaj, c.dodaj),
    poz('przypomnij', t.przypomnij, c.przypomnij),
    poz('pobierz', t.excel, c.excel),
    usuwanie('usun', M().usun, c.usun),
  ];
}

export function menuWiersza(c: { popraw: Czynnosc; przypomnij: Czynnosc; dodaj: Czynnosc; usun: Czynnosc }): ListaMenu {
  const t = M().lista;
  return [poz('popraw', M().popraw, c.popraw), poz('przypomnij', t.przypomnij, c.przypomnij), poz('dodaj', t.dodaj, c.dodaj), usuwanie('usun', M().usun, c.usun)];
}

/** Konto AI, skrzynka, aplikacja albo komunikator. */
export function menuPolaczenia(c: { otworz?: Czynnosc; polacz?: Czynnosc; sprawdz?: Czynnosc; ponownie?: Czynnosc; domyslne?: Czynnosc; domyslneOpis?: string; odlacz?: Czynnosc }): ListaMenu {
  const t = M().polaczenie;
  return [
    poz('otworz', M().otworz, c.otworz),
    poz('polacz', t.polacz, c.polacz),
    poz('sprawdz', t.sprawdz, c.sprawdz),
    poz('ponownie', t.ponownie, c.ponownie),
    poz('domyslne', t.domyslne, c.domyslne, c.domyslneOpis ? { opis: c.domyslneOpis } : undefined),
    usuwanie('odlacz', t.odlacz, c.odlacz),
  ];
}
