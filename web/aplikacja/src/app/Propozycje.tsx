/**
 * „Propozycje Kamila” w „Zaplanowanych”: jedno miejsce na stałe zadania i przypomnienia, które Kamil zaproponował sam.
 * Czekające to te same karty co w rozmowie, pominięte można pokazać jeszcze raz. Tylko w oknie na komputerze.
 */
import { useEffect, useState, useSyncExternalStore } from 'react';
import { apiAi, wAplikacji, type PropozycjeApi, type SzkicApi } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { pilotAktywny } from '../onboarding/telefon';
import { LOKALIZACJA, T } from '../i18n';
import { CircleNotch, Iskry } from '../ui/ikony';
import { BladWczytania } from './BladWczytania';
import { UstGrupa, UstStrona, UstWiersz } from './czesci';
import { KartaSzkicu, odswiezSzkice, useCzekajaceSzkice, zapiszSzkice } from './Zgoda';

const P = T.zaplanowane.propozycje;

/** Wybór w panelu „Zaplanowanych”: ekran propozycji zamiast stałego zadania. */
export const PROPOZYCJE = 'propozycje';

/* Panel i ekran pokazują to samo, więc lista jest jedna. */
let stan: { lista: PropozycjeApi | null; blad: string | null } = { lista: null, blad: null };
const sluchacze = new Set<() => void>();
const ustaw = (s: typeof stan) => {
  stan = s;
  sluchacze.forEach((f) => f());
};
const subskrybuj = (f: () => void) => {
  sluchacze.add(f);
  return () => sluchacze.delete(f);
};

async function odswiez(): Promise<void> {
  try {
    const lista = await apiAi.propozycje();
    zapiszSzkice(lista.czekaja);
    ustaw({ lista, blad: null });
  } catch (e) {
    ustaw({ lista: stan.lista, blad: trescBledu(e) });
  }
}

/** Lista z serwera, świeża po wejściu i po każdej decyzji na karcie, gdziekolwiek ją kliknięto. */
function usePropozycje() {
  const czekajace = useCzekajaceSzkice().join();
  useEffect(() => {
    if (wAplikacji() && !pilotAktywny()) void odswiez();
  }, [czekajace]);
  return useSyncExternalStore(subskrybuj, () => stan);
}

/** Wiersz w panelu; nie ma go, dopóki Kamil niczego nie zaproponował. */
export function NoweOdKamila({ wybrane, onWybierz }: { wybrane: boolean; onWybierz: () => void }) {
  const { lista } = usePropozycje();
  const czeka = lista?.czekaja.length ?? 0;
  if (!wybrane && !czeka && !lista?.pominiete.length) return null;
  return (
    <button type="button" className={`ka-chat${czeka ? ' is-two' : ' is-action'}${wybrane ? ' is-on' : ''}`} onClick={onWybierz}>
      <span className="ka-chat-st">
        <Iskry size={18} />
      </span>
      {czeka ? (
        <span>
          <b>{P.tytul}</b>
          <small>{P.czeka(czeka)}</small>
        </span>
      ) : (
        <span>{P.tytul}</span>
      )}
    </button>
  );
}

const dzien = (iso: string) => new Date(iso).toLocaleDateString(LOKALIZACJA, { day: 'numeric', month: 'long' });
/** Dwie pierwsze linie karty: kiedy i co. Całość jest na karcie. */
const wSkrocie = (sz: SzkicApi) => sz.podglad.split('\n').filter((l) => l.trim()).slice(0, 2);

export function PropozycjeWidok({ onZmiana }: { onZmiana?: () => void }) {
  const { lista, blad } = usePropozycje();
  // Karta zostaje do końca tej wizyty, żeby było widać wynik decyzji.
  const [widziane, setWidziane] = useState<number[]>([]);
  const [trwa, setTrwa] = useState<number | null>(null);
  const [komunikat, setKomunikat] = useState<string>();
  useEffect(() => {
    if (!lista) return;
    setWidziane((w) => [...w, ...lista.czekaja.map((s) => s.id).filter((id) => !w.includes(id))]);
    onZmiana?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- tylko nowa lista, nie nowa funkcja
  }, [lista]);

  const pokaz = async (id: number) => {
    setTrwa(id);
    setKomunikat(undefined);
    try {
      const nowa = await apiAi.propozycjaZnowu(id);
      zapiszSzkice([nowa]);
      setWidziane((w) => [nowa.id, ...w.filter((x) => x !== nowa.id && x !== id)]);
      await Promise.all([odswiez(), odswiezSzkice()]);
    } catch (e) {
      setKomunikat(trescBledu(e));
      void odswiez();
    } finally {
      setTrwa(null);
    }
  };

  // Odrzucona przed chwilą stoi jeszcze jako karta z wynikiem: drugi raz pod spodem byłaby powtórzeniem.
  const pominiete = lista?.pominiete.filter((s) => !widziane.includes(s.id)) ?? [];
  return (
    <UstStrona tytul={P.tytul} opis={P.opis}>
      {komunikat && (
        <p className="ka-ask-hint" role="status">
          {komunikat}
        </p>
      )}
      {!lista && blad && <BladWczytania blad={blad} onPonow={odswiez} />}
      {widziane.length > 0 && (
        <div style={{ display: 'grid', gap: 12 }}>
          {widziane.map((id) => (
            <KartaSzkicu key={id} id={id} />
          ))}
        </div>
      )}
      {pominiete.length > 0 && (
        <UstGrupa tytul={P.pominiete} opis={P.pominieteOpis}>
          {pominiete.map((s) => (
            <UstWiersz
              key={s.id}
              nazwa={s.tytul}
              opis={
                <>
                  {wSkrocie(s).map((l) => (
                    <span key={l} style={{ display: 'block' }}>
                      {l}
                    </span>
                  ))}
                  <span style={{ display: 'block' }}>{(s.stan === 'odrzucony' ? P.odrzucona : P.wygasla)(dzien(s.utworzono))}</span>
                </>
              }
            >
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => void pokaz(s.id)} disabled={trwa !== null}>
                {trwa === s.id && <CircleNotch size={14} className="ka-spin" />}
                {P.pokaz}
              </button>
            </UstWiersz>
          ))}
        </UstGrupa>
      )}
      {lista && widziane.length === 0 && pominiete.length === 0 && <p className="ks-lead">{P.pusto}</p>}
    </UstStrona>
  );
}
