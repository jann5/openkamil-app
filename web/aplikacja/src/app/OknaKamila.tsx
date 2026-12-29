/*
 * Części aplikacji na komputer, które rozmawiają z Electronem (desktop/preload.js → window.openkamil):
 * - „Co nowego” po aktualizacji: zwykłe okno dialogowe aplikacji (.ka-dlg), nie osobne okno systemu;
 * - „Hasła Kamila”: strona ustawień z sejfem. Hasła widzi tylko aplikacja (szyfruje je system), Kamil nigdy;
 * - prośby z aplikacji (menu, przeglądarka Kamila, link od Kamila): „pokaż Hasła dla tej strony”.
 * Na stronie w zwykłej przeglądarce (podgląd) nic z tego nie działa: window.openkamil nie istnieje.
 * - pliki upuszczone na ikonę aplikacji albo otwarte w niej z Findera: trafiają do pola wiadomości.
 */
import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { CircleNotch, DownloadSimple, Globus, Iskry, Klucz, Lock, Naprawa, Oko, OkoZamkniete, PencilSimple, Tarcza, Trash, Wzrost, X } from '../ui/ikony';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { UstGrupa, UstStrona, UstWiersz } from './czesci';
import { OBECNE, WSZYSTKIE, doZapisu, podpisy, pokazWybor, wybrana, type Przegladarka } from './hasloWPrzegladarce';
import { wJezykuOkna } from '../onboarding/bledyApi';
import { MAX_PLIKOW, plikiZZewnatrz, type PlikiZZewnatrz } from './plikiDoPola';
import { mostAplikacji } from '../onboarding/gdzie';
import { opisWpisu, type Wpis } from './nowosciWpis';
import { jezyk, LOKALIZACJA, T } from '../i18n';
import './okna-kamila.css';

const N = T.oknaKamila.nowosci;
const H = T.oknaKamila.hasla;
/** Tekst błędu z aplikacji na komputer (desktop/): w innym języku niż okno pokazujemy nasz. */
export const bladMostu = (blad: string | undefined, inaczej: string) => wJezykuOkna(blad) ?? inaczej;

type Nowosci = { wpisy: Wpis[]; poAktualizacji?: boolean };
type WpisSejfu = { id: string; strona: string; login: string; dodano: string; zmieniono?: string; dwuetapowe?: boolean; notatki?: boolean; nieczytelny?: boolean; przegladarki?: string[] };
type StanSejfu = { dziala: boolean; rodzaj?: 'system' | 'plik' | null; wpisy: WpisSejfu[]; nieczytelne?: number; przegladarki?: Przegladarka[] };
type DaneWpisu = { strona?: string; login?: string; haslo?: string; klucz2fa?: string; notatki?: string; przegladarki?: string[] };
type Import = { dodane: number; zmienione: number; bezZmian: number; pominiete: number };
type Wynik = ({ ok: boolean; blad?: string; import?: Import; tresc?: string; wpis?: WpisSejfu } & Partial<StanSejfu>) | null;

type Most = {
  ekranGotowy?: () => void;
  /** Kliknięte powiadomienie: rozmowa, o której mówiło. */
  naZlecenie?: (f: (d: { zlecenie: string }) => void) => () => void;
  /** Ekran ustawień z linku openkamil://ekran?strona=… (przycisk „Połącz…” na karcie Kamila) albo panel („Otwórz panel” w komunikatorze). */
  naEkran?: (f: (d: { strona: string; panel?: number }) => void) => () => void;
  /** „Znajdź…” z menu Edycja. */
  naZnajdz?: (f: () => void) => () => void;
  /** „Napraw” kliknięte w komunikatorze: co człowiek ma teraz połączyć. */
  naNapraw?: (f: (d: { co: string }) => void) => () => void;
  uruchomPonownie?: () => void;
  /** Liczba na ikonie aplikacji: ile rzeczy czeka na człowieka. */
  czeka?: (ile: number) => void;
  /** Pliki upuszczone na ikonę aplikacji albo otwarte przez „Otwórz w programie”. */
  plikiZZewnatrz?: { naNowe: (f: () => void) => () => void; odbierz: (limit: number) => Promise<PlikiZZewnatrz | null> };
  /** Zaznaczenie czegoś na ekranie; obraz przychodzi potem przez `plikiZZewnatrz`. Tylko aplikacja na Maca. */
  kawalekEkranu?: () => void;
  przegladarka?: { pokaz: () => void; jest?: () => Promise<boolean> };
  nowosci?: { stan: () => Promise<Nowosci>; przeczytane: () => void; naPokaz: (f: (n: Nowosci) => void) => () => void };
  sejf?: {
    stan: () => Promise<StanSejfu | null>;
    dodaj: (dane: DaneWpisu) => Promise<Wynik>;
    zmien?: (id: string, dane: DaneWpisu) => Promise<Wynik>;
    usun: (id: string) => Promise<Wynik>;
    usunNieczytelne?: (wszystkie?: boolean) => Promise<Wynik>;
    importuj?: (tekst: string) => Promise<Wynik>;
    notatki?: (id: string) => Promise<Wynik>;
    naPokaz: (f: (d: { strona: string }) => void) => () => void;
  };
};

