/* Dyktowanie w polu wiadomości: mikrofon → nagranie → tekst przepisany na tym komputerze (mowa_api.py).
   Stan każdego pola żyje poza Reactem: gdy człowiek przejdzie do innej rozmowy, nagranie kończy się samo, a tekst trafia
   do pola, w którym zaczął mówić. Logika bez Reacta (formaty, czas, błędy mikrofonu) jest w dyktowanieLogika.ts. */
import { useCallback, useEffect, useRef, useSyncExternalStore, type MouseEvent } from 'react';
import { apiAi, wAplikacji } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { pilotAktywny } from '../onboarding/telefon';
import { mostZgod } from '../onboarding/zgodyMaca';
import { jezyk, T } from '../i18n';
import { ArrowUp, Check, CircleNotch, X } from '../ui/ikony';
import { bladMikrofonu, czasNagrania, jestDzwiek, MAX_SEKUND, mikrofony, napisCzasu, napisPrzepisywania, nazwaNagrania, poziom, typNagrania, type Mikrofony } from './dyktowanieLogika';

const D = T.aplikacja.dyktowanie;

/** Ile słupków głośności widać na pasku nagrywania. */
const SLUPKI = 96;
/** Po tylu sekundach bez żadnego dźwięku mówimy, który mikrofon milczy. */
const CISZA_S = 6;
/** Tak długiego nagrania nie wyrzucamy, nawet gdy nie wyszło z niego żadne słowo. */
const DLUGIE_S = 5;
const KLUCZ_MIKROFONU = 'ok-mikrofon';

/** Co zrobić z tekstem po nagraniu: wstawić do pola czy od razu wysłać Kamilowi. */
export type Zamiar = 'wstaw' | 'wyslij';
export type FazaDyktowania = 'nic' | 'nagrywa' | 'przepisuje';
type Nagranie = { blob: Blob; sekundy: number; kiedy: Date };
type Stan = {
  faza: FazaDyktowania;
  napis: string;
  blad: string | null;
  /** Zwykła wiadomość, nie błąd: dlaczego nagranie skończyło się samo albo gdzie czeka. */
  uwaga: string | null;
  /** Nagranie, z którego nie ma jeszcze tekstu: można je przepisać drugi raz albo dać Kamilowi jako plik. */
  nagranie: Nagranie | null;
  /** Mikrofon od początku nagrania nie oddał żadnego dźwięku. */
  cisza: Mikrofony | null;
};
/** Co przyszło do pola, którego nie ma już na ekranie. */
export type WynikPoza = { tekst: string; zamiar: Zamiar } | { nieUdalo: true };

/** Dyktowanie działa w aplikacji na komputerze (rozpoznawanie mowy jest lokalne), nie na serwerze zespołu i nie w pilocie. */
export const dyktowanieDostepne = () => wAplikacji() && !pilotAktywny() && typeof window !== 'undefined' && typeof MediaRecorder !== 'undefined' && !!navigator.mediaDevices?.getUserMedia;

/** Klucz pola w formularzu. Formularz po zamknięciu nie wraca z wpisanym tekstem, więc nagranie znika razem z nim. */
export const POLE_FORMULARZA = 'formularz:';
const wFormularzu = (klucz: string) => klucz.startsWith(POLE_FORMULARZA);

/** Kliknięcie myszą w mikrofon albo w pasek zostawia kursor w polu: tam wejdzie tekst. */
export const bezZabieraniaFokusu = (e: MouseEvent) => e.preventDefault();

/* ---------- stan pól ---------- */

const PUSTY: Stan = { faza: 'nic', napis: D.przepisuje, blad: null, uwaga: null, nagranie: null, cisza: null };
const STANY = new Map<string, Stan>();
const sluchacze = new Set<() => void>();
const obserwuj = (f: () => void) => {
  sluchacze.add(f);
  return () => void sluchacze.delete(f);
};
const stan = (klucz: string) => STANY.get(klucz) ?? PUSTY;
function ustaw(klucz: string, zmiana: Partial<Stan>) {
  STANY.set(klucz, { ...stan(klucz), ...zmiana });
  for (const f of sluchacze) f();
}

