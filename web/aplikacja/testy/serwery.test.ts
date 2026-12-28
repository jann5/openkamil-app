import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import {
  adresPolaczenia, adresZakupu, CZEKAMY_NA_ZAPLATE_MS, krokZakupu,
  czytajPolaczenie,
  BEZ_ZGOD, CISZA_MS, zrobiKopie, OFERTA_WYLACZONA, STANY, adresSerwerow, adresStripe, brakujaceZgody, coZeZwrotem, maDaneNaSerwerze, poUmowie, wRezygnacji, czytajOferte, czytajPaczke, czytajSerwery, czytajStan, czytajWejscie, czyKilkaMinut, czekaNaRezygnacje, dodajDni, dzienPlatnosci, kawalkiZdania, kwota, minalCzasNaZaplate, mozeKupowac, mozeZrezygnowac, nastepnaPoZakupie, nieOdpowiada, opisSerwera, opisSprzetu, opisTutaj, mozeOdpowiedziec, poOdmowieZakupu, pokazywanySerwer, poprawnaPara, STRONA_PLATNOSCI_MS,
  type Serwer,
} from '../src/onboarding/serwery.ts';
import { serwer as pl } from '../src/i18n/pl/serwer.ts';
import { serwer as en } from '../src/i18n/en/serwer.ts';

const zrodlo = (sciezka: string) => readFileSync(new URL(sciezka, import.meta.url), 'utf8');
const TERAZ = Date.parse('2026-03-10T12:00:00Z');
const minutyTemu = (n: number) => new Date(TERAZ - n * 60_000).toISOString();
const serwer = (z: Partial<Serwer> = {}): Serwer => ({
  id: 's1', stan: 'dziala', wersja: null, ostatniPuls: minutyTemu(1), ostatniaKopia: null, oplaconyDo: null, konczySie: null, nastepna: null, doZaplaty: null, dluzej: false, odstapienieDo: null, odstapienieZwrot: null, odstapiono: null, zwrotDo: null, wznowienie: z.stan === 'wstrzymany' || z.stan === 'do_usuniecia', zwrot: null, rezygnacjaZwrot: null, zwrotSamOd: null, zwrotZlecony: false, spor: null, sprzet: null, polecenie: null,
  historia: { dzialal: true, wznowienie: false, ruszyl: !['oplacone', 'uruchamianie', 'blad'].includes(z.stan ?? '') }, dane: { do: null }, przyciski: ['uruchom_ponownie', 'zrob_kopie', 'pobierz_dane', 'usun_dane'], adresDoPoprawy: null, ...z,
});
const PLAN = { id: 'm', nazwa: 'Co miesiąc', cena_netto: 12345, waluta: 'pln', okres: 'miesiac' };

test('po usunięciu danych: odstąpienie zostaje na liście, ale nie zasłania żywego serwera', () => {
  const [bez, po] = czytajSerwery([
    { id: 'a', stan: 'usuniety', odstapienie_do: '2026-03-20T22:59:59Z', odstapienie_zwrot: { kwota: 14900, waluta: 'pln' } },
    { id: 'b', stan: 'usuniety', odstapiono: '2026-03-09T10:00:00Z', odstapienie_zwrot: null, zwrot: { kwota: 14900, waluta: 'pln', stan: 'oddajemy' }, zwrot_zlecony: true, spor_w_banku: 'cos_nowego' },
  ])!;
  assert.deepEqual([bez.odstapienieDo, bez.spor, coZeZwrotem(bez)], ['2026-03-20T22:59:59Z', null, null]);
  assert.equal(coZeZwrotem(po), 'zlecony');
  // Spór w banku wygrywa z naszym zwrotem: człowiek nie czyta o dwóch zwrotach naraz.
  assert.deepEqual((['trwa', 'bank'] as const).map((spor) => coZeZwrotem(serwer({ spor, zwrotZlecony: true }))), ['spor', 'bank']);
  const zywy = serwer({ id: 'z' });
  assert.equal(pokazywanySerwer([zywy, bez], null, 'a')?.id, 'z', 'połączony kiedyś z usuniętym');
  assert.equal(pokazywanySerwer([zywy, bez], 'a', null)?.id, 'a', 'sam go wybrał');
  assert.equal(pokazywanySerwer([bez], null, null)?.id, 'a');
  assert.equal(pokazywanySerwer([], 'a', 'a'), null);
});

test('po końcu umowy: „Kup nowy serwer” i kwota zwrotu zamiast „Opłać i wznów”, a o pieniądzach mówi tylko centrala', () => {
  const z = (stan: string, x: object = {}) => czytajSerwery([{ id: 'k', stan, wznowienie: false, zwrot: null, rezygnacja_zwrot: null, ...x }])![0];
  const oddano = { kwota: 14900, waluta: 'pln', stan: 'oddano' };
  // Odstąpienie i serwer, który ani razu nie ruszył: w obu nie ma czego wznawiać.
  const odstapil = z('do_usuniecia', { odstapiono: '2026-03-09T10:00:00Z', dane: { do: '2026-03-23T10:00:00Z' }, zwrot: { ...oddano, stan: 'oddajemy' } });
  // Zgłoszenie maszyny sprzed sprzedaży nie znaczy, że są na niej czyjeś dane.
  const nieRuszyl = z('do_usuniecia', { zwrot: oddano, ostatni_puls: '2026-03-08T10:00:00Z', historia: { dzialal: false, wznowienie: false, ruszyl: false }, dane: null });
  assert.deepEqual([odstapil, nieRuszyl].map((s) => [opisSerwera(s, TERAZ).opis, opisSerwera(s, TERAZ).glowny, coZeZwrotem(s), maDaneNaSerwerze(s), poUmowie(s)]), [
    ['odstapiono', 'kup', 'czeka', true, true],
    ['zakonczona', 'kup', 'oddano', false, true],
  ]);
  for (const s of [odstapil, nieRuszyl, z('usuniety'), z('usuniety', { odstapiono: '2026-03-09T10:00:00Z' })]) {
    assert.equal(pl.panel.stan[opisSerwera(s, TERAZ).opis].nazwa, 'Umowa zakończona');
    assert.equal(en.panel.stan[opisSerwera(s, TERAZ).opis].nazwa, 'Contract ended');
  }
  assert.equal(opisSerwera(z('do_usuniecia', { wznowienie: true, zwrot: oddano }), TERAZ).glowny, 'wznow');
  assert.equal(opisSerwera(z('wstrzymany'), TERAZ).glowny, 'napisz');
  for (const zly of [null, {}, { ...oddano, kwota: 0 }, { ...oddano, stan: 'moze' }]) assert.equal(z('usuniety', { zwrot: zly }).zwrot, null);
  // Zakończony serwer nie zasłania żywego.
  assert.equal(pokazywanySerwer([nieRuszyl, serwer({ id: 'z' })], null, 'k')?.id, 'z');
  // Rezygnacja: kwota tylko wtedy, gdy podała ją centrala, bez zgadywania po stanie i kopii.
  assert.deepEqual([z('blad', { rezygnacja_zwrot: { kwota: 14900, waluta: 'pln' } }), z('blad'), z('uruchamianie'), z('dziala'), z('wstrzymany')].map(wRezygnacji), ['zwrot', 'bezOplat', 'doKonca', 'doKonca', 'bezOplat']);
  // Opłacony powrót to „Wznawiamy”, pierwszy zakup to „Szykujemy”.
  const powrot = { historia: { dzialal: true, wznowienie: true, ruszyl: false } };
  assert.deepEqual([z('oplacone', powrot), z('uruchamianie', { ...powrot, dluzej: true }), z('oplacone', { ostatnia_kopia: '2026-03-08T10:00:00Z' })].map((s) => opisSerwera(s, TERAZ).opis), ['wznawiamy', 'wznawiamy_dluzej', 'szykujemy']);
});

