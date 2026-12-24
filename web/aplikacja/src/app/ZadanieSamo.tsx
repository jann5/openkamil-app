/**
 * Zadanie, które Kamil robi sam, bez pytania o każdą rzecz: jedno zdanie zakresu, „Zmień” i „Zatrzymaj”.
 * To samo co karta w Slacku. „Zatrzymaj” działa od razu, także w połowie pracy; „Zmień” to nowa wiadomość w rozmowie.
 */
import { useEffect, useState } from 'react';
import { ArrowsClockwise, CircleNotch, PencilSimple, Stop, X } from '../ui/ikony';
import { apiAi, type ZadanieApi } from '../onboarding/apiAi';
import { trescBledu, wJezykuOkna } from '../onboarding/bledyApi';
import { T } from '../i18n';
import { useTrwaDyktowanie } from './Dyktowanie';
import { PoleGlosem } from './PoleGlosem';

const Z = T.zgody.zadanie;

export function ZadanieSamo({
  id,
  odswiez,
  onZmien,
}: {
  id: number;
  /** Zmienia się, gdy w rozmowie coś doszło: wtedy sprawdzamy, czy zgoda nadal obowiązuje i ile już zrobiono. */
  odswiez: number;
  /** Wysyła zmianę jako wiadomość człowieka. Brak: Kamil właśnie pracuje, więc zmianę pisze się w polu wpisu. */
  onZmien?: (uwaga: string, polecenie: string) => void;
}) {
  const [stan, setStan] = useState<ZadanieApi>();
  const [zmieniam, setZmieniam] = useState(false);
  const [uwaga, setUwaga] = useState('');
  const [trwa, setTrwa] = useState(false);
  const [komunikat, setKomunikat] = useState('');
  const dyktuje = useTrwaDyktowanie();

  useEffect(() => {
    let zyje = true;
    const wczytaj = () => {
      if (document.visibilityState !== 'visible') return;
      void apiAi.zadanie(id).then((s) => zyje && setStan(s), () => undefined);
    };
    wczytaj();
    document.addEventListener('visibilitychange', wczytaj); // zatrzymane tymczasem w Slacku albo na telefonie
    return () => {
      zyje = false;
      document.removeEventListener('visibilitychange', wczytaj);
    };
  }, [id, odswiez]);
  if (!stan) return null;

  const zrob = async (akcja: () => Promise<void>) => {
    setTrwa(true);
    setKomunikat('');
    try {
      await akcja();
    } catch (e) {
      setKomunikat(trescBledu(e));
    } finally {
      setTrwa(false);
    }
  };
  const zatrzymaj = () =>
    zrob(async () => {
      const w = await apiAi.zatrzymajZadanie(id);
      setKomunikat(wJezykuOkna(w.tekst) ?? (w.ok ? Z.jakRuszyc : Z.nieUdaloSie));
      setZmieniam(false);
      setStan(await apiAi.zadanie(id));
    });
  const wyslij = () =>
    zrob(async () => {
      const t = uwaga.trim();
      const w = await apiAi.zmienZadanie(id, t);
      if (!w.ok || !w.polecenie) {
        setKomunikat(wJezykuOkna(w.tekst) ?? Z.nieUdaloSie);
        setStan(await apiAi.zadanie(id));
        return;
      }
      setZmieniam(false);
      setUwaga('');
      onZmien?.(t, w.polecenie);
    });

  const dawne = stan.dziala && stan.aktualne !== id;
  const czynne = stan.dziala && !dawne;
  const pisze = czynne && zmieniam && !!onZmien;
  return (
    <>
      <div className={`ka-tool is-zadanie${czynne ? '' : ' is-off'}`}>
        {czynne ? <ArrowsClockwise size={16} /> : <Stop size={16} />}
        <b>{dawne ? Z.zmienione : czynne ? Z.robiSam : Z.zatrzymane}</b>
        {!dawne && (
          <span className="ka-tool-detail" title={stan.opis}>
            {stan.opis}
            {stan.zrobione > 0 && `. ${Z.zrobione(stan.zrobione)}`}
          </span>
        )}
        {czynne && onZmien && !pisze && (
          <button type="button" className="ka-tool-btn" disabled={trwa} onClick={() => setZmieniam(true)}>
            <PencilSimple size={15} />
            {Z.zmien}
          </button>
        )}
        {czynne && (
          <button type="button" className="ka-tool-btn" disabled={trwa} onClick={() => void zatrzymaj()}>
            {trwa && !pisze ? <CircleNotch size={14} className="ka-spin" /> : <Stop size={15} />}
            {Z.zatrzymaj}
          </button>
        )}
      </div>
      {pisze && (
        <>
          <PoleGlosem
            className="ka-ask-edit"
            value={uwaga}
            onTekst={setUwaga}
            rows={2}
            maxLength={2000}
            placeholder={Z.coZmienic}
            aria-label={Z.coZmienicEtykieta}
            autoFocus
          />
          <div className="ka-ask-foot">
            <button type="button" className="ka-tool-btn" disabled={trwa} onClick={() => setZmieniam(false)}>
              <X size={15} />
              {T.wspolne.anuluj}
            </button>
            <span className="ka-ask-q" />
            <button type="button" className="ka-pill" disabled={trwa || dyktuje || !uwaga.trim()} onClick={() => void wyslij()}>
              {trwa && <CircleNotch size={14} className="ka-spin" />}
              {Z.zmien}
            </button>
          </div>
        </>
      )}
      {komunikat && (
        <p className="ka-side-empty" role="status">
          {komunikat}
        </p>
      )}
    </>
  );
}
