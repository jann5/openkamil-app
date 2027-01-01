/*
 * Zaplanowane: rutyny, które Kamil robi sam o stałej porze. Wzór: „Zaplanowane” w ChatGPT
 * (lista w panelu, szablony na pustym ekranie), ale pod biuro: co robi, kiedy, gdzie oddaje wynik.
 * Zasada: zgodę dajesz raz, przy zapisaniu rutyny. Potem Kamil wysyła sam, bez pytania przy każdym uruchomieniu.
 * Zapyta tylko, gdy coś odbiega od wzoru (Ustawienia › Stałe zadania). W podglądzie na stronie historia uruchomień jest
 * przykładowa; w aplikacji na komputerze lista, Wstrzymaj, Zmień i Usuń idą do serwera Kamila (apiAi.rutyny).
 */
import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { apiAi, type KanalRutynyApi, type ObserwujApi, type PlikNaDysku, type RutynaApi } from '../onboarding/apiAi';
import {
  ArrowsClockwise,
  ArrowUp,
  Kalendarz,
  Oko,
  ChartBar,
  CircleNotch,
  EnvelopeSimple,
  Globus,
  Graj,
  Pauza,
  Piorun,
  Plus,
  Receipt,
  SunHorizon,
  Teleskop,
  Trash,
  UsersThree,
} from '../ui/ikony';
import type { TaskId } from '../onboarding/data';
import { useLater, useMotion } from '../onboarding/parts';
import { ZdanieOPorze } from './SerwerPodReka';
import { Przelacznik, UstGrupa, UstStrona, UstWiersz, Wybor } from './czesci';
import { naZywo as kamilNaZywo } from './Ustawienia';
import { trescBledu } from '../onboarding/bledyApi';
import { LOKALIZACJA, slownik, T } from '../i18n';
import { coObserwuje } from './obserwuj';
import { stanUruchomienia, type StanUruchomienia } from './stanZlecenia';
import { MenuElementu } from './MenuElementu';
import { zIkonami } from './ikonyMenu';
import type { ListaMenu } from './menuLogika';
import { IKONA_OBSERWUJ, NoweObserwowanie } from './NoweObserwowanie';
import { NoweOdKamila, PROPOZYCJE, PropozycjeWidok } from './Propozycje';
import { PrzypomnieniaZListy } from './PrzypomnieniaZListy';
import { PytanieDoOsob } from './PytanieDoOsob';
import { DOMYSLNIE_WCZESNIEJ, gotoweJuzJest, opcjeWczesniej, wczesniejDlaSerwera } from './przedSpotkaniem';
import { WysylkaOPorze } from './WysylkaOPorze';
import { useTrwaDyktowanie } from './Dyktowanie';
import { PoleGlosem } from './PoleGlosem';
import type { PlikZRozmowy } from './menuTresci';
import { zNowymi } from './plikiDoPola';
import { IkonaRodzaju } from './Pliki';
import { BladWczytania } from './BladWczytania';

const Z = T.zaplanowane;

/** Wybór w panelu: ekran „Co Kamil ma obserwować?” zamiast formularza stałego zadania. */
export const NOWE_OBSERWOWANIE = 'obserwuj';

export interface Rutyna {
  id: string;
  nazwa: string;
  kiedy: string;
  on: boolean;
  ikona?: TaskId;
  /** Co dokładnie Kamil ma zrobić, słowami zlecenia. */
  opis?: string;
  /** Gdzie oddaje wynik. */
  gdzie?: Gdzie;
  /** Przy zakładaniu z gdzie „kanal”: który kanał Slacka. */
  kanalId?: string;
  /** Działa sam, bez pytania przy każdym uruchomieniu. Zgoda dana przy zapisaniu. */
  sam?: boolean;
  /** Przy zakładaniu: jednorazowa pora z samym przypomnieniem, bez pracy Kamila. */
  przypomnienie?: boolean;
  /** Przy zakładaniu: rusza dopiero po zmianie. */
  obserwuj?: ObserwujApi;
  /** Przy zakładaniu, zamiast pory: tyle minut przed każdym spotkaniem. */
  minutPrzed?: number;
  /** Przy zakładaniu: pliki do każdego uruchomienia, jeszcze niewysłane. */
  nowePliki?: File[];
  /** Przy zakładaniu: klucze plików z rozmowy, które leżą już u Kamila. */
  plikiZRozmowy?: string[];
  /** Rozmowa, z której wzięto treść nowego zadania (przy zapisie na serwerze). */
  zRozmowy?: string;
  /** Zlecenie z ostatnim uruchomieniem, gdy ma inne id niż rutyna. */
  zlecenieId?: string;
  /** Prawdziwa rutyna z serwera Kamila (aplikacja na komputerze); bez tego to podgląd. */
  naZywo?: NaZywo;
}

export interface NaZywo {
  nastepna: string | null;
  /** Do trzech najbliższych pór (ISO) i strefa osoby, w której zadanie je liczy. */
  terminy?: string[];
  strefa?: string;
  ostatnio: string | null;
  wynik: RutynaApi['wynik'];
  bledy: number;
  /** Rusza tylko po zmianie: strona, nowy mail albo plik. */
  obserwuje: ObserwujApi | null;
  adresy: string[];
  /** Jeden raz (np. „jutro o 10”), nie co jakiś czas. */
  jednorazowe?: boolean;
  /** Samo przypomnienie: o czasie przychodzi tekst, bez pracy Kamila. */
  przypomnienie?: boolean;
  /** Jednorazowe już się odbyło; zostaje na liście przez tydzień. */
  zrobione?: boolean;
  /** Pliki, z których Kamil korzysta przy każdym uruchomieniu. */
  pliki?: string[];
  /** Oddane poprzednim razem: następne uruchomienie pracuje dalej na nich. */
  ostatniePliki?: PlikNaDysku[];
  /** Prowadzi je program, a nie model: `zbieranie` (PytanieDoOsob.tsx), `zadania_z_listy` (PrzypomnieniaZListy.tsx) albo `wysylka` (WysylkaOPorze.tsx). */
  program?: RutynaApi['program'];
  /** Funkcja, która je prowadzi, jest wyłączona w Ustawieniach. */
  wylaczone?: RutynaApi['wylaczone'];
  kopiowalne?: boolean;
  /** Rusza tyle minut przed każdym spotkaniem z Kalendarza na Macu. */
  minutPrzed?: number | null;
}

/** Jak zadanie nazywa się dla człowieka: przy pytaniu do osób jest nim samo pytanie. */
export const nazwaZadania = (r: Rutyna): string => (r.naZywo?.program === 'zbieranie' && r.opis) || r.nazwa;

