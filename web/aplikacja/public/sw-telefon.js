/*
 * Pamięć strony na sparowanym telefonie (rejestruje ją telefonPwa.ts, tylko na telefonie-pilocie).
 * Najpierw sieć, żeby zawsze była najnowsza wersja; gdy sieci nie ma albo odpowiada dłużej niż 3 s, ostatnia wersja
 * z pamięci telefonu. Dotyczy tylko samej strony i jej plików (skrypty, style, czcionki, ikony): rozmowa z Kamilem idzie
 * przez przekaźnik i nie przechodzi przez tę pamięć. Nic tu nie zapisuje par, kluczy ani wiadomości.
 *
 * Powiadomienia: komputer z Kamilem wysyła krótkie „Kamil skończył” albo „Kamil czeka na Twoją zgodę” (bez treści
 * zlecenia). Tu tylko je pokazujemy, a po stuknięciu otwieramy Kamila (szczegóły przychodzą już przez przekaźnik).
 * Każde powiadomienie musi być pokazane (iOS wyłącza powiadomienia stronie, która tego nie robi), więc także wtedy,
 * gdy dane są uszkodzone: wtedy ogólne zdanie.
 */
const PAMIEC = 'openkamil-telefon-v1';
const CZEKAJ_NA_SIEC_MS = 3000;

self.addEventListener('install', () => self.skipWaiting());

self.addEventListener('activate', (e) => {
  e.waitUntil(
    (async () => {
      for (const k of await caches.keys()) if (k.startsWith('openkamil-telefon') && k !== PAMIEC) await caches.delete(k);
      await self.clients.claim();
    })(),
  );
});

const PLIKI_STRONY = new Set(['script', 'style', 'font', 'image', 'manifest']);

self.addEventListener('fetch', (e) => {
  const r = e.request;
  if (r.method !== 'GET' || new URL(r.url).origin !== self.location.origin) return;
  const strona = r.mode === 'navigate';
  if (!strona && !PLIKI_STRONY.has(r.destination)) return;
  // Jedna strona: klucz bez zapytania i części po #, więc każde otwarcie (także z ikony) trafia w tę samą kopię.
  const klucz = strona ? self.registration.scope : r.url;
  const siec = (async () => {
    const odp = await fetch(r);
    if (odp.ok && odp.type === 'basic') await (await caches.open(PAMIEC)).put(klucz, odp.clone());
    return odp;
  })();
  e.waitUntil(siec.catch(() => undefined));
  e.respondWith(
    (async () => {
      const zapas = new Promise((ok) => setTimeout(ok, CZEKAJ_NA_SIEC_MS)).then(() => caches.match(klucz));
      try {
        return await Promise.race([siec, zapas.then((z) => z || siec)]);
      } catch {
        return (await caches.match(klucz)) || Response.error();
      }
    })(),
  );
});

const krotki = (v, domyslnie) => (typeof v === 'string' && v.trim() ? v.trim().slice(0, 80) : domyslnie);

self.addEventListener('push', (e) => {
  let d = {};
  try {
    d = e.data ? e.data.json() : {};
  } catch {
    /* uszkodzone dane: pokażemy zdanie ogólne */
  }
  if (typeof d !== 'object' || d === null) d = {};
  e.waitUntil(
    self.registration.showNotification(krotki(d.tytul, 'OpenKamil'), {
      body: krotki(d.tekst, 'Kamil ma dla Ciebie wiadomość'),
      tag: krotki(d.tag, 'kamil'), // to samo zlecenie nie zrobi dwóch powiadomień
      icon: '/icon-192.png',
      badge: '/icon-192.png',
    }),
  );
});

self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  e.waitUntil(
    (async () => {
      const okna = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
      const nasze = okna.find((o) => o.url.startsWith(self.registration.scope)) || okna[0];
      if (nasze) return nasze.focus();
      return self.clients.openWindow(self.registration.scope);
    })(),
  );
});
