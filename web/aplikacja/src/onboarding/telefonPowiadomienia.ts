/*
 * Powiadomienia na sparowanym telefonie: włączanie i wyłączanie (wywołania przeglądarki). Czysta logika i teksty są
 * w telefonPush.ts. Włączać trzeba z dotknięcia przycisku: przeglądarki (zwłaszcza Safari na iPhonie) nie pytają
 * o zgodę bez gestu.
 */
import { T } from '../i18n';
import { bladPilota, pilot } from './telefon';
import { naIos } from './telefonEkran';
import { urzadzenie } from './telefonPwa';
import { stanPowiadomien, subskrypcjaDlaKomputera, tenSamKlucz, bajtyKlucza, type StanPowiadomien } from './telefonPush';

const obslugiwane = () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;

async function rejestracja(): Promise<ServiceWorkerRegistration | null> {
  if (!('serviceWorker' in navigator)) return null;
  // `ready` czeka bez końca, gdy strona nie ma Service Workera (np. adres bez HTTPS), więc nie czekamy dłużej niż chwilę.
  return Promise.race([navigator.serviceWorker.ready, new Promise<null>((ok) => setTimeout(() => ok(null), 4000))]);
}

export async function sprawdzPowiadomienia(): Promise<{ stan: StanPowiadomien; opisSrodowiska: Parameters<typeof stanPowiadomien>[0] }> {
  const u = urzadzenie();
  const obsluga = obslugiwane();
  const sub = obsluga ? await (await rejestracja())?.pushManager.getSubscription().catch(() => null) : null;
  const srodowisko = {
    ios: naIos(u),
    zEkranu: u.zEkranu,
    obsluga,
    zgoda: obsluga ? Notification.permission : ('default' as const),
    subskrybowany: !!sub,
  };
  return { stan: stanPowiadomien(srodowisko), opisSrodowiska: srodowisko };
}

/** Pyta o zgodę, bierze klucz od komputera, subskrybuje w przeglądarce i oddaje subskrypcję komputerowi. */
export async function wlaczPowiadomienia(): Promise<void> {
  if (!obslugiwane()) throw bladPilota(T.telefon.powiadomienia.bladBrakObslugi);
  const zgoda = await Notification.requestPermission();
  if (zgoda !== 'granted') {
    throw bladPilota(T.telefon.powiadomienia.bladBezZgody);
  }
  const reg = await rejestracja();
  if (!reg) throw bladPilota(T.telefon.powiadomienia.bladBezPamieci);
  const klucz = await pilot.pushKlucz();
  let sub = await reg.pushManager.getSubscription();
  // Subskrypcja na klucz innego komputera (albo po wymianie klucza) nie zadziała, więc ją zastępujemy.
  if (sub && !tenSamKlucz(sub.options.applicationServerKey, klucz)) {
    await sub.unsubscribe();
    sub = null;
  }
  sub ??= await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bajtyKlucza(klucz) });
  await pilot.pushWlacz(subskrypcjaDlaKomputera(sub.toJSON() as never));
}

/** Wyłącza w przeglądarce i na komputerze. Jeśli komputer śpi, i tak wypisujemy telefon: stara subskrypcja przestaje działać. */
export async function wylaczPowiadomienia(): Promise<void> {
  const reg = await rejestracja();
  const sub = await reg?.pushManager.getSubscription();
  await sub?.unsubscribe();
  await pilot.pushWylacz();
}
