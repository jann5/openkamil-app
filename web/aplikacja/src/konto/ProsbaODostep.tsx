/*
 * Nowe urządzenie zalogowane samym mailem. Mail nie wystarcza, bo ktoś mógł przejąć skrzynkę: nowe urządzenie pokazuje 4 cyfry,
 * a wpuszcza je dopiero ktoś, kto wpisze je tam, gdzie Kamil już jest. Bez starych urządzeń zostaje okno Kamila na samym
 * komputerze. Sam upływ czasu nikogo nie wpuszcza.
 */
import { useState, type FormEvent, type ReactNode } from 'react';
import { T } from '../i18n';
import { useOkno } from '../onboarding/parts';
import { Spinner } from '../onboarding/PolaczKonto';
import Rama from '../onboarding/Rama';
import { Desktop, Globus, Laptop, Tarcza, Telefon } from '../ui/ikony';
import PoleKodu from './PoleKodu';
import { CYFRY_PROSBY, cyfryProsby, minuty, PROBY_CYFR, type KomputerKonta, type StanOknaProsby, type UrzadzenieKonta } from './typy';
import './konto.css';

const ikona = (rodzaj: UrzadzenieKonta['rodzaj']) => (rodzaj === 'telefon' ? <Telefon size={18} /> : rodzaj === 'komputer' ? <Laptop size={18} /> : <Globus size={18} />);

/* ---------- Na nowym urządzeniu ---------- */

/** `bezUrzadzen`: te same cyfry, ale z drogą dla kogoś, kto ma już tylko komputer z Kamilem. */
export function EkranCyfr({ komputer, urzadzenia, cyfry, zostalo, koniec, bezUrzadzen, onNieMam, onJeszczeRaz, onOdNowa, onNowyKamil, onWstecz }: { komputer: KomputerKonta; urzadzenia: UrzadzenieKonta[]; /** null: komputer jeszcze nie odpowiedział, a bez niego cyfr nie ma. */ cyfry: string | null; /** Sekundy do końca prośby. */ zostalo: number; /** Prośba skończona: co się stało i jeden przycisk. `odNowa`: tamto logowanie już nie działa. */ koniec?: { tytul: string; opis: string; dalej: 'jeszczeRaz' | 'odNowa' | null } | null; bezUrzadzen?: boolean; onNieMam: () => void; onJeszczeRaz: () => void; onOdNowa: () => void; onNowyKamil: () => void; onWstecz: () => void }) {
  const P = T.kontoKamila.potwierdz;
  if (koniec)
    return (
      <Rama ekran="konto/cyfry-koniec" tytul={koniec.tytul} intro={koniec.opis} wstecz={onWstecz} komputer auto>
        {koniec.dalej && (
          <div className="ok-actions">
            <button type="button" className="ok-save" onClick={koniec.dalej === 'odNowa' ? onOdNowa : onJeszczeRaz}>
              {P[koniec.dalej]}
            </button>
          </div>
        )}
      </Rama>
    );
  const doWpisania = (
    <div className="kn-prosba">
      {cyfry && (
        // Czytnik ekranu ma przeczytać cztery cyfry, a nie liczbę „cztery tysiące…”.
        <div className="kn-kod is-cyfry is-duze" role="img" aria-label={P.cyfry([...cyfry].join(' '))}>
          {[...cyfry].map((c, i) => (
            <span key={i}>{c}</span>
          ))}
        </div>
      )}
      <p role="status" className="ok-sr-czekam">
        <Spinner /> {cyfry ? P.czekam(minuty(zostalo)) : komputer.wlaczony ? P.lacze(komputer.nazwa) : P.wylaczony(komputer.nazwa)}
      </p>
    </div>
  );
  if (bezUrzadzen)
    return (
      <Rama ekran="konto/cyfry-komputer" tytul={P.przyKomputerze} wstecz={onWstecz} komputer auto>
        <ol className="kn-kroki">
          {P.przyKomputerzeKroki(komputer.nazwa).map((k) => (
            <li key={k}>{k}</li>
          ))}
        </ol>
        {doWpisania}
        <p className="ok-sr-drobne">
          {P.bezKomputera}{' '}
          <button type="button" className="ok-link" onClick={onNowyKamil}>
            {P.nowyKamil}
          </button>
        </p>
      </Rama>
    );
  return (
    <Rama ekran="konto/cyfry" tytul={P.tytul} intro={cyfry ? P.intro : P.introBezCyfr} wstecz={onWstecz} komputer auto>
      {doWpisania}
      <ul className="kn-lista">
        {/* Serwer nie ma okna, w którym dałoby się coś wpisać. */}
        {!komputer.serwer && (
          <li>
            <Desktop size={18} />
            <b>{komputer.nazwa}</b>
            <small>{komputer.wlaczony ? T.kontoKamila.ustawienia.teraz : T.kontoKamila.ustawienia.ostatnio(komputer.ostatnio)}</small>
          </li>
        )}
        {urzadzenia.map((u) => (
          <li key={u.id}>
            {ikona(u.rodzaj)}
            <b>{u.nazwa}</b>
            {u.ostatnio && <small>{T.kontoKamila.ustawienia.ostatnio(u.ostatnio)}</small>}
          </li>
        ))}
      </ul>
      <p className="ok-sr-drobne">
        <button type="button" className="ok-link" onClick={onNieMam}>
          {P.nieMam}
        </button>
      </p>
    </Rama>
  );
}