/** Rutyna z serwera w kształcie ekranu. Pora z serwera („codziennie o 9:00”) dostaje wielką literę, jak w formularzu. */
export function zApi(r: RutynaApi): Rutyna {
  return {
    id: String(r.id),
    nazwa: r.nazwa,
    kiedy: poraZSerwera(r.kiedy),
    on: r.aktywna,
    opis: r.tresc,
    gdzie: r.kanal === 'aplikacja' ? 'aplikacja' : r.mail.length ? 'mail' : r.prywatna ? 'dm' : 'kanal',
    sam: true,
    naZywo: {
      nastepna: r.nastepna,
      terminy: r.terminy,
      strefa: r.strefa,
      ostatnio: r.ostatnio,
      wynik: r.wynik,
      bledy: r.bledy,
      obserwuje: r.obserwuje ?? null,
      adresy: r.mail,
      jednorazowe: r.jednorazowe,
      przypomnienie: r.przypomnienie,
      zrobione: r.zrobione,
      pliki: r.pliki,
      ostatniePliki: r.ostatnie_pliki,
      minutPrzed: r.minut_przed ?? null,
      program: r.program,
      wylaczone: r.wylaczone,
      kopiowalne: r.kopiowalne,
    },
  };
}

/** Rutyna, która po alarmie (2 nieudane uruchomienia z rzędu) czeka na człowieka. */
export const stoiNaZywo = (r: Rutyna): string | undefined => (r.naZywo && r.naZywo.bledy >= 2 ? Z.nieUdaloSieRazy(r.naZywo.bledy) : undefined);

const czas = (iso: string, timeZone?: string): string => {
  const jak = { weekday: 'short', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' } as const;
  try {
    return new Date(iso).toLocaleString(LOKALIZACJA, { ...jak, timeZone });
  } catch {
    return new Date(iso).toLocaleString(LOKALIZACJA, jak); // strefa, której okno nie zna
  }
};
/** Wiersz „Następne”: tyle najbliższych pór, ile zadanie ma przed sobą (najwyżej trzy), w strefie osoby. */
const nastepnePory = (z: NaZywo, nastepna: string): string => (z.terminy?.length ? z.terminy : [nastepna]).map((t) => czas(t, z.strefa)).join(' · ');

const WYNIK_NA_ZYWO: Record<StanUruchomienia, string> = Z.wynikNaZywo;

/** Drugi wiersz na liście: pora, a przed nią stan, gdy zadanie właśnie pracuje albo ktoś je zatrzymał. */
const poraZeStanem = (r: Rutyna, stan: StanUruchomienia | null): string =>
  stan === 'w-toku' ? Z.wTokuKiedy(r.kiedy) : stan === 'zatrzymane' ? (r.naZywo?.zrobione ? Z.zatrzymaneKiedy : Z.ostatnioZatrzymane)(r.kiedy) : r.kiedy;

/** Kto dostaje wynik i kiedy Kamil pyta, w prawdziwej rutynie (zasady z modułu zgód). */
function zasadyNaZywo(g: Gdzie): string {
  return Z.zasady[g];
}

export type Gdzie = 'dm' | 'kanal' | 'mail' | 'aplikacja';

export const KIEDY = Z.kiedy;

/** Pora z podpowiedzi albo własnymi słowami: dowolna godzina („codziennie o 7:45”) albo jeden raz („jutro o 10”). */
const PODPOWIEDZI_KIEDY = [...KIEDY, ...Z.kiedyJednorazowo];

/** Serwer Kamila rozumie pory tylko po polsku: pora z podpowiedzi w innym języku idzie jako polska o tym samym numerze. */
const PL = slownik('pl').zaplanowane;
const PORY = [...PODPOWIEDZI_KIEDY, ...Z.obserwuje.jakCzesto];
const PORY_PL = [...PL.kiedy, ...PL.kiedyJednorazowo, ...PL.obserwuje.jakCzesto];
function poraDlaSerwera(kiedy: string): string {
  const k = kiedy.trim().toLowerCase();
  const i = PORY.findIndex((p) => p.toLowerCase() === k);
  return i < 0 ? kiedy.trim() : PORY_PL[i];
}

/** Pora z serwera („codziennie o 9:00”) w języku aplikacji, gdy to pora z podpowiedzi; inna zostaje po polsku. */
function poraZSerwera(kiedy: string): string {
  const i = PORY_PL.findIndex((p) => p.toLowerCase() === kiedy.toLowerCase());
  return i < 0 ? kiedy.charAt(0).toUpperCase() + kiedy.slice(1) : PORY[i];
}

/** Pole „Kiedy”: wpisujesz słowami albo wybierasz z podpowiedzi. Serwer mówi, gdy pory nie rozumie. */
function PoleKiedy({ wartosc, onZmien, onZatwierdz, podpowiedzi = PODPOWIEDZI_KIEDY }: { podpowiedzi?: string[]; wartosc: string; onZmien: (v: string) => void; onZatwierdz?: (v: string) => void }) {
  const id = useId();
  return (
    <>
      <input
        className="ks-input"
        list={id}
        value={wartosc}
        onChange={(e) => onZmien(e.target.value)}
        onBlur={(e) => onZatwierdz?.(e.target.value.trim())}
        onKeyDown={(e) => e.key === 'Enter' && onZatwierdz?.(e.currentTarget.value.trim())}
        placeholder={Z.przykladKiedy}
        aria-label={Z.kiedyPole}
        data-cel="pora"
      />
      <datalist id={id}>
        {podpowiedzi.map((k) => (
          <option key={k} value={k} />
        ))}
      </datalist>
    </>
  );
}

/** W aplikacji na komputerze: wynik w aplikacji (zawsze działa), do Ciebie w komunikatorze (gdy połączony) albo mailem. */
const GDZIE_NA_ZYWO = (chat: string, komunikator: boolean): { id: Gdzie; nazwa: string; opis?: string }[] => [
  { id: 'aplikacja', nazwa: Z.wAplikacji },
  ...(komunikator ? [{ id: 'dm' as Gdzie, nazwa: Z.doMnie(chat), opis: Z.doMnieOpis }] : []),
  { id: 'mail', nazwa: Z.mailemDoMnie },
];

const GDZIE = (chat: string): { id: Gdzie; nazwa: string; opis?: string }[] => [
  { id: 'dm', nazwa: Z.doMnie(chat), opis: Z.doMnieOpis },
  { id: 'kanal', nazwa: Z.naKanal(chat), opis: Z.naKanalOpis },
  { id: 'mail', nazwa: Z.mailemDoWybranych },
  { id: 'aplikacja', nazwa: Z.wAplikacji },
];

/** Dokąd trafi wynik, jako dalszy ciąg zdania „Kamil zrobi to sam i …”. */
function oddaTxt(g: Gdzie, chat: string): string {
  return g === 'dm' ? Z.odda.dm(chat) : g === 'kanal' ? Z.odda.kanal(chat) : g === 'mail' ? Z.odda.mail : Z.odda.aplikacja;
}

/** Jak poszło ostatnie uruchomienie, zależnie od tego, gdzie rutyna oddaje wynik. */
function wynikTxt(g: Gdzie, chat: string): string {
  const w = Z.wynikPrzyklad;
  return g === 'dm' ? w.dm(chat) : g === 'kanal' ? w.kanal(chat) : g === 'mail' ? w.mail : w.aplikacja;
}

const IKONA_ZADANIA: Record<TaskId, ReactNode> = {
  poranny: <SunHorizon size={18} />,
  faktury: <Receipt size={18} />,
  raport: <ChartBar size={18} />,
  maile: <EnvelopeSimple size={18} />,
};

/**
 * Pora (numer w KIEDY), miejsce wyniku i ikona szablonu; nazwa i polecenie są w słowniku, w tej samej kolejności.
 * Szablon obiecuje tylko to, co formularz umie oddać: wynik do Ciebie (w aplikacji, w komunikatorze albo mailem do Ciebie),
 * bez kanałów, cudzych adresów i plików do wskazania.
 */
const SZABLONY_BEZ_TEKSTU: { kiedy: number; gdzie: Gdzie; ikona: ReactNode }[] = [
  { kiedy: 0, gdzie: 'dm', ikona: <EnvelopeSimple size={20} /> },
  { kiedy: 2, gdzie: 'dm', ikona: <Teleskop size={20} /> },
  { kiedy: 3, gdzie: 'dm', ikona: <Receipt size={20} /> },
  { kiedy: 4, gdzie: 'dm', ikona: <Kalendarz size={20} /> },
  { kiedy: 1, gdzie: 'dm', ikona: <Globus size={20} /> },
  { kiedy: 5, gdzie: 'dm', ikona: <ChartBar size={20} /> },
];
const SZABLONY: { nazwa: string; opis: string; kiedy: string; gdzie: Gdzie; ikona: ReactNode }[] = SZABLONY_BEZ_TEKSTU.map((s, i) => ({ ...Z.szablony[i], ...s, kiedy: KIEDY[s.kiedy] }));

/** Miejsce w poleceniu szablonu, które trzeba uzupełnić („[wpisz adres]”): początek i koniec, albo null. */
export function doUzupelnienia(opis: string): [number, number] | null {
  const m = /\[[^\]\n]+\]/.exec(opis);
  return m ? [m.index, m.index + m[0].length] : null;
}

