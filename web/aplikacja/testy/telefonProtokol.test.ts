import assert from 'node:assert/strict';
import { test } from 'node:test';

import { KAWALEK, MAKS_CIALO, b64, czyOdlaczony, kawalki, kluczOdlaczenia, odpowiedzSerwera, postepZWiadomosci, procent, tekstPostepu, typPliku, wynikZWiadomosci, zB64, zlecenieWLimicie } from '../src/onboarding/telefonProtokol.ts';

test('postęp z komputera: krok, kolejka i start; puste i obce wiadomości nic nie zmieniają', () => {
  assert.deepEqual(postepZWiadomosci({ typ: 'postep', tekst: '  Szukam w sieci ' }), { tekst: 'Szukam w sieci' });
  assert.deepEqual(postepZWiadomosci({ typ: 'kolejka', nr: 2 }), { kolejka: 2 });
  assert.deepEqual(postepZWiadomosci({ typ: 'kolejka', nr: 0 }), { kolejka: 1 });
  assert.deepEqual(postepZWiadomosci({ typ: 'zaczynam' }), { zaczynam: true });
  const teraz = { pl: 'Czytam plik', en: 'Reading a file', szczegol: 'faktura.pdf' };
  assert.deepEqual(postepZWiadomosci({ id: 'z.1', typ: 'teraz', ...teraz }), { teraz });
  assert.equal(postepZWiadomosci({ typ: 'teraz', pl: 'Czytam plik' }), null);
  assert.equal(postepZWiadomosci({ typ: 'postep', tekst: '   ' }), null);
  assert.equal(postepZWiadomosci({ typ: 'kolejka', nr: 'dwa' }), null);
  assert.equal(postepZWiadomosci({ typ: 'wynik', tekst: 'x' }), null);
});

test('tekst postępu w wątku mówi po ludzku, co się dzieje', () => {
  assert.equal(tekstPostepu({ tekst: 'Czytam maile' }), 'Czytam maile');
  assert.match(tekstPostepu({ kolejka: 3 }), /nr 3/);
  assert.equal(tekstPostepu({ zaczynam: true }), 'Kamil pracuje na Twoim komputerze');
});

test('wynik ze szkicami i plikami; bez nich pola nie ma, a zepsute wpisy odpadają', () => {
  const szkic = { id: 7, tytul: 'Mail do Ani', stan: 'czeka' };
  const plik = { klucz: 'z1/raport.pdf', nazwa: 'raport.pdf', rozmiar: 10 };
  const w = wynikZWiadomosci({ typ: 'wynik', tekst: 'Gotowe', dostawca: 'claude', ok: true, szkice: [szkic, null, { id: 'x' }], pliki: [plik, {}] });
  assert.equal(w.tekst, 'Gotowe');
  assert.equal(w.ok, true);
  assert.deepEqual(w.szkice, [szkic]);
  assert.deepEqual(w.pliki, [plik]);
  const pusty = wynikZWiadomosci({ typ: 'wynik', tekst: 'Nie wyszło', ok: false, szkice: [] });
  assert.equal('szkice' in pusty, false);
  assert.equal('pliki' in pusty, false);
  assert.equal('prosby' in pusty, false);
  assert.deepEqual(wynikZWiadomosci({ typ: 'wynik', prosby: [{ id: 'p1' }, null, {}] }).prosby, [{ id: 'p1' }]);
  assert.equal('formularze' in pusty, false);
  assert.deepEqual(wynikZWiadomosci({ typ: 'wynik', formularze: ['f1', null, 3] }).formularze, ['f1']);
  assert.equal(pusty.ok, false);
  assert.equal(pusty.dostawca, null);
});

test('plik jedzie kawałkami po kolei, pasek dochodzi do 100% dopiero na końcu', () => {
  assert.deepEqual(kawalki(0), [0]);
  assert.deepEqual(kawalki(KAWALEK), [0]);
  assert.deepEqual(kawalki(KAWALEK * 2 + 1), [0, KAWALEK, KAWALEK * 2]);
  assert.equal(procent(0, 1000), 0);
  assert.equal(procent(999, 1000), 99);
  assert.equal(procent(1000, 1000), 100);
  assert.equal(procent(0, 0), 100);
});

