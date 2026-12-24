/* Menu wiadomości i zaznaczonego tekstu w rozmowie. Wspólne menu: MenuElementu.tsx, zdania i kopie: menuTresci.ts. */
import { useRef, useState, useSyncExternalStore, type RefObject } from 'react';
import { T } from '../i18n';
import { apiAi, wAplikacji, type ListaApi, type PlikNaDysku, type RodzajPlikuOdpowiedzi } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { ArrowsClockwise, Clock, DownloadSimple, FilePdf, FileText, FileXls, Glosnik, Jezyk, Kopiuj, ListaKrokow, Odpowiedz, PencilSimple, Plus, Przywroc, Rozdzka, Rozgalezienie, Stop, Trash, Wiadomosc, Wyslij, Zapamietaj, Zaznaczenie } from '../ui/ikony';
import { maTabele } from '../ui/maTabele';
import { czytajNaGlos, czytana, daSieCzytac, obserwujCzytanie, przestanCzytac } from './czytanieNaGlos';
import { naTekst, skopiuj, zDrzewa, zZakresu, type Wezel } from './doSchowka';
import { MenuElementu } from './MenuElementu';
import { cytat, krotkiCytat } from './menuTresci';
import { nadajeSie } from './mojeZadania';
import { OknoZadania } from './ZapisaneZadania';
import { pilotAktywny } from '../onboarding/telefon';
import { zaznaczone } from './ZapytajOFragment';

const M = T.menuTresci;
const MAX_FAKT = 500; // tyle przyjmuje pamięć (pamiec.py)
/** Pamięć, listy i umiejętności leżą na komputerze: telefon nie ma do nich dostępu wprost. */
const lokalnie = () => wAplikacji() && !pilotAktywny();
const DOTYK = typeof window !== 'undefined' && window.matchMedia('(pointer: coarse)').matches;

export type Powiedz = (tekst: string, cofnij?: () => void) => void;
/** Zdanie do pola wpisu (człowiek dopisuje resztę i sam wysyła). */
type DoPola = (tekst: string) => void;

/** Element wiadomości, przy której stoi menu. */
function useWiadomosc(selektor: string) {
  const ref = useRef<HTMLSpanElement>(null);
  return { ref, tresc: () => ref.current?.closest(selektor)?.querySelector<HTMLElement>('[data-tresc]') ?? null };
}
const kopiuj = (tresc: Wezel[], powiedz: Powiedz) => void skopiuj(tresc).then(() => powiedz(T.wspolne.skopiowano), () => powiedz(M.nieSkopiowano));
/** Na telefonie długie przytrzymanie otwiera menu, więc zaznaczanie zaczyna się stąd, a potem działają uchwyty telefonu. */
const zaznacz = (el: HTMLElement | null) => {
  if (!el) return;
  el.setAttribute('data-zaznaczanie', '');
  window.setTimeout(() => document.getSelection()?.selectAllChildren(el), 50);
};