/** Godzina z „Codziennie o 7:00”. */
const godzina = (kiedy: string) => kiedy.match(/(\d{1,2}:\d{2})/)?.[1] ?? '9:00';

/* ---------- panel ---------- */

export function PanelRutyn({
  rutyny,
  wybrana,
  stoi,
  naZywo,
  stan,
  onPonow,
  onWybierz,
  menu,
}: {
  rutyny: Rutyna[];
  wybrana: string | null;
  stoi: Record<string, string>;
  /** Prawdziwy Kamil: umie też obserwować (w podglądzie na stronie tego nie ma). */
  naZywo?: boolean;
  /** Zanim lista przyjdzie, pusta nie znaczy, że zadań nie ma. */
  stan: 'wczytuje' | 'gotowe' | { blad: string };
  onPonow: () => unknown;
  onWybierz: (id: string | null) => void;
  /** Czynności pod prawym przyciskiem i „…”. */
  menu: (r: Rutyna) => ListaMenu;
}) {
  const praca = (r: Rutyna) => (r.naZywo ? stanUruchomienia(r.naZywo) : null);
  // Jednorazowe jest dla serwera „zrobione” od startu, a Kamil dopiero nad nim pracuje.
  const trwaRaz = (r: Rutyna) => !!r.naZywo?.zrobione && praca(r) === 'w-toku';
  const grupa = (tytul: string, lista: Rutyna[]) =>
    lista.length > 0 && (
      <section className="ka-sec">
        <h2>{tytul}</h2>
        <ul>
          {lista.map((r) => (
            <li key={r.id} className="ka-item">
              <button type="button" className={`ka-chat is-two${wybrana === r.id ? ' is-on' : ''}`} onClick={() => onWybierz(r.id)}>
                <span className="ka-chat-st">{stoi[r.id] ? <i className="ka-dot" aria-hidden="true" /> : praca(r) === 'w-toku' ? <CircleNotch size={17} className="ka-spin" aria-hidden="true" /> : r.ikona ? IKONA_ZADANIA[r.ikona] : r.naZywo?.obserwuje ? IKONA_OBSERWUJ(r.naZywo.obserwuje.rodzaj, 17) : r.naZywo?.minutPrzed ? <Kalendarz size={17} /> : r.naZywo?.program === 'wysylka' ? <ArrowUp size={17} /> : r.naZywo?.program ? <UsersThree size={17} /> : <ArrowsClockwise size={17} />}</span>
                <span>
                  <b>{nazwaZadania(r)}</b>
                  <small>{stoi[r.id] ? Z.stoiTrzebaNaprawic : r.naZywo?.program === 'wysylka' && r.naZywo.zrobione && r.naZywo.wynik === 'blad' ? T.wysylkaOPorze.nieWyszlo : poraZeStanem(r, praca(r))}</small>
                </span>
              </button>
              <MenuElementu etykieta={T.aplikacja.menuZlecenia.wiecej(nazwaZadania(r))} pozycje={() => zIkonami(menu(r))} />
            </li>
          ))}
        </ul>
      </section>
    );
  return (
    <div className="ka-side-scroll">
      <button type="button" className={`ka-chat is-action${wybrana === null ? ' is-on' : ''}`} onClick={() => onWybierz(null)}>
        <span className="ka-chat-st">
          <Plus size={18} />
        </span>
        <span>{Z.noweZadanie}</span>
      </button>
      {naZywo && (
        <button type="button" className={`ka-chat is-action${wybrana === NOWE_OBSERWOWANIE ? ' is-on' : ''}`} onClick={() => onWybierz(NOWE_OBSERWOWANIE)}>
          <span className="ka-chat-st">
            <Oko size={18} />
          </span>
          <span>{Z.obserwuje.nowe}</span>
        </button>
      )}
      <NoweOdKamila wybrane={wybrana === PROPOZYCJE} onWybierz={() => onWybierz(PROPOZYCJE)} />
      {grupa(Z.obserwuje.grupa, rutyny.filter((r) => r.on && r.naZywo?.obserwuje && !r.naZywo.zrobione))}
      {grupa(Z.aktywne, rutyny.filter((r) => (r.on && !r.naZywo?.obserwuje && !r.naZywo?.zrobione) || trwaRaz(r)))}
      {grupa(Z.wstrzymane, rutyny.filter((r) => !r.on && !r.naZywo?.zrobione))}
      {grupa(Z.zatrzymane, rutyny.filter((r) => r.naZywo?.zrobione && praca(r) === 'zatrzymane'))}
      {grupa(Z.zrobione, rutyny.filter((r) => r.naZywo?.zrobione && !trwaRaz(r) && praca(r) !== 'zatrzymane'))}
      {rutyny.length === 0 &&
        (typeof stan === 'object' ? (
          <div className="ka-side-empty ka-sec">
            <BladWczytania blad={stan.blad} onPonow={onPonow} />
          </div>
        ) : (
          <p className="ka-side-empty ka-sec">{stan === 'wczytuje' ? Z.wczytuje : Z.brakZadan}</p>
        ))}
    </div>
  );
}

