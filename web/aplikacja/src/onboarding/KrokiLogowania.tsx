/*
 * Łączenie konta AI, gdy człowiek ma przeglądarkę gdzie indziej niż serwer Kamila (serwer zespołu, tunel): trzy proste kroki
 * z małym obrazkiem, gdzie na stronie dostawcy jest to, co trzeba skopiować. Bez żargonu technicznego.
 * Na komputerze lokalnym ten widok nie jest używany: tam logowanie kończy się samo, bez żadnego kodu.
 */
import { useEffect, useRef, useState, type ClipboardEvent, type FormEvent, type ReactNode } from 'react';
import { Check, Copy } from '@phosphor-icons/react';
import { Spinner } from './PolaczKonto';
import type { StartLogowania } from './apiAi';
import { T } from '../i18n';

/** „state” z adresu logowania (losowy znacznik tej jednej próby). */
function stanLogowania(adres: string): string | null {
  try {
    return new URL(adres).searchParams.get('state');
  } catch {
    return null;
  }
}

/** Czy tekst ze schowka to kod albo adres zwrotny z tej konkretnej próby logowania. Bez tego nic nie wysyłamy. */
export function pasujeDoLogowania(t: string, info: Pick<StartLogowania, 'adres' | 'dostawca' | 'wklej'>): boolean {
  if (!t || t.length > 4000) return false;
  const stan = stanLogowania(info.adres);
  const zeStanem = !!stan && stan.length >= 8 && (t.endsWith(`#${stan}`) || (t.includes('code=') && t.includes(`state=${encodeURIComponent(stan)}`)));
  if (info.wklej === 'adres') return zeStanem;
  if (info.dostawca === 'gemini') return zeStanem || /^4\/[\w-]{20,}$/.test(t);
  return zeStanem;
}

/** Mały obrazek: strona dostawcy z kodem i przyciskiem „Kopiuj”. */
function ObrazekKod() {
  return (
    <svg className="ok-podglad" viewBox="0 0 320 112" role="img" aria-label={T.polaczKonto.kroki.obrazekKod}>
      <rect x="1" y="1" width="318" height="110" rx="8" className="p-okno" />
      <rect x="1" y="1" width="318" height="20" rx="8" className="p-pasek" />
      <circle cx="14" cy="11" r="3" className="p-kropka" />
      <circle cx="26" cy="11" r="3" className="p-kropka" />
      <circle cx="38" cy="11" r="3" className="p-kropka" />
      <rect x="24" y="36" width="140" height="7" rx="3" className="p-linia" />
      <rect x="24" y="52" width="104" height="7" rx="3" className="p-linia" />
      <rect x="24" y="72" width="178" height="26" rx="6" className="p-pole" />
      <text x="36" y="90" className="p-kod">
        ••••-••••-••••
      </text>
      <rect x="214" y="72" width="76" height="26" rx="6" className="p-przycisk" />
      <text x="252" y="89" textAnchor="middle" className="p-przycisk-tekst">
        {T.wspolne.kopiuj}
      </text>
    </svg>
  );
}

/** Mały obrazek: strona z komunikatem o błędzie i podświetlony pasek adresu, który trzeba skopiować. */
function ObrazekAdres() {
  return (
    <svg className="ok-podglad" viewBox="0 0 320 112" role="img" aria-label={T.polaczKonto.kroki.obrazekAdres}>
      <rect x="1" y="1" width="318" height="110" rx="8" className="p-okno" />
      <rect x="1" y="1" width="318" height="38" rx="8" className="p-pasek" />
      <circle cx="14" cy="12" r="3" className="p-kropka" />
      <circle cx="26" cy="12" r="3" className="p-kropka" />
      <circle cx="38" cy="12" r="3" className="p-kropka" />
      <rect x="10" y="20" width="300" height="15" rx="7" className="p-adres" />
      <text x="20" y="31" className="p-adres-tekst">
        127.0.0.1:1455/auth/callback?code=…
      </text>
      <text x="160" y="68" textAnchor="middle" className="p-blad-tytul">
        {T.polaczKonto.kroki.nieMoznaPolaczyc}
      </text>
      <text x="160" y="86" textAnchor="middle" className="p-blad-opis">
        {T.polaczKonto.kroki.toNormalne}
      </text>
    </svg>
  );
}

