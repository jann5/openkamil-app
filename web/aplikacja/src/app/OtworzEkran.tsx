/* Przycisk obok zdania „Otwórz w aplikacji … › …”: prowadzi prosto na ten ekran. Na telefonie i poza aplikacją go nie
   ma, bo tam tych ustawień nie ma. */
import { useContext } from 'react';
import { pilotAktywny } from '../onboarding/telefon';
import { T } from '../i18n';
import { ekranZTekstu, nazwaEkranu } from './ekranZTekstu';
import { Kontekst } from './kontekst';

/** Dokąd prowadzi zdanie i jak tam przejść; null, gdy nie ma dokąd albo to telefon. */
export function useEkranZTekstu(tekst: string | null | undefined): { nazwa: string; idz: () => void } | null {
  const kamil = useContext(Kontekst);
  const strona = ekranZTekstu(tekst);
  if (!kamil || !strona || pilotAktywny()) return null;
  return { nazwa: nazwaEkranu(T, strona), idz: () => kamil.idzUstawienia(strona) };
}

export function OtworzEkran({ ekran, glowny = false }: { ekran: { nazwa: string; idz: () => void }; glowny?: boolean }) {
  return (
    <button type="button" className={`ka-pill${glowny ? '' : ' is-ghost'}`} onClick={ekran.idz}>
      {T.zgody.otworz(ekran.nazwa)}
    </button>
  );
}

/** Zdanie, które odsyła na inny ekran, i od razu przycisk, który tam prowadzi. */
export function ZdanieZEkranem({ tekst, klasa }: { tekst: string; klasa?: string }) {
  const ekran = useEkranZTekstu(tekst);
  return (
    <>
      <p className={klasa}>{tekst}</p>
      {ekran && (
        <p>
          <OtworzEkran ekran={ekran} />
        </p>
      )}
    </>
  );
}