export function MenuKamila({
  zlecenie,
  tytul,
  m,
  prosba,
  plikGotowy,
  onPlik,
  doPola,
  onRegularnie,
  onRozgalez,
  onUsun,
  powiedz,
}: {
  zlecenie: string;
  tytul: string;
  m: { id: number; tekst: string };
  /** Prośba, na którą to jest odpowiedź: z niej powstaje stałe zadanie. */
  prosba: string | null;
  /** Bardzo długa odpowiedź: nazwa pliku, w którym jest całość (w rozmowie jest jej początek). */
  plikGotowy?: string;
  onPlik: (p: PlikNaDysku) => void;
  doPola: DoPola;
  onRegularnie: (prosba: string) => void;
  onRozgalez: () => void;
  /** Bez tego menu nie ma „Usuń” (odpowiedź czeka na decyzję). */
  onUsun?: () => void;
  powiedz: Powiedz;
}) {
  const { ref, tresc } = useWiadomosc('.ka-a');
  const czyta = useSyncExternalStore(obserwujCzytanie, czytana) === m.id;
  const wToku = useRef(false);
  const zapisz = (rodzaj: RodzajPlikuOdpowiedzi) => {
    if (wToku.current) return;
    wToku.current = true;
    apiAi
      .odpowiedzDoPliku(zlecenie, { tekst: m.tekst, rodzaj, tytul: tytul.slice(0, 300) })
      .then(
        (p) => {
          onPlik(p);
          powiedz(M.zapisanoPlik);
        },
        (e: unknown) => powiedz(trescBledu(e)),
      )
      .finally(() => (wToku.current = false));
  };
  const skrot = () => krotkiCytat(m.tekst);
  return (
    <span ref={ref} className="ka-wiad-menu">
      <MenuElementu
        etykieta={M.wiecejKamila}
        obszar=".ka-a"
        klasa=""
        pozycje={() => [
          { id: 'odpowiedz', ikona: <Odpowiedz size={16} />, nazwa: M.odpowiedz, onClick: () => doPola(M.zdanie.odpowiedz(skrot())) },
          { id: 'kopiuj', ikona: <Kopiuj size={16} />, nazwa: M.kopiuj, onClick: () => tresc() && kopiuj(zDrzewa(tresc()!), powiedz) },
          DOTYK && { id: 'zaznacz', ikona: <Zaznaczenie size={16} />, nazwa: M.zaznacz, onClick: () => zaznacz(tresc()) },
          wAplikacji() &&
            !plikGotowy && {
              id: 'plik',
              ikona: <DownloadSimple size={16} />,
              nazwa: M.zapiszPlik,
              podmenu: [
                { id: 'docx', ikona: <FileText size={16} />, nazwa: T.ui.zapiszJako.word, onClick: () => zapisz('docx') },
                { id: 'pdf', ikona: <FilePdf size={16} />, nazwa: 'PDF', onClick: () => zapisz('pdf') },
                maTabele(m.tekst) && { id: 'xlsx', ikona: <FileXls size={16} />, nazwa: T.ui.zapiszJako.excel, onClick: () => zapisz('xlsx') },
              ],
            },
          czyta
            ? { id: 'czytaj', ikona: <Stop size={16} />, nazwa: M.czytajStop, onClick: przestanCzytac }
            : daSieCzytac(m.tekst) && { id: 'czytaj', ikona: <Glosnik size={16} />, nazwa: M.czytaj, onClick: () => czytajNaGlos(m.id, m.tekst) },
          !!prosba && { id: 'regularnie', ikona: <Clock size={16} />, nazwa: M.regularnie, onClick: () => onRegularnie(prosba) },
          { id: 'wyslij', ikona: <Wyslij size={16} />, nazwa: M.wyslijKomus, onClick: () => doPola(M.zdanie.wyslij(skrot(), plikGotowy)) },
          { id: 'rozgalez', ikona: <Rozgalezienie size={16} />, nazwa: M.rozgalez, opis: M.rozgalezOpis, onClick: onRozgalez },
          !!onUsun && { id: 'usun', ikona: <Trash size={16} />, nazwa: M.usun, niebezpieczne: true, onClick: onUsun },
        ]}
      />
    </span>
  );
}

export type ModelDoWyboru = { slug: string; nazwa: string; teraz: boolean };

export function MenuMojej({
  tekst,
  modele,
  onPopraw,
  onPonow,
  onUsun,
  powiedz,
}: {
  tekst: string;
  /** Modele tego konta AI; jeden model albo żaden: bez „Zrób innym modelem”. */
  modele: ModelDoWyboru[];
  onPopraw: () => void;
  /** Bez tego nie ma „jeszcze raz” (Kamil jeszcze nad czymś pracuje). */
  onPonow?: (model?: string) => void;
  onUsun?: () => void;
  powiedz: Powiedz;
}) {
  const { ref, tresc } = useWiadomosc('.ka-u');
  const [zadanie, setZadanie] = useState(false);
  return (
    <span ref={ref} className="ka-wiad-menu">
      <MenuElementu
        etykieta={M.wiecejMojej}
        obszar=".ka-u"
        klasa=""
        pozycje={() => [
          { id: 'popraw', ikona: <PencilSimple size={16} />, nazwa: M.popraw, onClick: onPopraw },
          !!onPonow && { id: 'ponow', ikona: <Przywroc size={16} />, nazwa: M.ponow, onClick: () => onPonow() },
          !!onPonow &&
            modele.length > 1 && {
              id: 'model',
              ikona: <ArrowsClockwise size={16} />,
              nazwa: M.innymModelem,
              podmenu: modele.map((x) => ({ id: x.slug, nazwa: x.nazwa, wybrane: x.teraz, onClick: () => onPonow(x.slug) })),
            },
          !!tekst && { id: 'kopiuj', ikona: <Kopiuj size={16} />, nazwa: M.kopiuj, onClick: () => kopiuj([tekst], powiedz) },
          DOTYK && !!tekst && { id: 'zaznacz', ikona: <Zaznaczenie size={16} />, nazwa: M.zaznacz, onClick: () => zaznacz(tresc()) },
          lokalnie() && nadajeSie(tekst) && { id: 'zadanie', ikona: <Rozdzka size={16} />, nazwa: M.zadanie, onClick: () => setZadanie(true) },
          !!onUsun && { id: 'usun', ikona: <Trash size={16} />, nazwa: M.usun, niebezpieczne: true, onClick: onUsun },
        ]}
      />
      {zadanie && (
        <OknoZadania
          tekst={tekst}
          onClose={() => setZadanie(false)}
          onZapisane={(nazwa, cofnij) => {
            setZadanie(false);
            powiedz(M.zapisanoZadanie(nazwa), cofnij && (() => void cofnij().then(() => powiedz(M.cofnieto), (e: unknown) => powiedz(trescBledu(e)))));
          }}
        />
      )}
    </span>
  );
}

