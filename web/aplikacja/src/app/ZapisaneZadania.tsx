/*
 * „Zapisz jako gotowe zadanie” z menu własnej wiadomości i „Twoje gotowe zadania” na ekranie głównym.
 * Zapis idzie przez umiejętności (mojeZadania.ts), więc zmienia się je i usuwa w Wiedzy.
 */
import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { createPortal } from 'react-dom';
import { apiAi, type UmiejetnoscApi } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { useGdyKomputerWroci } from '../onboarding/powrotKomputera';
import { CaretRight, CircleNotch, Rozdzka, X } from '../ui/ikony';
import { T } from '../i18n';
import { Segmenty } from './czesci';
import { useTrwaDyktowanie } from './Dyktowanie';
import { doPola, ILE_MOICH, MAX_NAZWA, MAX_TRESC, naStart, nazwaZTekstu, opisZTekstu, zajeta } from './mojeZadania';
import { PoleGlosem } from './PoleGlosem';
import { naZywo } from './Ustawienia';
import './listy.css';
import './zapisaneZadania.css';

const t = T.mojeZadania;

/** Okno z menu własnej wiadomości. `cofnij` jest tylko przy nowym zadaniu: zastąpione przywraca się w Wiedzy. */
export function OknoZadania(p: { tekst: string; onClose: () => void; onZapisane: (nazwa: string, cofnij?: () => Promise<unknown>) => void }) {
  return createPortal(<Okno {...p} />, document.querySelector('.ka') ?? document.body); // kolory motywu są na .ka, a dymek wiadomości chowa się bez myszy
}

