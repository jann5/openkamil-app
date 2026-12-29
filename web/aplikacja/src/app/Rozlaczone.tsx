/* Nad polem wpisu: co się rozłączyło i „Napraw”. Najpierw Kamil próbuje sam, a gdy trzeba się zalogować, otwiera się logowanie. */
import { CircleNotch, Warning } from '@phosphor-icons/react';
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { apiAi, type Rozlaczone as Rzecz } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { useTuUstawiasz } from '../onboarding/powrotKomputera';
import { czekajacaNaprawa, obserwujNaprawe, wezNaprawe } from './naprawy';
import { odpytuj } from './odpytuj';
import { uruchomPonownie, usePrzegladarka } from './OknaKamila';
import { T } from '../i18n';

const CO_MS = 30_000;
const POTWIERDZENIE_MS = 4_000;

/** Strona, na której coś się łączy: gdy człowiek przyszedł z „Napraw”, od razu zaczyna logowanie. */
export function useDoNaprawy(rodzaje: readonly string[], gotowa: boolean, zacznij: (id: string, rodzaj: string) => void) {
  const cel = useSyncExternalStore(obserwujNaprawe, czekajacaNaprawa);
  useEffect(() => {
    const n = gotowa && cel ? wezNaprawe(rodzaje) : null;
    if (n) zacznij(n[1], n[0]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cel, gotowa]);
}

export function Rozlaczone({ napraw }: { napraw: (cel: string) => void }) {
  const N = T.naprawy;
  const wl = useTuUstawiasz();
  const [lista, setLista] = useState<Rzecz[]>([]);
  const [praca, setPraca] = useState<string | null>(null);
  const [odpowiedz, setOdpowiedz] = useState<{ cel: string; tekst: string; dziala: boolean } | null>(null);
  const { brak } = usePrzegladarka();
  const zyje = useRef(true);

  // Konto AI ma własny komunikat z wyborem innego konta (KlopotKonta).
  const wez = useCallback(async () => (await apiAi.naprawy()).filter((r) => r.cel !== 'ai' && !r.cel.startsWith('ai:')), []);
  useEffect(() => {
    zyje.current = true;
    if (!wl) return;
    const teraz = () => void wez().then((l) => zyje.current && setLista(l), () => undefined);
    teraz();
    window.addEventListener('focus', teraz);
    const stop = odpytuj({ coMs: CO_MS, pobierz: wez, wynik: setLista });
    return () => {
      zyje.current = false;
      window.removeEventListener('focus', teraz);
      stop();
    };
  }, [wl, wez]);

  // Naprawione: potwierdzenie chwilę zostaje, a potem pasek znika bez czekania na następne pytanie serwera.
  const gotowe = odpowiedz?.dziala ? odpowiedz.cel : null;
  useEffect(() => {
    if (!gotowe) return;
    const t = setTimeout(() => {
      setLista((l) => l.filter((r) => r.cel !== gotowe));
      setOdpowiedz(null);
    }, POTWIERDZENIE_MS);
    return () => clearTimeout(t);
  }, [gotowe]);

  const klik = async (cel: string) => {
    setPraca(cel);
    setOdpowiedz(null);
    try {
      const w = await apiAi.sprobujNaprawic(cel);
      if (!zyje.current) return;
      if (w.dziala || w.tekst) setOdpowiedz({ cel, tekst: w.dziala ? N.dziala : w.tekst!, dziala: w.dziala });
      else napraw(cel);
    } catch (e) {
      if (zyje.current) setOdpowiedz({ cel, tekst: trescBledu(e, N.nieSprawdzono), dziala: false });
    } finally {
      if (zyje.current) setPraca(null);
    }
  };

  if (!wl || (!lista.length && !brak)) return null;
  return (
    <div className="ka-klopot is-lista" role="status">
      <Warning size={16} weight="bold" aria-hidden="true" />
      <ul>
        {brak && (
          <li>
            <p>{N.przegladarka}</p>
            <button type="button" className="ka-pill is-sm" onClick={uruchomPonownie}>
              {N.uruchomPonownie}
            </button>
          </li>
        )}
        {lista.map((r) => {
          const sprawdz = r.cel === 'programy'; // naprawia to człowiek na swoim serwerze, tu tylko sprawdzamy
          const o = odpowiedz?.cel === r.cel ? odpowiedz : null;
          return (
            <li key={r.cel}>
              <p>{o ? `${r.nazwa}: ${o.tekst}` : r.opis}</p>
              {!o?.dziala && (
                <button type="button" className="ka-pill is-sm" disabled={praca !== null} aria-label={sprawdz ? `${N.sprawdz}: ${r.nazwa}` : N.naprawCo(r.nazwa)} onClick={() => void klik(r.cel)}>
                  {praca === r.cel && <CircleNotch size={14} className="ka-spin" />} {praca === r.cel ? N.sprawdzam : sprawdz ? N.sprawdz : N.napraw}
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
