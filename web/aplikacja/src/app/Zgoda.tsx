/**
 * Zgoda w aplikacji (A1): karta szkicu z tymi samymi trzema akcjami co w Slacku i mała linijka na ekranie głównym.
 * Zatwierdź wykonuje dokładnie raz (pilnuje serwer), Odrzuć niczego nie robi, Popraw = odrzuć z uwagą i nowe zadanie.
 * Po decyzji karta pokazuje wynik bez przycisków, także gdy szkic rozstrzygnięto w Slacku.
 */
import { createContext, useContext, useEffect, useId, useState, useSyncExternalStore } from 'react';
import { CaretDown, CaretUp, Check, CircleNotch, EnvelopeSimple, PencilSimple, X } from '../ui/ikony';
import { BrandColor } from '../ui/Brand';
import { apiAi, BladApi, wAplikacji, type SzkicApi } from '../onboarding/apiAi';
import { trescBledu, wJezykuOkna } from '../onboarding/bledyApi';
import { pilot, pilotAktywny } from '../onboarding/telefon';
import { jezyk, slownik, T } from '../i18n';
import { useTrwaDyktowanie } from './Dyktowanie';
import { OtworzEkran, useEkranZTekstu } from './OtworzEkran';
import { PoleGlosem } from './PoleGlosem';
import type { Czeka } from './poDecyzji';
import { mowiWiecej, pozycje, tylkoWAplikacji, type Pozycja, type Rozmowa } from './czekaWAplikacji';

const Z = T.zgody;

/** Tylko „**tekst**”: linków nie skracamy, bo przed zgodą trzeba widzieć cały adres. */
const pogrubione = (tekst: string) =>
  tekst.split(/\*\*([^*\n]+?)\*\*/g).map((t, i) => (i % 2 ? <strong key={i}>{t}</strong> : t));

/** Skąd szkice: serwer aplikacji na tym komputerze albo (na telefonie) komputer przez sparowany, szyfrowany przekaźnik.
 *  Oba mają te same metody i kształty odpowiedzi, a o decyzji i tak rozstrzyga komputer (dokładnie raz). */
const zrodlo = () => (pilotAktywny() ? pilot : apiAi);
const sa = () => wAplikacji() || pilotAktywny();

/* ---------- wspólny stan szkiców (linijka na pulpicie i karty w wątkach widzą to samo) ---------- */

const szkice = new Map<number, SzkicApi>();
let czekajace: number[] = [];
let wersja = 0;
const sluchacze = new Set<() => void>();
const zmienione = () => {
  wersja++;
  sluchacze.forEach((f) => f());
};
const subskrybuj = (f: () => void) => {
  sluchacze.add(f);
  return () => sluchacze.delete(f);
};

const WAZNOSC_MS = 7 * 24 * 3600_000; // tyle karta czeka na decyzję (szkice.py)
const PROBY = 3;
const zapisana = new Map<number, number>(); // karta -> kiedy ją zapisano, w kolejności zapisów
let zapisy = 0;
const nieMa = new Map<number, number>(); // karta, której serwer nie oddał -> ile razy z rzędu
const dopytaj = new Set<number>();

/** Szkice z odpowiedzi serwera (zlecenie, lista, decyzja) trafiają do wspólnego stanu. */
export function zapiszSzkice(lista: (SzkicApi | null | undefined)[]) {
  let zmiana = false;
  for (const s of lista)
    if (s) {
      szkice.set(s.id, s);
      zapisana.set(s.id, ++zapisy);
      nieMa.delete(s.id);
      zmiana = true;
    }
  if (zmiana) zmienione();
}

const poTerminie = (s: SzkicApi) => Date.now() - Date.parse(s.utworzono) >= WAZNOSC_MS;

/** Czy karta czeka na decyzję człowieka. undefined: serwer jeszcze o niej nie powiedział. */
export function kartaCzeka(id: number): Czeka {
  const s = szkice.get(id);
  if (s && s.stan !== 'czeka') return false;
  if (czekajace.includes(id)) return true;
  if ((nieMa.get(id) ?? 0) >= PROBY) return false;
  return s && !poTerminie(s);
}

