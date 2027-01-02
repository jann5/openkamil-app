/*
 * Pierwszy start nowej instalacji: po wyborze AI konto OpenKamil, z mailem wpisanym z konta AI, jeśli je podaje. Kto używał Kamila wcześniej, tego ekranu nie widzi.
 * Nie widzi go też ten, kto przyszedł przyciskiem z Teams: konto OpenKamil służy do telefonu i innych urządzeń, a do pracy
 * w Teams nie jest potrzebne. Zakłada je później w Ustawieniach.
 */
import { useEffect, useState, type ReactNode } from 'react';
import { apiAi } from '../onboarding/apiAi';
import Rama from '../onboarding/Rama';
import WejscieMailem from './WejscieMailem';
import LogowanieKonta, { drogaOkna } from './LogowanieKonta';
import type { MailZAi } from './Logowanie';
import { mailZKontaAi } from '../app/pierwszeKonto';
import { ekranNaStart } from './typy';

const POZNIEJ = 'ok-konto-pozniej';
/** Kamil na tym komputerze odpowiada od razu. Gdy milczy, konto nie może wstrzymać startu. */
const CZEKAJ_MS = 3000;

/** Czy ktoś już tu z Kamilem pracował. Pamięć okna bywa pusta także u niego, na przykład po jej wyczyszczeniu. */
const uzywany = () =>
  Promise.all([apiAi.wybrane().catch(() => null), apiAi.spisRozmow('', 1, '', '0').catch(() => null)]).then(([w, r]) => !!w || !!r?.rozmowy.length);

/** Podpowiedź maila nie może wstrzymać ekranu: gdy Kamil milczy, pole jest puste. */
const CZEKAJ_NA_MAIL_MS = 1500;
function KontoPoAi({ onGotowe, onPozniej, onWstecz }: { onGotowe: () => void; onPozniej: () => void; onWstecz?: () => void }) {
  const [zAi, setZAi] = useState<MailZAi | null | undefined>(undefined);
  useEffect(() => {
    const daj = (m: MailZAi | null) => setZAi((byl) => (byl === undefined ? m : byl));
    const t = window.setTimeout(() => daj(null), CZEKAJ_NA_MAIL_MS);
    apiAi.konta().then(
      (k) => {
        const m = mailZKontaAi(k);
        daj(m && { mail: m.mail, ai: m.konto.nazwa });
      },
      () => daj(null),
    );
    return () => clearTimeout(t);
  }, []);
  if (zAi === undefined) return <Rama ekran="konto/czekam" tytul="" pusta komputer auto />;
  return <LogowanieKonta droga={drogaOkna} pierwszy zAi={zAi} zTeams onGotowe={onGotowe} onPozniej={onPozniej} onWstecz={onWstecz} />;
}

/** Następne uruchomienie też nie zapyta o konto. */
export const kontoPozniej = () => localStorage.setItem(POZNIEJ, '1');

/**
 * Ekran, który ma stać zamiast kreatora, albo null, gdy konto jest już załatwione lub nowe łączenie wyłączone.
 * `zTeams`: aplikację otworzył przycisk Kamila z Teams, więc ekran ustępuje pytaniu „Połączyć z Teams?”.
 * `stan`: konto jest krokiem tego startu, już istnieje albo go tu nie ma (odłożone, niedostępne).
 * `wTrakcie`: okno zamknięto w połowie startu, więc połączone już AI nie znaczy, że ktoś tu wcześniej pracował.
 */
export function useKontoNaStart(nowaInstalacja: boolean, zTeams: boolean, wTrakcie: boolean, onWstecz?: () => void): { ekran: ReactNode; sprawdza: boolean; stan: 'krok' | 'jest' | 'brak'; odloz: () => void } {
  const [co, setCo] = useState<'sprawdza' | 'pyta' | 'gdzie' | 'nic'>(() => (nowaInstalacja && !localStorage.getItem(POZNIEJ) ? 'sprawdza' : 'nic'));
  const [stan, setStan] = useState<'krok' | 'jest' | 'brak'>('brak');
  useEffect(() => {
    if (co !== 'sprawdza') return;
    let minelo = false; // start poszedł dalej bez konta: późna odpowiedź nie może go dopisać do drogi
    const t = window.setTimeout(() => {
      minelo = true;
      setCo('nic');
    }, CZEKAJ_MS);
    Promise.all([apiAi.urzadzenia.stan(), uzywany()]).then(
      ([s, u]) => {
        const dalej = ekranNaStart(s.wlaczone ? s : { wlaczone: false }, u && !wTrakcie);
        setStan(!s.wlaczone ? 'brak' : s.konto ? 'jest' : dalej === 'pyta' && !minelo ? 'krok' : 'brak');
        setCo((byl) => (byl !== 'sprawdza' ? byl : dalej));
      },
      () => setCo((byl) => (byl === 'sprawdza' ? 'nic' : byl)),
    );
    return () => clearTimeout(t);
  }, [co]);
  const odloz = () => {
    kontoPozniej();
    setStan('brak');
    setCo('nic');
  };
  const sprawdza = co === 'sprawdza' && !zTeams;
  if (co === 'nic' || zTeams) return { ekran: null, sprawdza, stan, odloz };
  if (co === 'sprawdza') return { sprawdza, stan, odloz, ekran: <Rama ekran="konto/czekam" tytul="" pusta komputer auto /> };
  const gotowe = () => {
    setStan('jest');
    setCo('nic');
  };
  if (co === 'gdzie') return { sprawdza, stan, odloz, ekran: <WejscieMailem okno={{ tylkoGdySa: true, onTen: gotowe }} /> };
  return { sprawdza, stan, odloz, ekran: <KontoPoAi onGotowe={() => setCo('gdzie')} onPozniej={odloz} onWstecz={onWstecz} /> };
}
