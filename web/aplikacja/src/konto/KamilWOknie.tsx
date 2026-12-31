/*
 * „Gdzie ma pracować Kamil?” w aplikacji na komputerze: tutaj albo na innym komputerze z konta. W tym drugim ta aplikacja
 * jest tylko oknem: pokazuje rozmowy z tamtego komputera, a sama nic nie uruchamia (onboarding/okno.ts).
 */
import { useCallback, useEffect, useState } from 'react';
import { UstGrupa, UstWiersz } from '../app/czesci';
import { T } from '../i18n';
import { wOknie } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { innyKomputer } from '../onboarding/gdzie';
import { otworzOkno, wrocTutaj, type EkranOkna } from '../onboarding/okno';
import { Spinner } from '../onboarding/PolaczKonto';
import Rama from '../onboarding/Rama';
import { para, pilot } from '../onboarding/telefon';
import { Desktop } from '../ui/ikony';
import { OknoPytania } from './KontoUstawienia';
import WejscieMailem from './WejscieMailem';

/** Ekran zamiast aplikacji: wybór albo powrót. null: aplikacja jak zwykle. */
export function ekranOkna(): EkranOkna | 'bezPary' | null {
  if (!wOknie()) return null;
  const co = new URLSearchParams(location.search).get('gdzie');
  if (co === 'zmien' || co === 'tutaj' || co === 'pelna') return co;
  return innyKomputer && !para() ? 'bezPary' : null;
}

export default function KamilWOknie({ co }: { co: EkranOkna | 'bezPary' }) {
  const O = T.kontoKamila.okno;
  if (co === 'tutaj') return <Powrot />;
  if (co === 'pelna') return <Przelaczam napis="" blad={O.pelnaPamiec} onJeszczeRaz={() => otworzOkno(null)} onWstecz={() => otworzOkno('zostan')} />;
  return (
    <WejscieMailem
      okno={{
        // Bez połączenia lista ma też tamten komputer, żeby dało się wrócić do niego nowymi cyframi.
        bez: co === 'zmien' && para() ? innyKomputer?.id : undefined,
        intro: O.intro,
        bezDostepu: co === 'bezPary' ? O.bezPary(innyKomputer?.nazwa ?? '') : undefined,
        zInnego: innyKomputer !== null,
        tutaj: innyKomputer ? O.tutajWroc : O.tutajZostan,
        onTen: () => otworzOkno(innyKomputer ? 'tutaj' : null),
        onWstecz: co === 'zmien' ? () => otworzOkno(null) : undefined,
      }}
    />
  );
}

function Powrot() {
  const O = T.kontoKamila.okno;
  const [blad, setBlad] = useState<string | null>(null);
  const wroc = useCallback(() => {
    setBlad(null);
    wrocTutaj().catch((e: unknown) => setBlad(trescBledu(e, T.kontoKamila.ustawienia.nieUdalo)));
  }, []);
  useEffect(wroc, [wroc]);
  return <Przelaczam napis={O.wracam} blad={blad} onJeszczeRaz={wroc} onWstecz={() => otworzOkno(null)} />;
}

/** Program uruchamia się w nowym miejscu, zwykle kilka sekund. */
export function Przelaczam({ napis, blad, onJeszczeRaz, onWstecz }: { napis: string; blad: string | null; onJeszczeRaz: () => void; onWstecz?: () => void }) {
  return (
    <Rama ekran="konto/przelaczam" tytul={T.kontoKamila.gdzie.tytul} wstecz={blad ? onWstecz : undefined} komputer auto>
      {blad ? (
        <>
          <p role="alert" className="ok-err">
            {blad}
          </p>
          <div className="ok-actions">
            <button type="button" className="ok-save" onClick={onJeszczeRaz}>
              {T.kontoKamila.telefon.jeszczeRaz}
            </button>
          </div>
        </>
      ) : (
        <p role="status" className="ok-sr-czekam">
          <Spinner /> {napis}
        </p>
      )}
    </Rama>
  );
}

/** Pytanie przed powrotem, wspólne dla paska u góry i Ustawień. */
export function PytaniePowrotu({ onNie }: { onNie: () => void }) {
  const O = T.kontoKamila.okno;
  const czeka = pilot.czekaNa().length;
  return <OknoPytania tytul={O.wrocPytanie} opis={`${O.wrocOpis(innyKomputer?.nazwa ?? '')}${czeka ? ` ${O.czekaja(czeka)}` : ''}`} tak={O.wroc} nie={T.wspolne.anuluj} onTak={() => otworzOkno('tutaj')} onNie={onNie} />;
}

/** Wiersz w Ustawieniach. `zmiana`: nowe łączenie urządzeń jest włączone. */
export function GdziePracujeWiersz({ zmiana }: { zmiana: boolean }) {
  const O = T.kontoKamila.okno;
  const [pyta, setPyta] = useState(false);
  if (!wOknie() || (!innyKomputer && !zmiana)) return null;
  return (
    <UstGrupa>
      <UstWiersz ikona={<Desktop size={18} />} nazwa={innyKomputer ? O.pracujeNa(innyKomputer.nazwa) : O.pracujeTutaj} opis={innyKomputer ? O.pracujeNaOpis : undefined}>
        <div className="kn-akcje">
          {innyKomputer && (
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setPyta(true)}>
              {O.wroc}
            </button>
          )}
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => otworzOkno('zmien')}>
            {O.zmien}
          </button>
        </div>
      </UstWiersz>
      {pyta && <PytaniePowrotu onNie={() => setPyta(false)} />}
    </UstGrupa>
  );
}
