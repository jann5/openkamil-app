/* „Dodaj telefon” w oknie na komputerze: kod QR na kilka minut, który działa raz. Zamknięte okno od razu go unieważnia. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { apiAi } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { odswiez, useLaczenie, usePatrzy } from './laczenie';
import { OknoDodajTelefon } from './TelefonZKodu';
import type { StanLaczenia } from './zrodlo';

type Kod = { svg: string; koniec: number; /** Stan sprzed kodu: kto pojawi się później, wszedł tym kodem. */ przed: StanLaczenia | null };

/** Komputer ma jeden kod naraz. Po kolei, żeby „schowaj” z zamkniętego okna nie skasowało kodu z otwartego chwilę później. */
let kolej: Promise<unknown> = Promise.resolve();
function poKolei<X>(f: () => Promise<X>): Promise<X> {
  const w = kolej.then(f);
  kolej = w.catch(() => undefined);
  return w;
}

export default function DodajTelefon({ onClose }: { onClose: () => void }) {
  const { dane } = useLaczenie();
  usePatrzy();
  const [kod, setKod] = useState<Kod | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [pracuje, setPracuje] = useState(false);
  const [teraz, setTeraz] = useState(Date.now);
  const numer = useRef(0);
  const nowy = useCallback(async () => {
    const n = ++numer.current;
    setBlad(null);
    try {
      const k = await poKolei(apiAi.urzadzenia.kodQr);
      const s = await apiAi.urzadzenia.stan();
      if (n !== numer.current) return;
      setTeraz(Date.now());
      setKod({ svg: k.qr_svg, koniec: Date.now() + k.wazny_s * 1000, przed: s.wlaczone ? { ...s, ten: null, zaufane: true } : null });
      void odswiez();
    } catch (e) {
      if (n === numer.current) setBlad(trescBledu(e));
    }
  }, []);
  useEffect(() => {
    void nowy();
    const t = window.setInterval(() => setTeraz(Date.now()), 1000);
    return () => {
      window.clearInterval(t);
      numer.current++;
      void poKolei(apiAi.urzadzenia.schowajKod).catch(() => undefined);
    };
  }, [nowy]);
  const nowe = kod && dane?.urzadzenia.find((u) => !kod.przed?.urzadzenia.some((x) => x.id === u.id));
  const wstrzymany = nowe?.wstrzymane ? nowe : null;
  const przywroc = async () => {
    if (!wstrzymany) return;
    setPracuje(true);
    setBlad(null);
    try {
      await apiAi.urzadzenia.wznow(wstrzymany.id);
      await odswiez();
    } catch (e) {
      setBlad(trescBledu(e));
    }
    setPracuje(false);
  };
  return (
    <OknoDodajTelefon
      qrSvg={kod?.svg ?? null}
      zostalo={kod ? Math.max(0, Math.round((kod.koniec - teraz) / 1000)) : 0}
      polaczony={nowe && !wstrzymany ? nowe.nazwa : null}
      wstrzymany={wstrzymany?.nazwa}
      pracuje={pracuje}
      bezKonta={!dane?.konto}
      blad={blad}
      onNowyKod={() => void nowy()}
      onPrzywroc={() => void przywroc()}
      onClose={onClose}
    />
  );
}