/** Słupki i czas zmieniają się kilkanaście razy na sekundę, więc rysuje je tylko pasek, a nie całe pole. */
type NaZywo = { sekundy: number; poziomy: number[] };
const CISZA: NaZywo = { sekundy: 0, poziomy: Array<number>(SLUPKI).fill(0) };
let naZywo = CISZA;
const sluchaczeNaZywo = new Set<() => void>();
const obserwujNaZywo = (f: () => void) => {
  sluchaczeNaZywo.add(f);
  return () => void sluchaczeNaZywo.delete(f);
};
function ustawNaZywo(z: Partial<NaZywo>) {
  naZywo = { ...naZywo, ...z };
  for (const f of sluchaczeNaZywo) f();
}

/** Pola, które są teraz na ekranie. */
const ODBIORCY = new Map<string, (tekst: string, zamiar: Zamiar) => void>();
let poza: ((klucz: string, w: WynikPoza) => void) | null = null;
/** Kto dostaje tekst, gdy człowiek zdążył przejść gdzie indziej (aplikacja: szkic rozmowy i krótka wiadomość). */
export function naDyktowaniePoza(f: (klucz: string, w: WynikPoza) => void) {
  poza = f;
  return () => {
    if (poza === f) poza = null;
  };
}

/* ---------- przepisywanie ---------- */

const PRACE = new Map<string, number>();
let numer = 0;

async function przepisz(klucz: string, nagranie: Nagranie, co: Zamiar, uwaga: string | null = null) {
  const praca = ++numer;
  PRACE.set(klucz, praca);
  const moja = () => PRACE.get(klucz) === praca;
  ustaw(klucz, { ...PUSTY, faza: 'przepisuje', nagranie });
  // Pierwszy raz model mowy dopiero się pobiera: co sekundę pokazujemy postęp.
  const postep = window.setInterval(() => {
    apiAi.mowa().then(
      (s) => moja() && ustaw(klucz, { napis: napisPrzepisywania(s, !wFormularzu(klucz)) }),
      () => {},
    );
  }, 1000);
  try {
    const tekst = (await apiAi.przepisz(nagranie.blob, jezyk)).tekst.trim();
    if (!moja()) return;
    PRACE.delete(klucz);
    ustaw(klucz, { ...PUSTY, ...(tekst ? { uwaga } : { blad: D.nicNieSlychac, nagranie: nagranie.sekundy >= DLUGIE_S ? nagranie : null }) });
    if (!tekst) return;
    const pole = ODBIORCY.get(klucz);
    if (pole) pole(tekst, co);
    else poza?.(klucz, { tekst, zamiar: co });
  } catch (e) {
    if (!moja()) return;
    PRACE.delete(klucz);
    ustaw(klucz, { ...PUSTY, blad: trescBledu(e, D.nieUdalo), nagranie });
    if (!ODBIORCY.has(klucz)) poza?.(klucz, { nieUdalo: true });
  } finally {
    clearInterval(postep);
  }
}

/** Człowiek nie chce czekać (np. pierwsze pobieranie trwa): pole jest znów wolne, a nagranie zostaje przy nim. */
function przerwij(klucz: string) {
  const { faza, nagranie } = stan(klucz);
  if (faza !== 'przepisuje') return;
  PRACE.delete(klucz);
  ustaw(klucz, { ...PUSTY, nagranie, uwaga: D.przerwane });
}

/* ---------- nagrywanie: mikrofon jest jeden, więc nagranie też ---------- */

type Trwa = { klucz: string; strumien: MediaStream; rekorder: MediaRecorder; audio?: AudioContext; zegary: number[]; zamiar: Zamiar | 'anuluj' | null; uwaga: string | null };
let trwa: Trwa | null = null;
let rusza = false;

// Mikrofon, analizator i zegary gasną od razu po końcu nagrania (kropka „mikrofon w użyciu” znika).
function zwolnij(t: Trwa) {
  t.zegary.forEach((z) => clearInterval(z));
  t.zegary = [];
  t.strumien.getTracks().forEach((s) => s.stop());
  void t.audio?.close().catch(() => {});
  t.audio = undefined;
  if (trwa === t) trwa = null;
}

function zakoncz(klucz: string, co: Zamiar | 'anuluj', uwaga: string | null = null) {
  const t = trwa;
  if (!t || t.klucz !== klucz) return;
  t.zamiar = co;
  t.uwaga = uwaga;
  ustaw(klucz, co === 'anuluj' ? PUSTY : { ...PUSTY, faza: 'przepisuje' });
  if (t.rekorder.state !== 'inactive') t.rekorder.stop();
  zwolnij(t);
}