/* ---------- Tam, gdzie Kamil już jest ---------- */

function Okno({ tytul, opis, kto, children, onClose }: { tytul: string; opis?: string; kto?: string; children: ReactNode; onClose: () => void }) {
  const okno = useOkno(onClose);
  return (
    <div className="ka-modal">
      <div ref={okno} tabIndex={-1} className="ka-dlg ks-dlg" role="alertdialog" aria-modal="true" aria-labelledby="kn-n" aria-describedby={opis ? 'kn-no' : undefined}>
        <header className="ka-dlg-head">
          <h2 id="kn-n">{tytul}</h2>
        </header>
        <div className="ks-dlg-body">
          {kto && (
            <p className="kn-kto">
              <Tarcza size={18} /> <b>{kto}</b>
            </p>
          )}
          {opis && (
            <p id="kn-no" className="kn-skutek">
              {opis}
            </p>
          )}
          {children}
        </div>
      </div>
    </div>
  );
}

const Zamknij = ({ onClose }: { onClose: () => void }) => (
  <div className="kn-przyciski">
    <button type="button" className="ka-pill" onClick={onClose}>
      {T.wspolne.gotowe}
    </button>
  </div>
);

/** Ostatnie pytanie na nowym urządzeniu. Gdyby ktoś w środku połączenia trafił cyfry, na komputerze nie będzie nic widać. */
export function EkranSprawdz({ nazwa, komputer, przerwane, onTak, onNie, onJeszczeRaz }: { nazwa: string; /** Aplikacja, która będzie oknem tego komputera. */ komputer?: string; przerwane: boolean; onTak: () => void; onNie: () => void; onJeszczeRaz: () => void }) {
  const S = T.kontoKamila.sprawdz;
  if (przerwane)
    return (
      <Rama ekran="konto/przerwane" tytul={S.przerwane} intro={S.przerwaneOpis} komputer auto>
        <div className="ok-actions">
          <button type="button" className="ok-save" onClick={onJeszczeRaz}>
            {T.kontoKamila.potwierdz.jeszczeRaz}
          </button>
        </div>
      </Rama>
    );
  return (
    <Rama ekran="konto/sprawdz" tytul={S.tytul} intro={komputer ? S.opisOkna(nazwa, komputer) : S.opis(nazwa)} komputer auto>
      <div className="ok-actions">
        <button type="button" className="ok-later" onClick={onNie}>
          {S.nie}
        </button>
        <button type="button" className="ok-save" onClick={onTak}>
          {S.tak}
        </button>
      </div>
    </Rama>
  );
}