/* ---------- główna część ---------- */

export function RutynaWidok({
  rutyna,
  stoi,
  chat,
  onZmien,
  onUsun,
  onDodaj,
  onUruchom,
  onOdswiez,
  onLista,
  onPlik,
  onPokazPlik,
  onNapraw,
  onUstawienia,
  naZywo,
  komunikator,
  zadania,
  obserwowanie,
  propozycje,
  wzor,
}: {
  rutyna: Rutyna | null;
  /** Bez wybranej rutyny: formularz „Co Kamil ma obserwować?”. */
  obserwowanie?: boolean;
  /** Bez wybranej rutyny: „Propozycje Kamila”. */
  propozycje?: boolean;
  stoi?: string;
  chat: string;
  onZmien: (id: string, p: Partial<Rutyna>) => void;
  onUsun: (id: string) => void;
  onDodaj: (r: Rutyna) => void | Promise<void>;
  onUruchom: (r: Rutyna) => void;
  /** Stan zadania zmienił się bez kliknięcia w liście (np. Kamil skończył pytać). */
  onOdswiez?: () => void;
  /** Otwiera listę, z której Kamil przypomina (Wiedza, Listy). */
  onLista?: (id: number) => void;
  onPlik?: ZmianaPlikow;
  /** Podgląd pliku, na którym zadanie pracuje dalej. Bez tego (telefon) widać samą nazwę. */
  onPokazPlik?: (p: PlikNaDysku) => void;
  /** Bez tego (prawdziwa rutyna) alarm nie ma przycisku „Napraw”: Kamil napisał już, co się stało. */
  onNapraw?: (id: string) => void;
  onUstawienia: () => void;
  /** Formularz nowej rutyny zapisuje na serwerze Kamila (aplikacja na komputerze). */
  naZywo?: boolean;
  /** Komunikator (Slack albo Teams) jest połączony; bez niego wynik idzie „W aplikacji”. */
  komunikator?: boolean;
  /** Stałe zadania, które już są: gotowe pokazuje się jako włączone albo do wznowienia. */
  zadania?: Rutyna[];
  /** Nowe zadanie z gotowym opisem (np. „Rób to regularnie” z rozmowy). Czyta się go tylko na starcie formularza. */
  wzor?: WzorZadania;
}) {
  if (!rutyna && obserwowanie)
    return (
      <NoweObserwowanie
        opcjeGdzie={GDZIE_NA_ZYWO(chat, komunikator ?? false)}
        onDodaj={async (n) => {
          await onDodaj({ id: `r${Date.now()}`, nazwa: n.nazwa, opis: n.tresc, kiedy: n.kiedy, gdzie: n.gdzie as Gdzie, on: true, obserwuj: n.obserwuj });
        }}
      />
    );
  if (!rutyna && propozycje) return <PropozycjeWidok onZmiana={onOdswiez} />;
  if (!rutyna) return <NowaRutyna chat={chat} onDodaj={onDodaj} onUstawienia={onUstawienia} naZywo={naZywo} zPlikami={!!onPlik} komunikator={komunikator} zadania={zadania} onZmien={onZmien} wzor={wzor} />;
  if (rutyna.naZywo?.program === 'zbieranie') return <PytanieDoOsob r={rutyna} z={rutyna.naZywo} onZmien={onZmien} onUsun={onUsun} onOdswiez={onOdswiez} />;
  if (rutyna.naZywo?.program === 'zadania_z_listy') return <PrzypomnieniaZListy r={rutyna} z={rutyna.naZywo} onZmien={onZmien} onUsun={onUsun} onLista={onLista} />;
  if (rutyna.naZywo?.program === 'wysylka') return <WysylkaOPorze r={rutyna} z={rutyna.naZywo} onZmien={onZmien} onUsun={onUsun} onOdswiez={onOdswiez} />;
  if (rutyna.naZywo) return <RutynaNaZywo r={rutyna} z={rutyna.naZywo} stoi={stoi} chat={chat} onZmien={onZmien} onUsun={onUsun} onUruchom={onUruchom} onPlik={onPlik} onPokazPlik={onPokazPlik} />;
  const r = rutyna;
  const sam = r.sam ?? true;
  const gdzie = GDZIE(chat).find((g) => g.id === (r.gdzie ?? 'dm'))!;
  return (
    <UstStrona tytul={r.nazwa} opis={r.on ? `${r.kiedy}. ${sam ? Z.dzialaSam : Z.przedWyslaniemPyta}` : Z.wstrzymaneOpis}>
      {stoi && (
        <div className="ks-alert">
          <i className="ka-dot" aria-hidden="true" />
          <span>{Z.stoi(stoi.charAt(0).toLowerCase() + stoi.slice(1))}</span>
          {onNapraw && (
            <button type="button" className="ka-pill is-sm" onClick={() => onNapraw(r.id)}>
              {Z.napraw}
            </button>
          )}
        </div>
      )}
      <div className="ks-app-actions">
        <button type="button" className="ka-pill is-sm" onClick={() => onUruchom(r)}>
          <Graj size={14} /> {Z.uruchomTeraz}
        </button>
        <button type="button" className="ka-pill is-ghost is-sm" onClick={() => onZmien(r.id, { on: !r.on })}>
          {r.on ? <Pauza size={14} /> : <ArrowsClockwise size={14} />} {r.on ? Z.wstrzymaj : Z.wznow}
        </button>
        <button type="button" className="ka-pill is-danger is-sm" onClick={() => onUsun(r.id)}>
          <Trash size={14} /> {Z.usun}
        </button>
      </div>

      <UstGrupa tytul={Z.coRobi}>
        <textarea className="ks-textarea" rows={3} value={r.opis ?? r.nazwa} onChange={(e) => onZmien(r.id, { opis: e.target.value })} aria-label={Z.coRobiPole} />
      </UstGrupa>

      <UstGrupa>
        <UstWiersz nazwa={Z.kiedyPole}>
          <Wybor etykieta={Z.kiedyPole} wartosc={r.kiedy} onZmien={(v) => onZmien(r.id, { kiedy: v })} opcje={[...new Set([r.kiedy, ...KIEDY])].map((k) => ({ id: k, nazwa: k }))} />
        </UstWiersz>
        <UstWiersz nazwa={Z.wynik} opis={gdzie.opis}>
          <Wybor etykieta={Z.gdzieWynik} wartosc={gdzie.id} onZmien={(v) => onZmien(r.id, { gdzie: v })} opcje={GDZIE(chat)} />
        </UstWiersz>
        <UstWiersz
          nazwa={Z.dzialaSamBezPytania}
          opis={sam ? Z.samOpis : Z.nieSamOpis}
        >
          <Przelacznik wl={sam} onZmien={(v) => onZmien(r.id, { sam: v })} etykieta={Z.dzialaSamBezPytania} />
        </UstWiersz>
      </UstGrupa>

      {/* Historia uruchomień jest przykładowa: tylko w podglądzie bez prawdziwego Kamila. */}
      {!kamilNaZywo() && (
      <UstGrupa tytul={Z.ostatnieUruchomienia} opis={Z.przyklad}>
        {stoi ? (
          <UstWiersz ikona={<i className="ka-dot" />} nazwa={Z.dzis(godzina(r.kiedy))} opis={Z.nieRuszylo} />
        ) : (
          <UstWiersz ikona={<Piorun size={16} />} nazwa={Z.dzis(godzina(r.kiedy))} opis={sam ? wynikTxt(gdzie.id, chat) : Z.czekaloNaWyslij} />
        )}
        <UstWiersz ikona={<Piorun size={16} />} nazwa={Z.wczoraj(godzina(r.kiedy))} opis={sam ? wynikTxt(gdzie.id, chat) : Z.wyslanePoZgodzie} />
      </UstGrupa>
      )}
    </UstStrona>
  );
}