const zapamietanyMikrofon = () => {
  try {
    return localStorage.getItem(KLUCZ_MIKROFONU);
  } catch {
    return null;
  }
};

async function zacznij(klucz: string) {
  if (rusza || stan(klucz).faza !== 'nic') return;
  if (trwa) zakoncz(trwa.klucz, 'wstaw'); // mikrofon jest jeden: to, co powiedziane w innym polu, trafia do tamtego
  rusza = true; // blokuje drugi start, zanim system odda mikrofon
  ustaw(klucz, PUSTY);
  let strumien: MediaStream | undefined;
  try {
    const id = zapamietanyMikrofon();
    // Zapamiętany mikrofon bywa odłączony: wtedy system daje swój domyślny.
    strumien = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, ...(id ? { deviceId: { ideal: id } } : {}) },
    });
    if (!ODBIORCY.has(klucz)) return strumien.getTracks().forEach((s) => s.stop());
    nagrywaj(klucz, strumien);
  } catch (e) {
    strumien?.getTracks().forEach((s) => s.stop());
    const blad = bladMikrofonu(e);
    // Aplikacja z obrazu dysku: lista w Ustawieniach nic nie da, najpierw folder Aplikacje.
    const przenies = blad === D.brakZgody && (await mostZgod()?.stan().catch(() => null))?.przenies;
    ustaw(klucz, { ...PUSTY, blad: przenies ? T.dostepMaca.przenies : blad });
  } finally {
    rusza = false;
  }
}

function nagrywaj(klucz: string, strumien: MediaStream) {
  // Model mowy ładuje się, gdy człowiek mówi: po nagraniu tekst jest szybciej.
  void apiAi.przygotujMowe().catch(() => {});
  const typ = typNagrania((t) => MediaRecorder.isTypeSupported(t));
  const rekorder = new MediaRecorder(strumien, { ...(typ ? { mimeType: typ } : {}), audioBitsPerSecond: 32000 });
  const t: Trwa = { klucz, strumien, rekorder, zegary: [], zamiar: null, uwaga: null };
  const kawalki: Blob[] = [];
  const kiedy = new Date();
  const start = performance.now();
  const sekundy = () => (performance.now() - start) / 1000;
  rekorder.ondataavailable = (e) => {
    if (e.data.size) kawalki.push(e.data);
  };
  rekorder.onstop = () => {
    const dlugosc = sekundy();
    zwolnij(t);
    if (t.zamiar === 'anuluj') return;
    const blob = new Blob(kawalki, { type: rekorder.mimeType || typ || 'audio/webm' });
    if (blob.size < 800 || dlugosc < 0.4) return ustaw(klucz, { ...PUSTY, blad: D.nicNieSlychac });
    // Bez naszej prośby nagranie kończy się tylko wtedy, gdy mikrofon zniknął (np. słuchawki wróciły do etui).
    void przepisz(klucz, { blob, sekundy: dlugosc, kiedy }, t.zamiar ?? 'wstaw', t.zamiar ? t.uwaga : D.rozlaczony);
  };

  // Słupki głośności: człowiek widzi, że mikrofon go słyszy.
  let slychac = false;
  try {
    const audio = new AudioContext();
    const analizator = audio.createAnalyser();
    analizator.fftSize = 1024;
    audio.createMediaStreamSource(strumien).connect(analizator);
    const probki = new Uint8Array(analizator.fftSize);
    t.audio = audio;
    // Zegar zamiast klatek animacji: słupki idą dalej także wtedy, gdy okno jest w tle.
    t.zegary.push(
      window.setInterval(() => {
        analizator.getByteTimeDomainData(probki);
        const p = poziom(probki);
        ustawNaZywo({ poziomy: [...naZywo.poziomy.slice(1), p] });
        if (slychac || audio.state !== 'running') return;
        if (jestDzwiek(p)) {
          slychac = true;
          if (stan(klucz).cisza) ustaw(klucz, { cisza: null });
        } else if (sekundy() >= CISZA_S && !stan(klucz).cisza) {
          const slad = strumien.getAudioTracks()[0]?.label ?? '';
          ustaw(klucz, { cisza: mikrofony([], slad) });
          navigator.mediaDevices.enumerateDevices().then(
            (l) => trwa === t && !slychac && ustaw(klucz, { cisza: mikrofony(l, slad) }),
            () => {},
          );
        }
      }, 70),
    );
  } catch {
    /* bez słupków nagrywanie i tak działa */
  }
  t.zegary.push(
    window.setInterval(() => {
      const s = sekundy();
      ustawNaZywo({ sekundy: s });
      if (s >= MAX_SEKUND) zakoncz(klucz, 'wstaw', D.limit);
    }, 250),
  );

  ustawNaZywo(CISZA);
  trwa = t;
  try {
    rekorder.start(1000);
  } catch (e) {
    zwolnij(t);
    throw e;
  }
  ustaw(klucz, { ...PUSTY, faza: 'nagrywa' });
}

