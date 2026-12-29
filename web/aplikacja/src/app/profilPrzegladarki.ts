/*
 * „Usuń moje dane” w aplikacji na Macu: po usunięciu danych na serwerze okno prosi Electrona o wyczyszczenie profilu
 * przeglądarki Kamila (desktop/profil-przegladarki.js) i dopisuje wynik do podsumowania. Na stronie mostu nie ma.
 */
import { T } from '../i18n/index.ts';
import { mostAplikacji } from '../onboarding/gdzie.ts';

export type WynikProfilu = { wyczyszczone: string[]; nie_udalo_sie: string[] };
type Most = { przegladarka?: { wyczysc?: () => Promise<WynikProfilu | null> } };

const most = () => mostAplikacji<Most>()?.przegladarka?.wyczysc;

/** Dopisek do podsumowania i lista tego, czego nie udało się wyczyścić. Bez mostu (strona): nic. */
export function podsumowanieProfilu(w: WynikProfilu | null | undefined, jestMost: boolean): { dopisek: string; braki: string[] } {
  if (!jestMost) return { dopisek: '', braki: [] };
  const p = T.ustawienia.konto.profil;
  const nazwa = (k: string) => (k === 'ciasteczka' ? p.ciasteczka : k === 'dane_stron' ? p.daneStron : k === 'pamiec' ? p.pamiec : p.calosc);
  if (!w) return { dopisek: '', braki: [p.calosc] };
  return { dopisek: w.wyczyszczone.length && !w.nie_udalo_sie.length ? p.wyczyszczona : '', braki: w.nie_udalo_sie.map(nazwa) };
}

/** Czyści profil przeglądarki Kamila (tylko w aplikacji) i zwraca podsumowanie do pokazania. */
export async function wyczyscProfilPrzegladarki(): Promise<{ dopisek: string; braki: string[] }> {
  const wyczysc = most();
  if (!wyczysc) return podsumowanieProfilu(null, false);
  const w = await wyczysc().catch(() => null);
  return podsumowanieProfilu(w, true);
}