const most = (): Most | undefined => mostAplikacji<Most>();

/** „Kawałek ekranu” w menu „+”: tylko tam, gdzie aplikacja umie zaznaczać. */
export const kawalekEkranu = (): (() => void) | undefined => most()?.kawalekEkranu;

/** Hasła Kamila na tym komputerze. Nie ma ich na telefonie ani w zwykłej przeglądarce. */
export const sejfKamila = (): Most['sejf'] => most()?.sejf;

/* ---------- prośby z aplikacji ---------- */

// Strona, którą formularz „Hasła” ma mieć wpisaną (z karty przeglądarki Kamila albo z linku od Kamila).
let stronaDlaHasel = '';
const NOWA_STRONA = 'ok-hasla-strona';

/**
 * W głównym widoku aplikacji: nasłuch „pokaż Hasła”, klikniętych powiadomień i sygnał „ekran gotowy” (prośby czekające w aplikacji przychodzą
 * dopiero wtedy). Wołać w rodzicu okna „Co nowego”: efekty dzieci rejestrują się wcześniej.
 */
export function useProsbyAplikacji(prosby: {
  pokazHasla: () => void;
  otworzZlecenie: (id: string) => void;
  znajdz: () => void;
  napraw: (cel: string) => void;
  pokazEkran: (strona: string, panel?: number) => void;
  dajPliki: (pliki: File[], uwaga: string | null) => void;
}) {
  const teraz = useRef(prosby);
  useEffect(() => {
    teraz.current = prosby;
  });
  useEffect(() => {
    const m = most();
    if (!m) return;
    const wyl = m.sejf?.naPokaz((d) => {
      stronaDlaHasel = d?.strona || '';
      window.dispatchEvent(new Event(NOWA_STRONA));
      teraz.current.pokazHasla();
    });
    const wylZlecenie = m.naZlecenie?.((d) => teraz.current.otworzZlecenie(d.zlecenie));
    const wylEkran = m.naEkran?.((d) => teraz.current.pokazEkran(d.strona, d.panel));
    const wylZnajdz = m.naZnajdz?.(() => teraz.current.znajdz());
    const wylNapraw = m.naNapraw?.((d) => teraz.current.napraw(d.co));
    const wylPliki = m.plikiZZewnatrz?.naNowe(() => {
      void m.plikiZZewnatrz!.odbierz(MAX_PLIKOW).then(
        (w) => {
          if (!w) return;
          const { pliki, uwaga } = plikiZZewnatrz(w);
          if (pliki.length || uwaga) teraz.current.dajPliki(pliki, uwaga);
        },
        () => teraz.current.dajPliki([], T.aplikacja.pole.nieWczytano),
      );
    });
    m.ekranGotowy?.();
    return () => {
      wyl?.();
      wylZlecenie?.();
      wylEkran?.();
      wylZnajdz?.();
      wylNapraw?.();
      wylPliki?.();
    };
  }, []);
}

export const uruchomPonownie = () => most()?.uruchomPonownie?.();

/** Liczba na ikonie w Docku i w menu na pasku. Poza aplikacją na komputer nic nie robi. */
export function useLiczbaNaIkonie(ile: number) {
  useEffect(() => most()?.czeka?.(ile), [ile]);
}

