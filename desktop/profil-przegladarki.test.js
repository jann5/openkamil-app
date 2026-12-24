'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { wyczysc, razem, MAGAZYNY } = require('./profil-przegladarki');

/** Udawana sesja Electrona: zapisuje, co i w jakiej kolejności wyczyszczono. */
function sesja({ psujCache = false } = {}) {
  const log = [];
  return {
    log,
    clearStorageData: async (o) => log.push(['magazyny', [...o.storages].sort()]),
    cookies: { flushStore: async () => log.push(['zapisz-ciasteczka']) },
    clearCache: async () => {
      if (psujCache) throw new Error('dysk zajęty');
      log.push(['cache']);
    },
    clearAuthCache: async () => log.push(['auth']),
    clearHostResolverCache: async () => log.push(['dns']),
  };
}

test('„Usuń moje dane”: znikają ciasteczka, localStorage i reszta danych stron oraz pamięć podręczna', async () => {
  const s = sesja();
  const w = await wyczysc(s);
  assert.deepStrictEqual(w, { wyczyszczone: ['ciasteczka', 'dane_stron', 'pamiec'], nie_udalo_sie: [] });
  const magazyny = s.log.filter(([k]) => k === 'magazyny').flatMap(([, m]) => m);
  assert.deepStrictEqual([...magazyny].sort(), [...MAGAZYNY].sort());
  for (const m of ['cookies', 'localstorage', 'indexdb', 'serviceworkers', 'cachestorage']) assert.ok(magazyny.includes(m), m);
  assert.ok(s.log.some(([k]) => k === 'cache'));
  assert.ok(s.log.some(([k]) => k === 'auth'));
});

test('najpierw zamyka karty, żeby strona nie zapisała ciasteczek od nowa', async () => {
  const s = sesja();
  let zamkniete = false;
  await wyczysc(s, {
    zamknijKarty: () => {
      assert.strictEqual(s.log.length, 0);
      zamkniete = true;
    },
  });
  assert.ok(zamkniete);
});

test('nieudany krok trafia do podsumowania, reszta i tak jest czyszczona', async () => {
  const w = await wyczysc(sesja({ psujCache: true }));
  assert.deepStrictEqual(w, { wyczyszczone: ['ciasteczka', 'dane_stron'], nie_udalo_sie: ['pamiec'] });
});

test('kilka przeglądarek: krok jest udany tylko wtedy, gdy udał się w każdej', async () => {
  const w = razem([await wyczysc(sesja()), await wyczysc(sesja({ psujCache: true }))]);
  assert.deepStrictEqual(w, { wyczyszczone: ['ciasteczka', 'dane_stron'], nie_udalo_sie: ['pamiec'] });
});
