/*
 * „Kamil obserwuje”: strona, nowy mail albo plik. Sprawdza kod na serwerze Kamila (co 15 minut, bez modelu AI),
 * a Kamil rusza dopiero po zmianie. Zapis idzie do tych samych stałych zadań co „Zaplanowane” (apiAi.nowaRutyna).
 */
import { useState, type ReactNode } from 'react';
import type { ObserwujApi } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { slownik, T } from '../i18n';
import { CircleNotch, EnvelopeSimple, Folder, Globus } from '../ui/ikony';
import { UstGrupa, UstStrona, UstWiersz, Wybor } from './czesci';
import { mostAplikacji } from '../onboarding/gdzie';
import { coObserwuje, gotoweDoObserwowania } from './obserwuj';
import { useTrwaDyktowanie } from './Dyktowanie';
import { PoleGlosem } from './PoleGlosem';

const O = T.zaplanowane.obserwuje;
/** Serwer rozumie pory po polsku; wybór w innym języku idzie jako polski o tym samym numerze. */
const JAK_CZESTO = slownik('pl').zaplanowane.obserwuje.jakCzesto;

type Rodzaj = ObserwujApi['rodzaj'];
export const IKONA_OBSERWUJ = (rodzaj: Rodzaj, size: number): ReactNode =>
  rodzaj === 'strona' ? <Globus size={size} /> : rodzaj === 'poczta' ? <EnvelopeSimple size={size} /> : <Folder size={size} />;
const RODZAJE: Rodzaj[] = ['strona', 'poczta', 'plik'];

type Most = { rutyny?: { wybierzPlik?: () => Promise<string | null> } };
const wybierzPlik = () => mostAplikacji<Most>()?.rutyny?.wybierzPlik;

export type NoweObserwuj = { obserwuj: ObserwujApi; tresc: string; nazwa: string; kiedy: string; gdzie: string };

export function NoweObserwowanie({ opcjeGdzie, onDodaj }: { opcjeGdzie: { id: string; nazwa: string; opis?: string }[]; onDodaj: (n: NoweObserwuj) => Promise<void> }) {
  const [rodzaj, setRodzaj] = useState<Rodzaj>('strona');
  const [pola, setPola] = useState({ adres: '', od: '', temat: '', sciezka: '' });
  /** Własne polecenie; dopóki puste, idzie domyślne dla wybranego rodzaju. */
  const [tresc, setTresc] = useState<string | null>(null);
  const [czesto, setCzesto] = useState('0');
  const [gdzie, setGdzie] = useState(opcjeGdzie[0].id);
  const [zapisuje, setZapisuje] = useState(false);
  const dyktuje = useTrwaDyktowanie();
  const [blad, setBlad] = useState<string | null>(null);
  const cel = opcjeGdzie.find((x) => x.id === gdzie) ?? opcjeGdzie[0];
  const polecenie = tresc ?? O.polecenie[rodzaj];
  const obserwuj: ObserwujApi =
    rodzaj === 'strona' ? { rodzaj, adres: pola.adres.trim() } : rodzaj === 'plik' ? { rodzaj, sciezka: pola.sciezka.trim() } : { rodzaj, od: pola.od.trim(), temat: pola.temat.trim() };
  const gotowe = gotoweDoObserwowania(obserwuj);
  const pole = (k: keyof typeof pola, etykieta: string, przyklad: string) => (
    <input
      className="ks-input is-wide"
      value={pola[k]}
      onChange={(e) => {
        setBlad(null);
        setPola((p) => ({ ...p, [k]: e.target.value }));
      }}
      placeholder={przyklad}
      aria-label={etykieta}
      autoCapitalize="off"
      spellCheck={false}
    />
  );
  const zapisz = async () => {
    setZapisuje(true);
    setBlad(null);
    try {
      await onDodaj({ obserwuj, tresc: polecenie.trim(), nazwa: coObserwuje(obserwuj).slice(0, 120), kiedy: JAK_CZESTO[Number(czesto)], gdzie: cel.id });
    } catch (e) {
      setBlad(trescBledu(e, O.nieZapisano));
      setZapisuje(false);
    }
  };
  const zDysku = async () => {
    const sciezka = await wybierzPlik()?.();
    if (sciezka) setPola((p) => ({ ...p, sciezka }));
  };
  return (
    <UstStrona tytul={O.tytul} opis={O.opis}>
      <div className="kr-templates">
        {RODZAJE.map((r) => (
          <button
            key={r}
            type="button"
            className={`kr-tpl${rodzaj === r ? ' is-on' : ''}`}
            aria-pressed={rodzaj === r}
            onClick={() => {
              setRodzaj(r);
              setBlad(null);
            }}
          >
            <span className="kr-tpl-ic">{IKONA_OBSERWUJ(r, 20)}</span>
            <b>{O.rodzaje[r].nazwa}</b>
            <small>{O.rodzaje[r].opis}</small>
          </button>
        ))}
      </div>
      <UstGrupa tytul={O.coObserwowac} opis={O.podpowiedz[rodzaj]}>
        {rodzaj === 'strona' && pole('adres', O.adres, O.adresPrzyklad)}
        {rodzaj === 'poczta' && (
          <>
            {pole('od', O.od, O.odPrzyklad)}
            {pole('temat', O.temat, O.tematPrzyklad)}
          </>
        )}
        {rodzaj === 'plik' && (
          <>
            {pole('sciezka', O.sciezka, O.sciezkaPrzyklad)}
            {wybierzPlik() && (
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => void zDysku()}>
                <Folder size={14} /> {O.wybierz}
              </button>
            )}
          </>
        )}
      </UstGrupa>
      <UstGrupa tytul={O.coZrobic}>
        <PoleGlosem className="ks-textarea" rows={3} value={polecenie} onTekst={setTresc} aria-label={O.coZrobic} />
      </UstGrupa>
      <UstGrupa>
        <UstWiersz nazwa={O.jakCzestoPole} opis={O.jakCzestoOpis}>
          <Wybor etykieta={O.jakCzestoPole} wartosc={czesto} onZmien={setCzesto} opcje={O.jakCzesto.map((nazwa, i) => ({ id: String(i), nazwa }))} />
        </UstWiersz>
        <UstWiersz nazwa={T.zaplanowane.wynik} opis={cel.opis}>
          <Wybor etykieta={T.zaplanowane.gdzieWynik} wartosc={cel.id} onZmien={setGdzie} opcje={opcjeGdzie} />
        </UstWiersz>
      </UstGrupa>
      <div className="ks-app-actions">
        <button type="button" className="ka-pill" disabled={!gotowe || !polecenie.trim() || zapisuje || dyktuje} onClick={() => void zapisz()}>
          {zapisuje && <CircleNotch size={16} className="ka-spin" />}
          {zapisuje ? O.sprawdza : O.zacznij}
        </button>
        {!gotowe && rodzaj !== 'poczta' ? <span className="ks-hint">{O.najpierw[rodzaj]}</span> : !polecenie.trim() && <span className="ks-hint">{T.zaplanowane.najpierwOpisz}</span>}
      </div>
      {blad && (
        <div className="ks-alert" role="alert">
          <i className="ka-dot" aria-hidden="true" />
          <span>{blad}</span>
        </div>
      )}
    </UstStrona>
  );
}
