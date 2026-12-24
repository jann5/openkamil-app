/* Link „Otwórz przeglądarkę Kamila” ze Slacka, gdy pomaga osoba z zespołu: tylko okno z jej prośbą, bez parowania. */
import { useEffect, useState } from 'react';
import '../app/app.css';
import { PrzejmijZdalnie } from '../app/PrzejmijZdalnie';
import { T } from '../i18n';
import { ProstyEkran } from './StartStrony';
import { Pomoc, type Wejscie } from './pomoc';
import { PRZEKAZNIK } from './telefon';

const pamiecKarty = () => {
  try {
    return sessionStorage;
  } catch {
    return null;
  }
};

export default function PomocKamilowi({ wejscie }: { wejscie: Wejscie }) {
  const t = T.przejmij.zdalnie.pomoc;
  const [kanal] = useState(() => new Pomoc(wejscie, PRZEKAZNIK, pamiecKarty()));
  const [stan, setStan] = useState<'okno' | 'schowane' | 'zrobione' | 'anulowane' | 'koniec'>('okno');
  useEffect(() => {
    document.title = t.tytulStrony;
  }, [t.tytulStrony]);
  useEffect(() => {
    if (stan !== 'okno') kanal.zamknij();
  }, [kanal, stan]);

  if (stan === 'okno')
    return (
      <div className="ka ka-samo">
        <PrzejmijZdalnie kanal={kanal} bilet={wejscie.bilet} onKoniec={(s) => setStan(s ?? 'koniec')} onClose={() => setStan('schowane')} />
      </div>
    );
  return (
    <ProstyEkran {...t[stan]}>
      {stan === 'schowane' && (
        <button type="button" className="ok-save" onClick={() => setStan('okno')}>
          {t.wroc}
        </button>
      )}
    </ProstyEkran>
  );
}
