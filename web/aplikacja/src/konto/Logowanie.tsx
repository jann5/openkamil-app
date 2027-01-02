/*
 * Logowanie do konta: mail i kod z maila. Ten sam ekran zakłada konto i loguje, hasła nie ma.
 * Gdy konto ma już Kamila, sam mail go nie otwiera: dalej jest ProsbaODostep.tsx.
 */
import { useContext, useState, type FormEvent, type ReactNode } from 'react';
import { JEZYKI, NAZWY_JEZYKOW, T, jezyk, zmienJezyk, type Jezyk } from '../i18n';
import { Spinner } from '../onboarding/PolaczKonto';
import Rama from '../onboarding/Rama';
import { NadAplikacja } from '../onboarding/ramaKontekst';
import { Desktop } from '../ui/ikony';
import { zostawNaPotem } from './poZmianieJezyka';
import PoleKodu from './PoleKodu';
import { kawalki } from './warunki';
import { czystyKod, wyjscieZLogowania, ZNAKI_KODU, type BladLogowania } from './typy';
import './konto.css';

/** Mail z konta AI i nazwa tego AI, np. „Claude”. */
export type MailZAi = { mail: string; ai: string };

const Blad = ({ children, id }: { children: ReactNode; id?: string }) => (
  <p role="alert" className="ok-err" id={id}>
    {children}
  </p>
);

/** Zamiast osobnego ekranu z pytaniem o język: okno zna język systemu, a tu można go zmienić. */
export const WyborJezyka = ({ onZmien }: { onZmien: (j: Jezyk) => void }) => (
  <span className="kn-jezyk" role="group" aria-label={T.kontoKamila.jezyk}>
    {JEZYKI.map((j) => (
      <button key={j} type="button" lang={j} aria-pressed={j === jezyk} onClick={() => onZmien(j)}>
        {NAZWY_JEZYKOW[j]}
      </button>
    ))}
  </span>
);

/** `onTutaj`: wyjście do rozmów tego komputera, zawsze na ekranie. `onPozniej`: tylko gdy logowanie nie działa. */
export function EkranMaila({ poczatkowy = '', zAi, pierwszy, intro, wysyla, blad, telefon, zTeams, onWyslij, onPozniej, onTutaj, onWstecz }: { poczatkowy?: string; /** Mail podpowiedziany przez połączone konto AI. */ zAi?: MailZAi | null; /** Pierwsze uruchomienie: język był do wyboru na ekranie przed tym. */ pierwszy?: boolean; intro?: string; wysyla?: boolean; blad?: BladLogowania | null; telefon?: boolean; zTeams?: boolean; onWyslij: (mail: string) => void; onPozniej?: () => void; onTutaj?: () => void; onWstecz?: () => void }) {
  const M = T.kontoKamila.mail;
  const [mail, setMail] = useState(poczatkowy);
  // Nasza awaria nie może zatrzymać pierwszego uruchomienia. Literówkę w adresie człowiek poprawi sam.
  const wyjscie = wyjscieZLogowania({ tutaj: !!onTutaj, pozniej: !!onPozniej }, blad);
  const nad = useContext(NadAplikacja) !== null;
  // Zmiana języka wczytuje okno od nowa, więc otwarte logowanie i wpisany mail czekają na drugą stronę.
  const naJezyk = (j: Jezyk) => {
    if (j !== jezyk) zostawNaPotem({ mail, nad });
    zmienJezyk(j);
  };
  const wyslij = (e: FormEvent) => {
    e.preventDefault();
    if (!wysyla && mail.trim()) onWyslij(mail.trim());
  };
  return (
    <Rama ekran="konto/mail" tytul={pierwszy ? T.kontoKamila.start.tytul : M.tytul} intro={intro ?? (pierwszy ? T.kontoKamila.start.intro : M.intro)} rog={pierwszy ? undefined : <WyborJezyka onZmien={naJezyk} />} wstecz={onWstecz} komputer auto>
      <form className="ok-form" onSubmit={wyslij} noValidate>
        <label className="ok-field">
          {zAi && mail.trim() === zAi.mail ? M.poleZ(zAi.ai) : M.pole}
          <input
            type="email"
            inputMode="email"
            autoComplete="email"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={254}
            placeholder={M.przyklad}
            value={mail}
            aria-invalid={blad?.kod === 'zly' || undefined}
            aria-describedby={blad ? 'kn-blad' : undefined}
            onChange={(e) => setMail(e.target.value)}
          />
        </label>
        {blad && <Blad id="kn-blad">{blad.tekst}</Blad>}
        {wyjscie === 'pozniej' && <p className="ok-sr-drobne">{T.kontoKamila.bledy.pozniejOpis}</p>}
        <div className="ok-actions">
          {wyjscie && (
            <button type="button" className="ok-later" onClick={wyjscie === 'tutaj' ? onTutaj : onPozniej}>
              {wyjscie === 'tutaj' ? T.kontoKamila.gdzie.tenKomputer : T.kontoKamila.bledy.pozniej}
            </button>
          )}
          <button type="submit" className="ok-save" disabled={wysyla || !mail.trim()}>
            {wysyla ? M.wysylam : M.wyslij}
          </button>
        </div>
        <p className="ok-sr-drobne">
          {kawalki(M.warunki).map((k) =>
            k.adres ? (
              <a key={k.adres} className="ok-link" href={k.adres} target="_blank" rel="noopener noreferrer">
                {k.tekst}
              </a>
            ) : (
              k.tekst
            ),
          )}
        </p>
        {zTeams && <p className="ok-sr-drobne">{M.zTeams}</p>}
      </form>
      {telefon && (
        <aside className="kn-wskazowka">
          <span aria-hidden="true">
            <Desktop size={20} />
          </span>
          <p>
            <b>{M.telefonTytul}</b> {M.telefonOpis}
          </p>
        </aside>
      )}
    </Rama>
  );
}

