/*
 * Kalendarz w „Aplikacje i poczta”, gdy Kamil działa na serwerze (na Macu czyta program Kalendarz i tej grupy nie ma).
 * Dwie drogi: Kamil podłącza go sam w swojej przeglądarce albo człowiek wkleja tajny adres iCal. Bez logowania przez
 * aplikację Google. Wklejony adres nigdy nie wraca do okna.
 */
import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { apiAi, type KalendarzOsoby } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { useGdyKomputerWroci } from '../onboarding/powrotKomputera';
import { CircleNotch, Kalendarz } from '../ui/ikony';
import { T } from '../i18n';
import { BladWczytania } from './BladWczytania';
import { UstGrupa, UstWiersz } from './czesci';
import './okna-kamila.css';
import './poczta.css';
import './podpisSkrzynki.css';

const K = T.ustawienia.aplikacje.kalendarz;

type Props = { toast: (t: string) => void; poprosKamila: (zdanie: string) => void };

export function KalendarzNaSerwerze({ toast, poprosKamila }: Props) {
  const [stan, setStan] = useState<{ dostepny: boolean; kalendarze: KalendarzOsoby[] } | null>(null);
  const [bladListy, setBladListy] = useState<string | null>(null);
  const [forma, setForma] = useState(false);
  const [adres, setAdres] = useState('');
  const [trwa, setTrwa] = useState(false);
  const [blad, setBlad] = useState('');
  const [usuwam, setUsuwam] = useState<string | null>(null);

  const wczytaj = useCallback(
    () =>
      apiAi.kalendarze().then(
        (s) => {
          setStan(s);
          setBladListy(null);
        },
        (e) => setBladListy(trescBledu(e, K.nieWczytano)),
      ),
    [],
  );
  useEffect(() => void wczytaj(), [wczytaj]);
  useGdyKomputerWroci(stan ? null : wczytaj);

  const zamknij = () => {
    setForma(false);
    setAdres('');
    setBlad('');
  };

  const podlacz = async (e: FormEvent) => {
    e.preventDefault();
    if (!adres.trim() || trwa) return;
    setTrwa(true);
    setBlad('');
    try {
      const k = await apiAi.podlaczKalendarz(adres.trim());
      toast(K.podlaczono(k.nazwa));
      zamknij();
      await wczytaj();
    } catch (err) {
      const b = trescBledu(err, K.nieUdaloSie);
      setBlad(b.charAt(0).toUpperCase() + b.slice(1)); // te same zdania Kamil wplata w odpowiedź, stąd mała litera
    } finally {
      setTrwa(false);
    }
  };

  const odlacz = async (k: KalendarzOsoby) => {
    try {
      await apiAi.odlaczKalendarz(k.id);
      toast(K.odlaczono(k.nazwa));
      await wczytaj();
    } catch (err) {
      setBladListy(trescBledu(err, K.nieOdlaczono));
    } finally {
      setUsuwam(null);
    }
  };

  if (stan ? !stan.dostepny : !bladListy) return null;
  const sa = !!stan?.kalendarze.length;
  return (
    <UstGrupa
      tytul={K.tytul}
      opis={K.opis}
      akcja={
        sa && !forma ? (
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setForma(true)}>
            {K.dodaj}
          </button>
        ) : undefined
      }
    >
      {bladListy && <BladWczytania blad={bladListy} onPonow={wczytaj} />}
      {stan?.kalendarze.map((k) => (
        <UstWiersz key={k.id} ikona={<Kalendarz size={18} />} nazwa={k.nazwa} opis={K.uslugi[k.usluga]}>
          {usuwam === k.id ? (
            <>
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setUsuwam(null)}>
                {T.wspolne.anuluj}
              </button>
              <button key="tak" type="button" className="ka-pill is-sm is-danger" onClick={() => void odlacz(k)} autoFocus>
                {T.wspolne.odlacz}
              </button>
            </>
          ) : (
            <button type="button" className="ka-pill is-ghost is-sm" aria-label={K.odlaczNazwa(k.nazwa)} onClick={() => setUsuwam(k.id)}>
              {T.wspolne.odlacz}
            </button>
          )}
        </UstWiersz>
      ))}
      {stan && !sa && !forma && (
        <UstWiersz ikona={<Kalendarz size={18} />} nazwa={K.brak} opis={K.brakOpis}>
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setForma(true)}>
            {K.wklej}
          </button>
          <button type="button" className="ka-pill is-sm" onClick={() => poprosKamila(K.prosba)}>
            {K.popros}
          </button>
        </UstWiersz>
      )}
      {forma && (
        <form className="kh-form" onSubmit={podlacz}>
          <label className="kh-pole is-szerokie">
            <span>{K.adres}</span>
            <input
              className="ks-input"
              inputMode="url"
              value={adres}
              onChange={(e) => setAdres(e.target.value)}
              placeholder="https://…/basic.ics"
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              autoFocus
            />
          </label>
          {K.jak.map((droga) => (
            <p key={droga} className="kp-tekst is-szerokie">
              {droga}
            </p>
          ))}
          <p className="kp-tekst is-szerokie">{K.tajny}</p>
          {blad && (
            <p className="kh-info kp-tekst is-szerokie is-blad" role="alert">
              {blad}
            </p>
          )}
          <div className="kpp-akcje kp-wiecej">
            <button type="submit" className="ka-pill" disabled={!adres.trim() || trwa}>
              {trwa && <CircleNotch size={16} className="ka-spin" />} {trwa ? K.sprawdzam : K.podlacz}
            </button>
            <button type="button" className="ka-pill is-ghost" onClick={zamknij} disabled={trwa}>
              {T.wspolne.anuluj}
            </button>
          </div>
        </form>
      )}
    </UstGrupa>
  );
}
