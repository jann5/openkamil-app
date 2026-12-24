/* Co dalej: do trzech następnych kroków pod gotową odpowiedzią. Klik wstawia zdanie do pola wpisu, a wysyła człowiek. */
import { useEffect, useLayoutEffect, useState, useSyncExternalStore } from 'react';
import { apiAi, type PytanieCoDalej } from '../onboarding/apiAi';
import { T } from '../i18n';

/** Odpowiedzi z tego uruchomienia aplikacji. Pytamy raz i dopiero, gdy ktoś na odpowiedź patrzy. */
type Pytanie = { o: PytanieCoDalej; wynik?: Promise<string[]> };
const pytania = new Map<string, Pytanie>();
// Odpowiedź bywa na ekranie wcześniej niż to pytanie (serwer wpisuje ją do wspólnych rozmów sam), więc czekamy na nie.
const czekajacy = new Set<() => void>();
const czekaj = (f: () => void) => {
  czekajacy.add(f);
  return () => void czekajacy.delete(f);
};
const klucz = (zlecenie: string, wpis: number) => `${zlecenie}:${wpis}`;

/** Odpowiedź skończona i nic na nią nie czeka: pod nią mogą pokazać się następne kroki. */
export function zapamietajDoCoDalej(zlecenie: string, wpis: number, o: PytanieCoDalej) {
  for (const k of pytania.keys()) if (k.startsWith(`${zlecenie}:`)) pytania.delete(k); // kroki widać tylko pod ostatnią odpowiedzią
  pytania.set(klucz(zlecenie, wpis), { o });
  for (const f of czekajacy) f();
}

/** Usunięta wiadomość: następne kroki pod odpowiedzią powstałyby z jej treści. */
export function zapomnijCoDalej(zlecenie: string) {
  for (const k of pytania.keys()) if (k.startsWith(`${zlecenie}:`)) pytania.delete(k);
  for (const f of czekajacy) f();
}

function kroki(p: Pytanie): Promise<string[]> {
  // Bez podpowiedzi odpowiedź jest tak samo gotowa, więc błąd zostaje bez komunikatu.
  p.wynik ??= apiAi.coDalej(p.o).then((w) => w.propozycje, () => []);
  return p.wynik;
}

export function CoDalej({ zlecenie, wpis, onWybierz, onPojawily }: { zlecenie: string; wpis: number; onWybierz: (tekst: string) => void; onPojawily: () => void }) {
  const pytanie = useSyncExternalStore(czekaj, () => pytania.get(klucz(zlecenie, wpis)));
  const [lista, setLista] = useState<string[]>([]);
  useEffect(() => {
    let jest = true;
    setLista([]);
    if (pytanie) void kroki(pytanie).then((l) => jest && setLista(l));
    return () => {
      jest = false;
    };
  }, [pytanie]);
  useLayoutEffect(() => {
    if (lista.length) onPojawily();
  }, [lista, onPojawily]);
  if (!lista.length) return null;
  return (
    <section className="ka-dalej" aria-label={T.aplikacja.watek.coDalej}>
      <h3>{T.aplikacja.watek.coDalej}</h3>
      {lista.map((t) => (
        <button key={t} type="button" onClick={() => onWybierz(t)}>
          {t}
        </button>
      ))}
    </section>
  );
}
