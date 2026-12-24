// Czyszczenie profilu przeglądarki Kamila po „Usuń moje dane” (Ustawienia › Profil). Serwer Kamila usuwa dane osoby,
// a profil przeglądarki leży w aplikacji na Macu: tu znikają ciasteczka (logowania na stronach), dane stron
// (localStorage, IndexedDB, service workery) i pamięć podręczna. Sesja przychodzi z zewnątrz, więc da się to sprawdzić testem.
'use strict';

// Wszystko, co strona może zapisać w profilu (nazwy z Electron session.clearStorageData).
const MAGAZYNY = ['cookies', 'filesystem', 'indexdb', 'localstorage', 'shadercache', 'websql', 'serviceworkers', 'cachestorage'];

/**
 * Czyści profil i mówi, co się udało. Najpierw zamyka otwarte karty (`zamknijKarty`), żeby strona nie zapisała
 * ciasteczek od nowa. Zwraca { wyczyszczone: [...], nie_udalo_sie: [...] } z kluczami: ciasteczka, dane_stron, pamiec.
 */
async function wyczysc(sesja, { zamknijKarty } = {}) {
  const wynik = { wyczyszczone: [], nie_udalo_sie: [] };
  if (typeof zamknijKarty === 'function') {
    try {
      zamknijKarty();
    } catch {
      /* karta już zamknięta: czyścimy dalej */
    }
  }
  const krok = async (klucz, f) => {
    try {
      await f();
      wynik.wyczyszczone.push(klucz);
    } catch {
      wynik.nie_udalo_sie.push(klucz);
    }
  };
  await krok('ciasteczka', async () => {
    await sesja.clearStorageData({ storages: ['cookies'] });
    await sesja.cookies.flushStore?.();
  });
  await krok('dane_stron', () => sesja.clearStorageData({ storages: MAGAZYNY.filter((m) => m !== 'cookies') }));
  await krok('pamiec', async () => {
    await sesja.clearCache();
    await sesja.clearAuthCache?.();
    await sesja.clearHostResolverCache?.();
  });
  return wynik;
}

/** Podsumowanie kilku przeglądarek w tej samej postaci: krok udany tylko wtedy, gdy udał się w każdej. */
function razem(wyniki) {
  const nieudane = new Set(wyniki.flatMap((w) => w.nie_udalo_sie));
  const wszystkie = new Set(wyniki.flatMap((w) => [...w.wyczyszczone, ...w.nie_udalo_sie]));
  return { wyczyszczone: [...wszystkie].filter((k) => !nieudane.has(k)), nie_udalo_sie: [...nieudane] };
}

module.exports = { wyczysc, razem, MAGAZYNY };