test('pobrany plik dostaje rodzaj po rozszerzeniu, nieznany to zwykłe bajty', () => {
  assert.equal(typPliku('Raport.PDF'), 'application/pdf');
  assert.equal(typPliku('faktury.xlsx'), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
  assert.equal(typPliku('bez-rozszerzenia'), 'application/octet-stream');
});

test('odpowiedź serwera: mała w całości, duża kawałkami, także z polską literą na granicy', async () => {
  const nigdy = () => assert.fail('mała odpowiedź nie potrzebuje kawałków');
  assert.deepEqual(await odpowiedzSerwera({ status: 409, krok: 'konto', tresc: '{"detail":"x"}' }, nigdy), { status: 409, tekst: '{"detail":"x"}', krok: 'konto' });
  assert.deepEqual(await odpowiedzSerwera({ status: 204, tresc: '' }, nigdy), { status: 204, tekst: '', krok: null });
  const tekst = JSON.stringify({ a: 'zażółć gęślą jaźń'.repeat(5) });
  const u8 = new TextEncoder().encode(tekst);
  const czesc = (od: number) => ({ status: 200, rozmiar: u8.length, od, kawalek: b64(u8.subarray(od, od + 7)) });
  const pytane: number[] = [];
  const r = await odpowiedzSerwera(czesc(0), async (od) => (pytane.push(od), czesc(od)));
  assert.equal(r?.tekst, tekst);
  assert.deepEqual(pytane.slice(0, 2), [7, 14]);
});

test('odpowiedź serwera: urwana, zmieniona w trakcie albo obca nie udaje dobrej', async () => {
  const czesc = { status: 200, rozmiar: 10, od: 0, kawalek: b64(new Uint8Array(4)) };
  assert.equal(await odpowiedzSerwera(czesc, async () => ({ ...czesc, od: 4, kawalek: '' })), null);
  assert.equal(await odpowiedzSerwera(czesc, async () => ({ ...czesc, od: 4, rozmiar: 12 })), null);
  assert.equal(await odpowiedzSerwera(czesc, async () => ({ ...czesc, od: 4, kawalek: b64(new Uint8Array(9)) })), null);
  assert.equal(await odpowiedzSerwera({ typ: 'odpowiedz' }, async () => ({})), null);
});

/* Wektor z tests/test_telefon.py (test_klucz_odlaczenia_taki_sam_jak_na_telefonie): ten sam klucz pary po obu stronach. */
const PARA = { pokoj: '0123456789abcdef'.repeat(2), urz: 'fedcba9876543210', klucz: 'AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8' };
/** Wiadomość `odlaczony` zaszyfrowana przez telefon.py kluczem odłączenia tej pary. */
const ODLACZONY_Z_KOMPUTERA = 'VUuZOVJc6UwXFEfmk3j1j-Hbfpf3Wv9xj2arAghs9U2T-T1ZRVumkPoy-3AgyqUA9P3-UIHeMSlnsu0kWEHJZ4V7aS5JSA';

test('klucz odłączenia na telefonie jest taki sam jak na komputerze', async () => {
  const k = await kluczOdlaczenia(PARA.klucz, PARA.pokoj, PARA.urz);
  assert.equal(Buffer.from(k).toString('hex'), 'bec29d8b6fda3ed813d4d35a5c2ba7ebb59001f578551eb5175b70e46eb0f55c');
});

test('„odłączono” działa tylko od komputera z kluczem tej pary', async () => {
  assert.equal(await czyOdlaczony(PARA, ODLACZONY_Z_KOMPUTERA), true);
  // Inny telefon, inny pokój, inny klucz pary: to nie ich wiadomość.
  assert.equal(await czyOdlaczony({ ...PARA, urz: '0'.repeat(16) }, ODLACZONY_Z_KOMPUTERA), false);
  assert.equal(await czyOdlaczony({ ...PARA, pokoj: 'f'.repeat(32) }, ODLACZONY_Z_KOMPUTERA), false);
  assert.equal(await czyOdlaczony({ ...PARA, klucz: b64(new Uint8Array(32)) }, ODLACZONY_Z_KOMPUTERA), false);
  // Ktoś bez klucza pary szyfruje „odłączono” własnym kluczem albo przysyła śmieci.
  const obcy = await szyfrujOdl(crypto.getRandomValues(new Uint8Array(32)), { typ: 'odlaczony' });
  assert.equal(await czyOdlaczony(PARA, obcy), false);
  assert.equal(await czyOdlaczony(PARA, 'nie-szyfrogram'), false);
  assert.equal(await czyOdlaczony(PARA, ''), false);
  // Kluczem odłączenia, ale inna treść: to nie jest sygnał odłączenia.
  const inny = await szyfrujOdl(await kluczOdlaczenia(PARA.klucz, PARA.pokoj, PARA.urz), { typ: 'wynik' });
  assert.equal(await czyOdlaczony(PARA, inny), false);
});

async function szyfrujOdl(klucz: Uint8Array<ArrayBuffer>, tresc: unknown): Promise<string> {
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  const k = await crypto.subtle.importKey('raw', klucz, 'AES-GCM', false, ['encrypt']);
  const aad = new TextEncoder().encode(`openkamil|${PARA.pokoj}|${PARA.urz}|odl`);
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad }, k, new TextEncoder().encode(JSON.stringify(tresc))));
  const out = new Uint8Array(12 + ct.length);
  out.set(nonce);
  out.set(ct, 12);
  return b64(out);
}