function Okno({ tekst, onClose, onZapisane }: Parameters<typeof OknoZadania>[0]) {
  const id = useId();
  const [nazwa, setNazwa] = useState(() => nazwaZTekstu(tekst));
  const [tresc, setTresc] = useState(tekst.trim());
  const [zakres, setZakres] = useState<'osoba' | 'zespol'>('osoba');
  const [blad, setBlad] = useState<string | null>(null);
  /** Nazwa, pod którą coś już jest: drugi klik zapisuje w tym miejscu. */
  const [zastap, setZastap] = useState<string | null>(null);
  const [robi, setRobi] = useState(false);
  const wToku = useRef(false);
  const pierwsze = useRef<HTMLInputElement | null>(null);
  const dyktuje = useTrwaDyktowanie();
  const ruszone = nazwa !== nazwaZTekstu(tekst) || tresc !== tekst.trim();
  const przypadkiem = () => !ruszone && !robi && !dyktuje && onClose();
  const okno = useOkno(przypadkiem, pierwsze);
  const gotowe = nazwa.trim().length >= 2 && !!tresc.trim();

  const zapisz = async (e: FormEvent) => {
    e.preventDefault();
    if (wToku.current || !gotowe || dyktuje) return;
    wToku.current = true;
    setRobi(true);
    setBlad(null);
    try {
      let pod = nazwa.trim();
      const [wlasne, biurowe] = await Promise.all([apiAi.umiejetnosci(), apiAi.gotoweUmiejetnosci()]);
      const jest = zajeta(pod, zakres, wlasne, biurowe);
      if (jest === 'gotowa') return setBlad(t.nazwaKamila);
      if (jest) {
        if (zastap !== jest.nazwa) return setZastap(jest.nazwa);
        pod = jest.nazwa; // wielkość liter jak dotąd, inaczej powstałoby drugie obok
      }
      // Pliki poprzedniej wersji należały do innego zadania; wracają razem z nią z historii.
      const usun_pliki = jest?.pliki.map((p) => p.sciezka) ?? [];
      const { id: nowe } = await apiAi.zapiszUmiejetnosc({ nazwa: pod, opis: opisZTekstu(tresc), tresc: tresc.trim(), zakres, usun_pliki });
      // Kto zapisuje zadanie pod nazwą wyłączonego, chce go używać.
      if (jest?.wlaczona === false) await apiAi.przelaczUmiejetnosc(nowe, true);
      onZapisane(pod, jest ? undefined : () => apiAi.usunUmiejetnosc(nowe));
    } catch (x) {
      setBlad(trescBledu(x, t.nieZapisano));
    } finally {
      wToku.current = false;
      setRobi(false);
    }
  };
  const zmiana = () => {
    setBlad(null);
    setZastap(null);
  };
  return (
    <div className="ka-modal" {...tloZamyka(przypadkiem)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg kl-dlg" role="dialog" aria-modal="true" aria-labelledby={`${id}-t`}>
        <header className="ka-dlg-head">
          <div>
            <h2 id={`${id}-t`}>{t.tytul}</h2>
            <p>{t.opis}</p>
          </div>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={T.wspolne.zamknij}>
            <X size={18} />
          </button>
        </header>
        <form onSubmit={(e) => void zapisz(e)}>
          <div className="kl-pola">
            <label>
              <span>{t.nazwa}</span>
              <input
                ref={pierwsze}
                className="ks-input"
                value={nazwa}
                maxLength={MAX_NAZWA}
                onFocus={(e) => e.target.select()}
                onChange={(e) => {
                  setNazwa(e.target.value);
                  zmiana();
                }}
              />
            </label>
            <div className="kmz-pole">
              <span id={`${id}-c`}>{t.tresc}</span>
              <PoleGlosem className="ks-textarea" rows={5} maxLength={MAX_TRESC} value={tresc} onTekst={setTresc} aria-labelledby={`${id}-c`} />
              <small>{t.trescOpis}</small>
            </div>
            <div className="kmz-pole">
              <span>{t.kto}</span>
              <Segmenty
                etykieta={t.kto}
                wartosc={zakres}
                onZmien={(z) => {
                  setZakres(z);
                  zmiana();
                }}
                opcje={[
                  { id: 'osoba', nazwa: T.umiejetnosci.form.tylkoJa },
                  { id: 'zespol', nazwa: T.umiejetnosci.form.zespol },
                ]}
              />
            </div>
          </div>
          <footer className="ka-dlg-foot kl-stopka">
            {blad && (
              <p role="alert" className="kw-blad">
                {blad}
              </p>
            )}
            {zastap && (
              <p role="alert" className="kmz-uwaga">
                {t.zajeta(zastap)}
              </p>
            )}
            <button type="button" className="ka-pill is-ghost" onClick={onClose}>
              {T.wspolne.anuluj}
            </button>
            <button type="submit" className="ka-pill" disabled={robi || dyktuje || !gotowe}>
              {robi && <CircleNotch size={14} className="ka-spin" />} {zastap ? t.zastap : T.wspolne.zapisz}
            </button>
          </footer>
        </form>
      </div>
    </div>
  );
}

/** Nad gotowymi zadaniami Kamila. Dopóki niczego nie ma albo nie da się wczytać, nie zajmuje miejsca. */
export function TwojeZadania({ onWybierz, onWszystkie }: { onWybierz: (tekst: string) => void; onWszystkie: () => void }) {
  const [lista, setLista] = useState<UmiejetnoscApi[] | null>(null);
  const wczytaj = useCallback(() => {
    if (naZywo()) apiAi.umiejetnosci().then((l) => setLista(naStart(l.filter((u) => u.wlaczona !== false))), () => {});
  }, []);
  useEffect(() => wczytaj(), [wczytaj]);
  useGdyKomputerWroci(lista ? null : wczytaj);
  if (!lista?.length) return null;
  return (
    <section className="ka-start" aria-label={t.naglowek}>
      <h2>{t.naglowek}</h2>
      <div className="ka-start-lista">
        {lista.slice(0, ILE_MOICH).map((u) => (
          <button key={u.id} type="button" onClick={() => onWybierz(doPola(u))}>
            <Rozdzka size={20} />
            <span>
              <b>{u.nazwa}</b>
              <small>{u.opis}</small>
            </span>
          </button>
        ))}
      </div>
      <button type="button" className="ka-start-poczta" onClick={onWszystkie}>
        {lista.length > ILE_MOICH ? t.wszystkie(lista.length) : t.zmien}
        <CaretRight size={14} />
      </button>
    </section>
  );
}