function Krok({ nr, gotowy, tytul, children }: { nr: number; gotowy?: boolean; tytul: string; children?: ReactNode }) {
  return (
    <li className={`ok-krok${gotowy ? ' is-done' : ''}`}>
      <span className="ok-krok-nr" aria-hidden="true">
        {gotowy ? <Check size={12} weight="bold" /> : nr}
      </span>
      <div className="ok-krok-tresc">
        <b>{tytul}</b>
        {children}
      </div>
    </li>
  );
}

export function KopiujKod({ kod }: { kod: string }) {
  const [skopiowano, setSkopiowano] = useState(false);
  return (
    <span className="ok-code is-big">
      <code>{kod}</code>
      <button
        type="button"
        className="ok-small"
        onClick={() => {
          void navigator.clipboard?.writeText(kod).then(
            () => {
              setSkopiowano(true);
              window.setTimeout(() => setSkopiowano(false), 2500);
            },
            () => {},
          );
        }}
      >
        {skopiowano ? (
          <>
            <Check size={14} weight="bold" /> {T.wspolne.skopiowano}
          </>
        ) : (
          <>
            <Copy size={14} /> {T.wspolne.kopiuj}
          </>
        )}
      </button>
    </span>
  );
}

export function KrokiLogowania({
  nazwa,
  info,
  val,
  setVal,
  busy,
  onWyslij,
  onMetoda,
  link,
}: {
  nazwa: string;
  info: StartLogowania;
  val: string;
  setVal: (v: string) => void;
  busy: boolean;
  /** Wysyła wklejony tekst (z pola albo wprost ze schowka). */
  onWyslij: (tekst: string) => void;
  onMetoda: (m: 'adres' | 'kod') => void;
  link: (tekst: string) => ReactNode;
}) {
  const K = T.polaczKonto.kroki;
  const wklejAdres = info.wklej === 'adres';
  const kodJednorazowy = info.metoda === 'kod' && !!info.kod_urzadzenia;
  const [schowekInfo, setSchowekInfo] = useState<string | null>(null);
  const wyslane = useRef<string | null>(null);
  const busyRef = useRef(busy);
  busyRef.current = busy;

  // Po powrocie do tej karty Kamil sam bierze kod ze schowka, więc nie trzeba go wklejać. Wysyła tylko tekst, który pasuje
  // do TEGO logowania (Claude i ChatGPT: ten sam „state” co w adresie logowania; Gemini: kształt kodu Google). Inna treść
  // schowka nigdy nie wychodzi z przeglądarki.
  const czytajSchowek = async (zKlikniecia: boolean) => {
    if (busyRef.current || !navigator.clipboard?.readText) return;
    let t: string;
    try {
      t = (await navigator.clipboard.readText()).replace(/\s+/g, '');
    } catch {
      if (zKlikniecia) setSchowekInfo(K.bezSchowka);
      return;
    }
    if (pasujeDoLogowania(t, info) && t !== wyslane.current) {
      wyslane.current = t;
      setSchowekInfo(null);
      onWyslij(t);
    } else if (zKlikniecia) {
      setSchowekInfo(wklejAdres ? K.schowekBezAdresu : K.schowekBezKodu);
    }
  };
  useEffect(() => {
    if (kodJednorazowy) return;
    const poPowrocie = () => {
      if (document.visibilityState === 'visible') void czytajSchowek(false);
    };
    window.addEventListener('focus', poPowrocie);
    document.addEventListener('visibilitychange', poPowrocie);
    return () => {
      window.removeEventListener('focus', poPowrocie);
      document.removeEventListener('visibilitychange', poPowrocie);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [info.adres, kodJednorazowy]);

  const poWklejeniu = (e: ClipboardEvent<HTMLInputElement>) => {
    const t = e.clipboardData.getData('text').trim();
    if (!t || busy) return;
    e.preventDefault(); // wklejone od razu idzie do Kamila, nie zostaje w polu
    setVal('');
    onWyslij(t);
  };
  const wyslij = (e: FormEvent) => {
    e.preventDefault();
    if (val.trim()) onWyslij(val.trim());
  };

  return (
    <ol className="ok-kroki">
      <Krok nr={1} gotowy tytul={K.zalogujW(nazwa)}>
        <span>
          {K.otworzylaSie} {link(K.otworzTutaj)}.
        </span>
      </Krok>

      {kodJednorazowy ? (
        <>
          <Krok nr={2} tytul={K.skopiujKod}>
            <KopiujKod kod={info.kod_urzadzenia!} />
            <span>{K.kodWSchowku}</span>
          </Krok>
          <Krok nr={3} tytul={K.wklejNaStronie(nazwa)}>
            <span>
              <Spinner /> {K.wklejKodOpis}
            </span>
          </Krok>
        </>
      ) : (
        <>
          <Krok nr={2} tytul={wklejAdres ? K.skopiujAdres : K.skopiujKod}>
            <span>{wklejAdres ? K.skopiujAdresOpis : K.skopiujKodOpis}</span>
            {wklejAdres ? <ObrazekAdres /> : <ObrazekKod />}
          </Krok>
          <Krok nr={3} tytul={K.wrocDoKarty}>
            <span>
              <Spinner /> {wklejAdres ? K.samWezmieAdres : K.samWezmieKod}
            </span>
            <button type="button" className="ok-small is-dark" disabled={busy} onClick={() => void czytajSchowek(true)}>
              {busy ? <><Spinner /><span className="ok-sr">{T.wspolne.laczy}</span></> : wklejAdres ? K.wklejAdresZeSchowka : K.wklejKodZeSchowka}
            </button>
            {schowekInfo && <span role="status">{schowekInfo}</span>}
            <span>{K.alboRecznie}</span>
            <div className="ok-field">
            <form className="ok-inline" onSubmit={wyslij}>
              <label className="ok-sr" htmlFor="ok-wklej">
                {wklejAdres ? K.skopiowanyAdres : K.kodZeStrony}
              </label>
              <input
                id="ok-wklej"
                type={wklejAdres ? 'text' : 'password'}
                autoComplete="off"
                spellCheck={false}
                placeholder={wklejAdres ? K.wklejAdresPole : K.wklejKodPole}
                value={val}
                onChange={(e) => setVal(e.target.value)}
                onPaste={poWklejeniu}
              />
              <button type="submit" className="ok-small is-dark" disabled={!val.trim() || busy}>
                {busy ? <><Spinner /><span className="ok-sr">{T.wspolne.laczy}</span></> : T.wspolne.polacz}
              </button>
            </form>
            </div>
            <span>{K.poWklejeniu}</span>
          </Krok>
        </>
      )}

      {info.dostawca === 'chatgpt' && (
        <li className="ok-krok-inny">
          {kodJednorazowy ? (
            <details>
              <summary>{K.kodWylaczony}</summary>
              <p>
                {K.kodWylaczonyOpis}{' '}
                <button type="button" className="ok-link" onClick={() => onMetoda('adres')}>
                  {K.zAdresem}
                </button>
                {K.nicWlaczac}
              </p>
            </details>
          ) : (
            <span>
              {K.woliszKod}{' '}
              <button type="button" className="ok-link" onClick={() => onMetoda('kod')}>
                {K.zalogujKodem}
              </button>{' '}
              {K.trzebaWlaczyc}
            </span>
          )}
        </li>
      )}
    </ol>
  );
}
