/* Po podłączeniu usługi albo konta AI Kamil sam wraca do rozmowy, która na to czekała. */
import { useEffect, useRef, useState } from 'react';
import { apiAi, BladApi, type ProsbaApi } from '../onboarding/apiAi';
import { doDokonczenia, doSprawdzenia } from './polaczWRozmowie';

const CO_ILE_MS = 4000;

type Watki = Parameters<typeof doSprawdzenia>[0];
type Opcje = {
  watki: Watki;
  /** Telefon jako pilot: pracuje i pilnuje komputer. */
  wylaczone: boolean;
  /** Konto wybrane do pracy, gdy jest połączone. */
  konto: string | null;
  zmienProsbe: (zid: string, nowa: ProsbaApi) => void;
  /** Usługa podłączona: Kamil wraca do zadania z tym poleceniem. */
  wznow: (zid: string, polecenie: string) => void;
  /** Konto AI połączone: Kamil kończy to, co czekało od `od` (sekundy epoki). */
  dokoncz: (zid: string, od: number) => void;
};

/** Oddaje funkcję „to konto AI właśnie się połączyło”. */
export function usePolaczenia(o: Opcje): (konto: string) => void {
  const teraz = useRef(o);
  useEffect(() => {
    teraz.current = o;
  });
  const lista = o.wylaczone ? [] : doSprawdzenia(o.watki);
  const klucz = lista.map((x) => x.id).join(' ');
  const wTrakcie = useRef(false);

  // Człowiek podłącza w przeglądarce albo w innym oknie, więc sprawdzamy także wtedy, gdy tego okna nie widać.
  useEffect(() => {
    if (!klucz) return;
    const sprawdz = async () => {
      if (wTrakcie.current) return;
      wTrakcie.current = true;
      try {
        for (const { zid, id } of doSprawdzenia(teraz.current.watki)) {
          try {
            const p = await apiAi.prosba(id);
            if (p.stan === 'czeka') continue;
            if (p.stan !== 'zrobione') {
              teraz.current.zmienProsbe(zid, p);
              continue;
            }
            const { polecenie } = await apiAi.wznowProsbe(id);
            teraz.current.zmienProsbe(zid, { ...p, wznowiona: true });
            if (polecenie) teraz.current.wznow(zid, polecenie);
          } catch (e) {
            // Prośby już nie ma (czeka tydzień, także po ponownym uruchomieniu aplikacji). Inny błąd: spróbujemy za chwilę.
            if (e instanceof BladApi && e.kod === 404) {
              const p = teraz.current.watki.find((z) => z.id === zid)?.msgs.flatMap((m) => m.prosby ?? []).find((x) => x.id === id);
              if (p) teraz.current.zmienProsbe(zid, { ...p, stan: 'nie_ma' });
            }
          }
        }
      } finally {
        wTrakcie.current = false;
      }
    };
    void sprawdz();
    const t = window.setInterval(() => void sprawdz(), CO_ILE_MS);
    return () => window.clearInterval(t);
  }, [klucz]);

  // Konto wybiera się dopiero przy następnym narysowaniu okna, więc praca rusza po nim, a nie od razu w kliknięciu.
  const [polaczone, setPolaczone] = useState<string | null>(null);
  useEffect(() => {
    if (!polaczone || !o.konto) return;
    setPolaczone(null);
    if (!o.wylaczone) for (const x of doDokonczenia(o.watki, polaczone)) o.dokoncz(x.zid, x.od);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [polaczone, o.konto]);
  return setPolaczone;
}