test('oferta: wszystko niejasne znaczy „sprzedaż wyłączona”, czyli dzisiejszy zapis na listę', () => {
  for (const d of [null, undefined, 'x', [], {}, { sprzedaz: 'wylaczona', wolne: true, plany: [PLAN] }, { sprzedaz: 'cos', vat: 'zwolniony', plany: [PLAN] }, { sprzedaz: 'zywa', vat: 'zwolniony', plany: [] }, { sprzedaz: 'zywa', vat: 'zwolniony' }, { sprzedaz: 'zywa', plany: [PLAN] }])
    assert.deepEqual(czytajOferte(d), OFERTA_WYLACZONA);
  // Plan bez pewnej ceny nie trafia na ekran.
  for (const zly of [{ cena_netto: 0 }, { cena_netto: '12345' }, { cena_netto: 1.5 }, { cena_netto: -5 }, { waluta: 'zł' }, { okres: 'tydzien' }, { nazwa: ' ' }, { id: 7 }])
    assert.equal(czytajOferte({ sprzedaz: 'zywa', wolne: true, vat: 'zwolniony', plany: [{ ...PLAN, ...zly }] }).sprzedaz, 'wylaczona');
});

test('oferta: ceny i plany dokładnie takie, jakie podała centrala', () => {
  assert.deepEqual(czytajOferte({ sprzedaz: 'test', wolne: false, vat: 'zwolniony', kraje: ['PL'], plany: [PLAN, { ...PLAN, cena_netto: null }] }), {
    sprzedaz: 'test', wolne: false, powod: null, zwrot: null, vat: 'zwolniony', tylkoPolska: true, regulamin: null, polityka: null, zgody: null, serwer: null, sprawdzenie: null, plany: [{ id: 'm', nazwa: 'Co miesiąc', cenaNetto: 12345, waluta: 'PLN', okres: 'miesiac', nastepna: null }],
  });
});

test('sprawdzenie człowieka tylko wtedy, gdy centrala poda klucz', () => {
  const s = (sprawdzenie: unknown) => czytajOferte({ sprzedaz: 'zywa', vat: 'zwolniony', plany: [PLAN], sprawdzenie }).sprawdzenie;
  for (const brak of [undefined, null, {}, { klucz: '' }, { klucz: 5 }, 'x']) assert.equal(s(brak), null);
  assert.deepEqual(s({ klucz: '0xSTRONA', czynnosc: 'zakup' }), { klucz: '0xSTRONA', czynnosc: 'zakup' });
});

test('linki do regulaminu i prywatności: tylko z oferty i tylko bezpieczne adresy', () => {
  const o = (dokumenty: unknown) => czytajOferte({ sprzedaz: 'zywa', vat: 'zwolniony', plany: [PLAN], dokumenty });
  for (const brak of [undefined, null, 'x', {}]) assert.deepEqual([o(brak).regulamin, o(brak).polityka, o(brak).sprzedaz], [null, null, 'zywa']);
  assert.equal(o({ regulamin: 'https://openkamil.com/regulamin' }).regulamin, 'https://openkamil.com/regulamin');
  assert.equal(o({ polityka: 'https://openkamil.com/prywatnosc' }).polityka, 'https://openkamil.com/prywatnosc');
  for (const zly of [undefined, null, '', 7, 'http://openkamil.com/regulamin', 'javascript:alert(1)', '/regulamin'])
    assert.deepEqual([o({ regulamin: zly }).regulamin, o({ polityka: zly }).polityka, o({ regulamin: zly }).sprzedaz], [null, null, 'zywa']);
});

test('VAT zależy od sprzedawcy: bez VAT kwota jest końcowa, bez „netto” i „+ VAT”', () => {
  const vat = (v: string) => czytajOferte({ sprzedaz: 'zywa', vat: v, plany: [PLAN] });
  assert.equal(vat('zwolniony').vat, 'zwolniony');
  assert.equal(vat('doliczany').vat, 'doliczany');
  assert.equal(vat('inny').sprzedaz, 'wylaczona');
  assert.equal(vat('zwolniony').tylkoPolska, false);
  for (const s of [pl, en]) {
    assert.doesNotMatch(JSON.stringify(s.plan.naOkres.zwolniony), /netto|VAT/i);
    assert.match(JSON.stringify(s.plan.naOkres.doliczany), /netto|VAT/i);
    // „Rachunek” pasuje do obu sprzedawców, „faktura” tylko do jednego.
    assert.doesNotMatch(JSON.stringify(s), /faktur|invoice/i);
  }
});

test('w kodzie ekranów i w tekstach nie ma żadnej ceny', () => {
  for (const p of ['../src/onboarding/Serwer.tsx', '../src/onboarding/TwojSerwer.tsx', '../src/onboarding/WyborMiejsca.tsx', '../src/onboarding/WyborPlanu.tsx', '../src/onboarding/Zgody.tsx', '../src/onboarding/serwery.ts', '../src/onboarding/serweryApi.ts', '../src/i18n/pl/serwer.ts', '../src/i18n/en/serwer.ts'])
    assert.doesNotMatch(zrodlo(p), /\d\s?(zł|PLN|EUR|USD|€)|[€$]\s?\d/, p);
});

