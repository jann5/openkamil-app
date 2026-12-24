/**
 * „Przerwane zlecenia” na ekranie głównym: zlecenia ze Slacka, Teams, Telegrama i Discorda, które urwały się przez restart
 * aplikacji albo limit konta AI. Zamknięte po powrocie do kopii danych mają „Zleć jeszcze raz”: klik to nowe zlecenie.
 * „Dokończ” oddaje to samo zlecenie Kamilowi, a wynik przychodzi w jego wątku w komunikatorze.
 * „Ukryj” chowa je tylko w tym oknie; w komunikatorze przycisk „Dokończ” dalej działa.
 */
import { useCallback, useEffect, useState } from 'react';
import { CircleNotch, X } from '../ui/ikony';
import { BRAND_NAME, BrandColor, type BrandId } from '../ui/Brand';
import { apiAi, type PrzerwaneApi } from '../onboarding/apiAi';
import { trescBledu, wJezykuOkna } from '../onboarding/bledyApi';
import { useGdyKomputerWroci } from '../onboarding/powrotKomputera';
import { naZywo } from './Ustawienia';
import { LOKALIZACJA, T } from '../i18n';

const P = T.aplikacja.przerwaneZlecenia;
const KLUCZ = 'ok-przerwane-ukryte';

const ukryteZDysku = (): number[] => {
  try {
    const x: unknown = JSON.parse(localStorage.getItem(KLUCZ) ?? '[]');
    return Array.isArray(x) ? x.filter((n): n is number => typeof n === 'number') : [];
  } catch {
    return [];
  }
};

const marka = (kanal: string): BrandId | null => (kanal in BRAND_NAME ? (kanal as BrandId) : null);
const nazwaKanalu = (kanal: string) => (marka(kanal) ? BRAND_NAME[kanal as BrandId] : kanal);
const kiedy = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString(LOKALIZACJA, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }) : '';

export function PrzerwaneZlecenia() {
  const [lista, setLista] = useState<PrzerwaneApi[]>([]);
  const [ukryte, setUkryte] = useState(ukryteZDysku);
  const [trwa, setTrwa] = useState<number | null>(null);
  const [wynik, setWynik] = useState<string>();

  const odswiez = useCallback(() => {
    if (naZywo() && document.visibilityState === 'visible') void apiAi.przerwane().then(setLista, () => undefined);
  }, []);
  // Zlecenie może się przerwać, gdy okno jest otwarte, albo ktoś kliknie „Dokończ” w komunikatorze.
  useEffect(() => {
    odswiez();
    const t = window.setInterval(odswiez, 30_000);
    window.addEventListener('focus', odswiez);
    return () => {
      window.clearInterval(t);
      window.removeEventListener('focus', odswiez);
    };
  }, [odswiez]);
  useGdyKomputerWroci(odswiez);

  const widoczne = lista.filter((z) => !ukryte.includes(z.id));
  if (!widoczne.length && !wynik) return null;

  const dokoncz = async (z: PrzerwaneApi) => {
    setTrwa(z.id);
    setWynik(undefined);
    try {
      const r = await apiAi.dokonczZlecenie(z.id);
      setWynik(r.ok ? (z.po_kopii ? P.zlecone : P.ruszylo)(nazwaKanalu(z.kanal)) : (wJezykuOkna(r.tekst) ?? P.nieRuszylo));
      if (r.ok) setLista((l) => l.filter((x) => x.id !== z.id));
    } catch (e) {
      setWynik(trescBledu(e, P.nieRuszylo));
    }
    setTrwa(null);
    odswiez();
  };
  const ukryj = (id: number) => {
    const nowe = [...ukryte, id].slice(-200);
    setUkryte(nowe);
    try {
      localStorage.setItem(KLUCZ, JSON.stringify(nowe));
    } catch {
      /* ukryte do zamknięcia okna */
    }
  };

  return (
    <section className="ka-inbox" aria-label={P.naglowek}>
      <h2>{P.naglowek}</h2>
      {wynik && (
        <p className="ka-ask-hint ka-przerwane-wynik" role="status">
          {wynik}
        </p>
      )}
      <ul>
        {widoczne.map((z) => {
          const m = marka(z.kanal);
          const tekst = z.tekst.trim() || P.bezTresci;
          return (
            <li key={z.id} className="ka-przerwane">
              {m && <BrandColor id={m} size={18} />}
              <span className="ka-inbox-text">
                <b title={tekst}>{tekst}</b>
                <small>{P.skad(nazwaKanalu(z.kanal), kiedy(z.przerwano))}</small>
                {z.po_kopii && <small>{z.po_kopii === 'nic' ? P.nicNieWyszlo : P.mogloWyjsc}</small>}
              </span>
              <button type="button" className="ka-pill is-sm" onClick={() => void dokoncz(z)} disabled={trwa !== null}>
                {trwa === z.id && <CircleNotch size={14} className="ka-spin" />}
                {z.po_kopii ? P.jeszczeRaz : T.aplikacja.watek.dokoncz}
              </button>
              <button type="button" className="ka-przerwane-x" aria-label={P.ukryjTo(tekst)} title={P.ukryj} onClick={() => ukryj(z.id)}>
                <X size={16} />
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
