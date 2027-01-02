/* Formularz Kamila: jedna prośba o kilka rzeczy naraz, z wartościami, które już zna. Ten sam kafelek jest w oknie
   aplikacji i na telefonie, a wypełniony w jednym miejscu zamyka się w drugim. */
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { Check, CircleNotch, ListaKrokow, Paperclip, X } from '../ui/ikony';
import { apiAi, BladApi, type FormularzApi, type PoleFormularza } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { pilot, pilotAktywny } from '../onboarding/telefon';
import { T } from '../i18n';
import { czesci, doWyslania, KILKA, koniec, naStart, przelacz, samoHaslo } from './formularzLogika';
import { zglosStan } from './poDecyzji';
import { PoleHasla, zapomnijHasla, type ZapisHasla } from './PoleHasla';
import './formularz.css';

const t = T.formularz;
/** Wpisane i jeszcze niewysłane: zostaje po przejściu do innej rozmowy i gdy Kamil w tym czasie skończy odpowiedź. */
const wpisane = new Map<string, string[]>();
const znane = new Map<string, FormularzApi>();

type Props = {
  id: string;
  zlecenie: string;
  /** Formularz wypełniony (tu albo gdzie indziej): w rozmowie zaraz pojawi się ciąg dalszy. */
  onKoniec: () => void;
};

export function KafelekFormularza({ id, zlecenie, onKoniec }: Props) {
  const [f, setF] = useState(() => znane.get(id));
  const [wartosci, setWartosci] = useState<string[]>(() => wpisane.get(id) ?? (f ? naStart(f.pola) : []));
  const [bledy, setBledy] = useState<Record<number, string>>({});
  const [komunikat, setKomunikat] = useState<string>();
  const [trwa, setTrwa] = useState<'wyslij' | 'sam' | null>(null);
  const [nieMa, setNieMa] = useState(false);
  const zaczete = useRef(wpisane.has(id));
  const ruszone = useRef(0);
  const tid = useId();
  const formularz = useRef<HTMLFormElement>(null);
  const [hasla] = useState(() => new Map<number, ZapisHasla>());

  const przyjmij = (nowy: FormularzApi) => {
    if (znane.get(id)?.stan === 'czeka' && nowy.stan !== 'czeka') onKoniec();
    znane.set(id, nowy);
    zglosStan(id, nowy.stan === 'czeka');
    if (nowy.stan !== 'czeka') {
      wpisane.delete(id);
      zapomnijHasla(id);
    } else if (!zaczete.current) setWartosci(naStart(nowy.pola));
    setF(nowy);
  };
  const przyjmijRef = useRef(przyjmij);
  przyjmijRef.current = przyjmij;

  const czeka = !f || f.stan === 'czeka';
  useEffect(() => {
    if (!czeka || nieMa) return;
    let zyje = true;
    const pytaj = () => {
      if (document.hidden) return;
      void apiAi.formularz(id).then(
        (n) => zyje && przyjmijRef.current(n),
        (e: unknown) => zyje && e instanceof BladApi && e.kod === 404 && (setNieMa(true), zglosStan(id, false)),
      );
    };
    pytaj();
    const co = window.setInterval(pytaj, pilotAktywny() ? 10_000 : 4000);
    return () => {
      zyje = false;
      window.clearInterval(co);
    };
  }, [id, czeka, nieMa]);

  if (nieMa || !f) return null;

  const zmien = (i: number, wartosc: string) => {
    zaczete.current = true;
    const nowe = f.pola.map((_, j) => (j === i ? wartosc : (wartosci[j] ?? '')));
    wpisane.set(id, nowe);
    setWartosci(nowe);
    setBledy(({ [i]: _, ...reszta }) => reszta);
    // Kto właśnie wypełnia, dostaje więcej czasu, zanim Kamil zdecyduje sam.
    if (Date.now() - ruszone.current > 60_000) {
      ruszone.current = Date.now();
      void apiAi.wypelniamFormularz(id).catch(() => undefined);
    }
  };

  const pokazBledy = (zle: Record<number, string>) => {
    setBledy(zle);
    formularz.current?.querySelector<HTMLElement>(`[data-pole="${Object.keys(zle)[0]}"]`)?.focus();
  };

  const wyslij = async (decyduj: boolean) => {
    if (trwa) return;
    setTrwa(decyduj ? 'sam' : 'wyslij');
    setKomunikat(undefined);
    try {
      if (!decyduj) {
        const zle: Record<number, string> = {};
        for (const [nr, zapisz] of hasla) {
          const blad = await zapisz();
          if (blad) zle[nr] = blad;
        }
        if (Object.keys(zle).length) return pokazBledy(zle);
      }
      const w = await apiAi.wyslijFormularz(id, decyduj ? { decyduj } : { wartosci: doWyslania(wartosci), zlecenie });
      if (!w.ok) {
        pokazBledy(Object.fromEntries(w.bledy.map((b) => [b.pole, b.blad])));
        if (!w.bledy.length) setKomunikat(w.tekst);
      }
      przyjmij(w.formularz);
    } catch (e) {
      setKomunikat(trescBledu(e));
    } finally {
      setTrwa(null);
    }
  };

  const jak = koniec(f);
  const nic = jak === 'wygaslo' || jak === 'bezHasla' || jak === 'bezKlucza';
  if (jak)
    return (
      <section className={`ka-ask kf is-${jak === 'wygaslo' ? 'nie' : 'tak'}`} aria-labelledby={tid}>
        <p className={`kf-koniec${nic ? ' is-no' : ''}`} role="status">
          {nic ? <X size={16} /> : <Check size={16} weight="bold" />}
          <b id={tid}>{f.tytul || t.tytul}</b>
          <span>{t.koniec[jak]}</span>
        </p>
      </section>
    );

  return (
    <section className={`ka-ask kf is-${trwa ? 'trwa' : 'czeka'}`} aria-labelledby={tid}>
      <form
        ref={formularz}
        noValidate
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          void wyslij(false);
        }}
      >
        <div className="ka-ask-head">
          <span className="ka-ask-icon">
            <ListaKrokow size={18} />
          </span>
          <span className="ka-ask-title">
            <b id={tid}>{f.tytul || t.tytul}</b>
            <small className="kf-jak">{f.pola.some((p) => p.rodzaj === 'tajne') ? t.jakHaslo : t.jak}</small>
          </span>
        </div>
        <div className="kf-pola">
          {f.pola.map((p, i) =>
            p.rodzaj === 'tajne' ? (
              <PoleHasla key={i} formularz={id} nr={i} p={p} wymagane={samoHaslo(f.pola)} blad={bledy[i]} onZmien={() => zmien(i, '')} zapis={hasla} />
            ) : (
              <Pole key={i} nr={i} p={p} wartosc={wartosci[i] ?? ''} blad={bledy[i]} zlecenie={zlecenie} uwaga={`${tid}-sam`} onZmien={(w) => zmien(i, w)} />
            ),
          )}
          {f.pola.some(tylkoTy) && (
            <small id={`${tid}-sam`} className="kf-uwaga">
              {t.tylkoTy}
            </small>
          )}
        </div>
        <div className="ka-ask-foot">
          <button type="button" className="ka-tool-btn" onClick={() => void wyslij(true)} disabled={!!trwa}>
            {trwa === 'sam' && <CircleNotch size={14} className="ka-spin" />}
            {samoHaslo(f.pola) ? t.nieTeraz : t.sam}
          </button>
          <span className="ka-ask-q" />
          <button type="submit" className="ka-pill" disabled={!!trwa}>
            {trwa === 'wyslij' ? <CircleNotch size={16} className="ka-spin" /> : <Check size={16} />}
            {t.wyslij}
          </button>
        </div>
      </form>
      {komunikat && (
        <p className="ka-ask-hint" role="alert">
          {komunikat}
        </p>
      )}
    </section>
  );
}