/** Dodanie albo usunięcie plików stałego zadania. Bez tego (telefon) widać tylko ich listę. */
export type ZmianaPlikow = (id: string, z: { dodaj: File[] } | { usun: string }) => Promise<void>;

/** Gotowa treść nowego zadania; z „Rób to regularnie” także pliki, na których powstał wynik. */
export type WzorZadania = { opis: string; /** Rozmowa, z której jest ta treść. */ zlecenie?: string; nazwa?: string; /** Wysłane z tą prośbą: dołączone od razu. */ zProsby?: PlikZRozmowy[]; /** Starsze z tej rozmowy: do dołączenia jednym kliknięciem. */ wczesniej?: PlikZRozmowy[] };

/** Pliki do każdego uruchomienia: wzór, cennik, lista klientów. */
function PlikiZadania({ id, pliki, onPlik }: { id: string; pliki: string[]; onPlik?: ZmianaPlikow }) {
  const [praca, setPraca] = useState(false);
  if (!pliki.length && !onPlik) return null;
  const zmien = (z: Parameters<ZmianaPlikow>[1]) => {
    setPraca(true);
    void onPlik?.(id, z).finally(() => setPraca(false));
  };
  return <ListaPlikow pliki={pliki} praca={praca} onDodaj={onPlik && ((dodaj) => zmien({ dodaj }))} onUsun={onPlik && ((usun) => zmien({ usun }))} />;
}

/** Ta sama lista w gotowym zadaniu i w formularzu nowego. */
function ListaPlikow({ pliki, zRozmowy = [], propozycje = [], praca = false, onDolacz, onDodaj, onUsun }: { pliki: string[]; /** Które z nich przyszły z rozmowy. */ zRozmowy?: string[]; /** Pliki z rozmowy, których zadanie jeszcze nie ma. */ propozycje?: string[]; praca?: boolean; onDolacz?: (nazwa: string) => void; onDodaj?: (pliki: File[]) => void; onUsun?: (nazwa: string) => void }) {
  return (
    <UstGrupa
      tytul={Z.pliki.tytul}
      opis={Z.pliki.opis}
      akcja={
        onDodaj && (
          <label className={`ka-pill is-ghost is-sm kp-plik${praca ? ' is-disabled' : ''}`}>
            {praca ? <CircleNotch size={14} className="is-spin" /> : <Plus size={14} />} {Z.pliki.dodaj}
            <input
              type="file"
              multiple
              disabled={praca}
              onChange={(e) => {
                const dodaj = [...(e.target.files ?? [])];
                e.target.value = '';
                if (dodaj.length) onDodaj(dodaj);
              }}
            />
          </label>
        )
      }
    >
      {pliki.length ? (
        pliki.map((n) => (
          <UstWiersz key={n} ikona={<IkonaRodzaju nazwa={n} size={18} />} nazwa={n} opis={zRozmowy.includes(n) ? Z.pliki.zRozmowy : undefined}>
            {onUsun && (
              <button type="button" className="ka-pill is-ghost is-sm" disabled={praca} onClick={() => onUsun(n)} aria-label={Z.pliki.usunPlik(n)}>
                {Z.usun}
              </button>
            )}
          </UstWiersz>
        ))
      ) : (
        <p className="kp-meta">{Z.pliki.puste}</p>
      )}
      {propozycje.map((n) => (
        <UstWiersz key={n} ikona={<IkonaRodzaju nazwa={n} size={18} />} nazwa={n} opis={Z.pliki.propozycja}>
          <button type="button" className="ka-pill is-sm" disabled={praca} onClick={() => onDolacz?.(n)} aria-label={Z.pliki.dolaczPlik(n)}>
            {Z.pliki.dolacz}
          </button>
        </UstWiersz>
      ))}
    </UstGrupa>
  );
}