/** Karty z rozmów, o których serwer jeszcze nic nie powiedział (telefon nie pobiera wszystkich). */
export function dopytajOKarty(ids: readonly number[]) {
  const nowe = ids.filter((id) => !dopytaj.has(id));
  for (const id of nowe) dopytaj.add(id);
  if (nowe.length) void odswiezSzkice();
}

let odswiezanie: Promise<void> | null = null;
/** Lista czekających z serwera. O karty, których na niej nie ma, a tu nadal czekają, pytamy pojedynczo: ktoś zdecydował
 *  gdzie indziej albo minął ich termin. */
export function odswiezSzkice(): Promise<void> {
  if (!sa()) return Promise.resolve();
  const z = zrodlo();
  const od = zapisy;
  odswiezanie ??= z
    .szkice()
    .then(async (lista) => {
      // Decyzja zapadła, zanim przyszła odpowiedź: karta nie wraca na chwilę do „czeka”.
      const swieze = (s: SzkicApi | null, odKiedy: number) => !!s && (zapisana.get(s.id) ?? 0) <= odKiedy;
      const nowe = new Set(lista.map((s) => s.id));
      czekajace = lista.filter((s) => swieze(s, od) || szkice.get(s.id)?.stan === 'czeka').map((s) => s.id);
      zapiszSzkice(lista.filter((s) => swieze(s, od)));
      const brakuje = new Set([...szkice.values()].filter((s) => s.stan === 'czeka').map((s) => s.id));
      for (const id of dopytaj) if (szkice.has(id)) dopytaj.delete(id);
      for (const id of dopytaj) brakuje.add(id);
      const pytane = [...brakuje].filter((id) => !nowe.has(id) && (nieMa.get(id) ?? 0) < PROBY).slice(-30);
      zmienione();
      const odTeraz = zapisy;
      // Telefon nie dostaje kodu błędu: gdy lista przychodzi, a karty trzy razy z rzędu nie ma, to jej nie ma.
      const jeden = (id: number) =>
        z.szkic(id).catch((e: unknown) => {
          const kod = e instanceof BladApi ? e.kod : undefined;
          if (kod === 404) nieMa.set(id, PROBY);
          else if (!wAplikacji() && !kod) nieMa.set(id, (nieMa.get(id) ?? 0) + 1);
          return null;
        });
      zapiszSzkice((await Promise.all(pytane.map(jeden))).filter((s) => swieze(s, odTeraz)));
      zmienione();
    })
    .catch(() => undefined)
    .finally(() => {
      odswiezanie = null;
    });
  return odswiezanie;
}

/** Zmienia się z każdą zmianą kart. */
export const useWersjaSzkicow = () => useSyncExternalStore(subskrybuj, () => wersja);

function useSzkice() {
  useSyncExternalStore(subskrybuj, () => wersja);
  return { szkice, czekajace };
}

/** Numery szkiców, które czekają na decyzję (pulpit nie powtarza ich zleceń na liście „Czeka na Ciebie”). */
export const useCzekajaceSzkice = () => useSzkice().czekajace;

/** Odświeżanie listy (szkice ze Slacka pojawiają się same): w oknie aplikacji co 5 s, na telefonie co 30 s i tylko,
 *  gdy strona jest na wierzchu, a komputer osiągalny (każde pytanie idzie przez przekaźnik do komputera). */
export function useOdswiezanieSzkicow() {
  useEffect(() => {
    if (wAplikacji()) {
      void odswiezSzkice();
      const t = window.setInterval(() => void odswiezSzkice(), 5000);
      return () => window.clearInterval(t);
    }
    if (!pilotAktywny()) return;
    let online = false;
    const teraz = () => {
      if (online && document.visibilityState === 'visible') void odswiezSzkice();
    };
    const wypisz = pilot.subskrybuj((s) => {
      const byl = online;
      online = s.komputer === 'online';
      if (online && !byl) teraz();
    });
    const t = window.setInterval(teraz, 30_000);
    document.addEventListener('visibilitychange', teraz);
    return () => {
      wypisz();
      window.clearInterval(t);
      document.removeEventListener('visibilitychange', teraz);
    };
  }, []);
}

