/* Pole tajne w formularzu Kamila: login i hasło do jednej strony albo klucz do jednej podłączonej usługi. Hasło idzie z
   tego pola wprost do Haseł Kamila (szyfruje je system), a klucz do podłączonych aplikacji, które go sprawdzają i szyfrują.
   Nic z tego nie trafia do formularza ani rozmowy. Zapisuje je „Wyślij” w Formularz.tsx. */
import { useEffect, useId, useRef } from 'react';
import { Check, Lock } from '../ui/ikony';
import { apiAi, type PoleFormularza } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { pilotAktywny } from '../onboarding/telefon';
import { T } from '../i18n';
import { bladMostu, sejfKamila } from './OknaKamila';

const t = T.formularz.haslo;
const tk = T.formularz.klucz;
/** Zapisuje wpisane hasło albo klucz. Wynik: tekst błędu dla człowieka albo nic. */
export type ZapisHasla = () => Promise<string | undefined>;

/** Zaczęte i niewysłane, tylko w pamięci okna: kafelek zmienia miejsce, gdy Kamil kończy odpowiedź, i nie może zgubić wpisanego. */
const zaczete = new Map<string, { login: string; haslo: string }>();
export const zapomnijHasla = (formularz: string) => {
  for (const k of [...zaczete.keys()]) if (k.startsWith(`${formularz}/`)) zaczete.delete(k);
};

type Props = {
  formularz: string;
  nr: number;
  p: PoleFormularza;
  /** Puste pole zatrzymuje wysłanie: w formularzu nie ma nic poza hasłem. */
  wymagane: boolean;
  blad?: string;
  onZmien: () => void;
  zapis: Map<number, ZapisHasla>;
};

export function PoleHasla({ formularz, nr, p, wymagane, blad, onZmien, zapis }: Props) {
  const id = useId();
  const klucz = `${formularz}/${nr}`;
  const login = useRef<HTMLInputElement>(null);
  const haslo = useRef<HTMLInputElement>(null);
  const cel = p.cel ?? '';
  const usluga = p.aplikacja;
  const teksty = usluga ? tk : t;
  const tutaj = !p.zapisane && (usluga ? !pilotAktywny() : !!sejfKamila());
  useEffect(() => {
    if (!tutaj) return;
    zapis.set(nr, async () => {
      const dane = { strona: cel, login: login.current?.value.trim() ?? '', haslo: haslo.current?.value ?? '' };
      if (!dane.login && !dane.haslo) return wymagane ? teksty.wpisz : undefined;
      if (usluga) {
        const zle = await apiAi.kluczAplikacji(usluga, dane.haslo.trim()).then(() => undefined, trescBledu);
        if (zle) return zle;
      } else {
        const w = await sejfKamila()?.dodaj(dane).catch(() => null);
        if (!w?.ok) return bladMostu(w?.blad, t.nieZapisano);
      }
      if (haslo.current) haslo.current.value = '';
      zaczete.delete(klucz);
      return undefined;
    });
    return () => void zapis.delete(nr);
  }, [tutaj, nr, cel, usluga, teksty, zapis, klucz, wymagane]);
  const zmien = () => {
    zaczete.set(klucz, { login: login.current?.value ?? '', haslo: haslo.current?.value ?? '' });
    onZmien();
  };
  const zle = p.zapisane ? undefined : blad;
  const opis = [`${id}-opis`, zle && `${id}-blad`].filter(Boolean).join(' ');
  const wspolne = { className: 'ks-input', onChange: zmien, spellCheck: false, autoCapitalize: 'none', 'aria-invalid': !!zle || undefined, 'aria-describedby': opis };
  return (
    <div className="kf-pole" role="group" aria-labelledby={`${id}-nazwa ${id}-cel`}>
      <span className="kf-nazwa" id={`${id}-nazwa`}>
        {p.nazwa}
      </span>
      <b className="kf-cel" id={`${id}-cel`}>
        <Lock size={16} />
        <span>{cel.toUpperCase()}</span>
      </b>
      {tutaj && (
        <div className="kf-haslo">
          {!usluga && <input {...wspolne} ref={login} defaultValue={zaczete.get(klucz)?.login} data-pole={nr} aria-label={t.login} placeholder={t.login} autoComplete="off" />}
          <input
            {...wspolne}
            ref={haslo}
            defaultValue={zaczete.get(klucz)?.haslo}
            type="password"
            data-pole={usluga ? nr : undefined}
            aria-label={usluga ? tk.klucz : t.haslo}
            placeholder={usluga ? tk.klucz : t.haslo}
            autoComplete={usluga ? 'off' : 'new-password'}
          />
        </div>
      )}
      <small id={`${id}-opis`} className={`kf-uwaga${p.zapisane ? ' is-ok' : ''}`}>
        {p.zapisane && <Check size={14} weight="bold" />}
        {p.zapisane ? teksty.zapisane : tutaj ? teksty.tylkoTam : teksty.wAplikacji}
      </small>
      {zle && (
        <small id={`${id}-blad`} className="kf-blad" role="alert">
          {zle}
        </small>
      )}
    </div>
  );
}
