/*
 * Zmiana miejsca, w którym pracuje Kamil z tego okna: ten komputer albo inny z konta. Najpierw przełącza się program
 * (urzadzenia/okno.py), bo to on przestaje tu cokolwiek uruchamiać. Dopiero gdy wstanie w nowym trybie, okno wymienia
 * swoje zapisy: rozmowy i niewysłane wiadomości jednego Kamila idą na bok, a drugiego wracają. Nic się nie łączy.
 */
import { T } from '../i18n';
import { apiAi, wOknie, type StanOkna } from './apiAi';
import { innyKomputer, KLUCZ_OKNA, type InnyKomputer } from './gdzie';
import type { Dostep } from './noweUrzadzenie';
import { sprawdzMiejsce, wyjmij, wymienZapisy, zMiejscem } from './pamiecKomputera';
import { KLUCZE_ROZMOW, para, zapiszDostepOkna, zapomnijParowanie } from './telefon';

/** To, co okno pamięta o rozmowach i wyborach jednego Kamila. Wygląd, język i mikrofon są wspólne. */
const KLUCZE_KAMILA = ['ok-kolejka', 'ok-niewyslane', 'ok-nowe-wyniki', 'ok-rozmowy-usuniete', 'ok-ostatnie', 'ok-przerwane-ukryte', 'ok-model', 'ok-konto', 'ok-pierwsze-zadanie', 'ok-pierwsze-pokazane'];
const TUTEJSZY = 'tutaj';
/** Program wstaje zwykle w kilka sekund. */
const CZEKAJ_MS = 90_000;

const miejsce = (k: InnyKomputer | null) => k?.id ?? TUTEJSZY;
/** Ekran wyboru i powrót mają własny adres, żeby aplikacja pod spodem nie dopisała nic do cudzych zapisów. */
export type EkranOkna = 'zmien' | 'tutaj' | 'pelna';
/** `zostan`: aplikacja w dotychczasowym miejscu, żeby dało się w niej zrobić miejsce. Do następnego otwarcia. */
export function adresOkna(co: EkranOkna | 'zostan' | null): string {
  const q = new URLSearchParams(location.search);
  if (co) q.set('gdzie', co);
  else q.delete('gdzie');
  return location.pathname + (q.size ? `?${q}` : '');
}
export const otworzOkno = (co: EkranOkna | 'zostan' | null) => location.replace(adresOkna(co));

/** Z innego komputera idą na bok także rozmowy zapisane tak jak na telefonie, a wracają z nowym dostępem (telefon.ts). */
const doOdlozenia = () => (innyKomputer ? [...KLUCZE_KAMILA, ...KLUCZE_ROZMOW] : KLUCZE_KAMILA);

/** Zapis miejsca jest między odłożeniem jednych a wyjęciem drugich, więc przerwaną zmianę dokończy następny start. */
function wymien(na: InnyKomputer | null) {
  if (miejsce(na) === miejsce(innyKomputer)) return;
  zMiejscem(
    () =>
      wymienZapisy(
        localStorage,
        { klucze: doOdlozenia(), czyje: miejsce(innyKomputer) },
        () => (na ? localStorage.setItem(KLUCZ_OKNA, JSON.stringify(na)) : localStorage.removeItem(KLUCZ_OKNA)),
        { klucze: KLUCZE_KAMILA, czyje: miejsce(na) },
      ),
    T.kontoKamila.okno.pelnaPamiec,
  );
  if (para()) zapomnijParowanie();
}

/** Zanim program się przełączy: czy zapisy tego okna w ogóle dadzą się odłożyć. */
const zmiesciSie = () => zMiejscem(() => sprawdzMiejsce(localStorage, doOdlozenia(), miejsce(innyKomputer)), T.kontoKamila.okno.pelnaPamiec);

async function pokiWstanie(przed: string, id: string | null) {
  const koniec = Date.now() + CZEKAJ_MS;
  for (;;) {
    await new Promise((g) => setTimeout(g, 700));
    const s = await apiAi.okno.stan().catch(() => null);
    if (s && s.uruchomienie !== przed && (s.gdzie?.id ?? null) === id) return;
    // Zmiana jest już zapisana, więc po ponownym otwarciu aplikacji i tak będzie po niej.
    if (Date.now() > koniec) return;
  }
}

/** Od teraz to okno pokazuje Kamila z tamtego komputera, a tutejszy nic nie robi. */
export async function przelaczNa(k: InnyKomputer, d: Dostep): Promise<void> {
  const { uruchomienie, gdzie } = await apiAi.okno.stan();
  if (gdzie?.id !== k.id) {
    zmiesciSie();
    await apiAi.okno.inny(k);
    await pokiWstanie(uruchomienie, k.id);
  }
  wymien(k);
  zapiszDostepOkna(d, k.id);
  otworzOkno(null);
}

/** Kamil znowu pracuje tutaj, z tym, co tu zostało. */
let wraca: Promise<void> | null = null;
export const wrocTutaj = () => (wraca ??= powrot().finally(() => (wraca = null)));
async function powrot(): Promise<void> {
  const { uruchomienie, gdzie } = await apiAi.okno.stan();
  if (gdzie) {
    zmiesciSie();
    await apiAi.okno.ten();
    await pokiWstanie(uruchomienie, null);
  }
  wymien(null);
  otworzOkno(null);
}

/** Program decyduje, okno się dopasowuje: po przerwanej zmianie albo wyczyszczonej pamięci okna mówią to samo. */
export async function pilnujOkna(): Promise<void> {
  if (!wOknie() || new URLSearchParams(location.search).get('gdzie') === 'zostan') return;
  wyjmij(localStorage, KLUCZE_KAMILA, miejsce(innyKomputer));
  const s: StanOkna | null = await apiAi.okno.stan().catch(() => null); // starszy program tego nie zna
  if (!s || miejsce(s.gdzie) === miejsce(innyKomputer)) return;
  try {
    wymien(s.gdzie);
  } catch {
    return otworzOkno('pelna'); // zapisy zostały na miejscu, a człowiek dowie się, co zrobić (KamilWOknie.tsx)
  }
  otworzOkno(null);
}
