/* „Zaloguj się do Gmaila / Outlooka”: poczta w przeglądarce Kamila jednym kliknięciem, bez hasła do aplikacji.
   Kamil otwiera pocztę na swojej karcie; gdy trzeba się zalogować, pod przyciskiem pojawia się kafelek „Przejmij
   przeglądarkę”. Człowiek loguje się jak zwykle (kod z telefonu, passkey) i klika „Gotowe”. To jest pierwsza droga do
   poczty; logowanie Google/Microsoft (OAuth) jest tylko dodatkową opcją w Ustawieniach › Aplikacje i poczta, gdy wersja je ma. */
import { useState } from 'react';
import { Check, CircleNotch } from '../ui/ikony';
import { BrandColor } from '../ui/Brand';
import { apiAi, type PocztaWPrzegladarce, type ProsbaApi, type UslugaPoczty } from '../onboarding/apiAi';
import { KafelekProsby } from './Przejmij';
import { trescBledu } from '../onboarding/bledyApi';
import { T } from '../i18n';

/** Napis przycisku logowania do poczty w przeglądarce Kamila. */
export const DO_POCZTY: Record<UslugaPoczty, string> = T.poczta.zalogujDo;

type Props = {
  usluga: UslugaPoczty;
  /** Zlecenie z czatu: po „Gotowe” Kamil je dokańcza. */
  zadanie?: string;
  /** Rozmowa z tym zleceniem: Kamil wraca do niej także wtedy, gdy nikt na nią nie patrzy. */
  rozmowa?: string;
  /** Polecenie wznowienia po „Gotowe” (czat wysyła je Kamilowi). */
  onWznow?: (polecenie: string) => void;
  /** Logowanie skończone („Gotowe” albo przeglądarka już była zalogowana): odśwież listę skrzynek. */
  onKoniec?: () => void;
  /** Nieużywane: przycisk zawsze loguje w przeglądarce Kamila (zostaje, żeby stare wywołania się kompilowały). */
  onOauth?: () => void;
  klasa?: string;
};

export function ZalogujPoczte({ usluga, zadanie, rozmowa, onWznow, onKoniec, klasa = 'ka-pill' }: Props) {
  const [trwa, setTrwa] = useState(false);
  const [blad, setBlad] = useState('');
  const [prosba, setProsba] = useState<ProsbaApi | null>(null);
  const [gotowa, setGotowa] = useState<PocztaWPrzegladarce | null>(null);

  const zaloguj = async () => {
    setTrwa(true);
    setBlad('');
    try {
      const r = await apiAi.zalogujPoczteWPrzegladarce(usluga, zadanie, rozmowa);
      if (r.zalogowana) {
        setGotowa(r.zalogowana);
        onKoniec?.();
      } else setProsba(r.prosba ?? null);
    } catch (e) {
      setBlad(trescBledu(e, T.poczta.bledy.otworz));
    } finally {
      setTrwa(false);
    }
  };

  if (prosba)
    return (
      <KafelekProsby
        prosba={prosba}
        onNieudane={(zdanie) => {
          setProsba(null);
          setBlad(zdanie);
        }}
        onKoniec={onKoniec}
        onWznow={(polecenie) => onWznow?.(polecenie)}
      />
    );
  if (gotowa)
    return (
      <span className="kp-zalogowana">
        <Check size={15} /> {T.poczta.jestZalogowany(gotowa.adres ? `${gotowa.nazwa} (${gotowa.adres})` : gotowa.nazwa)}
      </span>
    );
  return (
    <>
      <button type="button" className={klasa} disabled={trwa} onClick={() => void zaloguj()}>
        {trwa ? <CircleNotch size={16} className="ka-spin" /> : <BrandColor id={usluga} size={16} />} {DO_POCZTY[usluga]}
      </button>
      {blad && <span className="kp-blad" role="alert">{blad}</span>}
    </>
  );
}
