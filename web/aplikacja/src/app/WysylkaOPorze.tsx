/*
 * „Napisz teraz, wyślij jutro o 8” w Zaplanowanych: zatwierdzona wiadomość, która sama wyjdzie o porze.
 * Zgoda dotyczyła tej treści, więc tu zmienia się tylko porę. Można też wysłać od razu, wstrzymać albo odwołać.
 */
import { useEffect, useState } from 'react';
import { apiAi } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { pilotAktywny } from '../onboarding/telefon';
import { ArrowUp, Check, Clock, X } from '../ui/ikony';
import { T } from '../i18n';
import { UstGrupa, UstStrona, UstWiersz } from './czesci';
import { minela, naPole, zPola } from './poraWysylki';
import { kiedy } from './WiedzaKamila';
import { AkcjeZadania } from './zadanieProgramu';
import type { NaZywo, Rutyna } from './Zaplanowane';

const t = T.wysylkaOPorze;
const BLISKO_MS = 6 * 60_000;

type Props = {
  r: Rutyna;
  z: NaZywo;
  onZmien: (id: string, p: Partial<Rutyna>) => void;
  onUsun: (id: string) => void;
  onOdswiez?: () => void;
};

export function WysylkaOPorze({ r, z, onZmien, onUsun, onOdswiez }: Props) {
  const [wysyla, setWysyla] = useState(false);
  const [blad, setBlad] = useState('');
  const wychodzi = r.on && !z.zrobione && minela(z.nastepna);

  // Gdy pora jest blisko, wynik pojawia się tu sam. W trakcie wysyłki serwer trzyma następną próbę o kilka minut dalej.
  useEffect(() => {
    if (z.zrobione || !r.on || !z.nastepna) return;
    const zaIle = new Date(z.nastepna).getTime() - Date.now() - BLISKO_MS;
    const i = setTimeout(() => onOdswiez?.(), Math.min(Math.max(zaIle, 5000), 3_600_000));
    return () => clearTimeout(i);
  });

  const teraz = async () => {
    setWysyla(true);
    setBlad('');
    try {
      await apiAi.wyslijTeraz(Number(r.id));
    } catch (e) {
      setBlad(trescBledu(e, t.nieWyslano));
    }
    setWysyla(false);
    onOdswiez?.();
  };

  const nieWyszlo = z.wynik === 'blad';
  const opis = z.zrobione
    ? nieWyszlo
      ? t.nieWyszlo
      : t.wyslane(z.ostatnio ? kiedy(z.ostatnio) : r.kiedy)
    : !r.on
      ? t.wstrzymane
      : wychodzi || !z.nastepna
        ? t.wychodzi
        : t.wyjdzie(kiedy(z.nastepna));

  return (
    <UstStrona tytul={r.nazwa} opis={opis}>
      <AkcjeZadania r={r} zrobione={z.zrobione} usun={z.zrobione ? undefined : t.odwolaj} onZmien={onZmien} onUsun={onUsun}>
        {!z.zrobione && !wychodzi && !pilotAktywny() && (
          <button type="button" className="ka-pill is-sm" disabled={wysyla} onClick={() => void teraz()}>
            <ArrowUp size={14} /> {t.teraz}
          </button>
        )}
      </AkcjeZadania>
      {blad && (
        <p role="alert" className="kw-blad">
          {blad}
        </p>
      )}
      <UstGrupa tytul={t.tresc} opis={z.zrobione ? undefined : t.trescOpis}>
        <p className="kpo-tekst">{r.opis}</p>
      </UstGrupa>
      <UstGrupa>
        {z.zrobione ? (
          <UstWiersz ikona={nieWyszlo ? <X size={18} /> : <Check size={18} />} nazwa={nieWyszlo ? t.coDalej : t.wyszlo} opis={nieWyszlo ? t.coDalejOpis : t.wyszloOpis} />
        ) : (
          <UstWiersz ikona={<Clock size={18} />} nazwa={t.pora} opis={t.poraOpis}>
            <PoraWysylki key={z.nastepna ?? r.kiedy} poczatek={z.nastepna} onPora={(p) => onZmien(r.id, { kiedy: p })} />
          </UstWiersz>
        )}
      </UstGrupa>
    </UstStrona>
  );
}

/** Dzień i godzina z kalendarza. „Zmień” pojawia się po zmianie, więc wpisywanie kolejnych cyfr niczego nie zapisuje. */
function PoraWysylki({ poczatek, onPora }: { poczatek: string | null; onPora: (pora: string) => void }) {
  const stara = poczatek ? naPole(new Date(poczatek)) : '';
  const [v, setV] = useState(stara);
  const zla = v !== '' && v !== stara && minela(v);
  const zapisz = () => v && v !== stara && !zla && onPora(zPola(v));
  return (
    <span className="kpo-pora">
      <input
        type="datetime-local"
        className="ks-input"
        value={v}
        min={naPole(new Date())}
        onChange={(e) => setV(e.target.value)}
        onKeyDown={(e) => e.key === 'Enter' && zapisz()}
        aria-label={t.pora}
        data-cel="pora"
        aria-invalid={zla || undefined}
      />
      {v !== '' && v !== stara && (
        <button type="button" className="ka-pill is-sm" disabled={zla} onClick={zapisz}>
          {t.zmien}
        </button>
      )}
      {zla && <small role="alert">{t.minela}</small>}
    </span>
  );
}