/** Prawdziwa rutyna: co robi i kiedy zmieniasz tutaj (zapis przy wyjściu z pola), gdzie oddaje wynik ustala rozmowa z Kamilem. */
function RutynaNaZywo({
  r,
  z,
  stoi,
  chat,
  onZmien,
  onUsun,
  onUruchom,
  onPlik,
  onPokazPlik,
}: {
  r: Rutyna;
  z: NaZywo;
  stoi?: string;
  chat: string;
  onZmien: (id: string, p: Partial<Rutyna>) => void;
  onUsun: (id: string) => void;
  onUruchom: (r: Rutyna) => void;
  onPlik?: ZmianaPlikow;
  onPokazPlik?: (p: PlikNaDysku) => void;
}) {
  const [opis, setOpis] = useState(r.opis ?? '');
  const zapiszOpis = (v: string) => void (v.trim() && v.trim() !== (r.opis ?? '').trim() && onZmien(r.id, { opis: v.trim() }));
  const [kiedy, setKiedy] = useState(r.kiedy);
  useEffect(() => setKiedy(r.kiedy), [r.id, r.kiedy]); // po zapisie pole pokazuje porę taką, jaką przyjął Kamil
  const g = r.gdzie ?? 'dm';
  const o = z.obserwuje;
  const wynik =
    g === 'mail' ? Z.mailemNa(z.adresy.join(', ')) : g === 'kanal' ? Z.naKanal(chat) : g === 'aplikacja' ? Z.wAplikacjiZPowiadomieniem : Z.doCiebie(chat);
  const praca = stanUruchomienia(z);
  const stan = z.zrobione
    ? praca === 'w-toku'
      ? Z.wTokuOpis
      : praca === 'zatrzymane'
        ? Z.zatrzymaneOpis
        : Z.zrobioneOpis
    : !r.on
      ? o
        ? Z.obserwuje.wstrzymane
        : Z.wstrzymaneOpis
      : o
        ? Z.obserwuje.stan(r.kiedy)
      : z.przypomnienie
        ? Z.przypomnienieRaz(r.kiedy)
        : `${praca === 'w-toku' ? `${Z.wTokuOpis} ` : ''}${r.kiedy}. ${z.jednorazowe ? Z.jedenRazSam : Z.dzialaSam}`;
  return (
    <UstStrona tytul={r.nazwa} opis={stan}>
      {stoi && (
        <div className="ks-alert">
          <i className="ka-dot" aria-hidden="true" />
          <span>{Z.stoiNaZywo(stoi.charAt(0).toLowerCase() + stoi.slice(1))}</span>
        </div>
      )}
      <div className="ks-app-actions">
        {/* Obserwowanie rusza po zmianie: bez niej Kamil nie miałby o czym napisać. */}
        {!z.przypomnienie && !o && (
          <button type="button" className="ka-pill is-sm" onClick={() => onUruchom(r)}>
            <Graj size={14} /> {Z.uruchomTeraz}
          </button>
        )}
        {!z.zrobione && (
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => onZmien(r.id, { on: !r.on })}>
            {r.on ? <Pauza size={14} /> : <ArrowsClockwise size={14} />} {r.on ? Z.wstrzymaj : Z.wznow}
          </button>
        )}
        <button type="button" className="ka-pill is-danger is-sm" onClick={() => onUsun(r.id)}>
          <Trash size={14} /> {z.przypomnienie && !z.zrobione ? Z.odwolaj : Z.usun}
        </button>
      </div>

      {o && (
        <UstGrupa tytul={Z.obserwuje.coObserwowac}>
          <UstWiersz ikona={IKONA_OBSERWUJ(o.rodzaj, 18)} nazwa={coObserwuje(o)} opis={o.rodzaj === 'strona' ? o.adres : o.rodzaj === 'plik' ? o.sciezka : Z.obserwuje.rodzaje.poczta.nazwa} />
        </UstGrupa>
      )}

      <UstGrupa tytul={o ? Z.obserwuje.coZrobic : Z.coRobi} opis={Z.zapisPozaPolem}>
        <PoleGlosem
          className="ks-textarea"
          rows={3}
          value={opis}
          onTekst={setOpis}
          onPozaPolem={zapiszOpis}
          onBlur={() => zapiszOpis(opis)}
          aria-label={Z.coRobiPole}
        />
      </UstGrupa>

      {!!z.ostatniePliki?.length && (
        <UstGrupa tytul={Z.pliki.dalej} opis={Z.pliki.dalejOpis}>
          {z.ostatniePliki.map((p) => (
            <UstWiersz key={p.klucz} ikona={<IkonaRodzaju nazwa={p.nazwa} size={18} />} nazwa={p.nazwa}>
              {onPokazPlik && (
                <button type="button" className="ka-pill is-ghost is-sm" onClick={() => onPokazPlik(p)} aria-label={Z.pliki.otworzPlik(p.nazwa)}>
                  {Z.pliki.otworz}
                </button>
              )}
            </UstWiersz>
          ))}
        </UstGrupa>
      )}

      {!z.przypomnienie && <PlikiZadania id={r.id} pliki={z.pliki ?? []} onPlik={onPlik} />}

      <UstGrupa>
        {z.minutPrzed ? (
          <UstWiersz nazwa={Z.spotkania.ilePole} opis={Z.spotkania.ileOpis}>
            <Wybor
              etykieta={Z.spotkania.ilePole}
              wartosc={String(z.minutPrzed)}
              onZmien={(m) => m !== String(z.minutPrzed) && onZmien(r.id, { kiedy: wczesniejDlaSerwera(m) })}
              opcje={opcjeWczesniej(z.minutPrzed)}
            />
          </UstWiersz>
        ) : (
          <UstWiersz nazwa={o ? Z.obserwuje.jakCzestoPole : Z.kiedyPole} opis={o ? undefined : <ZdanieOPorze />}>
            <PoleKiedy podpowiedzi={o ? Z.obserwuje.jakCzesto : undefined} wartosc={kiedy} onZmien={setKiedy} onZatwierdz={(v) => (v && v !== r.kiedy ? onZmien(r.id, { kiedy: poraDlaSerwera(v) }) : setKiedy(r.kiedy))} />
          </UstWiersz>
        )}
        <UstWiersz nazwa={Z.wynik} opis={zasadyNaZywo(g)}>
          <span className="ks-hint">{wynik}</span>
        </UstWiersz>
      </UstGrupa>

      <UstGrupa cel="wyniki" tytul={o ? Z.obserwuje.zagladanie : Z.uruchomienia}>
        {r.on && z.nastepna && <UstWiersz ikona={<Kalendarz size={16} />} nazwa={o ? Z.obserwuje.nastepnie : Z.nastepne} opis={nastepnePory(z, z.nastepna)} />}
        {r.on && !!z.minutPrzed && <UstWiersz ikona={<Kalendarz size={16} />} nazwa={Z.nastepne} opis={Z.spotkania.nastepne} />}
        {z.ostatnio && praca ? (
          <UstWiersz ikona={praca === 'blad' ? <i className="ka-dot" /> : praca === 'w-toku' ? <CircleNotch size={16} className="ka-spin" /> : <Piorun size={16} />} nazwa={o ? Z.obserwuje.ostatnio : Z.ostatnie} opis={`${czas(z.ostatnio)}: ${z.minutPrzed && praca === 'bez_zmian' ? Z.spotkania.bezZmian : (o ? Z.obserwuje.wynik : WYNIK_NA_ZYWO)[praca]}`} />
        ) : (
          <UstWiersz ikona={<Piorun size={16} />} nazwa={o ? Z.obserwuje.ostatnio : Z.ostatnie} opis={o ? Z.obserwuje.jeszczeNie : Z.jeszczeNie} />
        )}
      </UstGrupa>
    </UstStrona>
  );
}

/**
 * Gotowe zadania: jedno kliknięcie zakłada je na serwerze Kamila. Poranny skrót idzie do Ciebie, tydzień zespołu
 * na kanał, który wybierasz (kliknięcie jest zgodą na te wpisy).
 */
