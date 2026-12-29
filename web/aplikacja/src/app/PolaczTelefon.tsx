/*
 * Telefon jako pilot do Kamila na komputerze.
 * - OknoTelefonu: w aplikacji na komputerze. Kod QR do zeskanowania aparatem telefonu, lista telefonów, „Odłącz”.
 * - PasekPilota: na sparowanym telefonie. Czy komputer jest teraz osiągalny, a jeśli nie, co się stanie ze zleceniami.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { apiAi, type ParowanieTelefonu, type StanTelefonu } from '../onboarding/apiAi';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { adresPolaczenia } from '../onboarding/serwery';
import { paraSerwera, useSprzedaz } from '../onboarding/serweryApi';
import { zapomnijParowanie, type StanPilota } from '../onboarding/telefon';
import { PytaniePowrotu } from '../konto/KamilWOknie';
import { wOknie } from '../onboarding/apiAi';
import { innyKomputer } from '../onboarding/gdzie';
import { opisStanu } from '../onboarding/telefonStan';
import { jestPrzyciskInstalacji, podpowiedzEkranu, subskrybujInstalacje, zainstaluj } from '../onboarding/telefonPwa';
import { Check, Dzwonek, Kopiuj, Odlacz, Telefon, X } from '../ui/ikony';
import { trescBledu } from '../onboarding/bledyApi';
import { LOKALIZACJA, T } from '../i18n';
import { sprawdzPowiadomienia, wlaczPowiadomienia, wylaczPowiadomienia } from '../onboarding/telefonPowiadomienia';
import { useOtworzSerwer } from './SerwerPodReka';
import { opisPowiadomien, type StanPowiadomien, type Srodowisko } from '../onboarding/telefonPush';

const kiedy = (iso: string | null) => {
  if (!iso) return T.telefon.jeszczeNie;
  const d = new Date(iso);
  const dzis = new Date().toDateString() === d.toDateString();
  return T.telefon.ostatnio(dzis ? T.telefon.dzis : d.toLocaleDateString(LOKALIZACJA), d.toLocaleTimeString(LOKALIZACJA, { hour: '2-digit', minute: '2-digit' }));
};

export function OknoTelefonu({ onClose }: { onClose: () => void }) {
  const okno = useOkno(onClose);
  const [stan, setStan] = useState<StanTelefonu | null>(null);
  const [kod, setKod] = useState<ParowanieTelefonu | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [skopiowany, setSkopiowany] = useState(false);
  const [trwa, setTrwa] = useState(false);
  const nowy = useRef<string | null>(null);
  // Link skopiowany: ktoś może go otworzyć na telefonie później, więc po zamknięciu okna parowanie zostaje.
  const linkSkopiowany = useRef(false);

  const odswiez = useCallback(
    () =>
      apiAi
        .telefon()
        .then((s) => {
          setStan(s);
          // Nowy telefon odezwał się pierwszy raz: kod QR już niepotrzebny.
          if (nowy.current && s.urzadzenia.some((u) => u.id === nowy.current && u.ostatnio)) {
            nowy.current = null;
            setKod(null);
          }
        })
        .catch((e: unknown) => setBlad(trescBledu(e))),
    [],
  );
  useEffect(() => {
    void odswiez();
    const t = window.setInterval(odswiez, 3000);
    return () => window.clearInterval(t);
  }, [odswiez]);
  // Okno zamknięte, a kodu nikt nie zeskanował: usuwamy to parowanie, żeby na liście nie wisiał telefon, którego nie ma.
  useEffect(
    () => () => {
      const id = nowy.current;
      if (!id || linkSkopiowany.current) return;
      // Ostatnie sprawdzenie: telefon mógł zeskanować kod przed chwilą, między odświeżeniami listy.
      void apiAi
        .telefon()
        .then((s) => (s.urzadzenia.some((u) => u.id === id && u.ostatnio) ? undefined : apiAi.odlaczTelefon(id)))
        .catch(() => undefined);
    },
    [],
  );

  const pokazKod = () => {
    setTrwa(true);
    setBlad(null);
    linkSkopiowany.current = false;
    apiAi
      .parujTelefon(T.telefon.nazwaNumer((stan?.urzadzenia.length ?? 0) + 1))
      .then((k) => {
        nowy.current = k.id;
        setKod(k);
        void odswiez();
      })
      .catch((e: unknown) => setBlad(trescBledu(e)))
      .finally(() => setTrwa(false));
  };
  const kopiuj = () => {
    if (!kod) return;
    void navigator.clipboard?.writeText(kod.adres).then(() => {
      linkSkopiowany.current = true;
      setSkopiowany(true);
      window.setTimeout(() => setSkopiowany(false), 2000);
    });
  };
  const odlacz = (id: string) => {
    if (kod && nowy.current === id) setKod(null);
    apiAi
      .odlaczTelefon(id)
      .then(odswiez)
      .catch((e: unknown) => setBlad(trescBledu(e)));
  };

  const P = T.telefon;
  // Telefon, którego kod jest teraz na ekranie, jeszcze nie jest połączony: pokazujemy go jako kod QR, nie na liście.
  const lista = stan?.urzadzenia.filter((u) => u.id !== nowy.current || u.ostatnio) ?? [];
  const ktorysPisal = lista.some((u) => u.ostatnio);
  const status = !stan ? null : !stan.polaczony ? P.laczePrzekaznik : ktorysPisal ? P.zPrzekaznikiem : P.czekaNaTelefon;
  return (
    <div className="ka-modal" {...tloZamyka(onClose)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg kt-dlg" role="dialog" aria-modal="true" aria-labelledby="kt-t">
        <header className="ka-dlg-head">
          <div>
            <h2 id="kt-t">{P.tytul}</h2>
          </div>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={T.wspolne.zamknij}>
            <X size={18} />
          </button>
        </header>

        {kod ? (
          <div className="kt-kod">
            <div className="kt-qr" role="img" aria-label={P.kodQr} dangerouslySetInnerHTML={{ __html: kod.qr_svg }} />
            <ol className="kt-kroki">
              {P.kroki.map((k) => (
                <li key={k}>{k}</li>
              ))}
            </ol>
            <p className="kt-uwaga">
              {P.kluczUwaga}{' '}
              <button type="button" className="kt-link" onClick={kopiuj}>
                {skopiowany ? (
                  <>
                    <Check size={14} /> {P.skopiowano}
                  </>
                ) : (
                  <>
                    <Kopiuj size={14} /> {P.kopiujLink}
                  </>
                )}
              </button>
            </p>
          </div>
        ) : (
          <div className="kt-start">
            <button type="button" className="ka-pill" onClick={pokazKod} disabled={trwa}>
              <Telefon size={16} /> {lista.length ? P.kolejny : P.pokazKod}
            </button>
          </div>
        )}

        {blad && (
          <p className="ka-dlg-note" role="alert">
            {blad}
          </p>
        )}

        {lista.length > 0 && (
          <section className="kt-lista" aria-label={P.polaczone}>
            <h3>{P.polaczone}</h3>
            <ul>
              {lista.map((u) => (
                <li key={u.id}>
                  <Telefon size={18} />
                  <span>
                    <b>{u.nazwa}</b>
                    <small>{kiedy(u.ostatnio)}</small>
                  </span>
                  <button type="button" className="ka-pill is-ghost is-sm" onClick={() => odlacz(u.id)}>
                    <Odlacz size={14} /> {T.wspolne.odlacz}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {status && (kod || lista.length > 0) && (
          <p className={`kt-stan${stan?.polaczony && ktorysPisal ? ' is-ok' : ''}`} role="status">
            <i aria-hidden="true" />
            {status}
          </p>
        )}
      </div>
    </div>
  );
}

export function PasekPilota({ stan }: { stan: StanPilota }) {
  const [otwarty, setOtwarty] = useState(false);
  const [wraca, setWraca] = useState(false);
  const otworzSerwer = useOtworzSerwer();
  const sprzedaz = useSprzedaz();
  const o = opisStanu(stan);
  // Okno Kamila z innego komputera stale mówi, gdzie on pracuje, bo wygląda tak samo jak Kamil tutaj.
  const naInnym = wOknie() ? innyKomputer : null;
  const bezKonta = stan.komputer === 'online' && stan.konta !== null && !stan.konta.some((k) => k.zalogowany);
  return (
    <div className="kt-pilot">
      <button type="button" className={`kt-pilot-btn ${o.klasa}`} onClick={() => setOtwarty((x) => !x)} aria-expanded={otwarty}>
        <i aria-hidden="true" />
        {naInnym ? `${T.kontoKamila.okno.pracujeNa(naInnym.nazwa)}${stan.komputer === 'online' ? '' : ` (${o.krotko})`}` : o.krotko}
      </button>
      {wraca && <PytaniePowrotu onNie={() => setWraca(false)} />}
      {otwarty && (
        <div className="kt-pilot-pop" role="status">
          <p>{o.dlugo}</p>
          {o.plany && sprzedaz && !naInnym && !paraSerwera() && (
            <p>
              {T.telefon.pilot.planyPrzed}{' '}
              <button type="button" className="ks-link" onClick={otworzSerwer}>
                {T.telefon.pilot.planyLink}
              </button>
              .
            </p>
          )}
          {bezKonta && (
            <p>
              {T.telefon.pilot.bezKonta}
              {paraSerwera() && (
                <>
                  {' '}
                  <a className="ks-link" href={adresPolaczenia('ai')}>
                    {T.serwer.polacz.ai}
                  </a>
                </>
              )}
            </p>
          )}
          {naInnym ? (
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => (setOtwarty(false), setWraca(true))}>
              {T.kontoKamila.okno.wroc}
            </button>
          ) : (
            <>
          <DodajDoEkranu />
          <Powiadomienia />
          <button
            type="button"
            className="ka-pill is-ghost is-sm"
            onClick={() => {
              if (!window.confirm(T.telefon.pilot.odlaczPytanie)) return;
              zapomnijParowanie();
              location.reload();
            }}
          >
            <Odlacz size={14} /> {T.telefon.pilot.odlaczTen}
          </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}

/** „Dodaj do ekranu początkowego”: na Androidzie systemowe okno instalacji, na iPhonie krótka instrukcja. */
function DodajDoEkranu() {
  const [, odswiez] = useState(0);
  useEffect(() => subskrybujInstalacje(() => odswiez((n) => n + 1)), []);
  const rada = podpowiedzEkranu();
  if (!rada && !jestPrzyciskInstalacji()) return null;
  return (
    <div className="kt-pilot-ekran">
      <b>{T.telefon.ekran.tytul}</b>
      {rada && <p>{rada}</p>}
      {jestPrzyciskInstalacji() && (
        <button type="button" className="ka-pill is-sm" onClick={() => void zainstaluj()}>
          <Telefon size={14} /> {T.telefon.ekran.dodaj}
        </button>
      )}
    </div>
  );
}