/** „Popraw”: Aplikacja dopisuje uwagę do wątku zlecenia i pokazuje nową odpowiedź Kamila. */
export type Poprawka = (sz: SzkicApi, uwaga: string) => Promise<void>;
export const ZgodaKontekst = createContext<{ popraw: Poprawka } | null>(null);

/* ---------- karta szkicu ---------- */

/** Słowa ramki karty: w języku samej karty, żeby nigdy nie była pół na pół. */
const slowaKarty = (sz: SzkicApi | undefined) => (sz?.jezyk && sz.jezyk !== jezyk ? slownik(sz.jezyk) : T);

export function KartaSzkicu({ id }: { id: number }) {
  const { szkice: wszystkie } = useSzkice();
  const sz = wszystkie.get(id);
  const zgoda = useContext(ZgodaKontekst);
  const [trwa, setTrwa] = useState<string | null>(null);
  const dyktuje = useTrwaDyktowanie();
  const [poprawiam, setPoprawiam] = useState(false);
  const [uwaga, setUwaga] = useState('');
  const [komunikat, setKomunikat] = useState<string>();
  const [poprawione, setPoprawione] = useState(false);
  const tid = useId();

  useEffect(() => {
    if (!sz && sa()) void zrodlo().szkic(id).then((s) => zapiszSzkice([s]), () => undefined);
  }, [id, sz]);
  // Człowiek podłączył, czego brakowało: poprzednie zdanie na karcie już nie jest prawdą.
  const brak = sz?.stan === 'czeka' ? sz.brak : null;
  useEffect(() => {
    if (!brak) setKomunikat(undefined);
  }, [brak]);
  const powod = komunikat ?? brak ?? undefined;
  const S = slowaKarty(sz);
  const ekran = useEkranZTekstu(powod ?? (sz?.stan === 'blad' ? sz.wynik : null), S);
  if (!sz) return null;

  const Z = S.zgody;
  const otwarty = sz.stan === 'czeka';
  const wybory = sz.wybory ?? [];
  const decyzja = async (jak: 'zatwierdz' | 'odrzuc', wybor?: string) => {
    setTrwa(wybor ?? jak);
    setKomunikat(undefined);
    try {
      const r = jak === 'zatwierdz' ? await zrodlo().zatwierdzSzkic(id, wybor) : await zrodlo().odrzucSzkic(id);
      zapiszSzkice([r.szkic]);
      // Drugie kliknięcie albo szkic rozstrzygnięty już w Slacku: uprzejmy komunikat, nic się nie wykonało.
      // Gdy wykonanie się nie udało, powód stoi już na karcie: bez drugiego zdania pod nim.
      if (!r.ok && r.szkic?.stan !== 'blad') setKomunikat(wJezykuOkna(r.tekst) ?? Z.juzRozstrzygniety);
      void odswiezSzkice();
    } catch (e) {
      setKomunikat(trescBledu(e));
    } finally {
      setTrwa(null);
    }
  };
  const wyslijUwage = async () => {
    const t = uwaga.trim();
    if (!t || !zgoda) return;
    setTrwa('popraw');
    setKomunikat(undefined);
    try {
      await zgoda.popraw(sz, t);
      setPoprawione(true);
      setPoprawiam(false);
    } catch (e) {
      setKomunikat(trescBledu(e));
    } finally {
      setTrwa(null);
    }
  };

  const stanKarty = sz.stan === 'wykonany' ? 'tak' : sz.stan === 'czeka' ? (trwa ? 'trwa' : 'czeka') : 'nie';
  const odznaka = sz.wycofana ? Z.wycofane : sz.stan === 'czeka' ? null : Z.odznaki[sz.stan];
  const pokazCo = mowiWiecej(sz.co, sz.tytul); // zwykle to samo zdanie co nagłówek: drugi raz nic nie mówi
  return (
    <section className={`ka-ask is-${stanKarty}`} aria-labelledby={tid}>
      <div className="ka-ask-head">
        <span className="ka-ask-icon">{sz.skad !== 'aplikacja' ? <BrandColor id={sz.skad} size={18} /> : <EnvelopeSimple size={18} />}</span>
        <span className="ka-ask-title">
          <b id={tid}>{sz.tytul}</b>
          {!otwarty && <small>{Z.szkic}</small>}
        </span>
        {odznaka && (
          <span className={`ka-state${sz.stan === 'wykonany' ? ' is-ok' : ''}`}>
            {sz.stan === 'wykonany' && <Check size={14} weight="bold" />}
            {sz.stan === 'odrzucony' && poprawione ? Z.doPoprawy : odznaka}
          </span>
        )}
      </div>

      {(pokazCo || sz.komu || sz.gdzie) && (
        <dl className="ka-fields">
          {pokazCo && (
            <div>
              <dt>{Z.co}</dt>
              <dd>{sz.co}</dd>
            </div>
          )}
          {sz.komu && (
            <div>
              <dt>{Z.komu}</dt>
              <dd>{sz.komu}</dd>
            </div>
          )}
          {sz.gdzie && (
            <div>
              <dt>{Z.gdzie}</dt>
              <dd>{sz.gdzie}</dd>
            </div>
          )}
        </dl>
      )}

      <div className="ka-ask-body">
        {sz.podglad
          .split(/\n{2,}/)
          .filter(Boolean)
          .map((t, i) => (
            <p key={i} style={{ whiteSpace: 'pre-wrap' }}>
              {sz.pogrub ? pogrubione(t) : t}
            </p>
          ))}
      </div>

      {otwarty && poprawiam && (
        <PoleGlosem
          className="ka-ask-edit"
          value={uwaga}
          onTekst={setUwaga}
          rows={3}
          maxLength={2000}
          placeholder={Z.uwagaPole}
          aria-label={Z.uwagaEtykieta}
          autoFocus
        />
      )}

      {/* Czego brakuje i przycisk, który tam prowadzi, stoją razem: dopiero potem decyzja. */}
      {otwarty && !poprawiam && powod && ekran && (
        <div className="ka-ask-brak" role="status">
          <span>{powod}</span>
          <OtworzEkran ekran={ekran} slowa={S} glowny />
        </div>
      )}

      <div className={`ka-ask-foot${otwarty && !poprawiam && wybory.length > 0 ? ' is-wybory' : ''}`}>
        {otwarty ? (
          poprawiam ? (
            <>
              <button type="button" className="ka-tool-btn" onClick={() => setPoprawiam(false)} disabled={!!trwa}>
                <X size={15} />
                {S.wspolne.anuluj}
              </button>
              <span className="ka-ask-q" />
              <button type="button" className="ka-pill" onClick={() => void wyslijUwage()} disabled={!!trwa || dyktuje || !uwaga.trim()}>
                {trwa === 'popraw' && <CircleNotch size={14} className="ka-spin" />}
                {Z.popraw}
              </button>
            </>
          ) : (
            <>
              {!sz.odmowa && (
                <button type="button" className="ka-tool-btn" onClick={() => setPoprawiam(true)} disabled={!!trwa || !zgoda}>
                  <PencilSimple size={15} />
                  {Z.popraw}
                </button>
              )}
              <span className="ka-ask-q" />
              <button type="button" className="ka-pill is-ghost" onClick={() => void decyzja('odrzuc')} disabled={!!trwa}>
                {trwa === 'odrzuc' && <CircleNotch size={14} className="ka-spin" />}
                {sz.odmowa || Z.odrzuc}
              </button>
              {/* Jeden przycisk główny: ostatni wybór jest najwęższy. Gdy czegoś brakuje, najpierw trzeba to podłączyć. */}
              {wybory.map((w, i) => (
                <button key={w.klucz} type="button" className={`ka-pill${ekran || i < wybory.length - 1 ? ' is-ghost' : ''}`} onClick={() => void decyzja('zatwierdz', w.klucz)} disabled={!!trwa}>
                  {trwa === w.klucz && <CircleNotch size={14} className="ka-spin" />}
                  {w.nazwa}
                </button>
              ))}
              {wybory.length === 0 && (
                <button type="button" className={`ka-pill${ekran ? ' is-ghost' : ''}`} onClick={() => void decyzja('zatwierdz')} disabled={!!trwa}>
                  {trwa === 'zatwierdz' && <CircleNotch size={14} className="ka-spin" />}
                  {Z.zatwierdz}
                </button>
              )}
            </>
          )
        ) : (
          <>
            <span className="ka-ask-done">
              {sz.stan === 'wykonany'
                ? sz.wynik || Z.zrobione
                : sz.stan === 'blad'
                  ? sz.wynik || Z.nieWykonano
                  : sz.stan === 'zatwierdzony'
                    ? Z.wykonuje
                    : sz.stan === 'zastapiony'
                      ? Z.zastapiona
                      : sz.stan === 'wygasl'
                        ? Z.wygasla
                        : poprawione
                          ? Z.nowySzkic
                          : sz.odmowa
                            ? Z.bezTego
                            : Z.nicNieZrobilem}
            </span>
            {ekran && (
              <>
                <span className="ka-ask-q" />
                <OtworzEkran ekran={ekran} slowa={S} />
              </>
            )}
          </>
        )}
      </div>
      {powod && !(otwarty && !poprawiam && ekran) && (
        <p className="ka-ask-hint" role="status">
          {powod}
        </p>
      )}
    </section>
  );
}

