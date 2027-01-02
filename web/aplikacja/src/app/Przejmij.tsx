/* „Przejmij przeglądarkę”: kafelek pod odpowiedzią, gdy Kamil prosi o pomoc na stronie (logowanie, kod, captcha…).
   Przycisk otwiera podgląd karty Kamila na żywo: człowiek loguje się sam, a po „Gotowe” Kamil wraca do zlecenia. */
import { useEffect, useId, useRef, useState } from 'react';
import { Check, CircleNotch, Globus, X } from '../ui/ikony';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { ADRES_KAMILA_LOKALNIE, apiAi, BladApi, kamilNaKomputerze, type ProsbaApi } from '../onboarding/apiAi';
import { prosbaCzeka, zglosStan } from './poDecyzji';
import { STAN_KAFELKA, czyKoniec, odpowiedzPodgladu } from './przejecieLogika';
import { trescBledu } from '../onboarding/bledyApi';
import { T } from '../i18n';
import { oknoLogowania, pilot, pilotAktywny, zalogujeszStad } from '../onboarding/telefon';
import { ProsbaNaTelefonie } from './ZalogujZTelefonu';
import { biletZAdresu } from './przejecieZdalnie';
import { OtworzEkran, useEkranZTekstu } from './OtworzEkran';

type Props = {
  prosba: ProsbaApi;
  onWznow: (polecenie: string) => void;
  /** „Gotowe”, ale strona nadal chce logowania: kto umie zacząć od nowa, przejmuje to zdanie zamiast wznawiać. */
  onNieudane?: (zdanie: string) => void;
  /** Prośba się skończyła: w rozmowie mogła właśnie ruszyć praca. */
  onKoniec?: () => void;
};

export function KafelekProsby({ prosba, onWznow, onNieudane, onKoniec }: Props) {
  const [p, setP] = useState(prosba);
  const [trwa, setTrwa] = useState<'zrobione' | 'anulowane' | null>(null);
  const [komunikat, setKomunikat] = useState<string>();
  const [podglad, setPodglad] = useState(false);
  const wznowiono = useRef(false);
  const tid = useId();
  const czeka = p.stan === 'czeka';
  const zPrzegladarki = p.rodzaj !== 'mozliwosc';
  const ekran = useEkranZTekstu(zPrzegladarki ? null : p.opis);

  // Po „Gotowe” (tu, w podglądzie albo w samym oknie Kamila) do zadania wraca serwer. Gdy nie może, daje polecenie, a
  // z kilku otwartych okien i telefonów bierze je jedno.
  const wznow = async (nowa: ProsbaApi, polecenie: string) => {
    wznowiono.current = true;
    let moje: string | null;
    try {
      moje = (await apiAi.wznowProsbe(nowa.id)).polecenie;
    } catch (e) {
      // Kamil na komputerze w starszej wersji nie zna tej drogi z telefonu.
      if (!(e instanceof BladApi && e.kod === 403)) {
        wznowiono.current = false;
        return;
      }
      moje = polecenie;
    }
    setP({ ...nowa, polecenie: null });
    zglosStan(nowa.id, false);
    if (moje) onWznow(moje);
  };

  const przyjmij = (nowa: ProsbaApi) => {
    if (wznowiono.current) return;
    setP(nowa);
    zglosStan(nowa.id, prosbaCzeka(nowa));
    if (nowa.blad && onNieudane) {
      onNieudane(nowa.blad);
      wznowiono.current = true;
      return;
    }
    if (czyKoniec(nowa.stan)) {
      setPodglad(false);
      if (czeka) onKoniec?.();
    }
    if (nowa.stan === 'zrobione' && nowa.polecenie) void wznow(nowa, nowa.polecenie);
  };

  const przyjmijRef = useRef(przyjmij);
  przyjmijRef.current = przyjmij;
  const sprawdz = () => apiAi.prosba(p.id).then((n) => przyjmijRef.current(n), () => undefined);

  // Człowiek mógł skończyć w samym oknie Kamila: sprawdzamy co kilka sekund, póki prośba czeka.
  const pytac = czeka || (p.stan === 'zrobione' && !!p.polecenie);
  useEffect(() => {
    if (!pytac) return;
    const t = setInterval(() => {
      if (!document.hidden) void apiAi.prosba(p.id).then((n) => przyjmijRef.current(n), () => undefined);
    }, 4000);
    return () => clearInterval(t);
  }, [pytac, p.id]);

  const zakoncz = async (stan: 'zrobione' | 'anulowane') => {
    setTrwa(stan);
    setKomunikat(undefined);
    try {
      przyjmij(await apiAi.zakonczProsbe(p.id, stan));
    } catch (e) {
      setKomunikat(trescBledu(e));
    } finally {
      setTrwa(null);
    }
  };

  const otworz = () => {
    if (!p.adres) return;
    // Okno aplikacji ma ten sam adres co Kamil: podgląd w okienku. Strona w internecie: osobna karta na tym komputerze.
    if (pilotAktywny()) setPodglad(true);
    else if (kamilNaKomputerze()) window.open(`${ADRES_KAMILA_LOKALNIE}${p.adres}`, '_blank', 'noopener');
    else setPodglad(true);
  };

  const bilet = pilotAktywny() ? biletZAdresu(p.adres) : null;
  const zPolami = zalogujeszStad(pilot.stan.umie); // telefon: pola zamiast obrazu strony
  const opis = STAN_KAFELKA[p.stan] ?? STAN_KAFELKA.wygaslo;
  return (
    <section className={`ka-ask is-${czeka ? (trwa ? 'trwa' : 'czeka') : p.stan === 'zrobione' ? 'tak' : 'nie'}`} aria-labelledby={tid}>
      <div className="ka-ask-head">
        <span className="ka-ask-icon">
          <Globus size={18} />
        </span>
        <span className="ka-ask-title">
          <b id={tid}>
            <Barwa barwa={p.barwa} />
            {p.tytul}
          </b>
          <small>{czeka ? (zPrzegladarki ? T.przejmij.czeka : T.przejmij.stany.czeka) : opis}</small>
        </span>
      </div>
      {czeka && (
        <div className="ka-ask-body">
          {p.opis && <p style={{ whiteSpace: 'pre-wrap' }}>{p.opis}</p>}
          {!(zPrzegladarki && zPolami) && <p>{zPrzegladarki ? T.przejmij.jak : T.przejmij.jakMozliwosc}</p>}
        </div>
      )}
      <div className="ka-ask-foot">
        {czeka ? (
          <>
            <button type="button" className="ka-tool-btn" onClick={() => void zakoncz('anulowane')} disabled={!!trwa}>
              <X size={15} />
              {T.wspolne.anuluj}
            </button>
            <span className="ka-ask-q" />
            <button type="button" className="ka-tool-btn" onClick={() => void zakoncz('zrobione')} disabled={!!trwa}>
              {trwa === 'zrobione' ? <CircleNotch size={14} className="ka-spin" /> : <Check size={15} />}
              {T.wspolne.gotowe}
            </button>
            {ekran && <OtworzEkran ekran={ekran} glowny />}
            {zPrzegladarki && (
              <button type="button" className="ka-pill" onClick={otworz} disabled={!!trwa || !p.adres}>
                <Globus size={16} /> {p.logowanie && oknoLogowania(pilot.stan.umie) ? T.przejmij.zalogujTutaj.tutaj : zPolami ? T.przejmij.zTelefonu.tutaj : T.przejmij.przejmij}
              </button>
            )}
          </>
        ) : (
          <span className={`ka-ask-done${p.stan === 'zrobione' ? '' : ' is-no'}`}>
            {p.stan === 'zrobione' ? <Check size={16} weight="bold" /> : <X size={16} />}
            {opis}
          </span>
        )}
      </div>
      {(komunikat ?? p.blad) && (
        <p className="ka-ask-hint" role="alert">
          {komunikat ?? p.blad}
        </p>
      )}
      {podglad && bilet && (
        <ProsbaNaTelefonie
          bilet={bilet}
          onKoniec={() => {
            setPodglad(false);
            void sprawdz();
          }}
          onClose={() => setPodglad(false)}
        />
      )}
      {podglad && p.adres && !pilotAktywny() && <OknoPodgladu adres={p.adres} tytul={p.tytul} barwa={p.barwa} onKoniec={() => void sprawdz()} onClose={() => setPodglad(false)} />}
    </section>
  );
}

