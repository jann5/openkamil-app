/*
 * Wspólne części stron komunikatorów na żywo (Komunikatory.tsx): wczytanie stanu, „nie dociera, zrób to” i pole na kod bota.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { BladApi } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { BrandColor } from '../ui/Brand';
import { CircleNotch } from '../ui/ikony';
import { T } from '../i18n';
import { UstStrona } from './czesci';
import { odpytuj } from './odpytuj';
import { BEZ_PRZERWY, opisProblemu, type KomId, type Polaczenie } from './stanKomunikatora';

const t = T.komunikatory;
const CO_ILE = { problem: 10_000, dobrze: 30_000 };

/** Stan komunikatora z serwera Kamila. Podłączony odświeża się sam, więc strona mówi prawdę także po zerwaniu i powrocie. */
export function useStanKom<S>(pobierz: () => Promise<S>, ocen: (s: S) => Polaczenie, ustaw: (p: Polaczenie) => void) {
  const [st, setSt] = useState<S | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const zyje = useRef(true);

  const pokaz = (s: S) => {
    if (!zyje.current) return;
    setSt(s);
    ustaw(ocen(s));
  };
  const wczytaj = () => {
    setBlad(null);
    pobierz()
      .then(pokaz)
      .catch((e: unknown) => zyje.current && setBlad(trescBledu(e)));
  };

  useEffect(() => {
    zyje.current = true;
    wczytaj();
    return () => {
      zyje.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const { polaczony, problem } = st ? ocen(st) : { polaczony: false, problem: null };
  const coIle = problem ? CO_ILE.problem : polaczony ? CO_ILE.dobrze : 0;
  useEffect(() => {
    if (!coIle) return;
    return odpytuj({ coMs: coIle, pobierz, wynik: pokaz });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [coIle]);

  return { st, blad, pokaz, wczytaj, problem, zyje };
}

/** Pierwsze wczytanie: „Chwila…” albo błąd z przyciskiem, który naprawdę próbuje jeszcze raz. */
export function Wczytywanie({ id, opis, blad, onPonow }: { id: KomId; opis: string; blad: string | null; onPonow: () => void }) {
  return (
    <UstStrona tytul={t.kom[id].nazwa} opis={blad ? undefined : opis}>
      {blad ? (
        <div className="kk-hero">
          <p role="alert" className="kk-blad">
            {blad}
          </p>
          <button type="button" className="ka-pill is-sm" onClick={onPonow}>
            {T.wspolne.sprobujPonownie}
          </button>
        </div>
      ) : (
        <p role="status">
          <CircleNotch size={16} className="ka-spin" /> {t.chwila}
        </p>
      )}
    </UstStrona>
  );
}

/** Podłączony, ale nie działa: co się stało, jeden następny krok i przycisk (gdy człowiek ma co kliknąć). */
export function ProblemKom({ id, problem, children }: { id: KomId; problem: string; children?: ReactNode }) {
  const { tytul, opis } = opisProblemu(id, problem);
  return (
    <div className="kk-status is-uwaga" role={BEZ_PRZERWY.includes(problem) ? 'status' : 'alert'}>
      <span className="kk-logo is-sm">
        <BrandColor id={id} size={28} />
      </span>
      <span className="kk-status-txt">
        <b>{tytul}</b>
        <small>{opis}</small>
      </span>
      {children}
    </div>
  );
}

/** Pole na kod bota, którego firma założyła sama. Ten sam formularz przy pierwszym podłączeniu i przy wymianie kodu. */
export function KodBota({ id, przyklad, polacz }: { id: 'telegram' | 'discord'; przyklad: string; polacz: (kod: string) => Promise<void> }) {
  const slowa = t[id];
  const [kod, setKod] = useState('');
  const [lacze, setLacze] = useState(false);
  const [blad, setBlad] = useState<{ tytul?: string; opis: string } | null>(null);
  const zyje = useRef(true);
  useEffect(() => {
    zyje.current = true;
    return () => {
      zyje.current = false;
    };
  }, []);

  const wyslij = () => {
    const czysty = kod.trim();
    if (!czysty || lacze) return;
    setBlad(null);
    setLacze(true);
    polacz(czysty)
      .then(() => zyje.current && setKod(''))
      .catch((e: unknown) => zyje.current && setBlad(e instanceof BladApi && e.krok ? opisProblemu(id, e.krok, true) : { opis: trescBledu(e) }))
      .finally(() => zyje.current && setLacze(false));
  };

  return (
    <form
      className="kk-token"
      onSubmit={(e) => {
        e.preventDefault();
        wyslij();
      }}
    >
      <label>
        <b>{slowa.token}</b>
        <input
          className="ks-input is-wide"
          data-cel="polacz"
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={kod}
          onChange={(e) => setKod(e.target.value)}
          placeholder={przyklad}
        />
        <small>{slowa.tokenPomoc}</small>
      </label>
      {blad && (
        <p role="alert" className="kk-blad">
          {blad.tytul && <b>{blad.tytul}. </b>}
          {blad.opis}
        </p>
      )}
      <button type="submit" className="ka-pill kk-go" disabled={lacze || !kod.trim()}>
        {lacze ? <CircleNotch size={16} className="ka-spin" /> : <BrandColor id={id} size={16} />}
        {lacze ? slowa.lacze : slowa.polacz}
      </button>
    </form>
  );
}
