/* „Własny serwer” ma osobny wyłącznik, domyślnie wyłączony. Po włączeniu: mały link przy ofercie serwera albo, gdy serwera nie sprzedajemy,
   na pierwszym ekranie, i wiersz w Ustawieniach. */
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { slownik, slownikNaInnym, slownikNaSerwerze } from '../src/i18n/index.ts';
import { WLASNY_SERWER, wlasnyZAdresu } from '../src/onboarding/wlasnyWlaczony.ts';

const zrodlo = (p: string) => readFileSync(new URL(`../src/${p}`, import.meta.url), 'utf8');

test('przy dwóch drogach i na sparowanym telefonie nie ma zaproszenia na własny serwer', () => {
  for (const p of ['onboarding/WyborMiejsca.tsx', 'onboarding/DwieDrogi.tsx', 'onboarding/TelefonBezPary.tsx', 'app/PolaczTelefon.tsx'])
    assert.doesNotMatch(zrodlo(p), /wlasnySerwer\.wejscia|WyborWlasnego|<LinkWlasny|otworzSerwer\('wlasny'\)/, p);
});

test('jeden link: przy planach serwera albo na pierwszym ekranie bez sprzedaży, i wiersz w Ustawieniach', () => {
  for (const p of ['onboarding/WyborPlanu.tsx', 'onboarding/StartStrony.tsx', 'onboarding/Konfiguracja.tsx']) assert.equal(zrodlo(p).match(/<LinkWlasny /g)?.length, 1, p);
  assert.match(zrodlo('onboarding/StartStrony.tsx'), /\{!sprzedajemy && <LinkWlasny /);
  assert.equal(zrodlo('app/Ustawienia.tsx').match(/otworzSerwer\('wlasny'\)/g)?.length, 1);
});

const SLADY = /własn(y|ego|ym) serwer|your own server|sudo openkamil|homelab|docker/i;
/** Płatny serwer w UE ma w opisie „Your own server, just for you”: to inna rzecz. */
const teksty = (o: unknown, gdzie = ''): [string, string][] => {
  if (typeof o === 'string') return gdzie.startsWith('.serwer.') ? [] : [[gdzie, o]];
  if (typeof o === 'function') return [[gdzie, String(o)]];
  return o && typeof o === 'object' ? Object.entries(o).flatMap(([k, v]) => teksty(v, `${gdzie}.${k}`)) : [];
};

test('przy samym włączonym koncie nigdzie nie ma „Własny serwer” ani poleceń sudo openkamil', () => {
  // Wyłącznik jest osobny i domyślnie wyłączony: konto go nie włącza.
  assert.equal(WLASNY_SERWER, false);
  assert.equal(wlasnyZAdresu('?sciezka=wlasny'), false);
  assert.equal(wlasnyZAdresu('?sciezka=wlasny', true), true);
  const wylacznik = zrodlo('onboarding/wlasnyWlaczony.ts');
  assert.match(wylacznik, /VITE_WLASNY_SERWER === '1'/);
  assert.doesNotMatch(wylacznik, /VITE_KONTO/);

  // Teksty wszystkich okien, także na płatnym serwerze i z innego komputera. Zostaje tylko dział `wlasnySerwer`, a z niego „całą dobę”.
  for (const j of ['pl', 'en'] as const)
    for (const s of [slownik(j), slownikNaSerwerze(j, false), slownikNaInnym(j, 'Mac Studio')]) {
      const { wlasnySerwer, ...reszta } = s;
      assert.deepEqual(teksty(reszta).filter(([, t]) => SLADY.test(t)), []);
      assert.deepEqual(teksty(wlasnySerwer.calaDoba).filter(([, t]) => SLADY.test(t)), []);
    }

  // Każde miejsce, które sięga do działu `wlasnySerwer`, stoi za wyłącznikiem. Nowe miejsce ma tu trafić świadomie.
  const uzywa = (readdirSync(new URL('../src', import.meta.url), { recursive: true }) as string[])
    .map((p) => p.replaceAll('\\', '/')) // Windows oddaje ścieżki z „\”
    .filter((p) => /\.tsx?$/.test(p) && !p.startsWith('i18n') && /T\.wlasnySerwer\.(?!calaDoba)|<WlasnySerwer /.test(zrodlo(p)))
    .sort();
  assert.deepEqual(uzywa, ['app/SerwerPodReka.tsx', 'app/Ustawienia.tsx', 'onboarding/Konfiguracja.tsx', 'onboarding/LinkWlasny.tsx', 'onboarding/TelefonBezPary.tsx', 'onboarding/WlasnySerwer.tsx']);
  assert.match(zrodlo('onboarding/LinkWlasny.tsx'), /if \(!WLASNY_SERWER\) return null;/);
  assert.match(zrodlo('app/Ustawienia.tsx'), /\{WLASNY_SERWER && \(\s*<UstWiersz ikona=\{<Dom size=\{18\} \/>\} nazwa=\{T\.wlasnySerwer\.wejscia\.nazwa\}/);
  assert.match(zrodlo('app/Ustawienia.tsx'), /WLASNY_SERWER && \{ slowa: /);
  assert.match(zrodlo('app/SerwerPodReka.tsx'), /useState\(\(\) => WLASNY_SERWER && wHistorii\(\) === 'wlasny'\)/);
  assert.match(zrodlo('app/SerwerPodReka.tsx'), /stanHistorii\(WLASNY_SERWER && \(co === 'wlasny'/);
  assert.match(zrodlo('onboarding/serweryApi.ts'), /return WLASNY_SERWER && p\?\.wlasny \? p : null;/);
  assert.match(zrodlo('onboarding/serweryApi.ts'), /odlaczonaOdWlasnego = \(\) => WLASNY_SERWER && /);
  assert.match(zrodlo('i18n/index.ts'), /WLASNY_SERWER && kamilNaWlasnym/);
  for (const p of ['main.tsx', 'onboarding/Konfiguracja.tsx']) assert.doesNotMatch(zrodlo(p), /sciezka'?\)? === 'wlasny'/, p);
});
