'use strict';
// Zadania z drugiego komputera tej samej osoby: co widać na tym komputerze i jak to od razu przerwać. Tu jest sam
// przebieg (bez Electrona), okienko na wierzchu jest w drugi-komputer-okno.js, a zadania prowadzi serwer Kamila.

const CO_ILE_MS = { wlaczone: 2000, wylaczone: 60_000 };
const SCIEZKA = '/ai/drugi-komputer';
const NUMER = /^[0-9a-f]{16}$/;

/** Zapytanie do serwera Kamila na tym komputerze. Bez odpowiedzi: status 0. */
const serwerKamila = (adres, pobierz = fetch) => async (metoda, sciezka, cialo) => {
  try {
    const r = await pobierz(`${adres}${SCIEZKA}${sciezka}`, {
      method: metoda,
      headers: { 'X-OpenKamil': '1', ...(cialo ? { 'Content-Type': 'application/json' } : {}) },
      body: cialo ? JSON.stringify(cialo) : undefined,
      signal: AbortSignal.timeout(5000),
    });
    return { status: r.status, dane: r.status === 204 ? null : await r.json().catch(() => null) };
  } catch {
    return { status: 0, dane: null };
  }
};

/**
 * Pilnuje zadań z drugiego komputera. `zapytaj(metoda, sciezka, cialo)` → {status, dane}; `naZmiane()`: inne zadania
 * albo inny stan; `wTrakcie()`: co chwilę, dopóki jest zadanie; `zegar`: podmieniany w testach. Treść prośby bierzemy dopiero, gdy człowiek o nią kliknie.
 */
function pilnujZadan({ zapytaj, naZmiane, wTrakcie = () => {}, zegar = { ustaw: setTimeout, skasuj: clearTimeout } }) {
  let zadania = [];
  let wlaczone = false;
  let bezOdpowiedzi = 0;
  let nastepne = null;
  let koniec = false;
  let ostatni = '[[],[]]';
  let kolej = 0;
  const lokalne = new Map(); // numer → { zatrzymuje, blad, tresc }

  function zglos() {
    const teraz = JSON.stringify([zadania, [...lokalne]]);
    if (teraz === ostatni) return;
    ostatni = teraz;
    naZmiane();
  }
  function dopisz(numer, co) {
    if (!zadania.some((z) => z.numer === numer)) return;
    lokalne.set(numer, { ...lokalne.get(numer), ...co });
    zglos();
  }

  async function sprawdz() {
    zegar.skasuj(nastepne);
    const moja = ++kolej;
    const { status, dane } = await zapytaj('GET', '/pasek');
    if (koniec || moja !== kolej) return; // nowsze sprawdzenie już trwa
    if (status === 200 && dane) {
      bezOdpowiedzi = 0;
      wlaczone = dane.wlaczone === true;
      zadania = (Array.isArray(dane.zadania) ? dane.zadania : []).filter((z) => NUMER.test(z.numer));
    } else if (++bezOdpowiedzi >= 3) {
      zadania = []; // serwer Kamila nie działa, więc żadne zadanie też nie
    }
    for (const n of [...lokalne.keys()]) if (!zadania.some((z) => z.numer === n)) lokalne.delete(n);
    zglos();
    if (zadania.length) wTrakcie();
    // Zanim serwer wstanie, pytamy często: od tego zależy, czy pasek pokaże się od pierwszej chwili zadania.
    nastepne = zegar.ustaw(sprawdz, wlaczone || status !== 200 ? CO_ILE_MS.wlaczone : CO_ILE_MS.wylaczone);
  }

  /** `numer` bez wartości: wszystkie zadania z drugich komputerów. */
  async function zatrzymaj(numer) {
    const ktore = zadania.filter((z) => !numer || z.numer === numer).map((z) => z.numer);
    for (const n of ktore) dopisz(n, { zatrzymuje: true, blad: false });
    const { status } = await zapytaj('POST', '/zadania/zatrzymaj', numer ? { numer } : {});
    if (status !== 204) for (const n of ktore) dopisz(n, { zatrzymuje: false, blad: true });
    await sprawdz();
  }

  async function zacznij(numer) {
    const { status } = await zapytaj('POST', `/zadania/${numer}/zacznij`);
    // 409: zadanie już nie czeka (ktoś kliknął w oknie aplikacji albo laptop je odwołał), pasek zaraz to pokaże.
    dopisz(numer, { blad: status !== 204 && status !== 409 });
    await sprawdz();
  }

  async function tresc(numer) {
    if (lokalne.get(numer)?.tresc) return dopisz(numer, { tresc: null });
    const { status, dane } = await zapytaj('GET', `/zadania/${numer}`);
    if (status === 200 && dane) dopisz(numer, { blad: false, tresc: { slowa: (dane.slowa || []).map(String), opis: String(dane.opis || '') } });
    else dopisz(numer, { blad: true });
  }

  const znane = (f) => (numer) => (zadania.some((z) => z.numer === numer) ? f(numer) : undefined);
  return {
    sprawdz,
    zatrzymaj: (numer) => (numer === undefined ? zatrzymaj() : znane(zatrzymaj)(numer)),
    zacznij: znane(zacznij),
    tresc: znane(tresc),
    /** Gotowe napisy dla paska i menu, w kolejności: najpierw to, co się dzieje, potem to, co czeka na człowieka. */
    wiersze(t) {
      const kolejno = [...zadania].sort((a, b) => (a.stan === 'pytanie') - (b.stan === 'pytanie') || a.przyjeto - b.przyjeto);
      return kolejno.map((z) => {
        const l = lokalne.get(z.numer) || {};
        const pyta = z.stan === 'pytanie';
        return {
          numer: z.numer,
          pyta,
          tekst: pyta ? t.pyta(z.laptop) : t.robi(z.laptop),
          uwaga: l.blad ? t.nieUdaloSie : l.zatrzymuje && !pyta ? t.zatrzymuje : '',
          zatrzymuje: Boolean(l.zatrzymuje),
          tresc: l.tresc || null,
        };
      });
    },
    zakoncz() {
      koniec = true;
      zegar.skasuj(nastepne);
    },
  };
}

