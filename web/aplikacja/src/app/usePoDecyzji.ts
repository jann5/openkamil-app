/* Rozmowy z prawdziwym znakiem „Czeka na Ciebie”: reguła w poDecyzji.ts, stan kart w Zgoda.tsx. */
import { useEffect, useMemo, useRef, useSyncExternalStore } from 'react';
import { apiAi, BladApi, wAplikacji } from '../onboarding/apiAi';
import { pilotAktywny } from '../onboarding/telefon';
import { doDopytania, innaCzeka, obserwujStany, poDecyzji, prosbaCzeka, wersjaStanow, zglosStan, type Rozmowa } from './poDecyzji';
import { dopytajOKarty, kartaCzeka, useWersjaSzkicow } from './Zgoda';

const CO_ILE_MS = 30_000;
const SKAD = { karta: kartaCzeka, inna: innaCzeka };

/** Do pokazywania. Do zapisu (wspólne rozmowy, telefon) idzie dalej to, co jest w rozmowie. */
export function usePoDecyzji<Z extends Rozmowa & { archiwum?: boolean }>(zapisane: Z[]): Z[] {
  const karty = useWersjaSzkicow();
  const inne = useSyncExternalStore(obserwujStany, wersjaStanow);
  // Ten sam wynik to ta sama lista i te same rozmowy: karty odświeżają się co kilka sekund.
  const poprzednie = useRef<{ z: Map<Z, Z>; lista: Z[] }>({ z: new Map(), lista: [] });
  const rozmowy = useMemo(() => {
    const p = poprzednie.current;
    const lista = zapisane.map((z) => {
      const nowa = poDecyzji(z, SKAD);
      const byla = p.z.get(z);
      return byla && byla.status === nowa.status ? byla : nowa;
    });
    const ta = lista.length === p.lista.length && lista.every((z, i) => z === p.lista[i]) ? p.lista : lista;
    poprzednie.current = { z: new Map(zapisane.map((z, i) => [z, ta[i]])), lista: ta };
    return ta;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [zapisane, karty, inne]);

  const pytac = wAplikacji() || pilotAktywny();
  const o = pytac ? doDopytania(rozmowy, SKAD) : { karty: [], formularze: [], prosby: [] };
  const kluczKart = o.karty.join(' ');
  useEffect(() => {
    if (kluczKart) dopytajOKarty(kluczKart.split(' ').map(Number));
  }, [kluczKart]);

  // Formularz i prośba mogą się skończyć, gdy nikt nie patrzy na ich rozmowę: w komunikatorze, na telefonie albo same.
  const klucz = [...o.formularze.map((id) => `f ${id}`), ...o.prosby.map((id) => `p ${id}`)].join('|');
  useEffect(() => {
    if (!klucz) return;
    const sprawdz = () => {
      for (const [co, id] of klucz.split('|').map((x) => x.split(' ')))
        void (co === 'f' ? apiAi.formularz(id).then((f) => f.stan === 'czeka') : apiAi.prosba(id).then(prosbaCzeka)).then(
          (czeka) => zglosStan(id, czeka),
          (e: unknown) => e instanceof BladApi && e.kod === 404 && zglosStan(id, false),
        );
    };
    sprawdz();
    const t = window.setInterval(sprawdz, CO_ILE_MS);
    return () => window.clearInterval(t);
  }, [klucz]);
  return rozmowy;
}
