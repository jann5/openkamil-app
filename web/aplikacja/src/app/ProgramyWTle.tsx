/**
 * „Działa w tle” na ekranie głównym: długie programy, które Kamil zostawił na komputerze (budowa, import, liczenie).
 * Widać, co działa, od kiedy i z której rozmowy. „Zatrzymaj” kończy też programy, które ten uruchomił.
 */
import { useCallback, useEffect, useState } from 'react';
import { CircleNotch } from '../ui/ikony';
import { BRAND_NAME, BrandColor, type BrandId } from '../ui/Brand';
import { apiAi, type ProgramApi } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { useGdyKomputerWroci } from '../onboarding/powrotKomputera';
import { naZywo } from './Ustawienia';
import { LOKALIZACJA, T } from '../i18n';

const P = T.aplikacja.programyWTle;

const marka = (kanal: string): BrandId | null => (kanal in BRAND_NAME ? (kanal as BrandId) : null);
const kiedy = (iso: string) => {
  const d = new Date(iso);
  const dzis = d.toDateString() === new Date().toDateString();
  return d.toLocaleString(LOKALIZACJA, { ...(dzis ? {} : { day: 'numeric', month: 'short' }), hour: 'numeric', minute: '2-digit' });
};

export function ProgramyWTle() {
  const [lista, setLista] = useState<ProgramApi[]>([]);
  const [trwa, setTrwa] = useState<string | null>(null);
  const [blad, setBlad] = useState<string>();

  const odswiez = useCallback(() => {
    if (naZywo() && document.visibilityState === 'visible') void apiAi.programy().then(setLista, () => undefined);
  }, []);
  useEffect(() => {
    odswiez();
    const t = window.setInterval(odswiez, 5_000);
    window.addEventListener('focus', odswiez);
    return () => {
      window.clearInterval(t);
      window.removeEventListener('focus', odswiez);
    };
  }, [odswiez]);
  useGdyKomputerWroci(odswiez);

  if (!lista.length) return null;

  const zatrzymaj = async (id: string) => {
    setTrwa(id);
    setBlad(undefined);
    try {
      await apiAi.zatrzymajProgram(id);
      setLista((l) => l.filter((x) => x.id !== id));
    } catch (e) {
      setBlad(trescBledu(e, P.nieUdaloSie));
    }
    setTrwa(null);
    odswiez();
  };

  return (
    <section className="ka-inbox" aria-label={P.naglowek}>
      <h2>{P.naglowek}</h2>
      {blad && (
        <p className="ka-ask-hint ka-przerwane-wynik" role="status">
          {blad}
        </p>
      )}
      <ul>
        {lista.map((p) => {
          const m = marka(p.kanal);
          const skad = m ? BRAND_NAME[m] : P.wAplikacji;
          const opis = p.opis.trim() || p.prosba;
          return (
            <li key={p.id} className="ka-przerwane">
              {m && <BrandColor id={m} size={18} />}
              <span className="ka-inbox-text">
                <b title={p.prosba || opis}>{opis}</b>
                <small>{p.czeka ? P.wKolejce(skad) : P.od(skad, kiedy(p.od))}</small>
                {p.prosba && p.prosba !== opis && <small>{p.prosba}</small>}
              </span>
              <button type="button" className="ka-pill is-sm" aria-label={P.zatrzymajTo(opis)} onClick={() => void zatrzymaj(p.id)} disabled={trwa !== null}>
                {trwa === p.id && <CircleNotch size={14} className="ka-spin" />}
                {P.zatrzymaj}
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