/** Pozycje do menu ikony (pasek menu, zasobnik): to samo co na pasku, także na Windowsie. */
function pozycjeMenu(pilnuje, t) {
  const wiersze = pilnuje ? pilnuje.wiersze(t) : [];
  if (!wiersze.length) return [];
  return [
    ...wiersze.flatMap((w) => [
      { label: w.uwaga ? `${w.tekst}. ${w.uwaga}` : w.tekst, enabled: false },
      ...(w.pyta ? [{ label: t.zacznij, click: () => void pilnuje.zacznij(w.numer) }] : []),
      { label: w.pyta ? t.odrzuc : t.zatrzymaj, enabled: !w.zatrzymuje, click: () => void pilnuje.zatrzymaj(w.numer) },
    ]),
    { type: 'separator' },
  ];
}

/** Gdzie stoi pasek: na środku u góry ekranu, a po przesunięciu przez człowieka tam, gdzie go zostawił. */
function miejsce(teraz, obszar, rozmiar) {
  const wEkranie =
    teraz && teraz.x + teraz.width > obszar.x && teraz.x < obszar.x + obszar.width && teraz.y >= obszar.y && teraz.y < obszar.y + obszar.height - 40;
  if (!wEkranie) return { x: Math.round(obszar.x + (obszar.width - rozmiar.width) / 2), y: obszar.y, ...rozmiar };
  return { x: teraz.x, y: Math.max(obszar.y, Math.min(teraz.y, obszar.y + obszar.height - rozmiar.height)), ...rozmiar };
}

module.exports = { serwerKamila, pilnujZadan, pozycjeMenu, miejsce, CO_ILE_MS };
