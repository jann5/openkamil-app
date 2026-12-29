import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { NieWpuszczono, Prosba, wejdzKodem, type StanProsby } from '../src/onboarding/noweUrzadzenie.ts';
import { b64, zB64 } from '../src/onboarding/telefonProtokol.ts';
import * as p from '../src/onboarding/urzadzeniaProtokol.ts';

// Te same wartości liczy tests/test_urzadzenia_protokol.py.
const w = JSON.parse(readFileSync(new URL('./urzadzeniaWektory.json', import.meta.url), 'utf8'));
const g: p.Gosc = { chwilowy: zB64(w.urzadzenie.klucz), podpis: zB64(w.urzadzenie.podpis), nazwa: w.urzadzenie.nazwa, jezyk: w.urzadzenie.jezyk };
const nasz = () => crypto.subtle.importKey('jwk', w.urzadzenie.jwk, { name: 'ECDH', namedCurve: 'P-256' }, false, ['deriveBits']);
const komputer = { pokoj: 'c'.repeat(32), id: w.komputer.id as string, klucz: zB64(w.komputer.publiczny) };
const czekaj = (ms = 0) => new Promise((r) => setTimeout(r, ms));
const kto = async () => ({ podpis: (await p.nowyPodpis()).publicKey, nazwa: 'Telefon', jezyk: 'pl' as const });

test('przeglądarka liczy to samo co komputer: cyfry i kod QR', async () => {
  const c = w.cyfry;
  assert.equal(b64(await p.zobowiazanie(c.nr, komputer, g, zB64(c.los_urzadzenia))), c.zobowiazanie);
  const u = await p.uzgodnij(c.nr, komputer, g, await nasz(), zB64(c.los_urzadzenia), zB64(c.los_komputera), zB64(w.komputer.chwilowy));
  assert.deepEqual([b64(u.sesja), u.cyfry], [c.sesja, c.cyfry]);

  const kod = p.czytajKod(`#kod=${w.kod.pokoj}.${w.kod.sekret}.${w.kod.odcisk}`)!;
  assert.equal(b64(await p.odcisk(komputer.klucz)), b64(kod.odcisk));
  assert.equal(b64(await p.kluczKodu(kod)), w.kod.klucz);
  const sesja = await p.sesjaKodu(kod, g, await nasz(), komputer.klucz, zB64(w.komputer.chwilowy));
  assert.equal(b64(sesja), w.kod.sesja);
  assert.deepEqual(await p.otworz(sesja, 'k2u', w.kod.od_komputera), { nazwa: 'Żółty Mac' });
  await assert.rejects(p.otworz(sesja, 'u2k', w.kod.od_komputera));
  assert.equal(p.czytajKod('#para=x'), null);
});

test('podpis decyzji ma kształt, który czyta komputer, i za każdym razem inny numer', async () => {
  const k = await p.nowyPodpis();
  const d = { co: 'odlacz' as const, kto: 'a'.repeat(16), kogo: 'b'.repeat(16), komputer: komputer.id };
  const [wersja, tresc, podpis] = (await p.podpisz(k.privateKey, d, 5)).split('.');
  const t = JSON.parse(new TextDecoder().decode(zB64(tresc)));
  assert.equal(wersja, '1');
  assert.equal(zB64(podpis).length, 64);
  assert.match(t.numer, /^[0-9a-f]{32}$/);
  assert.deepEqual({ ...t, numer: 0 }, { ...d, czas: 5, numer: 0 });
  assert.ok(await crypto.subtle.verify({ name: 'ECDSA', hash: 'SHA-256' }, k.publicKey, zB64(podpis), new TextEncoder().encode(`openkamil-decyzja|1|${tresc}`)));
  assert.notEqual((await p.podpisz(k.privateKey, d, 5)).split('.')[1], tresc);
});

/** Przekaźnik z podstawionym komputerem: `odpowiedz` dostaje to, co wysłało urządzenie. */
function gniazdo(odpowiedz: (dane: string) => Promise<string[]> | string[]) {
  const wyslane: string[] = [];
  class G {
    readyState = 1;
    onopen: (() => void) | null = null;
    onclose: (() => void) | null = null;
    onmessage: ((e: { data: string }) => void) | null = null;
    constructor() {
      setTimeout(() => this.onopen?.());
    }
    async send(s: string) {
      const { dane } = JSON.parse(s);
      wyslane.push(dane);
      for (const o of await odpowiedz(dane)) this.onmessage?.({ data: JSON.stringify({ typ: 'wiadomosc', od: 'komputer', dane: o }) });
    }
    close() {
      this.readyState = 3;
    }
  }
  return { Gniazdo: G as unknown as typeof WebSocket, wyslane };
}