test('kwota: tyle miejsc po przecinku, ile ma waluta, bez pustych groszy', () => {
  const zwykle = (t: string) => t.replace(/\s/g, ' ');
  assert.equal(zwykle(kwota(12345, 'PLN', 'pl-PL')), '123,45 zł');
  assert.equal(zwykle(kwota(12300, 'PLN', 'pl-PL')), '123 zł');
  assert.equal(kwota(12345, 'EUR', 'en-GB'), '€123.45');
  assert.equal(kwota(500, 'JPY', 'en-GB'), 'JP¥500');
});

test('stany: każdy stan z umowy ma opis i następny krok, nieznany nie udaje działającego', () => {
  assert.equal(czytajStan('cos_nowego'), null);
  assert.equal(czytajSerwery([{ id: 's', stan: 'cos_nowego' }]), null);
  assert.equal(czytajSerwery({}), null);
  for (const stan of STANY) {
    const o = opisSerwera(serwer({ stan }), TERAZ);
    assert.ok(pl.panel.stan[o.opis].nazwa && en.panel.stan[o.opis].nazwa, stan);
    // Bez przycisku są tylko stany, w których naprawdę nic nie trzeba robić.
    if (o.glowny === null) assert.ok(stan === 'oplacone' || stan === 'uruchamianie', stan);
  }
  assert.equal(opisSerwera(serwer({ stan: 'zalegla_platnosc' }), TERAZ).glowny, 'platnosci');
  assert.equal(opisSerwera(serwer({ stan: 'wstrzymany' }), TERAZ).glowny, 'wznow');
  assert.equal(opisSerwera(serwer({ stan: 'do_usuniecia' }), TERAZ).glowny, 'wznow');
  assert.equal(opisSerwera(serwer({ stan: 'do_usuniecia', odstapiono: minutyTemu(5) }), TERAZ).opis, 'odstapiono');
  assert.deepEqual(opisSerwera(serwer({ stan: 'usuniety', odstapiono: minutyTemu(5) }), TERAZ), { opis: 'odstapiono_bez_danych', ton: 'czeka', glowny: 'kup' });
  assert.equal(opisSerwera(serwer({ stan: 'blad' }), TERAZ).glowny, 'napisz');
  assert.equal(opisSerwera(serwer({ konczySie: minutyTemu(-9999) }), TERAZ).opis, 'konczy');
  // Trwa wyraźnie dłużej: człowiek dostaje drogę do nas, a nie samo czekanie. Minut nie podajemy.
  for (const stan of ['oplacone', 'uruchamianie'] as const) assert.deepEqual(opisSerwera(serwer({ stan, dluzej: true }), TERAZ), { opis: 'szykujemy_dluzej', ton: 'uwaga', glowny: 'napisz' });
  for (const s of [pl, en]) assert.doesNotMatch(JSON.stringify([s.zamowienie.dluzej, s.zamowienie.szykujemy, s.zamowienie.bezpieczne, s.zamowienie.dluzej.intro, s.panel.stan.szykujemy_dluzej]), /\d|minut/i);
});

test('serwer milczy: jedno spóźnione zgłoszenie to nie kłopot, po nieudanym restarcie prowadzimy do człowieka', () => {
  assert.equal(nieOdpowiada(serwer({ ostatniPuls: minutyTemu(CISZA_MS / 60_000 - 1) }), TERAZ), false);
  assert.equal(nieOdpowiada(serwer({ ostatniPuls: minutyTemu(30) }), TERAZ), true);
  assert.equal(nieOdpowiada(serwer({ stan: 'wstrzymany', ostatniPuls: minutyTemu(9999) }), TERAZ), false);
  const cicho = { ostatniPuls: minutyTemu(30) };
  assert.equal(opisSerwera(serwer(cicho), TERAZ).glowny, 'uruchom');
  assert.equal(opisSerwera(serwer({ ...cicho, polecenie: { co: 'uruchom_ponownie', stan: 'blad' } }), TERAZ).glowny, 'napisz');
  assert.equal(opisSerwera(serwer({ ...cicho, polecenie: { co: 'uruchom_ponownie', stan: 'zrobione' } }), TERAZ).glowny, 'uruchom');
  assert.equal(opisSerwera(serwer({ polecenie: { co: 'usun', stan: 'czeka' } }), TERAZ).opis, 'usuwanie');
});

