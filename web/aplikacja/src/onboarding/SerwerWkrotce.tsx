/*
 * „Serwer w UE wkrótce”: zamiast makiety stawiania serwera prosta lista oczekujących.
 * Formularz pokazuje się tylko, gdy centrala ma włączone zapisy i politykę prywatności; inaczej „Zapisy ruszą wkrótce”.
 */
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { T } from '../i18n';
import { wOknie } from './apiAi';
import { LinkWlasny } from './LinkWlasny';
import { wczytajTurnstile } from './turnstile';
import { ZAPISY_WYLACZONE, adresZgloszen, czytajStan, komunikatZapisu, poprawnyEmail, trescZgloszenia, type StanZgloszen } from './zgloszenie';

export function SerwerWkrotce({ onBack, onWlasny }: { onBack: () => void; onWlasny: () => void }) {
  const adres = adresZgloszen(wOknie(), location.origin);
  const [stan, setStan] = useState<StanZgloszen | null>(null);
  const [email, setEmail] = useState('');
  const [zgoda, setZgoda] = useState(false);
  const [pulapka, setPulapka] = useState('');
  const [token, setToken] = useState<string | null>(null);
  const [wysylam, setWysylam] = useState(false);
  const [wynik, setWynik] = useState<{ ok: boolean; tekst: string } | null>(null);
  const widget = useRef<HTMLDivElement>(null);
  const widgetId = useRef<string | undefined>(undefined);

  useEffect(() => {
    let zywy = true;
    fetch(adres, { cache: 'no-store', signal: AbortSignal.timeout(10000) })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => zywy && setStan(czytajStan(d)))
      .catch(() => zywy && setStan(ZAPISY_WYLACZONE));
    return () => {
      zywy = false;
    };
  }, [adres]);

  useEffect(() => {
    const klucz = stan?.wlaczone ? stan.turnstile : null;
    if (!klucz || !widget.current) return;
    let zywy = true;
    wczytajTurnstile()
      .then((t) => {
        if (!zywy || !widget.current) return;
        widgetId.current = t.render(widget.current, { sitekey: klucz, callback: setToken, 'expired-callback': () => setToken(null) }) ?? undefined;
      })
      .catch(() => zywy && setWynik({ ok: false, tekst: T.kreator.serwer.bezOchrony }));
    return () => {
      zywy = false;
    };
  }, [stan]);

  const wyslij = async (e: FormEvent) => {
    e.preventDefault();
    if (!stan?.wlaczone || wysylam) return;
    if (!poprawnyEmail(email)) return setWynik({ ok: false, tekst: T.kreator.serwer.zlyEmail });
    if (!zgoda) return setWynik({ ok: false, tekst: T.kreator.serwer.bezZgody });
    setWysylam(true);
    setWynik(null);
    try {
      const r = await fetch(adres, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(trescZgloszenia(email, pulapka, stan.turnstile ? token : null)),
        signal: AbortSignal.timeout(15000),
      });
      const d = (await r.json().catch(() => ({}))) as { detail?: unknown };
      const w = komunikatZapisu(r.status, d.detail);
      setWynik(w);
      if (w.ok) setEmail('');
      else if (stan.turnstile) {
        window.turnstile?.reset(widgetId.current);
        setToken(null);
      }
    } catch {
      setWynik({ ok: false, tekst: T.kreator.serwer.bezInternetu });
    } finally {
      setWysylam(false);
    }
  };

  const zapisane = wynik?.ok === true;
  return (
    <div className="ok-serwer-wkrotce">
      <ul className="ok-serwer-punkty">
        {T.kreator.serwer.punkty.map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ul>
      {stan === null ? (
        <p role="status" className="ok-aside">
          <span>{T.kreator.serwer.sprawdzam}</span>
        </p>
      ) : !stan.wlaczone ? (
        <p role="status" className="ok-aside">
          <span>{T.kreator.serwer.wkrotce}</span>
        </p>
      ) : zapisane ? (
        <p role="status" className="ok-aside">
          <span>{wynik.tekst}</span>
        </p>
      ) : (
        <form className="ok-serwer-form" onSubmit={wyslij} noValidate>
          <div className="ok-field">
            <input
              type="email"
              autoComplete="email"
              inputMode="email"
              maxLength={254}
              placeholder={T.kreator.serwer.twojEmail}
              aria-label={T.kreator.serwer.adresEmail}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          {/* Pole-pułapka: człowiek go nie widzi, automat zwykle wypełnia. */}
          <input className="ok-pulapka" type="text" name="www" tabIndex={-1} autoComplete="off" aria-hidden="true" value={pulapka} onChange={(e) => setPulapka(e.target.value)} />
          <label className="ok-zgoda">
            <input type="checkbox" checked={zgoda} onChange={(e) => setZgoda(e.target.checked)} />
            <span>
              {T.kreator.serwer.zgoda}{' '}
              <a href={stan.polityka ?? undefined} target="_blank" rel="noopener noreferrer">
                {T.kreator.serwer.polityka}
              </a>
              .
            </span>
          </label>
          {stan.turnstile && <div ref={widget} className="ok-turnstile" />}
          {wynik && (
            <p role="alert" className="ok-err">
              {wynik.tekst}
            </p>
          )}
          <div className="ok-actions">
            <button type="submit" className="ok-save" disabled={wysylam || (Boolean(stan.turnstile) && !token)}>
              {wysylam ? T.wspolne.zapisuje : T.kreator.serwer.dajZnac}
            </button>
          </div>
        </form>
      )}
      <LinkWlasny onWlasny={onWlasny} />
      <div className="ok-actions">
        <button type="button" className="ok-later" onClick={onBack}>
          {T.wspolne.wroc}
        </button>
      </div>
    </div>
  );
}