/** Inny mikrofon zamiast tego, który milczy. W nagraniu i tak nic nie ma, więc zaczyna się od nowa. */
function zmienMikrofon(klucz: string, id: string) {
  try {
    localStorage.setItem(KLUCZ_MIKROFONU, id);
  } catch {
    return;
  }
  zakoncz(klucz, 'anuluj');
  void zacznij(klucz);
}

/* ---------- React ---------- */

export function useDyktowanie(klucz: string, onGotowe: (tekst: string, zamiar: Zamiar) => void) {
  const s = useSyncExternalStore(obserwuj, () => stan(klucz));
  const gotowe = useRef(onGotowe);
  gotowe.current = onGotowe;
  useEffect(() => {
    const f = (tekst: string, zamiar: Zamiar) => gotowe.current(tekst, zamiar);
    ODBIORCY.set(klucz, f);
    return () => {
      if (ODBIORCY.get(klucz) === f) ODBIORCY.delete(klucz);
      // Wyjście z rozmowy w trakcie mówienia: mikrofon gaśnie, a to, co już powiedziane, czeka w jej polu.
      if (!wFormularzu(klucz)) return zakoncz(klucz, 'wstaw');
      zakoncz(klucz, 'anuluj');
      PRACE.delete(klucz);
      STANY.delete(klucz);
    };
  }, [klucz]);
  useEffect(() => {
    if (s.faza !== 'nagrywa') return;
    const f = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      e.stopPropagation();
      zakoncz(klucz, 'anuluj');
    };
    window.addEventListener('keydown', f, true);
    return () => window.removeEventListener('keydown', f, true);
  }, [klucz, s.faza]);
  return {
    ...s,
    zacznij: useCallback(() => zacznij(klucz), [klucz]),
    zakoncz: useCallback((co: Zamiar | 'anuluj') => zakoncz(klucz, co), [klucz]),
    przerwij: useCallback(() => przerwij(klucz), [klucz]),
    ponow: useCallback(() => {
      const { faza, nagranie } = stan(klucz);
      if (faza === 'nic' && nagranie) void przepisz(klucz, nagranie, 'wstaw');
    }, [klucz]),
    zmienMikrofon: useCallback((id: string) => zmienMikrofon(klucz, id), [klucz]),
    zamknij: useCallback(() => ustaw(klucz, PUSTY), [klucz]),
  };
}
type Dyktowanie = ReturnType<typeof useDyktowanie>;

/** Przycisk zapisu formularza czeka, aż podyktowany tekst wejdzie do pola: inaczej zapisałby się bez niego. */
export const useTrwaDyktowanie = () => useSyncExternalStore(obserwuj, () => [...STANY].some(([klucz, s]) => wFormularzu(klucz) && s.faza !== 'nic'));

const Zamknij = ({ onClick }: { onClick: () => void }) => (
  <button type="button" className="ka-dykt-zamknij" onClick={onClick} aria-label={T.wspolne.zamknij}>
    <X size={14} />
  </button>
);

/** Ustawienia systemu otwiera tylko aplikacja na Macu; w przeglądarce zostaje opis drogi w treści błędu. */
type Most = { mikrofon?: { ustawienia: (co: 'zgoda' | 'wejscie') => void } };
const ustawieniaMikrofonu = () => (window as unknown as { openkamil?: Most }).openkamil?.mikrofon?.ustawienia;

