/* Telefon po zeskanowaniu kodu z „Dodaj telefon”: łączy się sam i otwiera rozmowy. main.tsx zdjął już kod z adresu. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { T, jezyk } from '../i18n';
import { kluczPodpisu, przyjmijDostep } from '../onboarding/kontoUrzadzenia';
import { NieWpuszczono, wejdzKodem, type PowodKonca } from '../onboarding/noweUrzadzenie';
import { pilotAktywny, PRZEKAZNIK } from '../onboarding/telefon';
import { koniecDrogi, toUrzadzenie } from './dane';
import { EkranLaczenia, EkranNieudanegoKodu, EkranZmianyKomputera } from './TelefonZKodu';
import { ADRES_WEJSCIA_MAILEM, naStart, WEJSCIE_MAILEM } from './drogaMaila';

/** Odcisk komputera z ostatniego udanego kodu: po nim poznajemy drugi skan z tego samego komputera. */
const KLUCZ_ODCISKU = 'ok-telefon-odcisk';
const odciskZ = (kod: string) => kod.split('.')[2] ?? '';

export default function KodZQr({ kod }: { kod: string }) {
  const [stan, setStan] = useState<'pyta' | 'laczy' | PowodKonca>(() => (pilotAktywny() ? 'pyta' : 'laczy'));
  const ruszylo = useRef(false);
  const polacz = useCallback(async () => {
    if (ruszylo.current) return; // kod działa raz
    ruszylo.current = true;
    setStan('laczy');
    try {
      const { nazwa, rodzaj } = toUrzadzenie();
      const dostep = await wejdzKodem(kod, { podpis: (await kluczPodpisu()).publicKey, nazwa, jezyk }, { przekaznik: PRZEKAZNIK });
      await przyjmijDostep(dostep, nazwa, rodzaj);
      localStorage.setItem(KLUCZ_ODCISKU, odciskZ(kod));
      naStart();
    } catch (e) {
      setStan(e instanceof NieWpuszczono ? e.powod : 'cisza');
    }
  }, [kod]);
  useEffect(() => {
    if (stan === 'laczy') void polacz();
  }, [stan, polacz]);

  if (stan === 'laczy') return <EkranLaczenia />;
  if (stan === 'pyta') return <EkranZmianyKomputera tenSam={localStorage.getItem(KLUCZ_ODCISKU) === odciskZ(kod)} onZmien={() => setStan('laczy')} onZostaw={naStart} />;
  const koniec = koniecDrogi(stan, 'qr');
  return (
    <EkranNieudanegoKodu {...koniec}>
      {pilotAktywny() ? (
        <button type="button" className="ok-save" onClick={naStart}>
          {T.kontoKamila.telefon.doRozmow}
        </button>
      ) : (
        WEJSCIE_MAILEM && (
          <button type="button" className="ok-later" onClick={() => location.replace(ADRES_WEJSCIA_MAILEM)}>
            {T.kontoKamila.telefon.mailem}
          </button>
        )
      )}
    </EkranNieudanegoKodu>
  );
}