/** Kropka w kolorze przeglądarki (ta sama co w pasku jej okna). Nazwa jest w tytule, więc czytnik ekranu ją pomija. */
function Barwa({ barwa }: { barwa?: string | null }) {
  return barwa ? <span className="ka-barwa" style={{ background: barwa }} aria-hidden="true" /> : null;
}

function OknoPodgladu({ adres, tytul, barwa, onKoniec, onClose }: { adres: string; tytul: string; barwa?: string | null; onKoniec: () => void; onClose: () => void }) {
  const okno = useOkno(onClose);
  const tid = useId();
  const ramka = useRef<HTMLIFrameElement>(null);
  const koniec = useRef(onKoniec);
  koniec.current = onKoniec;
  useEffect(() => {
    // Strona podglądu kończy się sama („Gotowe”, „Anuluj”, wygaśnięcie): kafelek pyta serwer o nowy stan.
    const sluchaj = (e: MessageEvent) => {
      if (e.source !== ramka.current?.contentWindow || e.origin !== location.origin) return;
      if (odpowiedzPodgladu(e.data) !== undefined) koniec.current();
    };
    window.addEventListener('message', sluchaj);
    return () => window.removeEventListener('message', sluchaj);
  }, []);
  return (
    <div className="ka-modal" {...tloZamyka(onClose)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg ka-podglad" role="dialog" aria-modal="true" aria-labelledby={tid}>
        <header className="ka-dlg-head">
          <div>
            <h2 id={tid}>{T.przejmij.przegladarka}</h2>
            <p>
              <Barwa barwa={barwa} />
              {tytul}
            </p>
          </div>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={T.przejmij.zamknijPodglad}>
            <X size={18} />
          </button>
        </header>
        <iframe ref={ramka} className="ka-podglad-ramka" src={adres} title={T.przejmij.strona} />
      </div>
    </div>
  );
}