/** Nad paskiem: co poszło nie tak i co dalej. Nagranie, z którego nie ma tekstu, zostaje do użycia. */
export function UwagaDyktowania({ d, onPlik }: { d: Dyktowanie; onPlik?: (f: File) => void }) {
  if (d.faza === 'nagrywa' && d.cisza) {
    const { teraz, inne } = d.cisza;
    return (
      <div className="ka-dykt-uwaga" role="status">
        <span>{inne.length ? D.cisza(teraz) : D.ciszaJeden(teraz)}</span>
        {inne.length > 0 && (
          <span className="ka-dykt-droga">
            {inne.map((m) => (
              <button key={m.id} type="button" className="ka-pill is-ghost is-sm" onClick={() => d.zmienMikrofon(m.id)}>
                {m.nazwa}
              </button>
            ))}
          </span>
        )}
      </div>
    );
  }
  if (d.faza !== 'nic' || !(d.blad || d.uwaga)) return null;
  const { nagranie } = d;
  const ustawienia = d.blad === D.brakZgody ? ('zgoda' as const) : d.blad === D.brakMikrofonu ? ('wejscie' as const) : null;
  const otworz = ustawienia && ustawieniaMikrofonu();
  return (
    <div className={`ka-dykt-uwaga${d.blad ? ' is-blad' : ''}`} role={d.blad ? 'alert' : 'status'}>
      <span>{d.blad ?? d.uwaga}</span>
      <Zamknij onClick={d.zamknij} />
      {nagranie && (
        <span className="ka-dykt-droga">
          <button type="button" className="ka-pill is-ghost is-sm" onClick={d.ponow}>
            {D.przepiszPonownie(czasNagrania(nagranie.sekundy))}
          </button>
          {onPlik && (
            <button
              type="button"
              className="ka-pill is-ghost is-sm"
              title={D.dolaczNagranieOpis}
              onClick={() => {
                onPlik(new File([nagranie.blob], nazwaNagrania(nagranie.blob.type, nagranie.kiedy), { type: nagranie.blob.type }));
                d.zamknij();
              }}
            >
              {D.dolaczNagranie}
            </button>
          )}
        </span>
      )}
      {otworz && (
        <span className="ka-dykt-droga">
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => otworz(ustawienia)}>
            {D.otworzUstawienia}
          </button>
        </span>
      )}
    </div>
  );
}

function Fala() {
  const { sekundy, poziomy } = useSyncExternalStore(obserwujNaZywo, () => naZywo);
  return (
    <>
      <div className="ka-dykt-fala" aria-hidden="true">
        {poziomy.map((p, i) => (
          <span key={i} style={{ transform: `scaleY(${Math.max(0.08, p)})` }} />
        ))}
      </div>
      <span className="ka-dykt-czas" aria-live="off">
        {napisCzasu(sekundy)}
      </span>
    </>
  );
}

/** Pasek w miejscu narzędzi pola: ✕ anuluj, słupki, czas, ✓ wstaw, strzałka wysyła od razu. */
export function PasekDyktowania({ d, bezWysylania }: { d: Dyktowanie; bezWysylania?: boolean }) {
  if (d.faza === 'nic') return null;
  const nagrywa = d.faza === 'nagrywa';
  const anuluj = nagrywa ? D.anuluj : D.nieCzekaj;
  return (
    <div className="ka-dykt" role="group" onMouseDown={bezZabieraniaFokusu} aria-label={nagrywa ? D.nagrywanie : d.napis}>
      <button type="button" className="ka-cbtn" onClick={() => (nagrywa ? d.zakoncz('anuluj') : d.przerwij())} aria-label={anuluj} title={anuluj}>
        <X size={17} />
      </button>
      {nagrywa ? (
        <>
          <Fala />
          <button type="button" className="ka-cbtn" onClick={() => d.zakoncz('wstaw')} aria-label={D.wstaw} title={D.wstaw}>
            <Check size={18} />
          </button>
          {!bezWysylania && (
            <button type="button" className="ka-csend" onClick={() => d.zakoncz('wyslij')} aria-label={D.wyslij} title={D.wyslij}>
              <ArrowUp size={18} weight="bold" />
            </button>
          )}
        </>
      ) : (
        <span className="ka-dykt-napis" role="status">
          <CircleNotch size={15} className="ka-spin" aria-hidden="true" />
          {d.napis}
        </span>
      )}
    </div>
  );
}
