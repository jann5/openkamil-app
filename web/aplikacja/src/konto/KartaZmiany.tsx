/*
 * Zmiana konta, która czeka: zapowiedziane usunięcie albo nowy mail. Widać ją w każdym oknie na tym koncie, dopóki ktoś jej
 * nie odwoła. Komputer, który założył konto, dostaje pytanie, bo tylko jego człowiek może je usunąć od razu.
 */
import { useState, type ReactNode } from 'react';
import { T } from '../i18n';
import type { DoUsuniecia } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { opisZmiany } from './dane';
import { OknoPytania } from './KontoUstawienia';
import { odswiezZmiane, rozstrzygnijUsuniecie, useLaczenie, usePilnujZmiany } from './laczenie';
import { zrodlo } from './zrodlo';
import './konto.css';

const Pasek = ({ tytul, opis, children }: { tytul: string; opis: string; children: ReactNode }) => (
  <section className="kn-pasek" role="status">
    <div>
      <h2>{tytul}</h2>
      <p>{opis}</p>
    </div>
    <div className="kn-akcje">{children}</div>
  </section>
);

/** Nad każdą stroną aplikacji. `wKoncie`: Ustawienia › Konto pokazują tę samą zmianę u siebie, więc zostaje tylko pytanie. */
export default function KartaZmiany({ wKoncie, toast }: { wKoncie: boolean; toast: (t: string) => void }) {
  usePilnujZmiany();
  const { zmiana, usuniecia } = useLaczenie();
  const [pracuje, setPracuje] = useState(false);
  const [pyta, setPyta] = useState<DoUsuniecia | null>(null);
  const U = T.kontoKamila.ustawienia;
  const zrob = async (f: () => Promise<string>) => {
    if (pracuje) return;
    setPracuje(true);
    try {
      toast(await f());
    } catch (e) {
      toast(trescBledu(e, U.nieUdalo));
    }
    await odswiezZmiane();
    setPracuje(false);
  };
  const decyzja = (p: DoUsuniecia, usun: boolean) => void zrob(async () => ((await rozstrzygnijUsuniecie(p, usun)).usuniete ? U.usunieto : U.odwolano));
  if (usuniecia.length > 0)
    return (
      <>
        {usuniecia.map((p) => (
          <Pasek key={`${p.konto}/${p.od}`} tytul={U.prosiUsun(p.mail)} opis={U.prosiUsunOpis}>
            <button type="button" className="ka-pill is-ghost is-sm" disabled={pracuje} onClick={() => setPyta(p)}>
              {U.usun}
            </button>
            <button type="button" className="ka-pill is-sm" disabled={pracuje} onClick={() => decyzja(p, false)}>
              {U.zostawKonto}
            </button>
          </Pasek>
        ))}
        {pyta && <OknoPytania grozne tytul={U.usunPytanie} opis={U.usunSkutek} tak={U.usun} nie={T.wspolne.anuluj} onTak={() => (setPyta(null), decyzja(pyta, true))} onNie={() => setPyta(null)} />}
      </>
    );
  if (!zmiana || wKoncie) return null;
  return (
    <Pasek {...opisZmiany(zmiana)}>
      <button type="button" className="ka-pill is-sm" disabled={pracuje} onClick={() => void zrob(() => zrodlo.odwolajZmiane().then(() => U.odwolano))}>
        {U.odwolaj}
      </button>
    </Pasek>
  );
}
