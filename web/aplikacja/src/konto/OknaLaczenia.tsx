/*
 * To, co łączenie urządzeń pokazuje samo z siebie: pytanie o nowe urządzenie (w oknie i na zaufanym telefonie), logowanie
 * mailem nad aplikacją i „Dostęp wstrzymany” na telefonie.
 */
import { useMemo, useRef, useState, type ReactNode } from 'react';
import { T } from '../i18n';
import { trescBledu } from '../onboarding/bledyApi';
import { useWarstwa } from '../onboarding/parts';
import Rama from '../onboarding/Rama';
import { NadAplikacja } from '../onboarding/ramaKontekst';
import { pilot, zapomnijParowanie, type StanPilota } from '../onboarding/telefon';
import { toUrzadzenie } from './dane';
import { wOknie } from '../onboarding/apiAi';
import { innyKomputer } from '../onboarding/gdzie';
import { otworzOkno } from '../onboarding/okno';
import { odswiez, pokazLogowanie, pokazProsbe, useLaczenie, useOdpytywanie } from './laczenie';
import LogowanieKonta, { drogaOkna, drogaPrzegladarki } from './LogowanieKonta';
import { OknoProsby } from './ProsbaODostep';
import { PROBY_CYFR, stanOkna, type StanOknaProsby } from './typy';
import { zrodlo } from './zrodlo';

/** `dziala`: okno zawsze, telefon dopiero, gdy komputer powie, że to umie. */
export function OknaLaczenia({ dziala, toast }: { dziala: boolean; toast: (t: string) => void }) {
  useOdpytywanie(dziala);
  const { dane, prosba: wybrana } = useLaczenie();
  const [schowane, setSchowane] = useState<ReadonlySet<string>>(new Set());
  // Raz otwarta prośba zostaje na ekranie do kliknięcia, bo jej koniec (kto wszedł, kto nie) też trzeba zobaczyć.
  const [otwarta, setOtwarta] = useState<{ nr: string; nazwa: string } | null>(null);
  const czeka = dane?.prosby.find((p) => p.nr === wybrana) ?? dane?.prosby.find((p) => (p.stan === 'czeka' || p.stan === 'przerwana') && !schowane.has(p.nr));
  if (!otwarta && czeka) setOtwarta({ nr: czeka.nr, nazwa: czeka.nazwa || T.kontoKamila.nazwy.nowe });
  if (!otwarta) return null;
  return (
    <Prosba
      key={otwarta.nr}
      {...otwarta}
      toast={toast}
      onClose={() => {
        setSchowane(new Set([...schowane, otwarta.nr]));
        pokazProsbe(null);
        setOtwarta(null);
      }}
    />
  );
}

function Prosba({ nr, nazwa, toast, onClose }: { nr: string; nazwa: string; toast: (t: string) => void; onClose: () => void }) {
  const { dane } = useLaczenie();
  const p = dane?.prosby.find((x) => x.nr === nr);
  /** Skutek decyzji podjętej tutaj; bez niej mówi komputer, bo zdecydować mogło inne urządzenie. */
  const [tutaj, setTutaj] = useState<StanOknaProsby | null>(null);
  const [zostalo, setZostalo] = useState<number | undefined>();
  const [blad, setBlad] = useState<string | null>(null);
  const [wylogowane, setWylogowane] = useState(true);
  const N = T.kontoKamila;
  const wpusc = async (cyfry: string) => {
    setBlad(null);
    setTutaj('sprawdza');
    try {
      const w = await zrodlo.wpusc(nr, cyfry);
      setZostalo(w.zostalo);
      if (w.kod === 'pelno') setBlad(N.nowe.pelno);
      setTutaj(w.ok ? 'wpuszczone' : w.kod === 'zle_cyfry' && w.zostalo === 0 ? 'pomylki' : null);
    } catch (e) {
      setTutaj(null);
      setBlad(trescBledu(e, N.ustawienia.nieUdalo));
    }
    void odswiez();
  };
  const nie = async () => {
    setBlad(null);
    try {
      const w = await zrodlo.toNieJa(nr);
      setWylogowane(w?.wylogowane ?? true);
      setTutaj(w ? 'odrzucone' : 'wygasla');
    } catch (e) {
      setBlad(trescBledu(e, N.ustawienia.nieUdalo));
    }
    void odswiez();
  };
  const wszedzie = async () => {
    try {
      await zrodlo.wylogujWszedzie();
      toast(N.ustawienia.wszedzieGotowe);
      onClose();
    } catch (e) {
      setBlad(trescBledu(e, N.ustawienia.nieUdalo));
    }
    void odswiez();
  };
  return <OknoProsby kto={nazwa} stan={tutaj ?? stanOkna(p)} zostaloProb={Math.min(p?.zostalo_prob ?? PROBY_CYFR, zostalo ?? PROBY_CYFR)} blad={blad} wylogowane={wylogowane} onCyfry={(c) => void wpusc(c)} onNie={() => void nie()} onWszedzie={dane?.konto ? () => void wszedzie() : undefined} onClose={onClose} />;
}

