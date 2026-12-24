/* Długie pole tekstowe w formularzu, które można też podyktować: stałe zadanie, umiejętność, poprawka na karcie zgody.
   Podyktowany tekst wchodzi tam, gdzie stoi kursor (zaznaczony fragment zastępuje); bez kursora w polu na koniec. */
import { useId, useRef, type ComponentPropsWithoutRef, type CSSProperties, type Ref } from 'react';
import { T } from '../i18n';
import { Mikrofon } from '../ui/ikony';
import { skrot } from '../ui/klawiatura';
import { bezZabieraniaFokusu, dyktowanieDostepne, PasekDyktowania, POLE_FORMULARZA, useDyktowanie, UwagaDyktowania } from './Dyktowanie';
import { wstawTekst } from './dyktowanieLogika';

const D = T.aplikacja.dyktowanie;

type Props = Omit<ComponentPropsWithoutRef<'textarea'>, 'value' | 'onChange'> & {
  value: string;
  onTekst: (tekst: string) => void;
  /** Pole zapisujące się po wyjściu z niego: tekst przyszedł, gdy człowiek był już w innym polu, więc nikt z tego nie wyjdzie. */
  onPozaPolem?: (tekst: string) => void;
  pole?: Ref<HTMLTextAreaElement>;
};

export function PoleGlosem(p: Props) {
  return dyktowanieDostepne() ? <ZMikrofonem {...p} /> : <Samo {...p} />;
}

function Samo({ onTekst, onPozaPolem: _, pole, ...reszta }: Props) {
  return <textarea {...reszta} ref={pole} onChange={(e) => onTekst(e.target.value)} />;
}

function ZMikrofonem({ value, onTekst, onPozaPolem, pole, ...reszta }: Props) {
  const el = useRef<HTMLTextAreaElement | null>(null);
  const teraz = useRef(value);
  teraz.current = value;
  const d = useDyktowanie(POLE_FORMULARZA + useId(), (nowy) => {
    const w = wstawTekst(teraz.current, nowy, el.current);
    onTekst(w.tekst);
    // Człowiek pisze już w innym polu: nie zabieramy mu kursora w pół słowa.
    const gdzie = document.activeElement;
    if (gdzie !== el.current && gdzie?.matches('input, textarea, [contenteditable]')) return onPozaPolem?.(w.tekst);
    window.setTimeout(() => {
      el.current?.focus();
      el.current?.setSelectionRange(w.kursor, w.kursor);
    });
  });
  const zaDlugi = reszta.maxLength !== undefined && value.length > reszta.maxLength;
  return (
    <div
      className="ka-glos"
      style={{ '--wiersze': reszta.rows ?? 3 } as CSSProperties}
      onKeyDown={(e) => {
        if (!(e.metaKey || e.ctrlKey) || !e.shiftKey || e.key.toLowerCase() !== 'd') return;
        // Ten sam skrót co w polu wiadomości, tylko dla pola, w którym stoi kursor.
        e.preventDefault();
        e.stopPropagation();
        if (d.faza === 'nic') void d.zacznij();
        else d.zakoncz('wstaw');
      }}
    >
      <div className="ka-glos-pole">
        <textarea
          {...reszta}
          value={value}
          ref={(e) => {
            el.current = e;
            if (typeof pole === 'function') pole(e);
            else if (pole) pole.current = e;
          }}
          onChange={(e) => onTekst(e.target.value)}
        />
        {d.faza === 'nic' && (
          <button type="button" className="ka-cbtn" disabled={reszta.disabled} onMouseDown={bezZabieraniaFokusu} onClick={() => void d.zacznij()} aria-label={D.dyktuj} title={D.dyktujPole(skrot('⇧', 'D'))}>
            <Mikrofon size={17} />
          </button>
        )}
      </div>
      {zaDlugi && (
        <p className="ka-dykt-blad" role="alert">
          {D.zaDlugi(value.length, reszta.maxLength!)}
        </p>
      )}
      <UwagaDyktowania d={d} />
      <PasekDyktowania d={d} bezWysylania />
    </div>
  );
}
