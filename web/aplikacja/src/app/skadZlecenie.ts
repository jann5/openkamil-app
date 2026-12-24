/**
 * Podpis pod zleceniem: skąd przyszło i kiedy („Z aplikacji, dziś, 14:05”, jutro „Z aplikacji, wczoraj”). Zlecenie pamięta chwilę powstania,
 * a dzień liczymy przy wyświetlaniu, bo zlecenia przeżywają zamknięcie okna i zapisane „dziś” następnego dnia by kłamało.
 */
import { T } from '../i18n/index.ts';
import { kiedy } from './plikiZlecenia.ts';

/** `powstalo` jest tylko wtedy, gdy podpis kończy się dniem („…, dziś”); podpis z porą powtarzania go nie ma. */
type ZeSkad = { kanal: string; skad: string; powstalo?: number };

const bezDnia = (skad: string) => skad.replace(/, [^,]*$/, '');

export function opisSkad(z: ZeSkad, teraz: Date = new Date()): string {
  if (!z.powstalo) return z.skad;
  return `${bezDnia(z.kanal === 'aplikacja' ? T.aplikacja.zAplikacjiDzis : z.skad)}, ${kiedy(z.powstalo / 1000, teraz)}`;
}

/** Zlecenie zapisane, zanim pamiętaliśmy chwilę powstania: dnia nie znamy, więc zostaje samo „Z aplikacji”. */
export const bezStaregoDzis = <Z extends ZeSkad>(z: Z): Z => (!z.powstalo && z.skad.endsWith(`, ${T.aplikacja.dzis}`) ? { ...z, skad: bezDnia(z.skad) } : z);
