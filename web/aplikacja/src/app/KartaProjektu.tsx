/*
 * Strona albo aplikacja od Kamila pod jego odpowiedzią: od razu działa i da się ją klikać. „Powiększ” rozciąga tę samą
 * ramkę na okno (popover), więc to, co człowiek zdążył w niej wpisać, zostaje. Na telefonie strona z komputera się nie
 * otworzy: tam jest obraz i zdanie, gdzie ją znaleźć.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { apiAi, type ProjektApi } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { pilotAktywny } from '../onboarding/telefon';
import { ArrowsClockwise, CircleNotch, Globus, Rozciagnij, Zewnetrzny, Zwin } from '../ui/ikony';
import { T } from '../i18n';
import type { ProjektWTekscie } from './podgladLogika';
import { RamkaPodgladu } from './RamkaPodgladu';

const P = T.projekty;

/** `obraz`: plik z podglądem, pokazywany, gdy strona się tu nie otworzy. `odRazu`: najnowsza odpowiedź uruchamia stronę sama. */
export function KartaProjektu({ p, odRazu, obraz }: { p: ProjektWTekscie; odRazu: boolean; obraz?: ReactNode }) {
  const naTelefonie = pilotAktywny();
  const [dane, setDane] = useState<ProjektApi | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [chce, setChce] = useState(odRazu);
  const [wczytana, setWczytana] = useState(false);
  const [proba, setProba] = useState(0);
  const [duza, setDuza] = useState(false);
  const karta = useRef<HTMLDivElement>(null);
  const przycisk = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (naTelefonie) return;
    let aktualne = true;
    apiAi.projekt(p.id).then(
      (d) => aktualne && setDane(d),
      (e: unknown) => aktualne && setBlad(trescBledu(e)),
    );
    return () => {
      aktualne = false;
    };
  }, [p.id, naTelefonie]);
  useEffect(() => {
    const el = karta.current;
    if (!duza || !el) return;
    el.showPopover();
    przycisk.current?.focus();
    const klawisz = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      setDuza(false);
    };
    document.addEventListener('keydown', klawisz);
    return () => {
      document.removeEventListener('keydown', klawisz);
      if (el.isConnected) el.hidePopover();
    };
  }, [duza]);

  const tytul = dane?.tytul ?? p.tytul;
  if (naTelefonie || blad)
    return (
      <>
        <div className="rp-karta is-nie-dziala">
          <div className="rp-glowa">
            <Globus size={20} />
            <span className="rp-nazwa">
              <b>{tytul}</b>
              <small>{blad ?? P.naKomputerze}</small>
            </span>
          </div>
        </div>
        {obraz}
      </>
    );
  return (
    <div ref={karta} popover="manual" className="rp-karta" role="group" aria-label={tytul}>
      <div className="rp-glowa">
        <Globus size={20} />
        <span className="rp-nazwa">
          <b title={tytul}>{tytul}</b>
          <small>{P.podpis}</small>
        </span>
        <span className="rp-akcje">
          {chce && dane && (
            <>
              <button type="button" className="ka-ib" onClick={() => (setWczytana(false), setProba((n) => n + 1))} aria-label={P.odNowa} title={P.odNowa}>
                <ArrowsClockwise size={16} />
              </button>
              <button ref={przycisk} type="button" className="ka-ib" onClick={() => setDuza((d) => !d)} aria-label={duza ? P.zmniejsz : P.powieksz} title={duza ? P.zmniejsz : P.powieksz}>
                {duza ? <Zwin size={16} /> : <Rozciagnij size={16} />}
              </button>
            </>
          )}
          <a className="ka-pill is-ghost is-sm" href={p.adres} target="_blank" rel="noopener noreferrer">
            <Zewnetrzny size={16} /> {P.wPrzegladarce}
          </a>
        </span>
      </div>
      <div className="rp-srodek">
        {!chce ? (
          <button type="button" className="ka-pill is-ghost" onClick={() => setChce(true)}>
            {P.uruchom}
          </button>
        ) : (
          <>
            {!wczytana && (
              <p className="rp-czeka" role="status">
                <CircleNotch size={20} className="ka-spin" /> {P.wczytuje}
              </p>
            )}
            {dane && <RamkaPodgladu key={proba} zrodlo={{ projekt: dane.adres }} tytul={tytul} naWczytana={() => setWczytana(true)} />}
          </>
        )}
      </div>
    </div>
  );
}