/* ---------- ekran główny: jedna mała linijka ---------- */

/** Karty, które człowiek ma tylko w aplikacji (nie ma ich w komunikatorze). */
export function useKartyWAplikacji(): number[] {
  const { szkice: wszystkie, czekajace: lista } = useSzkice();
  return tylkoWAplikacji(lista.map((id) => wszystkie.get(id) ?? { id })).map((k) => k.id);
}

export function CzekaNaDecyzje({ rozmowy, onOpen }: { rozmowy: (Rozmowa & { tytul: string })[]; onOpen: (id: string) => void }) {
  const { szkice: wszystkie } = useSzkice();
  const karty = useKartyWAplikacji();
  const [rozwiniete, setRozwiniete] = useState(false);
  // Karta bez rozmowy otwarta tutaj zostaje do końca tej wizyty, żeby było widać wynik decyzji.
  const [otwarte, setOtwarte] = useState<number[]>([]);
  const lista = pozycje(karty, rozmowy);
  if (!sa() || (lista.length === 0 && otwarte.length === 0)) return null;

  const pokaz = (p: Pozycja) =>
    p.rozmowa ? onOpen(p.rozmowa) : setOtwarte((o) => (p.karty.some((id) => o.includes(id)) ? o.filter((id) => !p.karty.includes(id)) : [...o, ...p.karty]));
  const jedna = lista.length === 1 ? lista[0] : undefined;
  const otwarta = (p: Pozycja) => (p.rozmowa ? undefined : p.karty.some((id) => otwarte.includes(id)));
  const napisLinijki = (p: Pozycja) => (otwarta(p) ? T.aplikacja.pulpit.zwin : T.aplikacja.pulpit.otworz);

  return (
    <section className="ka-inbox ka-decyzje" aria-label={Z.czekaNaDecyzje(karty.length)}>
      {lista.length > 0 && (
        <button type="button" className="ka-inbox-row" aria-expanded={jedna ? otwarta(jedna) : rozwiniete} onClick={() => (jedna ? pokaz(jedna) : setRozwiniete((r) => !r))}>
          <span className="ka-inbox-st">
            <i className="ka-dot" aria-hidden="true" />
          </span>
          <span className="ka-inbox-text">
            <b>{Z.czekaNaDecyzje(karty.length)}</b>
          </span>
          <span className="ka-inbox-go">{jedna ? napisLinijki(jedna) : rozwiniete ? <CaretUp size={14} /> : <CaretDown size={14} />}</span>
        </button>
      )}
      {!jedna && rozwiniete && (
        <ul>
          {lista.map((p) => (
            <li key={p.karty[0]}>
              <button type="button" className="ka-inbox-row" aria-expanded={otwarta(p)} onClick={() => pokaz(p)}>
                <span className="ka-inbox-st" />
                <span className="ka-inbox-text">
                  <b>{wszystkie.get(p.karty[0])?.co}</b>
                  {p.rozmowa && <small>{rozmowy.find((r) => r.id === p.rozmowa)?.tytul}</small>}
                </span>
                <span className="ka-inbox-go">{napisLinijki(p)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {otwarte.map((id) => (
        <KartaSzkicu key={id} id={id} />
      ))}
    </section>
  );
}
