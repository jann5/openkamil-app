/* „Połącz…” pod odpowiedzią: do zadania brakuje poczty, Notion, bazy albo innej aplikacji. Jeden przycisk prowadzi do
   podłączenia, a potem Kamil sam kończy zadanie (usePolaczenia.ts). „Gotowe” jest dopiero po otwarciu strony logowania albo gdy
   podłącza się w ustawieniach: na wypadek, gdyby Kamil tego nie zauważył. */
import { useContext, useId, useState } from 'react';
import { Zewnetrzny, Check, CircleNotch, Globus, X } from '../ui/ikony';
import { apiAi, type ProsbaApi, type UslugaPoczty } from '../onboarding/apiAi';
import { kartaLogowania } from '../onboarding/powrotLogowania';
import { trescBledu } from '../onboarding/bledyApi';
import { T } from '../i18n';
import { Kontekst } from './kontekst';
import { OtworzEkran, useEkranZTekstu } from './OtworzEkran';
import { STAN_KAFELKA } from './przejecieLogika';
import type { StronaUst } from './Ustawienia';
import { ZalogujPoczte } from './ZalogujPoczte';

const P = T.przejmij.polacz;

export function KafelekPolacz({ prosba: p, onZmiana }: { prosba: ProsbaApi; onZmiana: (nowa: ProsbaApi) => void }) {
  const [trwa, setTrwa] = useState('');
  const [otwarte, setOtwarte] = useState(false);
  const [blad, setBlad] = useState('');
  const ctx = useContext(Kontekst);
  const zTekstu = useEkranZTekstu(p.ekran ? null : p.opis);
  const tid = useId();
  const czeka = p.stan === 'czeka';
  const poczta = p.usluga === 'poczta';
  const logowania = p.logowania ?? [];
  const wUstawieniach = p.ekran && ctx ? () => ctx.idzUstawienia(p.ekran as StronaUst) : null;

  const zrob = async (co: string, praca: () => Promise<void>) => {
    setTrwa(co);
    setBlad('');
    try {
      await praca();
    } catch (e) {
      setBlad(trescBledu(e));
    } finally {
      setTrwa('');
    }
  };
  const zakoncz = (stan: 'zrobione' | 'anulowane') => void zrob(stan, async () => onZmiana(await apiAi.zakonczProsbe(p.id, stan)));
  const zaloguj = (usluga: string) =>
    void zrob(usluga, async () => {
      const karta = kartaLogowania();
      try {
        karta.idz((await apiAi.polaczZProsby(p.id, usluga)).adres);
      } catch (e) {
        karta.zamknij();
        throw e;
      }
      setOtwarte(true);
    });

  const opis = STAN_KAFELKA[p.stan] ?? STAN_KAFELKA.wygaslo;
  return (
    <section className={`ka-ask is-${czeka ? (trwa ? 'trwa' : 'czeka') : p.stan === 'zrobione' ? 'tak' : 'nie'}`} aria-labelledby={tid}>
      <div className="ka-ask-head">
        <span className="ka-ask-icon">
          <Globus size={18} />
        </span>
        <span className="ka-ask-title">
          <b id={tid}>{p.tytul}</b>
          <small>{czeka ? T.przejmij.stany.czeka : opis}</small>
        </span>
      </div>
      {czeka && (p.opis || otwarte) && (
        <div className="ka-ask-body">
          {p.opis && <p style={{ whiteSpace: 'pre-wrap' }}>{p.opis}</p>}
          {otwarte && <p role="status">{P.otwarte}</p>}
        </div>
      )}
      {czeka && (
        <div className="ka-ask-foot kp-zaloguj">
          <button type="button" className="ka-tool-btn" onClick={() => zakoncz('anulowane')} disabled={!!trwa}>
            <X size={15} />
            {T.wspolne.anuluj}
          </button>
          <span className="ka-ask-q" />
          {(otwarte || !logowania.length) && (
            <button type="button" className="ka-tool-btn" onClick={() => zakoncz('zrobione')} disabled={!!trwa}>
              {trwa === 'zrobione' ? <CircleNotch size={14} className="ka-spin" /> : <Check size={15} />}
              {T.wspolne.gotowe}
            </button>
          )}
          {poczta && logowania.length > 0 ? (
            <>
              {logowania.map((l) => (
                <ZalogujPoczte key={l.id} usluga={l.id as UslugaPoczty} />
              ))}
            </>
          ) : logowania.length > 0 ? (
            logowania.map((l) => (
              <button key={l.id} type="button" className="ka-pill" onClick={() => zaloguj(l.id)} disabled={!!trwa}>
                {trwa === l.id ? <CircleNotch size={16} className="ka-spin" /> : <Zewnetrzny size={16} />} {P.usluge(l.nazwa)}
              </button>
            ))
          ) : wUstawieniach ? (
            <button type="button" className="ka-pill" onClick={wUstawieniach}>
              {poczta ? P.poczte : p.usluga === 'baza' ? P.baze : p.nazwa ? P.usluge(p.nazwa) : P.bezNazwy}
            </button>
          ) : (
            zTekstu && <OtworzEkran ekran={zTekstu} glowny />
          )}
        </div>
      )}
      {(blad || p.blad) && (
        <p className="ka-ask-hint" role="alert">
          {blad || p.blad}
        </p>
      )}
    </section>
  );
}
