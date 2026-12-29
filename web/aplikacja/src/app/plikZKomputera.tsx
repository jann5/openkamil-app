/*
 * Plik Kamila na telefonie: leży na komputerze, więc „Pobierz” ściąga go kawałkami przez przekaźnik. Wspólne dla
 * karty pliku w rozmowie i listy „Pliki”.
 */
import { NOWA_KARTA } from './nowaKarta';
import { useEffect, useState } from 'react';
import { T } from '../i18n';
import { wOknie } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { pilot } from '../onboarding/telefon';
import { CircleNotch, DownloadSimple, Udostepnij } from '../ui/ikony';

type Stan = { proc: number } | { url: string; plik: File } | { blad: string } | null;

/** Okno na drugim komputerze: pobrany plik jest dopiero w pamięci okna, więc od razu pyta, gdzie go zapisać. */
function zapiszNaTymKomputerze(url: string, nazwa: string) {
  const a = Object.assign(document.createElement('a'), { href: url, download: nazwa });
  document.body.append(a);
  a.click();
  a.remove();
}

/** Pobieranie jednego pliku z komputera. Gotowy plik otwiera zwykły link (stuknięcie, więc przeglądarka telefonu go nie
 *  zablokuje), a „Udostępnij” daje arkusz systemu, gdy telefon go ma. */
export function usePlikZKomputera(klucz: string) {
  const [stan, setStan] = useState<Stan>(null);
  const url = stan && 'url' in stan ? stan.url : null;
  useEffect(() => () => {
    if (url) URL.revokeObjectURL(url);
  }, [url]);
  const pobierz = () => {
    setStan({ proc: 0 });
    pilot.pobierzPlik(klucz, (proc) => setStan({ proc })).then(
      (w) => {
        const gotowy = URL.createObjectURL(w.plik);
        setStan({ url: gotowy, plik: new File([w.plik], w.nazwa, { type: w.plik.type }) });
        if (wOknie()) zapiszNaTymKomputerze(gotowy, w.nazwa);
      },
      (e: unknown) => setStan({ blad: trescBledu(e) }),
    );
  };
  const plik = stan && 'plik' in stan ? stan.plik : null;
  const mozna = plik !== null && typeof navigator.canShare === 'function' && navigator.canShare({ files: [plik] });
  return {
    url,
    procent: stan && 'proc' in stan ? stan.proc : null,
    blad: stan && 'blad' in stan ? stan.blad : null,
    pobierz,
    udostepnij: mozna ? () => void navigator.share({ files: [plik] }).catch(() => undefined) : null,
  };
}

/** Przyciski przy pliku na liście „Pliki”: pobierz (z procentem), a potem otwórz i udostępnij. */
export function AkcjePlikuZKomputera({ klucz, nazwa, onBlad }: { klucz: string; nazwa: string; onBlad?: (tekst: string) => void }) {
  const { url, procent, blad, pobierz, udostepnij } = usePlikZKomputera(klucz);
  useEffect(() => {
    if (blad) onBlad?.(blad);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [blad]);
  const p = T.telefon.plik;
  if (url)
    return (
      <>
        <a className="ka-pill is-ghost is-sm" href={url} download={nazwa} {...NOWA_KARTA} aria-label={`${p.otworz}: ${nazwa}`}>
          {p.otworz}
        </a>
        {udostepnij && (
          <button type="button" className="kf-akcja" onClick={udostepnij} aria-label={`${p.udostepnij}: ${nazwa}`} title={p.udostepnij}>
            <Udostepnij size={17} />
          </button>
        )}
      </>
    );
  if (procent !== null)
    return (
      <span className="kf-procent" role="status" aria-label={p.pobieram(procent)}>
        <CircleNotch size={14} className="ka-spin" /> {procent}%
      </span>
    );
  return (
    <button type="button" className="kf-akcja" onClick={pobierz} aria-label={T.pliki.pobierzPlik(nazwa)} title={T.pliki.pobierz}>
      <DownloadSimple size={17} />
    </button>
  );
}
