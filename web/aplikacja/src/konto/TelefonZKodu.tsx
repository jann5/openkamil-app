/*
 * Telefon loguje się kodem QR z zalogowanego komputera, bez wpisywania maila.
 * OknoDodajTelefon jest na komputerze, ekrany niżej otwierają się na telefonie po zeskanowaniu (KodZQr.tsx).
 */
import type { ReactNode } from 'react';
import { T } from '../i18n';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { Spinner } from '../onboarding/PolaczKonto';
import Rama from '../onboarding/Rama';
import { Check, X } from '../ui/ikony';
import { minuty } from './typy';
import './konto.css';

/** `qrSvg` null: kod jeszcze się robi. `zostalo`: ile sekund działa, 0 = wygasł. `polaczony`: nazwa telefonu, który właśnie wszedł. `wstrzymany`: wrócił kodem telefon, któremu wstrzymano dostęp. */
export function OknoDodajTelefon({ qrSvg, zostalo, polaczony, wstrzymany, pracuje, bezKonta, blad, onNowyKod, onPrzywroc, onClose }: { qrSvg: string | null; zostalo: number; polaczony?: string | null; wstrzymany?: string | null; pracuje?: boolean; /** Komputer nie jest na koncie, więc kod daje sam dostęp do Kamila. */ bezKonta?: boolean; blad?: string | null; onNowyKod: () => void; onPrzywroc: () => void; onClose: () => void }) {
  const P = T.kontoKamila.telefon;
  const U = T.kontoKamila.ustawienia;
  const okno = useOkno(onClose);
  return (
    <div className="ka-modal" {...tloZamyka(onClose)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg kt-dlg" role="dialog" aria-modal="true" aria-labelledby="kn-tel">
        <header className="ka-dlg-head">
          <div>
            <h2 id="kn-tel">{P.tytul}</h2>
          </div>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={T.wspolne.zamknij}>
            <X size={18} />
          </button>
        </header>
        {polaczony ? (
          <div className="kt-kod kn-udalo" role="status">
            <Check size={28} weight="bold" />
            <b>{P.polaczony(polaczony)}</b>
            <button type="button" className="ka-pill" onClick={onClose}>
              {T.wspolne.gotowe}
            </button>
          </div>
        ) : wstrzymany ? (
          <div className="kt-kod kn-udalo" role="status">
            <b>{wstrzymany}</b>
            <p className="kn-skutek">{U.prosi}</p>
            {blad && (
              <p className="kn-pomylka" role="alert">
                {blad}
              </p>
            )}
            <button type="button" className="ka-pill" disabled={pracuje} onClick={onPrzywroc}>
              {U.wznow}
            </button>
          </div>
        ) : blad ? (
          <div className="kt-kod">
            <p className="kn-pomylka" role="alert">
              {blad}
            </p>
            <button type="button" className="ka-pill" onClick={onNowyKod}>
              {P.nowy}
            </button>
          </div>
        ) : !qrSvg ? (
          <p className="kt-start" role="status">
            {T.wspolne.laczy}
          </p>
        ) : (
          <div className="kt-kod">
            <div className={`kt-qr kn-qr${zostalo > 0 ? '' : ' is-stary'}`}>
              <div role="img" aria-label={P.kodQr} aria-hidden={zostalo <= 0} dangerouslySetInnerHTML={{ __html: qrSvg }} />
              {zostalo <= 0 && (
                <div className="kn-qr-nowy" role="status">
                  <p>{P.wygasl}</p>
                  <button type="button" className="ka-pill" onClick={onNowyKod}>
                    {P.nowy}
                  </button>
                </div>
              )}
            </div>
            <ol className="kt-kroki">
              {P.kroki.map((k) => (
                <li key={k}>{k}</li>
              ))}
            </ol>
            {zostalo > 0 && (
              <p className="kt-uwaga">
                {P.wazny(minuty(zostalo))} {bezKonta ? P.niePokazujBezKonta : P.niePokazuj}
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export const EkranLaczenia = () => (
  <Rama ekran="konto/telefon-laczy" tytul={T.kontoKamila.telefon.lacze} komputer auto>
    <p role="status" className="ok-sr-czekam">
      <Spinner /> {T.wspolne.laczy}
    </p>
  </Rama>
);

/** Telefon ma już Kamila, więc link z kodu sam niczego nie podmienia. */
export function EkranZmianyKomputera({ tenSam, onZmien, onZostaw }: { /** Kod jest z komputera, z którym ten telefon już jest połączony. */ tenSam: boolean; onZmien: () => void; onZostaw: () => void }) {
  const Q = T.kontoKamila.telefon;
  return (
    <Rama ekran="konto/telefon-zmiana" tytul={tenSam ? Q.tenSamTytul : Q.zmianaTytul} intro={tenSam ? undefined : Q.zmianaOpis} komputer auto>
      <div className="ok-actions">
        <button type="button" className="ok-later" onClick={onZostaw}>
          {Q.zostaw}
        </button>
        <button type="button" className="ok-save" onClick={onZmien}>
          {tenSam ? Q.polaczOdNowa : Q.zmien}
        </button>
      </div>
    </Rama>
  );
}

export const EkranNieudanegoKodu = ({ tytul, opis, children }: { tytul: string; opis: string; children?: ReactNode }) => (
  <Rama ekran="konto/telefon-zuzyty" tytul={tytul} intro={opis} komputer auto>
    {children && <div className="ok-actions">{children}</div>}
  </Rama>
);
