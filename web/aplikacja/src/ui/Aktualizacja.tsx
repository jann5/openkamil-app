import { useEffect, useState } from 'react';
import { T } from '../i18n';
import { mostAplikacji } from '../onboarding/gdzie';

/** Stan aktualizacji z aplikacji na komputer (desktop/aktualizacje.js). Na stronie w przeglądarce go nie ma. */
type Stan = { faza: 'brak' | 'dostepna' | 'pobieram' | 'czeka' | 'instaluje' | 'blad'; postep: number | null; blad: string | null };
type Most = {
  stan: () => Promise<Stan | null>;
  aktualizuj: () => Promise<Stan | null>;
  naZmiane: (f: (s: Stan) => void) => () => void;
};

const most = () => mostAplikacji<{ aktualizacja?: Most }>()?.aktualizacja;

/** Przycisk „Aktualizuj”: pokazuje się sam, gdy na stronie pobierania jest nowsza wersja aplikacji. */
export default function Aktualizacja() {
  const [stan, setStan] = useState<Stan | null>(null);
  useEffect(() => {
    const m = most();
    if (!m) return;
    m.stan().then((s) => s && setStan(s)).catch(() => {});
    return m.naZmiane(setStan);
  }, []);
  if (!stan || stan.faza === 'brak') return null;
  const zajety = stan.faza === 'pobieram' || stan.faza === 'instaluje';
  return (
    <div className="ok-aktualizacja" role="status">
      <span>
        {stan.faza === 'dostepna' && T.ui.aktualizacja.dostepna}
        {stan.faza === 'pobieram' && T.ui.aktualizacja.pobieram(stan.postep ?? 0)}
        {stan.faza === 'czeka' && T.ui.aktualizacja.czeka}
        {stan.faza === 'instaluje' && T.ui.aktualizacja.instaluje}
        {stan.faza === 'blad' && (stan.blad || T.ui.aktualizacja.nieUdalo)}
      </span>
      {!zajety && (
        <button type="button" onClick={() => most()?.aktualizuj()}>
          {stan.faza === 'blad' && T.wspolne.sprobujPonownie}
          {stan.faza === 'czeka' && T.ui.aktualizacja.teraz}
          {stan.faza === 'dostepna' && T.ui.aktualizacja.aktualizuj}
        </button>
      )}
    </div>
  );
}
