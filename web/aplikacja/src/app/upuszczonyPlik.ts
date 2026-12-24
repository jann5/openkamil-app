/*
 * Plik upuszczony albo wklejony poza polem rozmowy: trafia do przycisku „Dodaj plik”, który jest na ekranie.
 * Miejscem jest każdy `<label>` z polem wyboru pliku, więc nowy ekran z takim przyciskiem działa od razu, bez dopisywania
 * czegokolwiek tutaj. Bez Reacta: wybór miejsca i plików ma testy w testy/.
 */
import { T } from '../i18n/index.ts';
import { MAX_PLIKOW, nazwaWklejonego, plikiZPrzeniesienia, wklejonePliki } from './plikiDoPola.ts';

const t = T.aplikacja.upuszczanie;

type Wezel<W> = { parentElement: W | null; contains(inny: unknown): boolean };

/**
 * Do którego miejsca trafi plik: idziemy od kursora w górę i bierzemy pierwszą część ekranu, w której jest jakieś
 * miejsce na plik. Dwa miejsca naraz to nie zgadywanka: wtedy żadne, a na ekranie widać oba do wyboru.
 */
export function miejsceNaPlik<W extends Wezel<W>>(od: W | null, miejsca: W[]): W | null {
  for (let w = od; w; w = w.parentElement) {
    const wSrodku = miejsca.filter((m) => w!.contains(m));
    if (wSrodku.length) return wSrodku.length === 1 ? wSrodku[0] : null;
  }
  return miejsca.length === 1 ? miejsca[0] : null;
}

const naListe = (accept: string) =>
  accept
    .split(',')
    .map((x) => x.trim().toLowerCase())
    .filter(Boolean);

/** Czy pole przyjmie ten plik. Zasady jak w oknie wyboru: końcówka („.md”), rodzaj („image/*”) albo dokładny typ. */
export function pasujeDoPola(plik: { name: string; type: string }, accept: string): boolean {
  const lista = naListe(accept);
  const [nazwa, typ] = [plik.name.toLowerCase(), plik.type.toLowerCase()];
  return !lista.length || lista.some((x) => (x.startsWith('.') ? nazwa.endsWith(x) : x.endsWith('/*') ? typ.startsWith(x.slice(0, -1)) : typ === x));
}

/** Co z upuszczonych plików wchodzi i co powiedzieć o reszcie. */
export function wybierzPliki<P extends { name: string; type: string }>(pliki: P[], pole: { accept: string; multiple: boolean }): { biore: P[]; uwaga: string | null } {
  if (!pliki.length) return { biore: [], uwaga: T.aplikacja.pole.pustyFolder };
  const dobre = pliki.filter((p) => pasujeDoPola(p, pole.accept));
  const rodzaje = naListe(pole.accept).filter((x) => x.startsWith('.'));
  if (!dobre.length) return { biore: [], uwaga: t.zlyRodzaj(rodzaje) };
  if (!pole.multiple && dobre.length > 1) return { biore: [], uwaga: t.jedenNaraz };
  if (dobre.length > MAX_PLIKOW) return { biore: dobre.slice(0, MAX_PLIKOW), uwaga: t.zaDuzo(MAX_PLIKOW) };
  return { biore: dobre, uwaga: dobre.length < pliki.length ? t.pominiete(pliki.length - dobre.length, rodzaje) : null };
}

const POLE = 'label input[type="file"]:not(:disabled)';
/** Pole rozmowy bierze pliki samo, także z całego okna. */
const POLE_ROZMOWY = '.ka-comp';
const ZNAK = 'data-upusc';

const widac = (e: Element) => e.getClientRects().length > 0 && !e.closest('[inert]');

/** Miejsca na plik, które człowiek ma teraz przed sobą. Przy otwartym okienku liczy się tylko ono. */
function miejsca(): HTMLInputElement[] {
  const okienko = [...document.querySelectorAll('[role="dialog"][aria-modal="true"]')].filter(widac).pop();
  if (!okienko && [...document.querySelectorAll(POLE_ROZMOWY)].some(widac)) return [];
  return [...(okienko ?? document).querySelectorAll<HTMLInputElement>(POLE)].filter(widac);
}

/** Część ekranu, którą podświetlamy: formularz albo grupa z tym przyciskiem. */
const ramka = (pole: HTMLElement): HTMLElement => pole.closest<HTMLElement>('form, .ks-group, [role="dialog"]') ?? pole.closest<HTMLElement>('label')!;

