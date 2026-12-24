/* Karta, na którą wraca człowiek po zalogowaniu do aplikacji (powrotLogowania.ts): oddaje kod Kamilowi i mówi, co dalej. */
import { useEffect, useRef, useState } from 'react';
import { T } from '../i18n';
import { apiAi } from './apiAi';
import { trescBledu } from './bledyApi';
import type { PowrotLogowania } from './czytajPowrot';
import { ProstyEkran } from './StartStrony';
import { pilotAktywny } from './telefon';

export default function PoLogowaniu({ powrot }: { powrot: PowrotLogowania }) {
  const t = T.start.poLogowaniu;
  const [stan, setStan] = useState<{ tytul: string; wstep: string }>(pilotAktywny() ? t.trwa : t.innaPrzegladarka);
  const wyslane = useRef(false);
  useEffect(() => {
    if (wyslane.current || !pilotAktywny()) return;
    wyslane.current = true; // kod działa raz
    apiAi
      .dokonczLogowanie(powrot)
      .then(({ nazwa }) => setStan({ tytul: t.polaczono(nazwa), wstep: t.wroc }))
      .catch((e) => setStan({ tytul: t.nieUdalo, wstep: `${trescBledu(e, '')} ${t.sprobuj}`.trim() }));
  }, [powrot, t]);
  useEffect(() => {
    document.title = stan.tytul;
  }, [stan]);
  return (
    <div role="status">
      <ProstyEkran {...stan} />
    </div>
  );
}
