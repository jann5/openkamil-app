/*
 * Podpis pod mailami ze skrzynki („Aplikacje i poczta”, wiersz pod każdą skrzynką). Kamil dopisuje go sam pod każdym
 * mailem. „Weź z moich wysłanych maili” tylko wypełnia pole tym, co człowiek ma już w swojej poczcie; zapisuje dopiero
 * „Zapisz”. Nie trzeba logować się do skrzynki jeszcze raz.
 */
import { useState, type FormEvent } from 'react';
import { apiAi, type SkrzynkaPoczty } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { CircleNotch } from '../ui/ikony';
import { T } from '../i18n';
import { UstWiersz } from './czesci';
import { PoleGlosem } from './PoleGlosem';
import './podpisSkrzynki.css';

const P = T.poczta.podpis;
/** Tyle samo przyjmuje serwer (src/openkamil/poczta/podpis.py). */
const MAX = 2000;

type Props = { skrzynka: SkrzynkaPoczty; onZapisane: (s: SkrzynkaPoczty) => void; toast: (t: string) => void };

export function PodpisSkrzynki({ skrzynka: s, onZapisane, toast }: Props) {
  const [otwarty, setOtwarty] = useState(false);
  if (otwarty) return <Formularz skrzynka={s} toast={toast} onZapisane={onZapisane} onKoniec={() => setOtwarty(false)} />;
  return (
    <UstWiersz wciecie nazwa={P.tytul} opis={<span className="kpp-podglad">{s.podpis || P.brak}</span>}>
      <button type="button" className="ka-pill is-ghost is-sm" aria-label={(s.podpis ? P.zmienDla : P.dodajDla)(s.adres)} onClick={() => setOtwarty(true)}>
        {s.podpis ? P.zmien : P.dodaj}
      </button>
    </UstWiersz>
  );
}

function Formularz({ skrzynka: s, onZapisane, toast, onKoniec }: Props & { onKoniec: () => void }) {
  const [podpis, setPodpis] = useState(s.podpis);
  const [nazwa, setNazwa] = useState(s.nazwa);
  const [trwa, setTrwa] = useState<'szukam' | 'zapisuje' | null>(null);
  const [blad, setBlad] = useState('');
  const [info, setInfo] = useState('');

  const zMaili = async () => {
    setTrwa('szukam');
    setBlad('');
    setInfo('');
    try {
      const { podpis: znaleziony } = await apiAi.znajdzPodpis(s.id);
      if (znaleziony) setPodpis(znaleziony);
      setInfo(znaleziony ? P.znaleziony : P.nieZnaleziony);
    } catch (e) {
      setBlad(trescBledu(e, P.bladSzukania));
    } finally {
      setTrwa(null);
    }
  };

  const zapisz = async (e: FormEvent) => {
    e.preventDefault();
    setTrwa('zapisuje');
    setBlad('');
    try {
      const nowa = await apiAi.zmienSkrzynke(s.id, { podpis, nazwa: nazwa.trim() });
      onZapisane(nowa);
      toast(nowa.podpis ? P.zapisany(nowa.adres) : P.bezPodpisu(nowa.adres));
      onKoniec();
    } catch (err) {
      setBlad(trescBledu(err, P.bladZapisu)); // to, co wpisał człowiek, zostaje w polu
      setTrwa(null);
    }
  };

  return (
    <form className="kpp-form" onSubmit={zapisz} aria-label={P.zmienDla(s.adres)}>
      <label className="kh-pole">
        <span>{T.poczta.imieOd}</span>
        <input className="ks-input" value={nazwa} maxLength={120} onChange={(e) => setNazwa(e.target.value)} placeholder={T.poczta.przykladImie} autoComplete="off" />
      </label>
      <div className="kh-pole">
        <span>{P.tytul}</span>
        <PoleGlosem className="ks-textarea" rows={5} maxLength={MAX} value={podpis} onTekst={setPodpis} placeholder={P.przyklad} aria-label={P.tytul} autoFocus />
        <small>{P.opis}</small>
      </div>
      {info && (
        <p className="kpp-info" role="status">
          {info}
        </p>
      )}
      {blad && (
        <p className="kw-blad" role="alert">
          {blad}
        </p>
      )}
      <div className="kpp-akcje">
        <button type="submit" className="ka-pill is-sm" disabled={trwa !== null || podpis.length > MAX}>
          {trwa === 'zapisuje' ? T.wspolne.zapisuje : T.wspolne.zapisz}
        </button>
        <button type="button" className="ka-pill is-ghost is-sm" disabled={trwa === 'zapisuje'} onClick={onKoniec}>
          {T.wspolne.anuluj}
        </button>
        <button type="button" className="ka-pill is-ghost is-sm" disabled={trwa !== null} onClick={() => void zMaili()}>
          {trwa === 'szukam' && <CircleNotch size={14} className="ka-spin" />} {trwa === 'szukam' ? P.szukam : P.zMaili}
        </button>
      </div>
    </form>
  );
}
