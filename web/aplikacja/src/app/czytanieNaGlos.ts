/* „Czytaj na głos”: głos zainstalowany w systemie. Głosów z sieci nie bierzemy, bo wysyłałyby treść rozmowy na zewnątrz. */
import { jezyk } from '../i18n';
import { doCzytania, jezykTekstu } from './menuTresci';

const mowa = () => (typeof window !== 'undefined' && 'speechSynthesis' in window ? window.speechSynthesis : null);
const glos = (tekst: string) => {
  const j = jezykTekstu(tekst, jezyk);
  const swoje = (mowa()?.getVoices() ?? []).filter((v) => v.localService && v.lang.toLowerCase().startsWith(j));
  return swoje.find((v) => v.default) ?? swoje[0];
};
mowa()?.getVoices(); // przeglądarka wczytuje spis głosów dopiero po pierwszym pytaniu

let teraz: number | null = null;
const sluchacze = new Set<() => void>();
const ustaw = (id: number | null) => {
  teraz = id;
  for (const f of sluchacze) f();
};

export const obserwujCzytanie = (f: () => void) => {
  sluchacze.add(f);
  return () => void sluchacze.delete(f);
};
/** Wiadomość czytana w tej chwili. */
export const czytana = () => teraz;
/** Na tym urządzeniu jest głos w języku tego tekstu i jest co czytać. */
export const daSieCzytac = (tekst: string) => !!glos(tekst) && doCzytania(tekst).length > 0;

export function przestanCzytac() {
  mowa()?.cancel();
  if (teraz !== null) ustaw(null);
}

export function czytajNaGlos(id: number, tekst: string) {
  const m = mowa();
  const g = glos(tekst);
  if (!m || !g) return;
  m.cancel();
  ustaw(id);
  const kawalki = doCzytania(tekst);
  kawalki.forEach((t, i) => {
    const u = new SpeechSynthesisUtterance(t);
    u.voice = g;
    u.lang = g.lang;
    const koniec = () => teraz === id && ustaw(null);
    if (i === kawalki.length - 1) u.onend = koniec;
    u.onerror = (e) => e.error !== 'interrupted' && e.error !== 'canceled' && koniec();
    m.speak(u);
  });
}