async function prosba(odpowiedz: (t: Record<string, string>) => object[]) {
  const s = gniazdo((d) => {
    const t = JSON.parse(d);
    return odpowiedz(t).map((o) => JSON.stringify({ nr: t.nr, ...o }));
  });
  const stany: StanProsby[] = [];
  const pr = new Prosba(komputer, await kto(), { przekaznik: 'ws://x', Gniazdo: s.Gniazdo, pytajCoMs: 5 }, (x) => stany.push(x));
  await pr.zacznij(async () => undefined);
  for (let i = 0; i < 100 && stany.at(-1)?.etap !== 'koniec'; i++) await czekaj(3);
  pr.anuluj();
  return { stany, wyslane: s.wyslane.map((x) => JSON.parse(x)) };
}
const los = (x: object = {}) => ({ typ: 'los', komputer: w.komputer.publiczny, chwilowy: w.komputer.chwilowy, los: w.cyfry.los_komputera, ...x });

test('urządzenie odsłania swoją wartość dopiero po wartości komputera i pokazuje cyfry', async () => {
  const { stany, wyslane } = await prosba((t) => (t.typ === 'prosba' ? [los()] : t.typ === 'odslon' ? [{ typ: 'czeka' }] : t.typ === 'stan' ? [{ typ: 'koniec', powod: 'odrzucona' }] : []));
  // Urządzenie ponawia krok, aż dostanie odpowiedź; na zajętym komputerze bywa to kilka razy. Liczy się kolejność.
  const kroki = wyslane.map((x) => x.typ).filter((typ, i, w) => typ !== w[i - 1]);
  assert.deepEqual(kroki, ['prosba', 'odslon', 'stan']);
  assert.equal('los' in wyslane[0], false);
  assert.match((stany[1] as { cyfry: string }).cyfry, /^\d{4}$/);
  assert.deepEqual(stany.at(-1), { etap: 'koniec', powod: 'odrzucona' });
});

test('inny klucz niż na koncie albo druga wartość komputera kończą prośbę bez cyfr dla podstawionego', async () => {
  const obcy = b64(await p.publiczny((await p.nowyChwilowy()).publicKey));
  const a = await prosba((t) => (t.typ === 'prosba' ? [los({ komputer: obcy })] : []));
  assert.deepEqual(a.stany, [{ etap: 'laczy' }, { etap: 'koniec', powod: 'zmiana' }]);
  assert.equal(a.wyslane.some((x) => x.typ === 'odslon'), false);
  const b = await prosba((t) => (t.typ === 'prosba' ? [los(), los({ los: b64(p.losowe(32)) })] : []));
  assert.deepEqual(b.stany.at(-1), { etap: 'koniec', powod: 'zmiana' });
});

test('kod QR: komputer z innym odciskiem jest odrzucony, a zły kod mówi, dlaczego', async () => {
  const kod = p.czytajKod(`#kod=${w.kod.pokoj}.${w.kod.sekret}.${b64(p.losowe(32))}`)!;
  const adres = `#kod=${kod.pokoj}.${b64(kod.sekret)}.${b64(kod.odcisk)}`;
  const powod = (x: string) => (e: unknown) => e instanceof NieWpuszczono && e.powod === x;
  const klucz = await p.kluczKodu(kod);
  const podstawiony = gniazdo(async () => [await p.zamknij(klucz, 'k2u', { typ: 'witaj', komputer: w.komputer.publiczny, chwilowy: w.komputer.chwilowy, dane: '' })]);
  await assert.rejects(wejdzKodem(adres, await kto(), { przekaznik: 'ws://x', Gniazdo: podstawiony.Gniazdo }), powod('obcy'));
  const zuzyty = gniazdo(() => ['{"typ":"koniec","powod":"zuzyty"}']);
  await assert.rejects(wejdzKodem(adres, await kto(), { przekaznik: 'ws://x', Gniazdo: zuzyty.Gniazdo }), powod('zuzyty'));
  const cisza = gniazdo(() => ['nie dla nas']);
  await assert.rejects(wejdzKodem(adres, await kto(), { przekaznik: 'ws://x', Gniazdo: cisza.Gniazdo, najdluzejMs: 30 }), powod('cisza'));
  await assert.rejects(wejdzKodem('#kod=zly', await kto(), { przekaznik: 'ws://x' }), powod('kod'));
});
