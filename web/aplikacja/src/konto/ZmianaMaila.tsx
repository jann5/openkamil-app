/* Zmiana maila konta: nowy adres, kod z niego i gotowe. Stary mail działa, dopóki kod nie wejdzie, więc okno można zamknąć w każdej chwili. */
import { useState, type FormEvent } from 'react';
import { T } from '../i18n';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { X } from '../ui/ikony';
import { bladZmiany } from './dane';
import PoleKodu from './PoleKodu';
import { czystyKod, ZNAKI_KODU } from './typy';
import './konto.css';

export default function ZmianaMaila({ czeka, onWyslij, onKod, onClose }: { /** Nie ma komputera, który by to potwierdził: nowy mail działa po 7 dniach. */ czeka: boolean; onWyslij: (nowy: string) => Promise<unknown>; /** Udana zmiana zamyka okno. */ onKod: (kod: string) => Promise<unknown>; onClose: () => void }) {
  const M = T.kontoKamila.ustawienia.zmianaMaila;
  const K = T.kontoKamila.kod;
  const [mail, setMail] = useState('');
  const [krok, setKrok] = useState<'mail' | 'kod'>('mail');
  const [kod, setKod] = useState('');
  const [pracuje, setPracuje] = useState(false);
  const [blad, setBlad] = useState<ReturnType<typeof bladZmiany> | null>(null);
  const okno = useOkno(onClose);
  const zrob = async (f: () => Promise<unknown>) => {
    if (pracuje) return;
    setPracuje(true);
    setBlad(null);
    try {
      await f();
    } catch (e) {
      setBlad(bladZmiany(e));
    }
    setPracuje(false);
  };
  const wyslij = () =>
    zrob(async () => {
      await onWyslij(mail.trim());
      setKod('');
      setKrok('kod');
    });
  const wpisz = (k: string) => {
    setKod(k);
    if (k.length === ZNAKI_KODU && k !== kod) void zrob(() => onKod(k));
  };
  const martwy = krok === 'kod' && !!blad?.martwy;
  return (
    <div className="ka-modal" {...tloZamyka(onClose)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg ks-dlg" role="dialog" aria-modal="true" aria-labelledby="kn-zm">
        <header className="ka-dlg-head">
          <h2 id="kn-zm">{krok === 'mail' ? M.tytul : K.tytul}</h2>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={T.wspolne.zamknij}>
            <X size={18} />
          </button>
        </header>
        <div className="ks-dlg-body">
          {krok === 'mail' ? (
            <form
              onSubmit={(e: FormEvent) => {
                e.preventDefault();
                if (mail.trim()) void wyslij();
              }}
              noValidate
            >
              <p className="kn-skutek">{czeka ? M.opisCzeka : M.opis}</p>
              <label className="ks-label">
                {M.pole}
                <input className="ks-input is-wide" type="email" inputMode="email" autoComplete="off" autoCapitalize="none" spellCheck={false} maxLength={254} autoFocus value={mail} onChange={(e) => setMail(e.target.value)} />
              </label>
              {blad && (
                <p className="kn-pomylka" role="alert">
                  {blad.tekst}
                </p>
              )}
              <div className="kn-przyciski">
                <button type="submit" className="ka-pill" disabled={pracuje || !mail.trim()}>
                  {pracuje ? T.kontoKamila.mail.wysylam : T.kontoKamila.mail.wyslij}
                </button>
              </div>
            </form>
          ) : (
            <>
              <p className="kn-skutek">{M.kod(mail.trim())}</p>
              <PoleKodu ile={ZNAKI_KODU} etykieta={K.pole} czysc={czystyKod} kod={martwy ? '' : kod} onKod={wpisz} blad={!!blad} nieczynne={martwy || pracuje} />
              {blad && (
                <p className="kn-pomylka" role="alert">
                  {blad.tekst}
                </p>
              )}
              <p className="kn-skutek">{pracuje ? K.sprawdzam : K.spam}</p>
              <div className="kn-przyciski">
                <button type="button" className="ka-pill is-ghost" disabled={pracuje} onClick={() => (setBlad(null), setKrok('mail'))}>
                  {M.innyAdres}
                </button>
                <button type="button" className={`ka-pill${martwy ? '' : ' is-ghost'}`} disabled={pracuje} onClick={() => void wyslij()}>
                  {K.nowy}
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