export function EkranKodu({ mail, poczatkowy = '', sprawdza, blad, nowyZa, wyslane = 1, onKod, onNowy, onInnyMail, onPozniej, onTutaj }: { mail: string; poczatkowy?: string; sprawdza?: boolean; blad?: BladLogowania | null; nowyZa: number; /** Ile kodów już poszło. */ wyslane?: number; onKod: (kod: string) => void; onNowy: () => void; onInnyMail: () => void; onPozniej?: () => void; onTutaj?: () => void }) {
  const K = T.kontoKamila.kod;
  const [kod, setKod] = useState(poczatkowy);
  // Ten kod już nie zadziała, więc zamiast poprawiania liter jest jeden przycisk.
  const martwy = blad?.kod === 'wygasl' || blad?.kod === 'proby';
  const wyjscie = wyjscieZLogowania({ tutaj: !!onTutaj, pozniej: !!onPozniej }, blad, wyslane, nowyZa);
  const zmien = (k: string) => {
    setKod(k);
    if (k.length === ZNAKI_KODU && k !== kod) onKod(k);
  };
  return (
    <Rama ekran="konto/kod" tytul={K.tytul} intro={K.intro(mail)} wstecz={onInnyMail} komputer auto>
      <PoleKodu ile={ZNAKI_KODU} etykieta={K.pole} czysc={czystyKod} kod={martwy ? '' : kod} onKod={zmien} blad={martwy || blad?.kod === 'zly'} nieczynne={martwy || sprawdza} />
      {blad && <Blad>{blad.tekst}</Blad>}
      {sprawdza && (
        <p role="status" className="ok-sr-czekam">
          <Spinner /> {K.sprawdzam}
        </p>
      )}
      {martwy ? (
        <div className="ok-actions">
          <button type="button" className="ok-later" onClick={onInnyMail}>
            {K.innyMail}
          </button>
          <button type="button" className="ok-save" onClick={onNowy}>
            {K.nowy}
          </button>
        </div>
      ) : (
        <div className="kn-pod-kodem">
          <p>{K.spam}</p>
          <button type="button" className="ok-link" onClick={onInnyMail}>
            {K.innyMail}
          </button>
          {nowyZa > 0 ? (
            <span className="kn-licznik">{K.nowyZa(nowyZa)}</span>
          ) : (
            <button type="button" className="ok-link" onClick={onNowy}>
              {K.nowy}
            </button>
          )}
        </div>
      )}
      {wyjscie === 'tutaj' && (
        <button type="button" className="ok-link" onClick={onTutaj}>
          {T.kontoKamila.gdzie.tenKomputer}
        </button>
      )}
      {wyjscie === 'pozniej' && !sprawdza && (
        <p className="ok-sr-drobne">
          {T.kontoKamila.bledy.pozniejOpis}{' '}
          <button type="button" className="ok-link" onClick={onPozniej}>
            {T.kontoKamila.bledy.pozniej}
          </button>
        </p>
      )}
    </Rama>
  );
}
