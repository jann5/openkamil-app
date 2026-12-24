/*
 * Ustawienia › Zespół › „Zaproś zespół”: zaznaczasz osoby ze Slacka, a Kamil pisze do każdej prywatnie wiadomość
 * z jednym przyciskiem „Połącz swoje AI”. Wysyła tylko to kliknięcie.
 */
import { useEffect, useState } from 'react';
import { apiAi, type OsobaDoZaproszenia, type WynikZaproszenia } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { pasujeDo } from '../ui/szukanie';
import { T } from '../i18n';
import { UstWiersz } from './czesci';
import { ZdanieZEkranem } from './OtworzEkran';

const t = T.ustawienia.zespol;

/** Co wyszło z zaproszeń, zdaniami dla człowieka. */
export const zdanieOWyniku = (w: WynikZaproszenia) =>
  [
    w.wyslane.length && t.wyslano(w.wyslane.length),
    w.wczesniej.length && t.wczesniej(w.wczesniej.length),
    w.spoza.length && t.spoza(w.spoza.length),
    w.nie_wyszlo.length && t.nieWyszlo(w.nie_wyszlo.length),
  ]
    .filter(Boolean)
    .join(' ');

/** Tyle osób naraz przyjmuje serwer; następne można zaprosić od razu potem. */
const MAX_NARAZ = 30;

export function ZaprosZespol({ onKoniec, toast }: { onKoniec: () => void; toast: (s: string) => void }) {
  const [ludzie, setLudzie] = useState<OsobaDoZaproszenia[] | null>(null);
  const [wybrane, setWybrane] = useState<string[]>([]);
  const [szukaj, setSzukaj] = useState('');
  const [wysylam, setWysylam] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);

  useEffect(() => {
    let zyje = true;
    apiAi.ludzieZespolu().then(
      (l) => zyje && setLudzie(l),
      (e: Error) => zyje && setBlad(trescBledu(e)),
    );
    return () => {
      zyje = false;
    };
  }, []);

  const wyslij = () => {
    setWysylam(true);
    setBlad(null);
    apiAi.zaprosZespol(wybrane).then(
      (w) => {
        toast(zdanieOWyniku(w));
        onKoniec();
      },
      (e: Error) => {
        setWysylam(false);
        setBlad(trescBledu(e));
      },
    );
  };

  const widoczni = (ludzie ?? []).filter((o) => pasujeDo(o.nazwa, szukaj));
  return (
    <div className="ka-zapros">
      {blad && <ZdanieZEkranem klasa="ka-none" tekst={blad} />}
      {!ludzie && !blad && <p className="ka-none">{T.wspolne.wczytuje}</p>}
      {ludzie?.length === 0 && <p className="ka-none">{t.nieMaKogo}</p>}
      {ludzie && ludzie.length > 0 && (
        <>
          <p className="ka-none">{t.coDostana}</p>
          <input className="ks-input is-wide" type="text" value={szukaj} placeholder={t.szukajOsoby} aria-label={t.szukajOsoby} onChange={(e) => setSzukaj(e.target.value)} />
          <div className="ka-zapros-lista">
            {widoczni.map((o) => {
              const jest = wybrane.includes(o.id);
              return (
                <UstWiersz key={o.id} nazwa={o.nazwa} opis={o.stan === 'nowa' ? undefined : t.stany[o.stan]}>
                  <input
                    type="checkbox"
                    aria-label={o.nazwa}
                    checked={jest}
                    disabled={o.stan !== 'nowa' || wysylam || (!jest && wybrane.length >= MAX_NARAZ)}
                    onChange={() => setWybrane(jest ? wybrane.filter((x) => x !== o.id) : [...wybrane, o.id])}
                  />
                </UstWiersz>
              );
            })}
            {widoczni.length === 0 && <p className="ka-none">{t.nieZnalazlem}</p>}
          </div>
        </>
      )}
      <div className="ka-zapros-akcje">
        <button type="button" className="ka-pill is-ghost is-sm" onClick={onKoniec}>
          {T.wspolne.anuluj}
        </button>
        {ludzie && ludzie.length > 0 && (
          <button type="button" className="ka-pill is-sm" disabled={!wybrane.length || wysylam} onClick={wyslij}>
            {wysylam ? t.wysylam : t.wyslij(wybrane.length)}
          </button>
        )}
      </div>
    </div>
  );
}