test('zielonego „Działa” nie ma, gdy Kamil milczy w tej przeglądarce albo nie ma konta AI, a ekrany nie odsyłają do siebie', () => {
  const zdrowy = opisSerwera(serwer(), TERAZ);
  const t = (x: object) => opisTutaj(zdrowy, { odpowiada: true, ai: true, poRestarcie: false, ...x });
  assert.deepEqual(t({}), zdrowy);
  assert.deepEqual(t({ odpowiada: null, ai: null }), zdrowy);
  assert.deepEqual(t({ ai: false }), { opis: 'czeka_na_ai', ton: 'uwaga', glowny: 'ai' });
  // Milczenie jest ważniejsze niż brak konta AI: przycisk nie wraca na ekran, który właśnie czeka na odpowiedź.
  assert.deepEqual(t({ odpowiada: false, ai: false }), { opis: 'cisza_tutaj', ton: 'zle', glowny: 'uruchom' });
  assert.equal(t({ odpowiada: false, poRestarcie: true }).glowny, 'napisz');
  // Po rezygnacji zostaje „do końca okresu”, a stan z centrali, w którym Kamil i tak stoi, się nie zmienia.
  assert.deepEqual(opisTutaj(opisSerwera(serwer({ konczySie: minutyTemu(-99) }), TERAZ), { odpowiada: true, ai: false, poRestarcie: false }), { opis: 'konczy', ton: 'uwaga', glowny: 'ai' });
  const stoi = opisSerwera(serwer({ stan: 'wstrzymany' }), TERAZ);
  assert.deepEqual(opisTutaj(stoi, { odpowiada: false, ai: false, poRestarcie: false }), stoi);
  // Ekran łączenia AI: po końcu umowy od razu „Twój serwer”, a po kilku minutach ciszy także „Napisz do nas”.
  assert.deepEqual((['dziala', 'zalegla_platnosc', 'wstrzymany', 'do_usuniecia', 'usuniety'] as const).map((stan) => mozeOdpowiedziec(serwer({ stan }))), [true, true, false, false, false]);
  const k = zrodlo('../src/onboarding/Konfiguracja.tsx');
  assert.match(k, /if \(!mozeOdpowiedziec\(s\)\) location\.replace\(STAN_SERWERA\)/);
  assert.match(k, /dlugo && \([\s\S]{0,400}adresNapisz\(\)/);
});

test('odczyt serwera: zła data i nieznane polecenie znikają, zamiast wyświetlić się jako „Invalid Date”', () => {
  const [s] = czytajSerwery([{ id: 's', stan: 'dziala', oplacony_do: 'jutro', ostatnia_kopia: '2026-03-10T02:00:00Z', polecenie: { co: 'sformatuj', stan: 'czeka' } }]) ?? [];
  assert.equal(s.oplaconyDo, null);
  assert.equal(s.ostatniaKopia, '2026-03-10T02:00:00Z');
  assert.equal(s.polecenie, null);
  assert.equal(dodajDni('2026-03-20T10:00:00.000Z', 14), '2026-04-03T10:00:00.000Z');
});

test('następna i zaległa płatność: kwota z centrali albo nic, a zrezygnować da się też przy zaległej', () => {
  const s = (z: object) => (czytajSerwery([{ id: 's', stan: 'zalegla_platnosc', ...z }]) ?? [])[0];
  const pelny = s({ nastepna_platnosc: { data: '2026-04-10T00:00:00Z', kwota: 12345, waluta: 'pln' }, do_zaplaty: { kwota: 12345, waluta: 'PLN' }, dluzej: true, odstapienie_do: '2026-03-20T00:00:00Z' });
  assert.deepEqual([pelny.nastepna, pelny.doZaplaty, pelny.dluzej, pelny.odstapienieDo], [{ data: '2026-04-10T00:00:00Z', kwota: 12345, waluta: 'PLN' }, { kwota: 12345, waluta: 'PLN' }, true, '2026-03-20T00:00:00Z']);
  for (const zla of [undefined, null, 'x', { kwota: 1.5, waluta: 'PLN' }, { kwota: 0, waluta: 'PLN' }, { kwota: 100 }]) assert.deepEqual([s({ do_zaplaty: zla }).doZaplaty, s({ nastepna_platnosc: zla }).nastepna], [null, null]);
  assert.equal(s({ nastepna_platnosc: { kwota: 100, waluta: 'PLN', data: 'jutro' } }).nastepna, null);
  for (const stan of ['zalegla_platnosc', 'wstrzymany', 'oplacone', 'uruchamianie', 'blad'] as const) assert.equal(mozeZrezygnowac(serwer({ stan, konczySie: minutyTemu(-99) })), true, stan);
  assert.equal(mozeZrezygnowac(serwer()), true);
  for (const po of [{ konczySie: minutyTemu(-99) }, { stan: 'do_usuniecia' }, { stan: 'usuniety' }] as const) assert.equal(mozeZrezygnowac(serwer(po)), false);
  // Serwer stoi po awarii: jak przy działającym, z datą końca nie ma już z czego rezygnować.
  const stojacy = { stan: 'blad', historia: { dzialal: true, wznowienie: false, ruszyl: true } } as const;
  assert.deepEqual([mozeZrezygnowac(serwer(stojacy)), mozeZrezygnowac(serwer({ ...stojacy, konczySie: minutyTemu(-99) }))], [true, false]);
  // Powrót ze Stripe: dopóki nie ma daty końca, ekran potwierdza rezygnację zamiast pokazywać następną płatność.
  assert.equal(czekaNaRezygnacje(serwer()), true);
  for (const po of [{ konczySie: minutyTemu(-99) }, { stan: 'zalegla_platnosc', konczySie: minutyTemu(-99) }, { stan: 'usuniety' }] as const) assert.equal(czekaNaRezygnacje(serwer(po)), false);
  assert.match(zrodlo('../src/onboarding/TwojSerwer.tsx'), /s\.nastepna && wUmowie && !potwierdzana/);
  // Panel nie chowa rachunków, gdy główny przycisk to „Popraw płatność”.
  assert.match(zrodlo('../src/onboarding/TwojSerwer.tsx'), /if \(zPieniedzmi\) czynnosci\.push\(rachunki\)/);
  // Rachunki i odstąpienie są też wtedy, gdy dane właśnie znikają.
  assert.match(zrodlo('../src/onboarding/TwojSerwer.tsx'), /if \(usuwa\) czynnosci\.push\(rachunki, \.\.\.odstapienie\)/);
});

test('strona płatności działa pół godziny: na starą nie prowadzimy, a wpis bez godziny zostaje', () => {
  assert.equal(minalCzasNaZaplate(TERAZ - STRONA_PLATNOSCI_MS - 1, TERAZ), true);
  assert.equal(minalCzasNaZaplate(TERAZ - 60_000, TERAZ), false);
  assert.equal(minalCzasNaZaplate(undefined, TERAZ), false);
});

test('płacimy tylko na stronach Stripe', () => {
  assert.equal(adresStripe('https://checkout.stripe.com/c/pay/x#y'), 'https://checkout.stripe.com/c/pay/x#y');
  assert.equal(adresStripe('https://billing.stripe.com/p/session/x'), 'https://billing.stripe.com/p/session/x');
  for (const zly of [null, '', 'http://checkout.stripe.com/x', 'https://stripe.com.zly.example/x', 'https://zlystripe.com/x', 'https://a@checkout.stripe.com/x', 'https://checkout.stripe.com:8443/x', 'javascript:alert(1)'])
    assert.equal(adresStripe(zly), null, String(zly));
});

test('kupuje się na stronie: aplikacja i localhost tylko czytają ofertę', () => {
  assert.equal(mozeKupowac(false, 'https://openkamil.com'), true);
  assert.equal(mozeKupowac(false, 'http://localhost:5173'), false);
  assert.equal(mozeKupowac(true, 'https://openkamil.com'), false);
  assert.equal(adresSerwerow(true, 'http://127.0.0.1:47615'), 'https://openkamil.com/serwery');
  assert.equal(adresSerwerow(false, 'https://podglad.example.workers.dev'), 'https://podglad.example.workers.dev/serwery');
});

test('oferta czytana z aplikacji na komputerze idzie bez własnego nagłówka, reszta z nim', () => {
  assert.match(zrodlo('../src/onboarding/serweryApi.ts'), /mozeKupowac\(wOknie\(\), location\.origin\) \? \{ 'X-OpenKamil': '1' \} : \{\}/);
});

const KLIK = '0b7e2c1a-4d5f-4a6b-8c9d-0e1f2a3b4c5d';
test('adres strony: powrót z płatności, „Twój serwer” i link z maila', () => {
  assert.deepEqual(czytajWejscie('?sciezka=serwer', ''), { powrot: null, moj: false, kod: null, klik: null });
  assert.equal(czytajWejscie('?sciezka=serwer&powrot=zaplacono', '').powrot, 'zaplacono');
  assert.equal(czytajWejscie('?powrot=cokolwiek', '').powrot, null);
  assert.equal(czytajWejscie('?widok=moj', '').moj, true);
  assert.equal(czytajWejscie('', '#wejscie=abcdefghijklmnop1234').kod, 'abcdefghijklmnop1234');
  assert.equal(czytajWejscie('', '#wejscie=krotki').kod, null);
  assert.equal(czytajWejscie('', `#zamow=${KLIK}`).klik, KLIK);
  for (const zle of ['#zamow=', '#zamow=abc', `#zamow=${KLIK}x`, `#zamow=${KLIK.toUpperCase()}`]) assert.equal(czytajWejscie('', zle).klik, null, zle);
  assert.equal(czytajWejscie('', '#wejscie=<script>alert(1)</script>').kod, null);
});

test('dane parowania: tylko taki kształt jak w kodzie QR', () => {
  const dobra = `${'a1'.repeat(16)}.${'b2'.repeat(8)}.${'x'.repeat(43)}`;
  assert.equal(poprawnaPara(dobra), true);
  assert.equal(poprawnaPara(`${dobra}x`), false);
  assert.equal(poprawnaPara(dobra.replace('.', ':')), false);
});

test('teksty bez technicznych słów', () => {
  for (const s of [pl, en]) assert.doesNotMatch(JSON.stringify(s), /\bVPS|kontener|container|\btoken|Docker|\bAPI\b/i);
});

test('nieudane parowanie: nazwany powód ma swoje zdanie w obu językach i kończy czekanie', () => {
  for (const s of [pl, en]) {
    assert.deepEqual(Object.keys(s.bledy.powody).sort(), ['nie_odpowiada', 'wstrzymany', 'za_duzo_urzadzen']);
    assert.equal(new Set(Object.values(s.bledy.powody)).size, 3);
  }
  // Zdanie „odłącz jedno urządzenie” prowadzi do okna, które naprawdę istnieje pod tą nazwą.
  for (const s of [pl, en]) assert.ok(s.bledy.powody.za_duzo_urzadzen.includes(s.panel.urzadzenia.nazwa));
  assert.match(zrodlo('../src/onboarding/serweryApi.ts'), /if \(nazwanyPowod\(e\)/);
});

test('„Kup” na wygasłym zamówieniu: jedno ponowienie z nowym kluczem, bez pytania o tamto', () => {
  assert.equal(poOdmowieZakupu('wygaslo'), 'od-nowa');
  assert.equal(poOdmowieZakupu('idem_inne'), 'sprawdz');
  for (const p of ['zaplacone', 'proba', 'brak_maszyn', null]) assert.equal(poOdmowieZakupu(p), null);
  const kup = zrodlo('../src/onboarding/serweryApi.ts').match(/export async function zamow\([\s\S]*?\n}\n/)?.[0] ?? '';
  assert.ok(kup.indexOf('zacznijOdNowa()') > 0 && kup.indexOf('zacznijOdNowa()') < kup.lastIndexOf('zamowRaz('));
  assert.equal(kup.match(/zamowRaz\(/g)?.length, 2);
});

test('za dużo prób: „kilka minut” tylko przy zwykłym limicie, odmowa z własną nazwą zostaje przy swoim czasie', () => {
  assert.equal(czyKilkaMinut(429, 'za_duzo_prob'), true);
  assert.equal(czyKilkaMinut(429, null), true);
  assert.equal(czyKilkaMinut(429, 'wspolna_siec'), false);
  assert.equal(czyKilkaMinut(403, 'proba'), false);
});

test('zakup bez adresu e-mail: zbiera go dopiero Stripe, a dalsze ekrany go nie udają', () => {
  assert.doesNotMatch(zrodlo('../src/onboarding/WyborPlanu.tsx'), /type="email"|poprawnyEmail/);
  const zamow = zrodlo('../src/onboarding/serweryApi.ts').match(/async function zamowRaz\([\s\S]*?\n}\n/)?.[0] ?? '';
  assert.match(zamow, /cialo: \{ plan, jezyk, zgody:/);
  assert.doesNotMatch(zamow, /email/);
  for (const s of [pl, en]) for (const t of [s.zamowienie.dlugo, s.zamowienie.szykujemy.intro, s.zamowienie.dluzej.intro, s.zamowienie.blad.intro]) assert.equal(typeof t, 'string');
});

test('zgody: przycisk nazywa się zawsze tak samo, a kliknięty mówi, której brakuje', () => {
  assert.deepEqual(brakujaceZgody(BEZ_ZGOD), ['regulamin', 'od_razu']);
  assert.deepEqual(brakujaceZgody({ regulamin: true, od_razu: false }), ['od_razu']);
  assert.deepEqual(brakujaceZgody({ regulamin: true, od_razu: true }), []);
  assert.equal(pl.plan.przycisk, 'Zamawiam z obowiązkiem zapłaty');
  assert.equal(en.plan.przycisk, 'Order with obligation to pay');
  for (const s of [pl, en]) assert.equal(new Set(Object.values(s.plan.brakZgody)).size, 3);
  // Jedyny napis na przycisku.
  assert.equal(zrodlo('../src/onboarding/WyborPlanu.tsx').match(/<button type="submit"[^>]*>\s*\{droga === 'aplikacja' \? T\.serwer\.wPrzegladarce\.przycisk : P\.przycisk\}\s*<\/button>/g)?.length, 1);
});

test('dane serwera: z oferty, komplet albo nic, i nigdy z tekstów aplikacji', () => {
  const s = { ram_gb: 16, vcpu: 6, dysk_gb: 200, dysk_rodzaj: 'NVMe', miasto: 'Amsterdam' };
  const o = (serwer: unknown) => czytajOferte({ sprzedaz: 'zywa', vat: 'zwolniony', plany: [PLAN], serwer }).serwer;
  assert.deepEqual(o(s), { ramGb: 16, vcpu: 6, dyskGb: 200, dyskRodzaj: 'NVMe', miasto: 'Amsterdam' });
  for (const zle of [undefined, null, [], { ...s, ram_gb: '16' }, { ...s, vcpu: 0 }, { ...s, dysk_gb: 1.5 }, { ...s, miasto: ' ' }]) assert.equal(o(zle), null);
  // Współdzielone rdzenie tylko wtedy, gdy powie o nich centrala.
  assert.equal(o({ ...s, rdzenie: 'wspoldzielone' })?.rdzenie, 'wspoldzielone');
  assert.equal('rdzenie' in o({ ...s, rdzenie: 'cos' })!, false);
  assert.match(opisSprzetu(o({ ...s, rdzenie: 'wspoldzielone' })!), /6\u00a0vCPU, współdzielony procesor, /);
  assert.equal(czytajSerwery([{ id: 's', stan: 'dziala', serwer: s }])?.[0].sprzet?.miasto, 'Amsterdam');
  assert.equal(opisSprzetu(o(s)!).replace(/\s/g, ' '), '16 GB RAM, 6 vCPU, 200 GB NVMe, Amsterdam');
  for (const p of ['../src/onboarding/WyborPlanu.tsx', '../src/i18n/pl/serwer.ts', '../src/i18n/en/serwer.ts']) assert.doesNotMatch(zrodlo(p), /Amsterdam|NVMe|\b\d+(\s|\\u00a0)?(GB|vCPU)/, p);
});

test('następna płatność: ten sam dzień za miesiąc albo rok, a gdy go nie ma, ostatni dzień miesiąca', () => {
  const po = (okres: 'miesiac' | 'rok', r: number, m: number, d: number) => {
    const x = nastepnaPoZakupie(okres, new Date(r, m - 1, d, 23, 30));
    return [x.getFullYear(), x.getMonth() + 1, x.getDate()];
  };
  assert.deepEqual(po('miesiac', 2026, 12, 22), [2027, 1, 22]);
  assert.deepEqual(po('miesiac', 2027, 1, 31), [2027, 2, 28]);
  assert.deepEqual(po('miesiac', 2028, 1, 30), [2028, 2, 29]);
  assert.deepEqual(po('rok', 2028, 2, 29), [2029, 2, 28]);
  assert.equal(dzienPlatnosci(new Date(2027, 0, 22), 'miesiac', 'pl-PL').replace(/\s/g, ' '), '22 stycznia');
  assert.equal(dzienPlatnosci(new Date(2027, 0, 22), 'rok', 'en-GB').replace(/\s/g, ' '), '22 January 2027');
});

test('włączona sprzedaż nie ma zapisów na listę, także gdy zabraknie maszyn', () => {
  const k = zrodlo('../src/onboarding/WyborPlanu.tsx');
  assert.match(k, /oferta\.sprzedaz === 'wylaczona'\)\s*return \(\s*<Rama[^>]*>\s*<SerwerWkrotce/);
  assert.equal(k.match(/<SerwerWkrotce/g)?.length, 1);
  assert.match(k, /!wolne \? `\$\{oferta\.powod \?\? P\.brakMaszyn\} \$\{P\.samRuszy\}`/);
  for (const s of [pl, en]) assert.doesNotMatch(JSON.stringify(s), /[Zz]ostaw adres|[Ll]eave your address/);
});

test('zdania zgód z centrali: komplet albo robocze, a linkiem staje się tylko adres https', () => {
  const o = (zgody: unknown) => czytajOferte({ sprzedaz: 'zywa', vat: 'zwolniony', plany: [PLAN], zgody }).zgody;
  const pelne = { wersja: '2026-12', regulamin: 'Akceptuję [regulamin](https://openkamil.com/r).', od_razu: 'Chcę od razu.' };
  assert.deepEqual(o(pelne), pelne);
  for (const zle of [undefined, null, 'x', {}, { ...pelne, wersja: '' }, { ...pelne, od_razu: undefined }]) assert.equal(o(zle), null);
  assert.deepEqual(kawalkiZdania('Akceptuję [regulamin](https://a.pl/r) i [umowę](https://a.pl/u).'), [
    { tekst: 'Akceptuję ' }, { tekst: 'regulamin', adres: 'https://a.pl/r' }, { tekst: ' i ' }, { tekst: 'umowę', adres: 'https://a.pl/u' }, { tekst: '.' },
  ]);
  assert.equal(kawalkiZdania('[regulamin](http://kamil.localhost:8798/r)')[0].adres, 'http://kamil.localhost:8798/r', 'próba na tym komputerze');
  for (const zly of ['http://a.pl/r', 'http://localhost.a.pl/r']) assert.equal(kawalkiZdania(`[x](${zly})`)[0].adres, undefined);
  assert.deepEqual(kawalkiZdania('[zły](javascript:alert(1)) i <b>'), [{ tekst: '[zły](javascript:alert(1)) i <b>' }]);
});

test('cyfry cen i dat: bez zamiany na cyfry do tabel, które w tym kroju wyglądają jak inna czcionka', () => {
  assert.doesNotMatch(zrodlo('../src/styles.css'), /tabular-nums/);
});

test('zdania centrali o braku miejsc i zwrocie oraz dzień następnej płatności bierzemy z oferty', () => {
  const o = (x: object, p: object = {}) => czytajOferte({ sprzedaz: 'zywa', wolne: false, vat: 'zwolniony', plany: [{ ...PLAN, ...p }], ...x });
  const pelna = o({ powod: ' Zajęte. ', zwrot: 'Masz 14 dni.' }, { nastepna_platnosc: '2027-01-22T10:00:00Z' });
  assert.deepEqual([pelna.powod, pelna.zwrot, pelna.plany[0].nastepna], ['Zajęte.', 'Masz 14 dni.', '2027-01-22T10:00:00Z']);
  const zla = o({ powod: 5, zwrot: '' }, { nastepna_platnosc: 'jutro' });
  assert.deepEqual([zla.powod, zla.zwrot, zla.plany[0].nastepna], [null, null, null]);
});

test('adres z płatności da się poprawić tylko wtedy, gdy centrala na to pozwala', () => {
  const [a, b] = czytajSerwery([
    { id: 'a', stan: 'dziala', email: 'ola@przyklad.pl', zmiana_adresu: true },
    { id: 'b', stan: 'dziala', email: 'ola@przyklad.pl' },
  ])!;
  assert.equal(a.adresDoPoprawy, 'ola@przyklad.pl');
  assert.equal(b.adresDoPoprawy, null);
});

test('powrót bez zapłaty mówi spokojnie, że nic nie zapłacono', () => {
  assert.match(pl.zamowienie.przerwana.tytul + pl.zamowienie.przerwana.intro, /Nic nie zapłacono/);
  for (const t of [pl, en]) assert.doesNotMatch(`${t.zamowienie.przerwana.tytul} ${t.zamowienie.przerwana.intro}`, /nie doszła|didn’t go through/);
});

test('przy wyłączonej sprzedaży zostają zgody, bo obecny klient może wznowić serwer', () => {
  const zgody = { wersja: 'a1', regulamin: 'Akceptuję regulamin.', od_razu: 'Od razu.' };
  assert.deepEqual(czytajOferte({ sprzedaz: 'wylaczona', wolne: false, plany: [], zgody }), { ...OFERTA_WYLACZONA, zgody });
  const api = readFileSync(new URL('../src/onboarding/serweryApi.ts', import.meta.url), 'utf8');
  assert.match(api, /\/wznow`, \{ metoda: 'POST', \.\.\.\(wersja \? \{ cialo: \{ zgody: \{ regulamin: true, od_razu: true, wersja \} \} \}/);
});

test('paczka z danymi: nigdy nie zamawiana to nie to samo co odpowiedź nie do odczytania', () => {
  const GOTOWA = { paczka_id: 'p1', stan: 'gotowa', czesci: 2, rozmiar: 13, wygasa: '2026-03-10T13:00:00Z' };
  assert.equal(czytajPaczke(null), null);
  assert.deepEqual(czytajPaczke(GOTOWA), { id: 'p1', stan: 'gotowa', czesci: 2, rozmiar: 13, wygasa: '2026-03-10T13:00:00Z' });
  assert.deepEqual(czytajPaczke({ paczka_id: 'p1', stan: 'blad', powod: 'malo_dysku' }), { id: 'p1', stan: 'blad' });
  for (const zle of [undefined, 'x', [], {}, { paczka_id: 'p1', stan: 'cos' }, { ...GOTOWA, czesci: 0 }, { ...GOTOWA, rozmiar: '13' }, { ...GOTOWA, wygasa: 'jutro' }]) assert.equal(czytajPaczke(zle), undefined);
});

test('odstąpienie: kwotę zwrotu mówimy tylko wtedy, gdy podała ją centrala', () => {
  const [s] = czytajSerwery([{ id: 's', stan: 'dziala', odstapienie_do: '2026-03-20T00:00:00Z', odstapienie_zwrot: { kwota: 14900, waluta: 'pln' } }])!;
  assert.deepEqual(s.odstapienieZwrot, { kwota: 14900, waluta: 'PLN' });
  assert.equal(czytajSerwery([{ id: 's', stan: 'dziala' }])![0].odstapienieZwrot, null);
  assert.match(pl.panel.pytanieOdstap.zwrot('149 zł'), /^Oddamy Ci 149 zł najpóźniej w 14 dni/);
  assert.match(pl.panel.pytanieOdstap.zwrot(null), /^Pieniądze oddamy najpóźniej/);
  assert.match(en.panel.pytanieOdstap.zwrot(null), /^We’ll refund the money within 14 days/);
});

test('konto AI połączone: przeglądarkę oznacza główny ekran, bo krok z kontem znika w tej samej chwili', () => {
  const kod = zrodlo('../src/onboarding/Konfiguracja.tsx');
  const glowny = kod.slice(kod.indexOf('export default function Konfiguracja('), kod.indexOf('function krokNaSerwerze('));
  assert.match(glowny, /zapiszPareSerwera\(\{ \.\.\.p, gotowe: true \}\)/);
  const krok = kod.slice(kod.indexOf('function KontoAiNaSerwerze('), kod.indexOf('function KontoAi('));
  assert.doesNotMatch(krok, /zapiszPareSerwera/);
});

test('„Połącz konto AI” i „Połącz teraz” z ustawień otwierają jeden krok, a nie zakup', () => {
  assert.equal(czytajPolaczenie(adresPolaczenia('ai')), 'ai');
  assert.equal(czytajPolaczenie(adresPolaczenia('czat')), 'czat');
  assert.equal(czytajPolaczenie('?sciezka=serwer&polacz=inne'), null);
  assert.equal(czytajPolaczenie('?sciezka=serwer'), null);
});

test('„Zamów serwer” w aplikacji: klucz za „#”, a zapłata i zgody w przeglądarce', () => {
  const a = new URL(adresZakupu(KLIK, 'miesiac', 'pl', false));
  assert.equal(a.origin, 'https://openkamil.com');
  assert.equal(a.search.includes(KLIK), false);
  assert.equal(czytajWejscie(a.search, a.hash).klik, KLIK);
  assert.equal(a.searchParams.has('proba'), false);
  assert.equal(new URL(adresZakupu(KLIK, 'miesiac', 'pl', true)).searchParams.get('proba'), '1');
});

test('aplikacja po „Zamów serwer”: tylko prawdziwy stan z centrali', () => {
  // Numer jest w linku, więc nie może być kluczem zamówienia: kto zna klucz, dostałby wejście na serwer.
  assert.match(zrodlo('../src/onboarding/serweryApi.ts'), /'Idempotency-Key': proba\.klucz, \.\.\.\(klik \? \{ 'X-Klikniecie': klik \} : \{\}\)/);
  assert.doesNotMatch(zrodlo('../src/onboarding/serweryApi.ts'), /klucz: klik/);
  const z = { klik: KLIK, plan: 'miesiac', kiedy: TERAZ, sprzet: null };
  const k = (stan: Parameters<typeof krokZakupu>[1], o = {}, teraz = TERAZ) => krokZakupu({ ...z, ...o }, stan, teraz);
  assert.equal(k(null), 'placi');
  assert.equal(k({ stan: 'czeka_na_platnosc', dluzej: false }), 'placi');
  assert.equal(k(null, {}, TERAZ + CZEKAMY_NA_ZAPLATE_MS + 1), 'od_nowa');
  assert.equal(k({ stan: 'oplacone', dluzej: false }, {}, TERAZ + CZEKAMY_NA_ZAPLATE_MS + 1), 'szykujemy');
  assert.equal(k({ stan: 'uruchamianie', dluzej: false }), 'szykujemy');
  assert.equal(k({ stan: 'uruchamianie', dluzej: true }), 'klopot');
  assert.equal(k({ stan: 'blad', dluzej: false }), 'klopot');
  assert.equal(k({ stan: 'dziala', dluzej: false }), 'moj');
  assert.equal(k({ stan: 'zalegla_platnosc', dluzej: false }), 'moj');
  assert.equal(k({ stan: 'usuniety', dluzej: false }, { oplacone: true }), 'od_nowa');
});

test('termin samodzielnego zwrotu: zdanie z datą tylko wtedy, gdy centrala ją poda', () => {
  const z = (x: object) => czytajSerwery([{ id: 'k', stan: 'blad', ...x }])![0].zwrotSamOd;
  assert.equal(z({}), null);
  assert.equal(z({ zwrot_sam_od: null }), null);
  assert.equal(z({ zwrot_sam_od: '2026-03-20T12:00:00Z' }), '2026-03-20T12:00:00Z');
});

test('historia serwera, dane i przyciski: tylko z centrali, a nieznane znika', () => {
  const [s] = czytajSerwery([{ id: 's', stan: 'dziala', historia: { dzialal: true, wznowienie: 'tak', ruszyl: true }, dane: { do: 'jutro' }, przyciski: ['usun_dane', 'sformatuj', 'uruchom_ponownie'] }])!;
  assert.deepEqual([s.historia, s.dane, s.przyciski], [{ dzialal: true, wznowienie: false, ruszyl: true }, { do: null }, ['uruchom_ponownie', 'usun_dane']]);
  const [bez] = czytajSerwery([{ id: 's', stan: 'blad', ostatnia_kopia: '2026-03-08T10:00:00Z', ostatni_puls: '2026-03-08T10:00:00Z' }])!;
  assert.deepEqual([maDaneNaSerwerze(bez), bez.przyciski, opisSerwera(bez, TERAZ).opis], [false, [], 'blad']);
});

test('działający serwer, który zamilkł na dłużej: „Kamil teraz nie pracuje”, a ponowne uruchomienie zostaje', () => {
  const ruszyl = { dzialal: true, wznowienie: false, ruszyl: true };
  const stoi = (x: Partial<Serwer> = {}) => opisSerwera(serwer({ stan: 'blad', historia: ruszyl, przyciski: ['uruchom_ponownie'], ...x }), TERAZ);
  assert.deepEqual(stoi(), { opis: 'stoi', ton: 'zle', glowny: 'uruchom' });
  assert.equal(stoi({ przyciski: [] }).glowny, 'napisz');
  assert.deepEqual(stoi({ polecenie: { co: 'uruchom_ponownie', stan: 'blad' } }), { opis: 'cisza_po_restarcie', ton: 'zle', glowny: 'napisz' });
  assert.match(pl.panel.stan.stoi.nazwa, /^Kamil teraz nie pracuje$/);
  // Nowa maszyna w miejsce zepsutej: to nie jest pierwszy start po zakupie.
  assert.equal(opisSerwera(serwer({ stan: 'uruchamianie', historia: ruszyl }), TERAZ).opis, 'restart');
});

test('wznowiony serwer, który nie rusza: panel i okno „Zrezygnuj” mówią, że dawne dane czekają', () => {
  const powrot = { dzialal: true, wznowienie: true, ruszyl: false };
  assert.equal(opisSerwera(serwer({ stan: 'blad', historia: powrot }), TERAZ).opis, 'blad_wznowienie');
  for (const t of [pl, en]) assert.match(t.panel.stan.blad_wznowienie.opis + t.panel.pytanieRezygnacja.bezpieczne(14), /(bezpieczne|safe)[^]*14[^]*(bezpieczne|safe)[^]*14/);
  // Po zwrocie nie piszemy „Opłacony okres się skończył”, skoro serwer w tej umowie nie pracował.
  assert.equal(opisSerwera(serwer({ stan: 'do_usuniecia', historia: powrot }), TERAZ).opis, 'nie_ruszyl');
  assert.equal(opisSerwera(serwer({ stan: 'do_usuniecia' }), TERAZ).opis, 'do_usuniecia');
});

test('jedno zdanie o stanie naraz: trwający restart i przyjęte odstąpienie zastępują poprzedni stan', () => {
  const czeka = { co: 'uruchom_ponownie', stan: 'czeka' } as const;
  for (const x of [{}, { ostatniPuls: minutyTemu(30) }, { stan: 'blad', historia: { dzialal: true, wznowienie: false, ruszyl: true } }] as Partial<Serwer>[])
    assert.deepEqual(opisSerwera(serwer({ ...x, polecenie: czeka }), TERAZ), { opis: 'restart', ton: 'czeka', glowny: null });
  // Stripe nie odpowiada, więc centrala ma jeszcze „działa”, ale odstąpienie już przyjęła.
  const zwrot = { kwota: 14900, waluta: 'PLN', stan: 'oddajemy' } as const;
  for (const stan of ['dziala', 'blad', 'uruchamianie', 'zalegla_platnosc'] as const) {
    const s = serwer({ stan, odstapiono: minutyTemu(1), zwrot, polecenie: czeka });
    assert.deepEqual(opisSerwera(s, TERAZ), { opis: 'konczymy_zwrot', ton: 'czeka', glowny: null });
    assert.equal(mozeZrezygnowac(s), false);
    // O zwrocie w toku nie mówimy, gdy pieniądze oddaje bank albo nic nie wraca.
    assert.deepEqual([{ ...s, spor: 'trwa' as const }, { ...s, zwrot: null }].map((x) => opisSerwera(x, TERAZ).opis), ['konczymy', 'konczymy']);
  }
  assert.equal(pl.panel.stan.konczymy_zwrot.nazwa, 'Umowa zakończona, zwrot w toku');
  // Każda czynność z listy zdejmuje zdanie po poprzedniej, a jej przycisk zależy od centrali.
  const t = zrodlo('../src/onboarding/TwojSerwer.tsx');
  assert.doesNotMatch(t, /ikona: \w+, onClick: \(\) => setOkno\(/);
  for (const co of ['uruchom_ponownie', 'usun_dane', 'pobierz_dane']) assert.ok(t.includes(`moze(s, '${co}')`), co);
  // Przycisk znika, gdy serwer zamilknie, ale otwarte okno i pobieranie w nim zostają.
  assert.ok(t.includes(`okno === 'pobierz' && maDane ?`));
});

test('„Zrób kopię teraz” tylko przy serwerze, który odpowiada, a czekająca kopia nie blokuje restartu', () => {
  assert.equal(zrobiKopie(serwer(), TERAZ), true);
  for (const x of [{ stan: 'blad' }, { ostatniPuls: minutyTemu(9) }, { przyciski: [] }] as Partial<Serwer>[]) assert.equal(zrobiKopie(serwer(x), TERAZ), false);
  assert.ok(zrodlo('../src/onboarding/TwojSerwer.tsx').includes(`wyl: trwa === 'uruchom_ponownie'`));
});

test('zapłacony serwer, który nie wraca: płatność jest przyjęta, a okna rezygnacji nie mają dwuznacznego „Cancel”', () => {
  assert.match(pl.panel.stan.blad_wznowienie.opis, /Płatność jest przyjęta, nie płać drugi raz/);
  assert.match(en.panel.stan.blad_wznowienie.opis, /payment is in, don’t pay again/);
  assert.deepEqual([en.panel.pytanieRezygnacja.zostaw, en.panel.pytanieOdstap.zostaw], ['Keep the server', 'Keep the contract']);
});