function Gotowe({
  chat,
  komunikator,
  zadania,
  onDodaj,
  onZmien,
}: {
  chat: string;
  komunikator: boolean;
  zadania: Rutyna[];
  onZmien: (id: string, p: Partial<Rutyna>) => void;
  onDodaj: (r: Rutyna) => void | Promise<void>;
}) {
  const [kanaly, setKanaly] = useState<KanalRutynyApi[] | null>(null);
  const [kanal, setKanal] = useState('');
  const [zKalendarzem, setZKalendarzem] = useState(false);
  const [wczesniej, setWczesniej] = useState(String(DOMYSLNIE_WCZESNIEJ));
  const [wlacza, setWlacza] = useState<string | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  useEffect(() => {
    let zywy = true;
    apiAi.kanalyRutyn().then(
      (k) => zywy && setKanaly(k),
      () => zywy && setKanaly([]),
    );
    // Bez Kalendarza na Macu (serwer, telefon) nie ma czego włączać, więc nie ma też przycisku.
    apiAi.mozliwosciRutyn().then(
      (m) => zywy && setZKalendarzem(m.przed_spotkaniem),
      () => {},
    );
    return () => {
      zywy = false;
    };
  }, [komunikator]);
  const { skrot, tydzien } = Z.gotowe;
  const wybrany = kanaly?.find((k) => k.id === kanal) ?? kanaly?.[0];
  const jest = (opis: string) => gotoweJuzJest(zadania, (r) => r.opis?.trim() === opis);
  const spotkania = gotoweJuzJest(zadania, (r) => !!r.naZywo?.minutPrzed);
  const wTrakcie = useRef(false); // drugie kliknięcie, zanim przycisk zdąży zgasnąć, nie zakłada drugiego zadania
  const wlacz = (r: Omit<Rutyna, 'id' | 'on' | 'sam'>) => {
    if (wTrakcie.current) return;
    wTrakcie.current = true;
    setWlacza(r.nazwa);
    setBlad(null);
    Promise.resolve(onDodaj({ ...r, id: `r${Date.now()}`, on: true, sam: true })).catch((e: unknown) => {
      wTrakcie.current = false;
      setBlad(trescBledu(e, Z.nieZapisano));
      setWlacza(null);
    });
  };
  const przycisk = (nazwa: string, zadanie: Rutyna | undefined, onClick: () => void) =>
    zadanie && !zadanie.on ? (
      <button type="button" className="ka-pill is-sm" onClick={() => onZmien(zadanie.id, { on: true })}>
        <ArrowsClockwise size={14} /> {Z.wznow}
      </button>
    ) : (
      <button type="button" className="ka-pill is-sm" disabled={!!zadanie || wlacza !== null} onClick={onClick}>
        {wlacza === nazwa && <CircleNotch size={14} className="ka-spin" />}
        {zadanie ? Z.gotowe.wlaczone : Z.gotowe.wlacz}
      </button>
    );
  return (
    <UstGrupa tytul={Z.gotowe.tytul}>
      <UstWiersz ikona={<SunHorizon size={18} />} nazwa={skrot.nazwa} opis={skrot.kiedyIDokad(komunikator ? chat : null)}>
        {przycisk(skrot.nazwa, jest(skrot.polecenie), () =>
          wlacz({ nazwa: skrot.nazwa, opis: skrot.polecenie, kiedy: poraDlaSerwera(KIEDY[2]), gdzie: komunikator ? 'dm' : 'aplikacja' }),
        )}
      </UstWiersz>
      {(zKalendarzem || spotkania) && (
        <UstWiersz ikona={<Kalendarz size={18} />} nazwa={Z.spotkania.nazwa} opis={Z.spotkania.kiedyIDokad(komunikator ? chat : null)}>
          {!spotkania && <Wybor etykieta={Z.spotkania.ilePole} wartosc={wczesniej} onZmien={setWczesniej} opcje={opcjeWczesniej()} />}
          {przycisk(Z.spotkania.nazwa, spotkania, () =>
            wlacz({ nazwa: Z.spotkania.nazwa, opis: Z.spotkania.polecenie, kiedy: '', minutPrzed: Number(wczesniej), gdzie: komunikator ? 'dm' : 'aplikacja' }),
          )}
        </UstWiersz>
      )}
      <UstWiersz ikona={<UsersThree size={18} />} nazwa={tydzien.nazwa} opis={kanaly && !wybrany ? tydzien.bezKanalu : tydzien.kiedyIDokad}>
        {wybrany && (
          <>
            <Wybor etykieta={tydzien.kanal} wartosc={wybrany.id} onZmien={setKanal} opcje={kanaly!.map((k) => ({ id: k.id, nazwa: `#${k.nazwa}` }))} />
            {przycisk(tydzien.nazwa, undefined, () =>
              wlacz({ nazwa: tydzien.nazwa, opis: tydzien.polecenie, kiedy: poraDlaSerwera(KIEDY[4]), gdzie: 'kanal', kanalId: wybrany.id }),
            )}
          </>
        )}
      </UstWiersz>
      {blad && (
        <div className="ks-alert" role="alert">
          <i className="ka-dot" aria-hidden="true" />
          <span>{blad}</span>
        </div>
      )}
    </UstGrupa>
  );
}

