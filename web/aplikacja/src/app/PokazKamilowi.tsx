/*
 * „Pokaż Kamilowi”: człowiek raz robi zadanie w przeglądarce Kamila (podgląd na żywo, ten sam co przy przejęciu), a po
 * „Zakończ pokaz” rusza nowa rozmowa, w której Kamil dopytuje i zapisuje umiejętność. Pusty pokaz niczego nie wysyła.
 */
import { useId, useRef, useState } from 'react';
import { CircleNotch, X } from '../ui/ikony';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { apiAi, BladApi } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import type { KanalOkna } from '../onboarding/pomoc';
import { T } from '../i18n';
import { BladPrzejecia } from './przejecieZdalnie';
import { PrzejmijZdalnie } from './PrzejmijZdalnie';

const t = T.pokaz;

/** 410: pokaz się skończył (np. Kamil wystartował od nowa), nie ma czego ponawiać. */
const zKoncem = <X,>(p: Promise<X>) =>
  p.catch((e: unknown) => {
    throw e instanceof BladApi && e.kod === 410 ? new BladPrzejecia(e.message, true) : e;
  });

type Props = { onPolecenie: (polecenie: string) => void; onClose: () => void };

export function PokazKamilowi({ onPolecenie, onClose }: Props) {
  const [id, setId] = useState<string>();
  const [pusty, setPusty] = useState(false);
  const polecenie = useRef<string | null>(null);
  const [kanal] = useState<KanalOkna>(() => ({
    klatkaOkna: (p, mam) => zKoncem(apiAi.obrazPokazu(p, mam)),
    ruchOkna: async (p, nr, ruch) => void (await zKoncem(apiAi.ruchPokazu(p, nr, ruch))),
    koniecOkna: async (p, stan) => {
      polecenie.current = (await zKoncem(apiAi.koniecPokazu(p, stan))).polecenie;
    },
  }));

  if (!id)
    return (
      <Start
        pusty={pusty}
        onStart={(nowy) => {
          setPusty(false);
          setId(nowy);
        }}
        onClose={onClose}
      />
    );
  return (
    <PrzejmijZdalnie
      bilet={id}
      kanal={kanal}
      pokaz={{ adres: (a) => zKoncem(apiAi.stronaPokazu(id, a)) }}
      onKoniec={(stan) => {
        if (stan === 'zrobione' && polecenie.current) return onPolecenie(polecenie.current);
        if (stan !== 'zrobione') return onClose();
        setPusty(true);
        setId(undefined);
      }}
      onClose={onClose}
    />
  );
}

function Start({ pusty, onStart, onClose }: { pusty: boolean; onStart: (id: string) => void; onClose: () => void }) {
  const pole = useRef<HTMLInputElement>(null);
  const zywe = useRef(true);
  const zamknij = () => {
    zywe.current = false;
    onClose();
  };
  const okno = useOkno(zamknij, pole);
  const tid = useId();
  const [adres, setAdres] = useState('');
  const [otwiera, setOtwiera] = useState(false);
  const [blad, setBlad] = useState<string>();

  const start = async () => {
    setOtwiera(true);
    setBlad(undefined);
    try {
      const { id } = await apiAi.zacznijPokaz(adres.trim());
      if (zywe.current) onStart(id);
      else void apiAi.koniecPokazu(id, 'anulowane').catch(() => {}); // okno zamknięte w trakcie otwierania strony
    } catch (e) {
      setBlad(trescBledu(e));
      setOtwiera(false);
    }
  };

  return (
    <div className="ka-modal" {...tloZamyka(zamknij)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg" role="dialog" aria-modal="true" aria-labelledby={tid}>
        <header className="ka-dlg-head">
          <div>
            <h2 id={tid}>{t.nazwa}</h2>
            <p>{pusty ? t.pusty : t.wstep}</p>
          </div>
          <button type="button" className="ka-ib" onClick={zamknij} aria-label={T.wspolne.zamknij}>
            <X size={18} />
          </button>
        </header>
        <form
          className="ka-pokaz-start"
          onSubmit={(e) => {
            e.preventDefault();
            if (adres.trim() && !otwiera) void start();
          }}
        >
          <label>
            <b>{t.adres}</b>
            <input ref={pole} value={adres} onChange={(e) => setAdres(e.target.value)} placeholder={t.adresWzor} inputMode="url" autoComplete="off" autoCapitalize="off" autoCorrect="off" spellCheck={false} />
          </label>
          {blad && <p role="alert">{blad}</p>}
          <p>{t.zapisuje}</p>
          <p>{t.prawdziwe}</p>
          <footer className="ka-podglad-stopka">
            <button type="button" className="ka-tool-btn" onClick={zamknij}>
              {T.wspolne.anuluj}
            </button>
            <button type="submit" className="ka-pill" disabled={!adres.trim() || otwiera}>
              {otwiera && <CircleNotch size={14} className="ka-spin" />} {otwiera ? t.otwieram : pusty ? t.jeszczeRaz : t.zacznij}
            </button>
          </footer>
        </form>
      </div>
    </div>
  );
}
