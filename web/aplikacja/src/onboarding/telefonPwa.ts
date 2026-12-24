/*
 * Sparowany telefon jak aplikacja: ikona na ekranie początkowym, pełny ekran bez paska przeglądarki, kolor paska
 * stanu jak tło aplikacji i szybkie otwieranie także bez sieci (ostatnia wersja strony z pamięci telefonu).
 * Tylko na sparowanym telefonie: aplikacja na komputerze i zwykła strona /start/ zostają bez zmian.
 * Zasady (np. dlaczego na iPhonie para zostaje w adresie) są w telefonEkran.ts.
 */
import { haszPary, jakDodacDoEkranu, kolorPaska, trzymacPareWAdresie, type Urzadzenie } from './telefonEkran';

type PromptInstalacji = Event & { prompt: () => Promise<void>; userChoice: Promise<{ outcome: string }> };

let przycisk: PromptInstalacji | null = null;
const sluchacze = new Set<() => void>();
const powiadom = () => sluchacze.forEach((f) => f());

// Android: przeglądarka daje własne okno instalacji tylko wtedy, gdy złapiemy to zdarzenie od razu po starcie strony.
if (typeof window !== 'undefined') {
  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault();
    przycisk = e as PromptInstalacji;
    powiadom();
  });
  window.addEventListener('appinstalled', () => {
    przycisk = null;
    powiadom();
  });
}

export function urzadzenie(): Urzadzenie {
  const standalone = (navigator as Navigator & { standalone?: boolean }).standalone === true;
  return {
    ua: navigator.userAgent,
    dotyk: navigator.maxTouchPoints || 0,
    zEkranu: standalone || matchMedia('(display-mode: standalone)').matches || matchMedia('(display-mode: fullscreen)').matches,
  };
}

/** Podpowiedź „Dodaj do ekranu początkowego” (null: już jest na ekranie). */
export const podpowiedzEkranu = () => jakDodacDoEkranu(urzadzenie(), przycisk !== null);
export const jestPrzyciskInstalacji = () => przycisk !== null;

/** Android: systemowe okno instalacji. Zwraca, czy człowiek się zgodził. */
export async function zainstaluj(): Promise<boolean> {
  const p = przycisk;
  if (!p) return false;
  await p.prompt();
  const { outcome } = await p.userChoice;
  przycisk = null;
  powiadom();
  return outcome === 'accepted';
}

export function subskrybujInstalacje(f: () => void): () => void {
  sluchacze.add(f);
  return () => sluchacze.delete(f);
}

function meta(nazwa: string, tresc: string, atrybut: 'name' | 'property' = 'name'): HTMLMetaElement {
  let m = document.head.querySelector<HTMLMetaElement>(`meta[${atrybut}="${nazwa}"]`);
  if (!m) {
    m = document.createElement('meta');
    m.setAttribute(atrybut, nazwa);
    document.head.appendChild(m);
  }
  m.content = tresc;
  return m;
}

function link(rel: string, href: string) {
  if (document.head.querySelector(`link[rel="${rel}"]`)) return;
  const l = document.createElement('link');
  l.rel = rel;
  l.href = href;
  document.head.appendChild(l);
}

let gotowe = false;

/** Raz po starcie sparowanego telefonu: znaczniki aplikacji, pamięć strony na brak sieci, para w adresie na iPhonie. */
export function przygotujTelefon(p: { pokoj: string; urz: string; klucz: string }) {
  if (trzymacPareWAdresie(urzadzenie()) && location.hash !== haszPary(p)) {
    history.replaceState(null, '', location.pathname + location.search + haszPary(p));
  }
  if (gotowe) return;
  gotowe = true;
  // Pełny ekran z marginesami na wycięcie i pasek gestów (app.css: env(safe-area-inset-*)).
  const vp = document.head.querySelector<HTMLMetaElement>('meta[name="viewport"]');
  if (vp && !vp.content.includes('viewport-fit')) vp.content += ', viewport-fit=cover';
  link('manifest', './telefon.webmanifest');
  link('apple-touch-icon', '/apple-touch-icon.png');
  meta('apple-mobile-web-app-capable', 'yes');
  meta('mobile-web-app-capable', 'yes');
  meta('apple-mobile-web-app-title', 'Kamil');
  meta('apple-mobile-web-app-status-bar-style', 'default');
  ustawKolorPaska(matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.dataset.telefon = urzadzenie().zEkranu ? 'ekran' : 'przegladarka';
  // Ostatnia wersja strony w pamięci telefonu: otwiera się od razu i bez sieci (pasek powie wtedy „Brak internetu”).
  if ('serviceWorker' in navigator && window.isSecureContext) {
    navigator.serviceWorker.register('./sw-telefon.js', { scope: './' }).catch(() => {
      /* bez pamięci strona po prostu ładuje się z sieci */
    });
  }
}

/** Kolor paska stanu telefonu jak tło aplikacji (jasny albo ciemny motyw). Poza sparowanym telefonem nic nie robi. */
export function ustawKolorPaska(ciemny: boolean) {
  if (!gotowe) return;
  meta('theme-color', kolorPaska(ciemny));
}
