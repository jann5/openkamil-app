/*
 * „Specjaliści” na ekranie „Umiejętności”: jedno kliknięcie włącza gotową rolę dla całego zespołu, a pod nią są trzy
 * zlecenia na próbę. Obok stoją ci, których firma założyła sama. „Wypróbuj” i „Zmień” wstawiają treść do nowej rozmowy;
 * wysyła ją człowiek.
 */
import { useCallback, useEffect, useState } from 'react';
import { apiAi, type GotowySpecjalista } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { useGdyKomputerWroci } from '../onboarding/powrotKomputera';
import { CaretRight, CircleNotch, Rozdzka } from '../ui/ikony';
import { pasujeDo } from '../ui/szukanie';
import { LOKALIZACJA, T } from '../i18n';
import { ZdanieZEkranem } from './OtworzEkran';
import { UstGrupa, UstWiersz } from './czesci';
import type { UstCtx } from './Ustawienia';

const t = T.umiejetnosci.specjalisci;
const dzien = (s: string) => new Date(s).toLocaleDateString(LOKALIZACJA, { day: 'numeric', month: 'long' });

type Props = { szukaj: string; toast: UstCtx['toast']; zacznij: UstCtx['zacznij'] };

export function GotowiSpecjalisci({ szukaj, toast, zacznij }: Props) {
  const [stan, setStan] = useState<{ specjalisci: GotowySpecjalista[]; poczta: boolean } | null>(null);
  const [otwarty, setOtwarty] = useState<string | null>(null);
  const [jak, setJak] = useState(false);
  const [wlacza, setWlacza] = useState<string | null>(null);
  const [blad, setBlad] = useState<string | null>(null);

  // Bez tej listy (starszy serwer, brak połączenia) ekran umiejętności działa dalej, tylko bez tej części.
  const odswiez = useCallback(async () => {
    await apiAi.gotowiSpecjalisci().then(setStan, () => undefined);
  }, []);
  useEffect(() => {
    void odswiez();
  }, [odswiez]);
  useGdyKomputerWroci(stan ? null : odswiez);

  const przelacz = async ({ klucz, nazwa }: GotowySpecjalista, wlaczyc: boolean) => {
    setWlacza(klucz);
    setBlad(null);
    try {
      const x = await (wlaczyc ? apiAi.wlaczSpecjaliste(klucz) : apiAi.wylaczSpecjaliste(klucz));
      setStan((s) => s && { ...s, specjalisci: s.specjalisci.map((y) => (y.klucz === klucz ? x : y)) });
      otworz(wlaczyc ? x.klucz : null);
      if (wlaczyc) toast(x.nazwa === nazwa ? t.wlaczony(x.nazwa) : t.wrocilJako(nazwa, x.nazwa));
      else toast(t.wylaczony(x.nazwa), () => void przelacz(x, true));
      void odswiez(); // włączenie i wyłączenie przestawiają też inne pozycje
    } catch (e) {
      setBlad(trescBledu(e, wlaczyc ? t.nieWlaczono : t.nieWylaczono));
    } finally {
      setWlacza(null);
    }
  };
  const otworz = (klucz: string | null) => {
    setOtwarty(klucz);
    setJak(false);
  };

  const lista = (stan?.specjalisci ?? []).filter((x) => pasujeDo(`${x.nazwa} ${x.opis}`, szukaj));
  if (!stan || !lista.length) return null;
  return (
    <UstGrupa tytul={t.tytul} opis={t.opis}>
      {blad && (
        <p role="alert" className="kw-blad">
          {blad}
        </p>
      )}
      {lista.map((x) => (
        <div key={x.klucz} className="kp-fakt">
          <UstWiersz
            ikona={<Rozdzka size={18} />}
            nazwa={x.nazwa}
            opis={
              <>
                {x.opis}
                {x.wlaczony && (
                  <span className="ku-meta">
                    {t.jakWolac(x.nazwa)}
                    {!x.wspolny && ` ${t.tylkoTy}`}
                  </span>
                )}
                {!x.wlaczony && x.wroci_do && <span className="ku-meta">{t.wroci(dzien(x.wroci_do))}</span>}
              </>
            }
          >
            {x.wlaczony ? (
              <button
                type="button"
                className={`ka-ib ku-strzalka${otwarty === x.klucz ? ' is-on' : ''}`}
                aria-expanded={otwarty === x.klucz}
                aria-label={t.pokazCo(x.nazwa)}
                onClick={() => otworz(otwarty === x.klucz ? null : x.klucz)}
              >
                <CaretRight size={16} />
              </button>
            ) : (
              <button type="button" className="ka-pill is-sm" aria-label={t.wlaczCo(x.nazwa)} disabled={wlacza !== null} onClick={() => void przelacz(x, true)}>
                {wlacza === x.klucz && <CircleNotch size={14} className="ka-spin" />} {t.wlacz}
              </button>
            )}
          </UstWiersz>
          {x.wlaczony && otwarty === x.klucz && (
            <div className="ku-szczegoly" role="group" aria-label={x.nazwa}>
              {x.proby.map((p) => (
                <UstWiersz key={p.nazwa} nazwa={p.nazwa} opis={p.wynik}>
                  <button type="button" className="ka-pill is-ghost is-sm" aria-label={t.wyprobujCo(p.nazwa)} onClick={() => zacznij({ tekst: p.polecenie })}>
                    {t.wyprobuj}
                  </button>
                </UstWiersz>
              ))}
              {!stan.poczta && x.proby.length > 0 && <ZdanieZEkranem klasa="ku-meta" tekst={t.bezPoczty} />}
              <span className="ku-akcje">
                <button type="button" className="ka-pill is-ghost is-sm" aria-expanded={jak} onClick={() => setJak((j) => !j)}>
                  {t.jakPracuje}
                </button>
                <button type="button" className="ka-pill is-ghost is-sm" onClick={() => zacznij({ tekst: t.zmienTekst(x.nazwa) })}>
                  {t.zmien}
                </button>
                <button type="button" className="ka-pill is-ghost is-sm" aria-label={t.wylaczCo(x.nazwa)} disabled={wlacza !== null} onClick={() => void przelacz(x, false)}>
                  {t.wylacz}
                </button>
              </span>
              {jak && <pre>{[x.instrukcja || x.opis, x.wiedza.length ? `${t.wie}\n${x.wiedza.map((z) => `- ${z}`).join('\n')}` : ''].filter(Boolean).join('\n\n')}</pre>}
            </div>
          )}
        </div>
      ))}
    </UstGrupa>
  );
}