const TYP: Record<string, string> = { data: 'date', godzina: 'time', data_godzina: 'datetime-local' };
const KLAWIATURA: Record<string, 'decimal' | 'email'> = { liczba: 'decimal', email: 'email' };
/** Tyle odpowiedzi widać od razu jako przyciski, dłuższa lista się rozwija. */
const PRZYCISKOW = 5;
/** Kwota, adresat, termin wysyłki: gdy zostanie puste, Kamil tego nie zgaduje. */
const tylkoTy = (p: PoleFormularza) => p.na_zewnatrz && p.rodzaj !== 'tajne';

function Pole({ nr, p, wartosc, blad, zlecenie, uwaga, onZmien }: { nr: number; p: PoleFormularza; wartosc: string; blad?: string; zlecenie: string; uwaga: string; onZmien: (w: string) => void }) {
  const id = useId();
  const opisy = [tylkoTy(p) && uwaga, blad && `${id}-blad`].filter(Boolean).join(' ') || undefined;
  const wspolne = { id, 'data-pole': nr, 'aria-invalid': !!blad || undefined, 'aria-describedby': opisy };
  const kilka = p.rodzaj === 'wybor_kilka';
  const przyciski = p.opcje.length > 0 && (kilka || p.opcje.length <= PRZYCISKOW);
  const nazwaOpcji = (o: string) => (p.rodzaj === 'tak_nie' ? (o === p.opcje[0] ? t.tak : t.nie) : o);
  const grupa = przyciski || p.rodzaj === 'plik';
  const nazwa = tylkoTy(p) ? `${p.nazwa} *` : p.nazwa;
  return (
    <div className="kf-pole">
      {grupa ? (
        <span className="kf-nazwa" id={`${id}-nazwa`}>
          {nazwa}
        </span>
      ) : (
        <label className="kf-nazwa" htmlFor={id}>
          {nazwa}
        </label>
      )}
      {przyciski ? (
        <div className="kf-opcje" role="group" aria-labelledby={`${id}-nazwa`} aria-describedby={opisy}>
          {p.opcje.map((o, i) => {
            const on = czesci(wartosc).includes(o);
            return (
              <button
                key={o}
                type="button"
                aria-pressed={on}
                data-pole={i === 0 ? nr : undefined}
                className="kf-opcja"
                onClick={() => onZmien(przelacz(p, wartosc, o))}
              >
                {on && <Check size={14} weight="bold" />}
                {nazwaOpcji(o)}
              </button>
            );
          })}
        </div>
      ) : p.opcje.length ? (
        <select {...wspolne} className="ks-input" value={wartosc} onChange={(e) => onZmien(e.target.value)}>
          <option value="">{t.wybierz}</option>
          {p.opcje.map((o) => (
            <option key={o}>{o}</option>
          ))}
        </select>
      ) : p.rodzaj === 'plik' ? (
        <PolePliku nr={nr} nazwa={`${id}-nazwa`} opis={opisy} wartosc={wartosc} zlecenie={zlecenie} onZmien={onZmien} />
      ) : p.rodzaj === 'dlugi_tekst' ? (
        <textarea {...wspolne} className="ks-textarea" rows={2} value={wartosc} onChange={(e) => onZmien(e.target.value)} />
      ) : (
        <>
          <input
            {...wspolne}
            className="ks-input"
            type={TYP[p.rodzaj] ?? 'text'}
            inputMode={KLAWIATURA[p.rodzaj]}
            autoCapitalize={p.rodzaj === 'email' ? 'none' : undefined}
            placeholder={p.rodzaj === 'kwota' ? t.przykladKwoty : undefined}
            list={p.rodzaj === 'osoba' ? `${id}-osoby` : undefined}
            autoComplete="off"
            value={wartosc}
            onChange={(e) => onZmien(e.target.value)}
          />
          {p.rodzaj === 'osoba' && <Osoby id={`${id}-osoby`} />}
        </>
      )}
      {blad && (
        <small id={`${id}-blad`} className="kf-blad" role="alert">
          {blad}
        </small>
      )}
    </div>
  );
}