function NowaRutyna({
  chat,
  onDodaj,
  onUstawienia,
  naZywo,
  zPlikami,
  komunikator,
  zadania,
  onZmien,
  wzor,
}: {
  chat: string;
  onDodaj: (r: Rutyna) => void | Promise<void>;
  onUstawienia: () => void;
  naZywo?: boolean;
  /** Da się od razu dołożyć pliki (okno aplikacji na komputerze). */
  zPlikami?: boolean;
  komunikator?: boolean;
  zadania?: Rutyna[];
  onZmien: (id: string, p: Partial<Rutyna>) => void;
  wzor?: WzorZadania;
}) {
  const [opis, setOpis] = useState(wzor?.opis ?? '');
  const [nazwa, setNazwa] = useState(wzor?.nazwa ?? '');
  const [kiedy, setKiedy] = useState(KIEDY[0]);
  const [gdzie, setGdzie] = useState<Gdzie>(naZywo && !komunikator ? 'aplikacja' : 'dm');
  const [przypomnienie, setPrzypomnienie] = useState(false);
  const [sam, setSam] = useState(true);
  const [pliki, setPliki] = useState<File[]>([]);
  /** Pliki z rozmowy, które zadanie dostanie; pozostałe z niej czekają pod listą z „Dołącz”. */
  const zRozmowy = [...(wzor?.zProsby ?? []), ...(wzor?.wczesniej ?? [])];
  const [wybrane, setWybrane] = useState<string[]>(() => (wzor?.zProsby ?? []).map((p) => p.klucz));
  // Nowszy plik o tej samej nazwie, dodany tutaj, zastępuje ten z rozmowy.
  const wolne = zRozmowy.filter((p) => !pliki.some((x) => x.name === p.nazwa));
  const dolaczone = wolne.filter((p) => wybrane.includes(p.klucz));
  const [zapisuje, setZapisuje] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  const dyktuje = useTrwaDyktowanie();
  const later = useLater();
  const ruch = useMotion();
  /** Wybrany szablon (numer) i licznik wypełnień: po kliknięciu (albo od razu, gdy jest wzór) formularz przewija się do widoku i dostaje fokus. */
  const [szablon, setSzablon] = useState<number | null>(null);
  const [wypelnienie, setWypelnienie] = useState(wzor ? 1 : 0);
  const grupaId = useId();
  const nazwaRef = useRef<HTMLInputElement>(null);
  const opisRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (!wypelnienie) return;
    document.getElementById(grupaId)?.scrollIntoView({ behavior: ruch ? 'smooth' : 'auto', block: 'start' });
    // Polecenie z miejscem do uzupełnienia: fokus od razu na tym miejscu, z zaznaczeniem do nadpisania.
    const pole = opisRef.current;
    const luka = pole ? doUzupelnienia(pole.value) : null;
    if (pole && luka) {
      pole.focus({ preventScroll: true });
      pole.setSelectionRange(luka[0], luka[1]);
    } else nazwaRef.current?.focus({ preventScroll: true });
  }, [wypelnienie, grupaId, ruch]);
  const opcjeGdzie = naZywo ? GDZIE_NA_ZYWO(chat, komunikator ?? false) : GDZIE(chat);
  const g = opcjeGdzie.find((x) => x.id === gdzie) ?? opcjeGdzie[0];
  const zapisz = () => {
    const n = nazwa.trim() || (opis.length > 48 ? `${opis.slice(0, 46).trimEnd()}…` : opis.trim());
    const r: Rutyna = { id: `r${Date.now()}`, zRozmowy: wzor?.zlecenie, nazwa: n, opis: opis.trim(), kiedy: naZywo ? poraDlaSerwera(kiedy) : kiedy.trim(), gdzie: g.id, sam: naZywo ? true : sam, on: true, przypomnienie: naZywo && przypomnienie, nowePliki: przypomnienie ? [] : pliki, plikiZRozmowy: przypomnienie ? [] : dolaczone.map((p) => p.klucz) };
    setZapisuje(true);
    setBlad(null);
    if (!naZywo) return later(() => onDodaj(r), 500);
    Promise.resolve(onDodaj(r)).catch((e: unknown) => {
      setBlad(trescBledu(e, Z.nieZapisano));
      setZapisuje(false);
    });
  };
  return (
    <UstStrona tytul={Z.noweZadanie} opis={Z.noweOpis}>
      {naZywo && <Gotowe chat={chat} komunikator={komunikator ?? false} zadania={zadania ?? []} onDodaj={onDodaj} onZmien={onZmien} />}
      <div className="kr-templates">
        {SZABLONY.map((t, i) => (
          <button
            key={t.nazwa}
            type="button"
            className={`kr-tpl${szablon === i ? ' is-on' : ''}`}
            aria-pressed={szablon === i}
            onClick={() => {
              setNazwa(t.nazwa);
              setOpis(t.opis);
              setKiedy(t.kiedy);
              setGdzie(naZywo && t.gdzie !== 'mail' ? (komunikator ? 'dm' : 'aplikacja') : t.gdzie);
              setSzablon(i);
              setWybrane([]); // szablon to inne zadanie niż to z rozmowy
              setWypelnienie((n) => n + 1);
            }}
          >
            <span className="kr-tpl-ic">{t.ikona}</span>
            <b>{t.nazwa}</b>
            <small>{t.kiedy}</small>
          </button>
        ))}
      </div>
      <UstGrupa tytul={Z.coMaRobic} id={grupaId}>
        <input ref={nazwaRef} className="ks-input is-wide" value={nazwa} onChange={(e) => setNazwa(e.target.value)} placeholder={Z.nazwaPrzyklad} aria-label={Z.nazwaPole} />
        <PoleGlosem pole={opisRef} className="ks-textarea" rows={3} value={opis} onTekst={setOpis} placeholder={Z.opisPrzyklad} aria-label={Z.coMaRobic} />
      </UstGrupa>
      <UstGrupa>
        <UstWiersz nazwa={Z.kiedyPole} opis={naZywo ? <ZdanieOPorze /> : undefined}>
          {naZywo ? <PoleKiedy wartosc={kiedy} onZmien={setKiedy} /> : <Wybor etykieta={Z.kiedyPole} wartosc={kiedy} onZmien={setKiedy} opcje={KIEDY.map((k) => ({ id: k, nazwa: k }))} />}
        </UstWiersz>
        <UstWiersz nazwa={Z.wynik} opis={g.opis}>
          <Wybor etykieta={Z.gdzieWynik} wartosc={g.id} onZmien={setGdzie} opcje={opcjeGdzie} />
        </UstWiersz>
        {naZywo && (
          <UstWiersz
            nazwa={Z.samoPrzypomnienie}
            opis={przypomnienie ? Z.przypomnienieOpis : Z.zrobiOpisane}
          >
            <Przelacznik wl={przypomnienie} onZmien={setPrzypomnienie} etykieta={Z.samoPrzypomnienie} />
          </UstWiersz>
        )}
        {!naZywo && (
          <UstWiersz nazwa={Z.dzialaSamBezPytania} opis={sam ? Z.poZapisaniuNiePyta : Z.poczekaNaWyslij}>
            <Przelacznik wl={sam} onZmien={setSam} etykieta={Z.dzialaSamBezPytania} />
          </UstWiersz>
        )}
      </UstGrupa>
      {naZywo && (zPlikami || !!zRozmowy.length) && !przypomnienie && (
        <ListaPlikow
          pliki={[...dolaczone.map((p) => p.nazwa), ...pliki.map((p) => p.name)]}
          zRozmowy={dolaczone.map((p) => p.nazwa)}
          propozycje={wolne.filter((p) => !wybrane.includes(p.klucz)).map((p) => p.nazwa)}
          praca={zapisuje}
          onDolacz={(n) => setWybrane((s) => [...s, ...wolne.filter((p) => p.nazwa === n).map((p) => p.klucz)])}
          onDodaj={zPlikami ? (nowe) => setPliki((s) => zNowymi(s, nowe)) : undefined}
          onUsun={(n) => {
            setPliki((s) => s.filter((p) => p.name !== n));
            setWybrane((s) => s.filter((k) => !zRozmowy.some((p) => p.klucz === k && p.nazwa === n)));
          }}
        />
      )}
      {(opis.trim() || nazwa.trim()) && (
        <div className="ks-explain">
          <Piorun size={18} />
          <p>
            {naZywo
              ? Z.wyjasnienieNaZywo(
                  kiedy.trim() ? kiedy.trim().charAt(0).toUpperCase() + kiedy.trim().slice(1) : Z.oWybranejPorze,
                  przypomnienie ? Z.przypomni : Z.zrobiSam,
                  g.id === 'mail' ? Z.dokadMail : g.id === 'aplikacja' ? Z.dokadAplikacja : oddaTxt(g.id, chat),
                )
              : sam
              ? Z.wyjasnienieSam(kiedy.charAt(0).toLowerCase() + kiedy.slice(1), oddaTxt(g.id, chat))
              : Z.wyjasnienieNieSam(kiedy)}{' '}
            <button type="button" className="ks-link" onClick={onUstawienia}>
              {Z.zasadyAutomatyzacji}
            </button>
          </p>
        </div>
      )}
      <div className="ks-app-actions">
        <button
          type="button"
          className="ka-pill"
          disabled={!opis.trim() || !kiedy.trim() || zapisuje || dyktuje}
          onClick={zapisz}
        >
          {zapisuje && <CircleNotch size={16} className="ka-spin" />}
          {Z.zapiszZadanie}
        </button>
        {!opis.trim() && <span className="ks-hint">{Z.najpierwOpisz}</span>}
      </div>
      {blad && (
        <div className="ks-alert" role="alert">
          <i className="ka-dot" aria-hidden="true" />
          <span>{blad}</span>
        </div>
      )}
    </UstStrona>
  );
}
