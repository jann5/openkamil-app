/* Mail, potem kod z maila. Ta sama droga w oknie na komputerze i na telefonie, różni się tylko tym, kto pyta konto. */
import { useEffect, useState } from 'react';
import { jezyk } from '../i18n';
import { apiAi } from '../onboarding/apiAi';
import { wejdzKodemZMaila, wyslijKod } from '../onboarding/kontoUrzadzenia';
import { bladLogowania, toUrzadzenie } from './dane';
import { EkranKodu, EkranMaila, type MailZAi } from './Logowanie';
import { zostawione } from './poZmianieJezyka';
import type { BladLogowania } from './typy';

export type DrogaKonta = { wyslij: (mail: string) => Promise<{ nowy_za_s: number }>; wejdz: (kod: string) => Promise<unknown> };

/** Okno na komputerze: sesję konta trzyma Kamil, nie strona. */
export const drogaOkna: DrogaKonta = {
  wyslij: (mail) => apiAi.urzadzenia.kodKonta(mail, jezyk),
  wejdz: (kod) => apiAi.urzadzenia.wejscie(kod, jezyk),
};

export function drogaPrzegladarki(): DrogaKonta {
  let proba = '';
  return {
    wyslij: async (mail) => {
      const w = await wyslijKod(mail);
      proba = w.proba;
      return w;
    },
    wejdz: (kod) => {
      const { nazwa, rodzaj } = toUrzadzenie();
      return wejdzKodemZMaila(proba, kod, nazwa, rodzaj);
    },
  };
}

export default function LogowanieKonta({ droga, telefon, zTeams, pierwszy, zAi, intro, onGotowe, onPozniej, onTutaj, onWstecz }: { droga: DrogaKonta; telefon?: boolean; /** Podpowiedź dla osoby, która ma już Kamila w Teams. */ zTeams?: boolean; pierwszy?: boolean; zAi?: MailZAi | null; intro?: string; onGotowe: () => void; /** Tylko pierwszy start: wyjście na wypadek awarii. */ onPozniej?: () => void; /** Okno innego komputera: droga do własnych rozmów. */ onTutaj?: () => void; onWstecz?: () => void }) {
  const [mail, setMail] = useState(zostawione?.mail || zAi?.mail || '');
  const [krok, setKrok] = useState<'mail' | 'kod'>('mail');
  const [pracuje, setPracuje] = useState(false);
  const [blad, setBlad] = useState<BladLogowania | null>(null);
  const [nowyZa, setNowyZa] = useState(0);
  /** Każdy nowy kod zaczyna od pustego pola. */
  const [ktory, setKtory] = useState(0);
  useEffect(() => {
    if (nowyZa <= 0) return;
    const t = window.setTimeout(() => setNowyZa(nowyZa - 1), 1000);
    return () => clearTimeout(t);
  }, [nowyZa]);

  const wyslij = async (na: string) => {
    if (pracuje) return;
    setPracuje(true);
    setBlad(null);
    setMail(na);
    try {
      const w = await droga.wyslij(na);
      setNowyZa(w.nowy_za_s);
      setKtory((n) => n + 1);
      setKrok('kod');
    } catch (e) {
      setBlad(bladLogowania(e, 'mail'));
    }
    setPracuje(false);
  };
  const wejdz = async (kod: string) => {
    if (pracuje) return;
    setPracuje(true);
    setBlad(null);
    try {
      await droga.wejdz(kod);
      onGotowe();
    } catch (e) {
      setBlad(bladLogowania(e, 'kod'));
    }
    setPracuje(false);
  };

  if (krok === 'mail') return <EkranMaila poczatkowy={mail} zAi={zAi} pierwszy={pierwszy} intro={intro} wysyla={pracuje} blad={blad} telefon={telefon} zTeams={zTeams} onWyslij={(m) => void wyslij(m)} onPozniej={onPozniej} onTutaj={onTutaj} onWstecz={onWstecz} />;
  return (
    <EkranKodu
      key={ktory}
      mail={mail}
      sprawdza={pracuje}
      blad={blad}
      nowyZa={nowyZa}
      wyslane={ktory}
      onKod={(k) => void wejdz(k)}
      onNowy={() => void wyslij(mail)}
      onInnyMail={() => (setBlad(null), setKrok('mail'))}
      onPozniej={onPozniej}
      onTutaj={onTutaj}
    />
  );
}
