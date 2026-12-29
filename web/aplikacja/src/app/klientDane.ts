/* Karta klienta (KartaKlienta.tsx): terminy, kwoty i stan wpłaty słowami. Bez Reacta, z testami. */
import type { KartaKlientaApi, KlientApi, WplataKlienta } from '../onboarding/apiAi.ts';
import { T } from '../i18n/index.ts';
import { data, liczba, miejsc, zTekstu } from './paneleDane.ts';

const t = T.klient;

const ZNAK: Record<string, string> = { PLN: 'zł', EUR: '€', USD: '$', GBP: '£' }; // i18n-pomin: znaki walut

export const znakWaluty = (waluta: string) => ZNAK[waluta] ?? waluta;
export const pieniadze = (v: number, waluta: string) => liczba(v, miejsc([v], '', 'kwota'), znakWaluty(waluta));

/** Ile dni do terminu; ujemne: tyle minęło. */
export function dniDo(termin: string, teraz = new Date()): number {
  const d = zTekstu(termin);
  return Math.round((d.getTime() - new Date(teraz.getFullYear(), teraz.getMonth(), teraz.getDate()).getTime()) / 86_400_000);
}

/** „dziś”, „jutro”, „do 12 gru” albo „3 dni po terminie”. */
export function terminSlowem(termin: string, teraz = new Date()): string {
  const dni = dniDo(termin, teraz);
  if (dni < 0) return t.minelo(-dni);
  if (dni < 2) return dni ? t.jutro : t.dzis;
  const d = zTekstu(termin);
  return t.do(data(d, d.getFullYear() !== teraz.getFullYear()));
}

export function stanWplaty(w: WplataKlienta): string {
  if (w.zostalo === null) return t.stan.nieznany;
  if (w.zostalo <= 0) return t.stan.zaplacona;
  if (w.zostalo < w.kwota) return t.stan.czesc(pieniadze(w.zostalo, w.waluta));
  return w.spozniona ? t.stan.poTerminie : t.stan.czeka;
}

/** Zaległe wpłaty jednym zdaniem dla Kamila: „FV 1/12 (1 200 zł, termin 1 gru 2026)”. */
export const zaleglosci = (wplaty: WplataKlienta[]) =>
  wplaty
    .filter((w) => w.spozniona)
    .map((w) => `${w.nazwa || t.bezNazwy} (${pieniadze(w.zostalo ?? w.kwota, w.waluta)}${w.termin ? `, ${t.kolumny.termin.toLowerCase()} ${data(zTekstu(w.termin))}` : ''})`)
    .join(', ');

const bezOgonkow = (s: string) =>
  s
    .toLowerCase()
    .replace(/ł/g, 'l') // i18n-pomin: litera, nie tekst
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '');

export const pasujacy = (klienci: KlientApi[], szukane: string) => klienci.filter((k) => bezOgonkow(k.nazwa).includes(bezOgonkow(szukane.trim())));

/** Kamil zna samą nazwę: zamiast pustych działów karta mówi, skąd się wypełni. */
export const samaNazwa = (k: KartaKlientaApi) => !(k.kontakt.length || k.z_plikow?.length || k.kroki.length || k.zrobione.length || k.wplaty.length || k.wiedza.length || k.inne.length);