/** „Powiadomienia”: krótka wiadomość od komputera, gdy Kamil skończy albo czeka na zgodę (bez treści zlecenia). */
function Powiadomienia() {
  const [stan, setStan] = useState<{ stan: StanPowiadomien; opisSrodowiska: Srodowisko } | null>(null);
  const [pracuje, setPracuje] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  const odswiez = useCallback(() => void sprawdzPowiadomienia().then(setStan, () => undefined), []);
  useEffect(odswiez, [odswiez]);
  if (!stan) return null;
  const opis = opisPowiadomien(stan.opisSrodowiska);
  const zrob = async (f: () => Promise<void>) => {
    setPracuje(true);
    setBlad(null);
    try {
      await f();
    } catch (e) {
      setBlad(trescBledu(e));
    } finally {
      setPracuje(false);
      odswiez();
    }
  };
  return (
    <div className="kt-pilot-ekran" data-powiadomienia={stan.stan}>
      <b>{T.telefon.powiadomienia.tytul}</b>
      {opis && <p>{opis}</p>}
      <p>{T.telefon.powiadomienia.uspionyKomputer}</p>
      {stan.stan === 'mozna' && (
        <button type="button" className="ka-pill is-sm" disabled={pracuje} onClick={() => void zrob(wlaczPowiadomienia)}>
          <Dzwonek size={14} /> {pracuje ? T.telefon.powiadomienia.wlaczam : T.telefon.powiadomienia.wlacz}
        </button>
      )}
      {stan.stan === 'wlaczone' && (
        <button type="button" className="ka-pill is-ghost is-sm" disabled={pracuje} onClick={() => void zrob(wylaczPowiadomienia)}>
          <Dzwonek size={14} /> {pracuje ? T.telefon.powiadomienia.wylaczam : T.telefon.powiadomienia.wylacz}
        </button>
      )}
      {blad && (
        <p className="ka-dlg-note" role="alert">
          {blad}
        </p>
      )}
    </div>
  );
}