/* ---------- pełne ekrany nad aplikacją ---------- */

function Nad({ ciemny, zamknij, children }: { ciemny: boolean; zamknij: (() => void) | null; children: ReactNode }) {
  const ekran = useRef<string | null>(null);
  const nad = useMemo(() => ({ ciemny, zamknij, ekran }), [ciemny, zamknij]);
  useWarstwa();
  return (
    <div className="ok-nad">
      <NadAplikacja.Provider value={nad}>{children}</NadAplikacja.Provider>
    </div>
  );
}
const zamknijLogowanie = () => pokazLogowanie(false);

/** Co zasłania całą aplikację, albo null. */
export function useEkranLaczenia(pilotTeraz: StanPilota | null): 'wstrzymany' | 'logowanie' | null {
  const { logowanie } = useLaczenie();
  return pilotTeraz?.wstrzymany ? 'wstrzymany' : logowanie ? 'logowanie' : null;
}

export function EkranLaczeniaNad({ co, ciemny }: { co: 'wstrzymany' | 'logowanie'; ciemny: boolean }) {
  if (co === 'wstrzymany')
    return (
      <Nad ciemny={ciemny} zamknij={null}>
        <Wstrzymany />
      </Nad>
    );
  return (
    <Nad ciemny={ciemny} zamknij={zamknijLogowanie}>
      <Logowanie />
    </Nad>
  );
}

function Logowanie() {
  const [droga] = useState(() => (wOknie() ? drogaOkna : drogaPrzegladarki()));
  const gotowe = () => {
    if (!zrodlo.okno) return location.reload(); // nowe połączenie powie komputerowi, które to urządzenie na koncie
    void odswiez();
    zamknijLogowanie();
  };
  return <LogowanieKonta droga={droga} telefon={!wOknie() && toUrzadzenie().rodzaj === 'telefon'} onGotowe={gotowe} onWstecz={zamknijLogowanie} />;
}

/** Klucz, rozmowy i niewysłane wiadomości zostają na telefonie; znikają tylko z oczu, dopóki ktoś nie przywróci dostępu. */
function Wstrzymany() {
  const W = T.kontoKamila.wstrzymany;
  const [stan, setStan] = useState<'nic' | 'wysyla' | 'poszlo' | 'blad'>('nic');
  const popros = async () => {
    setStan('wysyla');
    setStan((await pilot.popros().catch(() => false)) ? 'poszlo' : 'blad');
  };
  return (
    <Rama ekran="konto/wstrzymany" tytul={W.tytul} intro={W.opis} komputer auto>
      {stan === 'poszlo' && (
        <p role="status" className="ok-sr-czekam">
          {W.poproszono}
        </p>
      )}
      {stan === 'blad' && (
        <p role="alert" className="ok-err">
          {T.kontoKamila.ustawienia.nieUdalo}
        </p>
      )}
      <div className="ok-actions">
        <button
          type="button"
          className="ok-later"
          onClick={() => {
            if (innyKomputer) return otworzOkno('tutaj');
            if (!window.confirm(T.telefon.pilot.odlaczPytanie)) return;
            zapomnijParowanie();
            location.reload();
          }}
        >
          {innyKomputer ? T.kontoKamila.gdzie.tenKomputer : T.telefon.pilot.odlaczTen}
        </button>
        {stan !== 'poszlo' && (
          <button type="button" className="ok-save" disabled={stan === 'wysyla'} onClick={() => void popros()}>
            {W.popros}
          </button>
        )}
      </div>
    </Rama>
  );
}