/** Escape tylko chowa okno: prośba dalej czeka w Ustawieniach na ekranie konta, a bez cyfr nikt nie wejdzie. */
export function OknoProsby({ kto, stan, zostaloProb = PROBY_CYFR, blad, wylogowane = true, onCyfry, onNie, onWszedzie, onClose }: { /** Nazwa, którą podało samo nowe urządzenie. */ kto: string; stan: StanOknaProsby; zostaloProb?: number; /** Coś poszło nie tak poza samymi cyframi, np. brak miejsca na liście. */ blad?: string | null; /** Po „To nie ja”: czy konto wylogowało tamto urządzenie. */ wylogowane?: boolean; onCyfry: (cyfry: string) => void; onNie: () => void; onWszedzie?: () => void; onClose: () => void }) {
  const N = T.kontoKamila.nowe;
  if (stan === 'przerwana')
    return (
      <Okno tytul={N.przerwanaTytul} opis={N.przerwana} kto={kto} onClose={onClose}>
        {blad && (
          <p role="alert" className="kn-pomylka">
            {blad}
          </p>
        )}
        <div className="kn-przyciski">
          <button type="button" className="ka-pill is-danger" onClick={onNie}>
            {N.nie}
          </button>
          <button type="button" className="ka-pill" onClick={onClose}>
            {N.toJa}
          </button>
        </div>
      </Okno>
    );
  if (stan === 'odrzucone')
    return (
      <Okno tytul={N.koniec.odrzucone.tytul} opis={N.koniec.odrzucone.opis} onClose={onClose}>
        {onWszedzie && <p className="kn-skutek">{wylogowane ? N.niepokoi : N.sesjaZostala}</p>}
        {blad && (
          <p role="alert" className="kn-pomylka">
            {blad}
          </p>
        )}
        <div className="kn-przyciski">
          {onWszedzie && (
            <button type="button" className="ka-pill is-ghost" onClick={onWszedzie}>
              {T.kontoKamila.ustawienia.wszedzie}
            </button>
          )}
          <button type="button" className="ka-pill" onClick={onClose}>
            {T.wspolne.gotowe}
          </button>
        </div>
      </Okno>
    );
  if (stan !== 'pytanie' && stan !== 'sprawdza')
    return (
      <Okno tytul={stan === 'wpuszczone' ? N.wpuszczone(kto) : N.koniec[stan].tytul} opis={stan === 'wpuszczone' ? undefined : N.koniec[stan].opis} onClose={onClose}>
        <Zamknij onClose={onClose} />
      </Okno>
    );
  return (
    <Okno tytul={N.tytul} opis={N.opis} kto={kto} onClose={onClose}>
      {/* Po pomyłce pole zaczyna od nowa, puste. */}
      <Cyfry key={zostaloProb} zostaloProb={zostaloProb} blad={blad} sprawdza={stan === 'sprawdza'} onCyfry={onCyfry} onNie={onNie} />
    </Okno>
  );
}

function Cyfry({ zostaloProb, blad, sprawdza, onCyfry, onNie }: { zostaloProb: number; blad?: string | null; sprawdza: boolean; onCyfry: (cyfry: string) => void; onNie: () => void }) {
  const N = T.kontoKamila.nowe;
  const [cyfry, setCyfry] = useState('');
  const pomylka = zostaloProb < PROBY_CYFR && !cyfry;
  const wyslij = (e: FormEvent) => {
    e.preventDefault();
    if (!sprawdza && cyfry.length === CYFRY_PROSBY) onCyfry(cyfry);
  };
  return (
    <form onSubmit={wyslij}>
      <PoleKodu cyfry ile={CYFRY_PROSBY} etykieta={N.pole} czysc={cyfryProsby} kod={cyfry} onKod={setCyfry} blad={pomylka} nieczynne={sprawdza} />
      {pomylka && (
        <p role="alert" className="kn-pomylka">
          {N.zle(zostaloProb)}
        </p>
      )}
      {blad && (
        <p role="alert" className="kn-pomylka">
          {blad}
        </p>
      )}
      <div className="kn-przyciski">
        <button type="button" className="ka-pill is-danger" onClick={onNie}>
          {N.nie}
        </button>
        {/* Bez wysyłania po czwartej cyfrze: pomyłki są liczone, a dostęp do komputera to nie literówka w kodzie. */}
        <button type="submit" className="ka-pill" disabled={sprawdza || cyfry.length < CYFRY_PROSBY}>
          {sprawdza ? N.sprawdzam : N.wpusc}
        </button>
      </div>
    </form>
  );
}