test('base64url w obie strony jak w telefon.py', () => {
  const u8 = new Uint8Array([0, 251, 255, 62, 63]);
  assert.equal(b64(u8), 'APv_Pj8');
  assert.deepEqual([...zB64('APv_Pj8')], [...u8]);
});

test('długa rozmowa z telefonu mieści się w limicie przekaźnika: zlecenie całe, najstarsza historia odpada', () => {
  const ile = (x: unknown) => new TextEncoder().encode(JSON.stringify(x)).length;
  const krotkie = { tekst: 'Streść', historia: [{ kto: 'ty', tekst: 'cześć' }], watek: { msgs: [1] } };
  assert.equal(zlecenieWLimicie(krotkie), krotkie);

  // Umowa wklejona w tym zleceniu i jej kopia w rozmowie: kopia odpada, treść i historia zostają.
  const umowa = 'Najemca płaci żółto. '.repeat(4200);
  const z = zlecenieWLimicie({ tekst: umowa, historia: [{ kto: 'ty', tekst: 'cześć' }], watek: { msgs: [umowa] } });
  assert.equal(z.tekst, umowa);
  assert.equal(z.watek, undefined);
  assert.equal(z.historia.length, 1);
  assert.ok(ile(z) <= MAKS_CIALO);

  // Dwie umowy w historii: nowsza cała, starsza bez środka, a jeszcze starsze wpisy odpadają.
  const d = zlecenieWLimicie({
    tekst: 'Porównaj je',
    historia: [{ kto: 'ty', tekst: 'stare' }, { kto: 'ty', tekst: `Pierwsza:\n${umowa}` }, { kto: 'ty', tekst: umowa }, { kto: 'kamil', tekst: 'Mam obie.' }],
    watek: { msgs: [] },
  });
  assert.ok(ile(d) <= MAKS_CIALO);
  assert.deepEqual(d.historia.slice(1).map((w) => w.tekst), [umowa, 'Mam obie.']);
  assert.match(d.historia[0].tekst, /^Pierwsza:\n[^]*\n\[…\]\n/);
  assert.ok(d.historia[0].tekst.length > 8000); // komputer dalej widzi wklejoną treść, a nie słowa osoby
  assert.deepEqual(d.watek, { msgs: [] });
});