/** Menu działa na zaznaczeniu: „Popraw” i „Przetłumacz” to zwykłe zlecenia z tym tekstem w środku. */
export function MenuZaznaczenia({
  obszar,
  przycisk,
  onZapytaj,
  onZlec,
  powiedz,
}: {
  obszar: RefObject<HTMLElement | null>;
  przycisk?: boolean;
  onZapytaj: (cytat: string) => void;
  onZlec: (tekst: string) => void;
  powiedz: Powiedz;
}) {
  const [listy, setListy] = useState<ListaApi[]>([]);
  const wybor = useRef<{ krotko: string; tresc: Wezel[]; tekst: string } | null>(null);
  const naOtwarcie = () => {
    const z = obszar.current && zaznaczone(obszar.current);
    const tresc = z ? zZakresu(z.zakres) : [];
    wybor.current = z ? { krotko: z.tekst, tresc, tekst: naTekst(tresc) } : null;
    if (lokalnie()) apiAi.listy().then((l) => setListy(l.listy), () => undefined);
  };
  const zlec = (tekst: string) => {
    document.getSelection()?.removeAllRanges();
    onZlec(tekst);
  };
  const zapamietaj = async (tekst: string) => {
    try {
      const byly = (await apiAi.pamiec()).fakty.map((f) => f.id);
      const { id } = await apiAi.dodajFakt(tekst);
      // To samo Kamil już wiedział: nic nowego nie powstało, więc „Cofnij” zabrałoby stary wpis.
      const cofnij = () => void apiAi.cofnijFakt(id).then(() => powiedz(M.cofnieto), (e: unknown) => powiedz(trescBledu(e)));
      powiedz(M.zapamietano, byly.includes(id) ? undefined : cofnij);
    } catch (e) {
      powiedz(trescBledu(e));
    }
  };
  return (
    <MenuElementu
      etykieta={M.wiecejZaznaczenia}
      obszar={przycisk ? undefined : obszar}
      przycisk={!!przycisk}
      zaznaczenie
      klasa=""
      naOtwarcie={naOtwarcie}
      pozycje={() => {
        const w = wybor.current;
        if (!w?.tekst) return [];
        const c = cytat(naTekst(w.tresc, true));
        return [
          {
            id: 'zapytaj',
            ikona: <Wiadomosc size={16} />,
            nazwa: M.zapytaj,
            onClick: () => {
              document.getSelection()?.removeAllRanges();
              onZapytaj(w.krotko);
            },
          },
          { id: 'popraw', ikona: <PencilSimple size={16} />, nazwa: M.poprawTekst, onClick: () => zlec(M.zdanie.popraw(c)) },
          { id: 'przetlumacz', ikona: <Jezyk size={16} />, nazwa: M.przetlumacz, podmenu: M.jezyki.map((j) => ({ id: j, nazwa: j, onClick: () => zlec(M.zdanie.przetlumacz(j, c)) })) },
          lokalnie() && {
            id: 'lista',
            ikona: <ListaKrokow size={16} />,
            nazwa: M.doListy,
            podmenu: [
              ...listy.map((l) => ({ id: `l${l.id}`, nazwa: l.nazwa, onClick: () => zlec(M.zdanie.doListy(l.nazwa, c)) })),
              !!listy.length && '-',
              { id: 'nowa', ikona: <Plus size={16} />, nazwa: M.nowaLista, onClick: () => zlec(M.zdanie.nowaLista(c)) },
            ],
          },
          lokalnie() && w.tekst.length <= MAX_FAKT && { id: 'zapamietaj', ikona: <Zapamietaj size={16} />, nazwa: M.zapamietaj, onClick: () => void zapamietaj(w.tekst) },
          { id: 'kopiuj', ikona: <Kopiuj size={16} />, nazwa: M.kopiuj, onClick: () => kopiuj(w.tresc, powiedz) },
        ];
      }}
    />
  );
}