/** Czy w tej aplikacji jest przeglądarka Kamila (aplikacja na komputer z działającym mostem). `brak`: powinna być, a nie ruszyła. */
export function usePrzegladarka(): { jest: boolean; brak: boolean; pokaz: () => void } {
  const [jest, setJest] = useState<boolean | null>(null);
  useEffect(() => {
    const p = most()?.przegladarka;
    if (!p) return;
    if (!p.jest) return setJest(true);
    p.jest().then(setJest, () => setJest(false));
  }, []);
  return { jest: jest === true, brak: jest === false && !!most()?.uruchomPonownie, pokaz: () => most()?.przegladarka?.pokaz() };
}

/* ---------- Co nowego ---------- */

const CZESCI: { klucz: 'nowe' | 'ulepszone' | 'naprawione'; nazwa: string; ikona: ReactNode }[] = [
  { klucz: 'nowe', nazwa: N.czesci.nowe, ikona: <Iskry size={16} /> },
  { klucz: 'ulepszone', nazwa: N.czesci.ulepszone, ikona: <Wzrost size={16} /> },
  { klucz: 'naprawione', nazwa: N.czesci.naprawione, ikona: <Naprawa size={16} /> },
];

/** „3 grudnia 2025” / „3 December 2025” z daty wydania RRRR-MM-DD. */
function dzien(data?: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(data || '');
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])).toLocaleDateString(LOKALIZACJA, { day: 'numeric', month: 'long', year: 'numeric' }) : '';
}

/** „Co nowego”: samo po aktualizacji (raz), a z menu OpenKamil › Co nowego… zawsze. */
export function CoNowego() {
  const [dane, setDane] = useState<Nowosci | null>(null);
  useEffect(() => {
    const n = most()?.nowosci;
    if (!n) return;
    n.stan().then((d) => d?.wpisy?.length && setDane(d), () => {});
    return n.naPokaz((d) => d?.wpisy?.length && setDane(d));
  }, []);
  const zamknij = useCallback(() => {
    if (dane?.poAktualizacji) most()?.nowosci?.przeczytane();
    setDane(null);
  }, [dane]);
  if (!dane) return null;
  return <OknoNowosci dane={dane} onClose={zamknij} />;
}