/** Imiona z zespołu jako podpowiedzi. Można wpisać też kogoś innego. */
function Osoby({ id }: { id: string }) {
  const [osoby, setOsoby] = useState<string[]>([]);
  useEffect(() => {
    void apiAi.osobyDoFormularza().then(setOsoby, () => undefined);
  }, []);
  return (
    <datalist id={id}>
      {osoby.map((o) => (
        <option key={o} value={o} />
      ))}
    </datalist>
  );
}

function PolePliku({ nr, nazwa, opis, wartosc, zlecenie, onZmien }: { nr: number; nazwa: string; opis?: string; wartosc: string; zlecenie: string; onZmien: (w: string) => void }) {
  const wybor = useRef<HTMLInputElement>(null);
  const [wysyla, setWysyla] = useState(false);
  const [uwaga, setUwaga] = useState<string>();
  const nazwy = czesci(wartosc);
  const dodaj = async (pliki: File[]) => {
    setWysyla(true);
    setUwaga(undefined);
    const doszly = [...nazwy];
    try {
      for (const p of pliki) {
        const w = pilotAktywny() ? await pilot.wyslijPlik(zlecenie, p) : await apiAi.dolaczPlik(zlecenie, p);
        if (!doszly.includes(w.nazwa)) doszly.push(w.nazwa);
      }
    } catch (e) {
      setUwaga(e instanceof Error && e.message ? e.message : trescBledu(e));
    } finally {
      setWysyla(false);
      if (doszly.length > nazwy.length) onZmien(doszly.join(KILKA));
    }
  };
  return (
    <div className="kf-pliki">
      {nazwy.map((n) => (
        <span key={n} className="kf-plik">
          <Paperclip size={14} />
          <span>{n}</span>
          <button type="button" className="ka-ib" aria-label={t.usunPlik(n)} onClick={() => onZmien(nazwy.filter((x) => x !== n).join(KILKA))}>
            <X size={14} />
          </button>
        </span>
      ))}
      <button type="button" data-pole={nr} className="kf-opcja" aria-labelledby={`${nazwa} ${nazwa}-dodaj`} aria-describedby={opis} disabled={wysyla} onClick={() => wybor.current?.click()}>
        {wysyla ? <CircleNotch size={14} className="ka-spin" /> : <Paperclip size={14} />}
        <span id={`${nazwa}-dodaj`}>{wysyla ? t.wysylam : nazwy.length ? t.kolejnyPlik : t.dodajPlik}</span>
      </button>
      <input
        ref={wybor}
        type="file"
        multiple
        hidden
        onChange={(e) => {
          const pliki = [...(e.target.files ?? [])];
          e.target.value = '';
          if (pliki.length) void dodaj(pliki);
        }}
      />
      {uwaga && (
        <small className="kf-blad" role="alert">
          {uwaga}
        </small>
      )}
    </div>
  );
}