function wEkran(e: HTMLElement) {
  const r = e.getBoundingClientRect();
  if (r.bottom > 40 && r.top < window.innerHeight - 40) return;
  const spokojnie = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  e.scrollIntoView({ behavior: spokojnie ? 'auto' : 'smooth', block: 'center' });
}

function podswietl(wszystkie: HTMLInputElement[], wybrane: HTMLInputElement | null) {
  const nowe = new Map(wszystkie.map((p) => [ramka(p), p === wybrane ? 'tu' : 'mozna']));
  // Formularz w grupie, która ma też własny przycisk: wybrana ramka ma pierwszeństwo.
  if (wybrane) nowe.set(ramka(wybrane), 'tu');
  for (const e of document.querySelectorAll(`[${ZNAK}]`)) if (!nowe.has(e as HTMLElement)) e.removeAttribute(ZNAK);
  for (const [e, znak] of nowe) if (e.getAttribute(ZNAK) !== znak) e.setAttribute(ZNAK, znak);
}

/** Wkłada pliki do pola tak, jakby człowiek wybrał je w oknie wyboru: resztę robi ekran, do którego pole należy. */
async function wloz(pole: HTMLInputElement, dt: DataTransfer, powiedz: (tekst: string) => void, nazwa = (f: File) => f) {
  let pliki: File[];
  try {
    pliki = (await plikiZPrzeniesienia(dt, MAX_PLIKOW)).map(nazwa);
  } catch {
    return powiedz(t.nieWczytano);
  }
  if (!pole.isConnected || pole.disabled) return powiedz(t.nieWczytano);
  const { biore, uwaga } = wybierzPliki(pliki, pole);
  if (uwaga) powiedz(uwaga);
  if (!biore.length) return;
  const paczka = new DataTransfer();
  for (const f of biore) paczka.items.add(f);
  wEkran(ramka(pole));
  pole.files = paczka.files;
  pole.dispatchEvent(new Event('change', { bubbles: true }));
}

/** Włącza upuszczanie i wklejanie plików w całym oknie. Zwraca wyłączenie. */
export function sluchajPlikow(powiedz: (tekst: string) => void): () => void {
  const sprzatnij = () => podswietl([], null);
  const nad = (e: DragEvent) => {
    if (e.defaultPrevented || !e.dataTransfer?.types.includes('Files')) return;
    // Plik upuszczony tam, gdzie nie ma na niego miejsca, nie może otworzyć się zamiast aplikacji.
    e.preventDefault();
    const pola = miejsca();
    const cel = miejsceNaPlik<HTMLElement>(e.target as HTMLElement | null, pola) as HTMLInputElement | null;
    podswietl(pola, cel);
    if (cel && e.type === 'dragenter') wEkran(ramka(cel));
    e.dataTransfer.dropEffect = cel ? 'copy' : 'none';
    if (e.type !== 'drop') return;
    sprzatnij();
    if (cel) void wloz(cel, e.dataTransfer, powiedz);
  };
  const poza = (e: DragEvent) => {
    if (!e.relatedTarget) sprzatnij();
  };
  // W trakcie przeciągania pliku mysz nie zgłasza ruchu. Skoro zgłasza, to przeciąganie przerwał Escape albo inne okno.
  const poPrzerwaniu = () => {
    if (document.querySelector(`[${ZNAK}]`)) sprzatnij();
  };
  const wklejone = (e: ClipboardEvent) => {
    const dt = e.clipboardData;
    if (e.defaultPrevented || !dt || !wklejonePliki([...dt.files], dt.getData('text/plain'))) return;
    const cel = miejsceNaPlik<HTMLElement>(e.target as HTMLElement | null, miejsca()) as HTMLInputElement | null;
    if (!cel) return;
    e.preventDefault();
    const teraz = new Date();
    void wloz(cel, dt, powiedz, (f) => {
      const n = nazwaWklejonego(f.name, T.aplikacja.pole.wklejonyObraz, teraz);
      return n === f.name ? f : new File([f], n, { type: f.type });
    });
  };
  const ruchy = ['dragenter', 'dragover', 'drop'] as const;
  for (const r of ruchy) window.addEventListener(r, nad);
  window.addEventListener('dragleave', poza);
  window.addEventListener('pointermove', poPrzerwaniu);
  window.addEventListener('paste', wklejone);
  return () => {
    sprzatnij();
    for (const r of ruchy) window.removeEventListener(r, nad);
    window.removeEventListener('dragleave', poza);
    window.removeEventListener('pointermove', poPrzerwaniu);
    window.removeEventListener('paste', wklejone);
  };
}