function OknoNowosci({ dane, onClose }: { dane: Nowosci; onClose: () => void }) {
  const okno = useOkno(onClose);
  const tytul = useId();
  const [pierwszy, ...starsze] = dane.wpisy;
  return (
    <div className="ka-modal" {...tloZamyka(onClose)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg kn-dlg" role="dialog" aria-modal="true" aria-labelledby={tytul}>
        <header className="ka-dlg-head">
          <div>
            <h2 id={tytul}>{dane.poAktualizacji ? N.zaktualizowany : N.coNowego}</h2>
            <p>{dane.poAktualizacji ? N.coSieZmienilo : dzien(pierwszy.data) ? N.ostatnieZ(dzien(pierwszy.data)) : N.ostatnie}</p>
          </div>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={T.wspolne.zamknij}>
            <X size={18} />
          </button>
        </header>
        <div className="kn-body">
          <Wydanie w={pierwszy} />
          {starsze.map((w) => (
            <section key={w.id} className="kn-starsze">
              <h3>{dzien(w.data) || N.wczesniej}</h3>
              <Wydanie w={w} />
            </section>
          ))}
        </div>
        <footer className="ka-dlg-foot">
          <p>{N.wrocisz}</p>
          <button type="button" className="ka-pill" onClick={onClose}>
            {T.wspolne.gotowe}
          </button>
        </footer>
      </div>
    </div>
  );
}

function Wydanie({ w }: { w: Wpis }) {
  const opis = opisWpisu(w, jezyk);
  return (
    <>
      {CZESCI.filter((c) => opis[c.klucz]?.length).map((c) => (
        <section key={c.klucz} className={`kn-czesc is-${c.klucz}`}>
          <h4>
            <span className="kn-znak">{c.ikona}</span>
            {c.nazwa}
          </h4>
          <ul>
            {opis[c.klucz]!.map((t) => (
              <li key={t}>{t}</li>
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}

/* ---------- Hasła Kamila (strona ustawień) ---------- */

function dodano(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : H.dodano(d.toLocaleDateString(LOKALIZACJA, { day: 'numeric', month: 'short' }));
}

const bezAdresu = (s: string) => s.trim().replace(/^https?:\/\//, '').replace(/^www\./, '').split('/')[0];

export function HaslaKamila({ toast }: { toast: (t: string) => void }) {
  const sejf = most()?.sejf;
  const przegladarka = usePrzegladarka();
  const [stan, setStan] = useState<StanSejfu | null>(null);
  const [strona, setStrona] = useState(stronaDlaHasel);
  const [login, setLogin] = useState('');
  const [haslo, setHaslo] = useState('');
  const [klucz2fa, setKlucz2fa] = useState('');
  const [notatki, setNotatki] = useState('');
  const [wiecej, setWiecej] = useState(false);
  const [gdzie, setGdzie] = useState(WSZYSTKIE);
  const [edytuje, setEdytuje] = useState<WpisSejfu | null>(null);
  const [widac, setWidac] = useState(false);
  const [blad, setBlad] = useState('');
  const [zapisuje, setZapisuje] = useState(false);
  const [usuwam, setUsuwam] = useState<string | null>(null);
  const [importuje, setImportuje] = useState(false);
  const [czyscNieczytelne, setCzyscNieczytelne] = useState(false);
  const poleLoginu = useRef<HTMLInputElement>(null);
  const poleStrony = useRef<HTMLInputElement>(null);
  const plik = useRef<HTMLInputElement>(null);
  const idBledu = useId();

  const odswiez = (w: Wynik) => {
    if (w?.wpisy) setStan({ dziala: w.dziala ?? true, rodzaj: w.rodzaj, wpisy: w.wpisy, nieczytelne: w.nieczytelne, przegladarki: w.przegladarki });
  };

  const wyczysc = () => {
    setHaslo('');
    setLogin('');
    setStrona('');
    setKlucz2fa('');
    setNotatki('');
    setWiecej(false);
    setGdzie(WSZYSTKIE);
    setEdytuje(null);
    setBlad('');
    stronaDlaHasel = '';
    setWidac(false);
  };

  useEffect(() => {
    sejf?.stan().then((s) => s && setStan(s), () => {});
    // Prośba „Hasła dla tej strony” przy już otwartej stronie ustawień: wpisujemy stronę i przechodzimy do loginu.
    const nowa = () => {
      setEdytuje(null);
      setGdzie(WSZYSTKIE);
      setStrona(stronaDlaHasel);
      setBlad('');
      requestAnimationFrame(() => (stronaDlaHasel ? poleLoginu : poleStrony).current?.focus());
    };
    if (stronaDlaHasel) requestAnimationFrame(() => poleLoginu.current?.focus());
    window.addEventListener(NOWA_STRONA, nowa);
    return () => window.removeEventListener(NOWA_STRONA, nowa);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const przegladarki = stan?.przegladarki ?? [];
  const wybor = pokazWybor(przegladarki, stan?.wpisy ?? []);
  const nazwyTych = (w: WpisSejfu) => podpisy(w.przegladarki, przegladarki, H.usunietaPrzegladarka);

  /** Ta sama strona może mieć kilka kont, więc przyciski mówią czytnikowi ekranu, o które chodzi. */
  const ktore = (w: WpisSejfu) => [w.strona, w.login, ...(wybor ? nazwyTych(w).map((p) => p.nazwa) : [])].filter(Boolean).join(', ');

  const zapisz = async (e: FormEvent) => {
    e.preventDefault();
    if (!sejf || zapisuje) return;
    setZapisuje(true);
    setBlad('');
    const dane: DaneWpisu = { strona, login, haslo, klucz2fa: klucz2fa.trim(), notatki };
    const idy = doZapisu(gdzie);
    if (wybor && idy) dane.przegladarki = idy;
    let w: Wynik;
    if (edytuje && sejf.zmien) {
      // Przy zmianie: puste hasło zostawia stare; klucz 2FA zmieniamy tylko, gdy coś wpisano albo kazano usunąć.
      if (!haslo) delete dane.haslo;
      if (!klucz2fa.trim() && edytuje.dwuetapowe) delete dane.klucz2fa;
      w = await sejf.zmien(edytuje.id, dane).catch(() => null);
    } else w = await sejf.dodaj(dane).catch(() => null);
    setZapisuje(false);
    if (!w?.ok) {
      setBlad(bladMostu(w?.blad, H.nieZapisano));
      return;
    }
    odswiez(w);
    // To konto było już zapisane dla wszystkich przeglądarek: nowe hasło tego nie zmienia, więc mówimy, gdzie to zmienić.
    const wszedzie = !edytuje && idy?.length && w.wpis?.przegladarki?.length === 0;
    toast((edytuje ? H.zapisanoZmiany : wszedzie ? H.zapisanoWszedzie : H.zapisanoHaslo)(bezAdresu(strona)));
    wyczysc();
  };

  const edytuj = async (w: WpisSejfu) => {
    setEdytuje(w);
    setStrona(w.strona);
    setLogin(w.login);
    setHaslo('');
    setKlucz2fa('');
    setNotatki('');
    setBlad('');
    setWiecej(Boolean(w.dwuetapowe || w.notatki));
    setGdzie(wybrana(w.przegladarki, przegladarki));
    requestAnimationFrame(() => poleStrony.current?.focus());
    if (w.notatki && sejf?.notatki) {
      const r = await sejf.notatki(w.id).catch(() => null);
      if (r?.ok) setNotatki(r.tresc || '');
    }
  };

  const usunKlucz2fa = async () => {
    if (!sejf?.zmien || !edytuje) return;
    const w = await sejf.zmien(edytuje.id, { klucz2fa: '' }).catch(() => null);
    if (!w?.ok) return toast(bladMostu(w?.blad, H.nieUsunietoKlucza));
    odswiez(w);
    setEdytuje({ ...edytuje, dwuetapowe: false });
    toast(H.usunietoKlucz);
  };

  const usun = async (w: WpisSejfu) => {
    if (!sejf) return;
    const r = await sejf.usun(w.id).catch(() => null);
    setUsuwam(null);
    if (r?.ok) {
      odswiez(r);
      if (edytuje?.id === w.id) wyczysc();
      toast(H.usunietoHaslo(w.strona));
    } else toast(bladMostu(r?.blad, H.nieUsunieto));
  };

  const usunNieczytelne = async () => {
    if (!sejf?.usunNieczytelne) return;
    const r = await sejf.usunNieczytelne().catch(() => null);
    setCzyscNieczytelne(false);
    if (r?.ok) {
      odswiez(r);
      toast(H.usunietoNieczytelne);
    } else toast(bladMostu(r?.blad, H.nieUsunieto));
  };

  const importuj = async (f: File | undefined) => {
    if (!f || !sejf?.importuj) return;
    if (f.size > 4 * 1024 * 1024) return toast(H.zaDuzyPlik);
    setImportuje(true);
    const r = await f
      .text()
      .then((t) => sejf.importuj!(t))
      .catch(() => null);
    setImportuje(false);
    if (plik.current) plik.current.value = '';
    if (!r?.ok || !r.import) return toast(bladMostu(r?.blad, H.nieWczytanoPliku));
    odswiez(r);
    const { dodane, zmienione, bezZmian, pominiete } = r.import;
    const I = H.import;
    const czesci = [dodane && I.dodano(dodane), zmienione && I.zmieniono(zmienione), bezZmian && I.bezZmian(bezZmian), pominiete && I.pominieto(pominiete)].filter(Boolean);
    toast(I.usunPlik(czesci.join(', ') || I.nic));
  };

  const opis = H.opis;

  if (!sejf) {
    return (
      <UstStrona tytul={H.tytul} opis={opis}>
        <p className="kh-info">
          <Lock size={16} />
          {H.tylkoWAplikacji}
        </p>
      </UstStrona>
    );
  }

  const wpisy = stan?.wpisy ?? [];
  const gotowe = strona.trim() && (haslo || edytuje) && stan?.dziala !== false;
  const nieczytelne = stan?.nieczytelne ?? wpisy.filter((w) => w.nieczytelny).length;

  return (
    <UstStrona tytul={H.tytul} opis={opis}>
      {stan?.dziala === false && (
        <p className="kh-info is-blad" role="alert">
          <Lock size={16} />
          {H.bezSzyfrowania}
        </p>
      )}

      {nieczytelne > 0 && (
        <div className="kh-info is-blad" role="alert">
          <Lock size={16} />
          <span className="kh-info-tekst">
            {H.nieczytelne(nieczytelne)}
          </span>
          {czyscNieczytelne ? (
            <span className="kh-info-akcje">
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setCzyscNieczytelne(false)}>
                {T.wspolne.anuluj}
              </button>
              <button type="button" className="ka-pill is-sm is-danger" onClick={usunNieczytelne} autoFocus>
                {H.usunNieczytelne}
              </button>
            </span>
          ) : (
            sejf.usunNieczytelne && (
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setCzyscNieczytelne(true)}>
                {H.usunPytanie}
              </button>
            )
          )}
        </div>
      )}

      <UstGrupa
        tytul={edytuje ? H.zmien(edytuje.strona) : H.dodajHaslo}
        opis={edytuje ? H.pusteZostawia : stronaDlaHasel && strona === stronaDlaHasel ? H.kamilProsi : undefined}
      >
        <form className="kh-form" onSubmit={zapisz} aria-describedby={blad ? idBledu : undefined}>
          <label className="kh-pole">
            <span>{H.strona}</span>
            <input ref={poleStrony} data-cel="haslo" className="ks-input" value={strona} onChange={(e) => setStrona(e.target.value)} placeholder={H.przykladStrona} autoComplete="off" spellCheck={false} />
          </label>
          <label className="kh-pole">
            <span>{H.login}</span>
            <input ref={poleLoginu} className="ks-input" value={login} onChange={(e) => setLogin(e.target.value)} placeholder={H.przykladLogin} autoComplete="off" spellCheck={false} />
          </label>
          <label className="kh-pole is-haslo">
            <span>{H.haslo}</span>
            <span className="kh-haslo">
              <input
                className="ks-input"
                type={widac ? 'text' : 'password'}
                value={haslo}
                onChange={(e) => setHaslo(e.target.value)}
                placeholder={edytuje ? '••••••••' : undefined}
                autoComplete="new-password"
                spellCheck={false}
              />
              <button type="button" className="ka-ib is-sm" onClick={() => setWidac((v) => !v)} aria-label={widac ? H.ukryj : H.pokaz} title={widac ? H.ukryj : H.pokaz}>
                {widac ? <OkoZamkniete size={16} /> : <Oko size={16} />}
              </button>
            </span>
          </label>
          {wybor && (
            <label className="kh-pole is-szerokie">
              <span>{H.wPrzegladarce}</span>
              <select className="ks-input" value={gdzie} onChange={(e) => setGdzie(e.target.value)}>
                <option value={WSZYSTKIE}>{H.weWszystkich}</option>
                {przegladarki.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.nazwa}
                  </option>
                ))}
                {edytuje && wybrana(edytuje.przegladarki, przegladarki) === OBECNE && (
                  <option value={OBECNE}>
                    {nazwyTych(edytuje)
                      .map((p) => p.nazwa)
                      .join(', ')}
                  </option>
                )}
              </select>
              {gdzie !== WSZYSTKIE && <small className="kh-podpis">{edytuje && gdzie === OBECNE && nazwyTych(edytuje).every((p) => p.usunieta) ? H.wybierzInna : H.tylkoTam}</small>}
            </label>
          )}
          {wiecej ? (
            <>
              <label className="kh-pole is-szerokie">
                <span>
                  {H.klucz2fa} <em>{H.opcjonalnie}</em>
                </span>
                <input
                  className="ks-input"
                  type="password"
                  value={klucz2fa}
                  onChange={(e) => setKlucz2fa(e.target.value)}
                  placeholder={edytuje?.dwuetapowe ? H.kluczZapisany : H.kluczPrzyklad}
                  autoComplete="off"
                  spellCheck={false}
                />
                <small className="kh-podpis">
                  {H.kluczOpis}
                  {edytuje?.dwuetapowe && sejf.zmien && (
                    <>
                      {' '}
                      <button type="button" className="kh-link" onClick={usunKlucz2fa}>
                        {H.usunKlucz}
                      </button>
                    </>
                  )}
                </small>
              </label>
              <label className="kh-pole is-szerokie">
                <span>
                  {H.notatki} <em>{H.notatkiOpcjonalnie}</em>
                </span>
                <textarea className="ks-input kh-notatki" value={notatki} onChange={(e) => setNotatki(e.target.value)} rows={2} spellCheck={false} placeholder={H.notatkiPrzyklad} />
              </label>
            </>
          ) : (
            <button type="button" className="kh-link is-szerokie" onClick={() => setWiecej(true)}>
              {H.kluczINotatki}
            </button>
          )}
          <div className="kh-akcje">
            {blad ? (
              <p id={idBledu} className="kh-blad" role="alert">
                {blad}
              </p>
            ) : (
              <p className="kh-cicho">
                <Lock size={14} />
                {stan?.rodzaj === 'plik' ? H.szyfrPlik : H.szyfrSystem}
              </p>
            )}
            <span className="kh-przyciski">
              {edytuje && (
                <button type="button" className="ka-pill is-ghost" onClick={wyczysc}>
                  {T.wspolne.anuluj}
                </button>
              )}
              <button type="submit" className="ka-pill" disabled={!gotowe || zapisuje}>
                {zapisuje && <CircleNotch size={16} className="ka-spin" />}
                {edytuje ? H.zapiszZmiany : T.wspolne.zapisz}
              </button>
            </span>
          </div>
        </form>
      </UstGrupa>

      <UstGrupa tytul={H.zapisane} opis={wpisy.length ? H.ileStron(wpisy.length) : undefined}>
        {!stan ? (
          <div className="kh-szkielet" aria-hidden="true">
            <i />
            <i />
          </div>
        ) : wpisy.length === 0 ? (
          <div className="kh-pusto">
            <span className="kh-pusto-ic">
              <Klucz size={20} />
            </span>
            <p>
              <b>{H.brakHasel}</b>
              {H.brakHaselOpis}
            </p>
          </div>
        ) : (
          wpisy.map((w) => (
            <UstWiersz
              key={w.id}
              ikona={<span className="kh-znak">{w.strona.slice(0, 1)}</span>}
              nazwa={
                <span className="kh-nazwa">
                  {w.strona}
                  {w.dwuetapowe && (
                    <span className="kh-znaczek" title={H.kod2fa}>
                      2FA
                    </span>
                  )}
                  {wybor &&
                    nazwyTych(w).map((p) => (
                      <span key={p.id} className={`kh-gdzie${p.usunieta ? ' is-blad' : ''}`} title={p.usunieta ? H.wybierzInna : H.tylkoWPrzegladarce(p.nazwa)}>
                        {p.barwa && <i style={{ background: p.barwa }} aria-hidden="true" />}
                        <span>{p.nazwa}</span>
                      </span>
                    ))}
                  {w.nieczytelny && <span className="kh-znaczek is-blad">{H.nieczytelneZnaczek}</span>}
                </span>
              }
              opis={[w.login || H.bezLoginu, dodano(w.dodano), w.notatki && H.notatkiZnaczek].filter(Boolean).join(' · ')}
            >
              {usuwam === w.id ? (
                <>
                  <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setUsuwam(null)}>
                    {T.wspolne.anuluj}
                  </button>
                  <button type="button" className="ka-pill is-sm is-danger" onClick={() => usun(w)} autoFocus>
                    {H.usunHaslo}
                  </button>
                </>
              ) : (
                <>
                  {sejf.zmien && (
                    <button type="button" className="ka-ib" onClick={() => edytuj(w)} aria-label={H.zmienHasloDo(ktore(w))} title={H.zmienKrotko}>
                      <PencilSimple size={18} />
                    </button>
                  )}
                  <button type="button" className="ka-ib" onClick={() => setUsuwam(w.id)} aria-label={H.usunHasloDo(ktore(w))} title={T.wspolne.usun}>
                    <Trash size={18} />
                  </button>
                </>
              )}
            </UstWiersz>
          ))
        )}
      </UstGrupa>

      {sejf.importuj && (
        <UstGrupa tytul={H.przenies}>
          <UstWiersz
            ikona={<DownloadSimple size={18} />}
            nazwa={H.wczytajCsv}
            opis={H.wczytajCsvOpis}
          >
            <input ref={plik} type="file" accept=".csv,text/csv" hidden onChange={(e) => importuj(e.target.files?.[0])} />
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => plik.current?.click()} disabled={importuje || stan?.dziala === false}>
              {importuje && <CircleNotch size={16} className="ka-spin" />}
              {H.wybierzPlik}
            </button>
          </UstWiersz>
          <p className="kh-cicho kh-pod">
            <Tarcza size={14} />
            {H.plikTylkoTu}
          </p>
        </UstGrupa>
      )}

      {przegladarka.jest && (
        <UstGrupa tytul={H.samemu}>
          <UstWiersz ikona={<Globus size={18} />} nazwa={H.oknoKamila} opis={H.oknoKamilaOpis}>
            <button type="button" className="ka-pill is-ghost is-sm" onClick={przegladarka.pokaz}>
              {T.wspolne.otworz}
            </button>
          </UstWiersz>
        </UstGrupa>
      )}
    </UstStrona>
  );
}
