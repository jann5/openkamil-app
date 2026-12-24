// Lista przeglądarek Kamila: „Główna” i te, które doda człowiek („Firma A”, „Firma B”, „Prywatne”). Każda ma osobną,
// trwałą sesję, więc ta sama strona może być zalogowana na kilka kont naraz. Nazwa i kolor to tylko podpis: sesję
// wyznacza stałe losowe id, więc zmiana nazwy nie rusza logowań. Pierwsza przeglądarka zostaje na sesji sprzed tej
// funkcji, dlatego po aktualizacji nikt nie loguje się od nowa. Zapis lokalny: przegladarki.json w danych aplikacji.
'use strict';

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { SLOWNIKI, t } = require('./teksty-aplikacji');

const napisy = () => t().przegladarka;
const bledy = () => napisy().bledy; // widzi je człowiek w formularzu i Kamil w wyniku narzędzia

const PLIK = 'przegladarki.json';
const GLOWNA = 'glowna';
const PARTYCJA = 'kamil-przegladarka'; // sesja pierwszej przeglądarki; następne: kamil-przegladarka-<id>
const NAJWIECEJ = 20;
const NAZWA_MAX = 40;
// Jeden odcień na jasny i ciemny wygląd: to zawsze kropka albo kreska obok nazwy, nigdy tło pod tekstem.
const BARWY = {
  niebieski: '#3b6cf0',
  zielony: '#2f9e5b',
  pomaranczowy: '#e8862e',
  fioletowy: '#8a5cf0',
  rozowy: '#e0559b',
  turkusowy: '#1f9aa8',
  czerwony: '#d9453c',
  szary: '#7d879f',
};
const KOLORY = Object.keys(BARWY);
const LOSOWE_ID = /^[0-9a-f]{32}$/;

const idOk = (id) => id === GLOWNA || (typeof id === 'string' && LOSOWE_ID.test(id));

/** Nazwa sesji Electrona dla przeglądarki. Zły identyfikator to błąd: nigdy nie wchodzimy wtedy do innej sesji. */
function partycja(id) {
  if (!idOk(id)) throw new Error('zły identyfikator przeglądarki');
  return `persist:${PARTYCJA}${id === GLOWNA ? '' : `-${id}`}`;
}

const oczysc = (tekst) =>
  String(tekst ?? '')
    .replace(/[\p{Cc}\p{Cf}]/gu, ' ')
    .replace(/\s+/g, ' ')
    .trim();
const doPorownania = (tekst) => oczysc(tekst).toLocaleLowerCase('pl');

// Pierwsza przeglądarka bez nazwy od człowieka nazywa się tak, jak mówi aplikacja: „Główna” albo „Main”.
const NAZWY_GLOWNEJ = Object.values(SLOWNIKI).map((s) => s.przegladarka.glowna);
const domyslnaGlowna = (w) => w.id === GLOWNA && NAZWY_GLOWNEJ.includes(w.nazwa);

/** Prywatna: korzysta z niej tylko właściciel komputera, nie zespół. Pole jest we wpisie tylko, gdy tak jest. */
function ustawPrywatna(wpis, tak) {
  delete wpis.prywatna;
  if (tak) wpis.prywatna = true;
  return wpis;
}

function utworz({ katalog }) {
  const plik = path.join(katalog, PLIK);
  const partycje = path.join(katalog, 'Partitions');
  const glowna = () => ({ id: GLOWNA, nazwa: napisy().glowna, kolor: KOLORY[0] });

  /** Identyfikatory przeglądarek, które mają dane na dysku (także gdy nie ma ich już na liście). */
  function naDysku() {
    try {
      return fs
        .readdirSync(partycje)
        .filter((n) => n.startsWith(`${PARTYCJA}-`))
        .map((n) => n.slice(PARTYCJA.length + 1))
        .filter((id) => LOSOWE_ID.test(id));
    } catch {
      return [];
    }
  }

  /** Lista zginęła albo jest uszkodzona: logowania są dalej na dysku, więc przeglądarki wracają z nazwą zastępczą. */
  function odzyskaj() {
    const lista = [glowna()];
    for (const id of naDysku().sort()) lista.push({ id, nazwa: napisy().odzyskana(lista.length), kolor: kolorNajrzadszy(lista) });
    return { lista, usuwane: [] };
  }

  let pamiec = null; // plik zmienia tylko ta aplikacja, a pasek pyta o listę przy każdej zmianie strony
  const kopia = (d) => ({ lista: d.lista.map((w) => ({ ...w, ...(domyslnaGlowna(w) ? { nazwa: napisy().glowna } : {}) })), usuwane: [...d.usuwane] });

  function czytaj() {
    if (!pamiec) pamiec = zPliku();
    return kopia(pamiec);
  }

  function zPliku() {
    let d;
    try {
      d = JSON.parse(fs.readFileSync(plik, 'utf8'));
      if (!Array.isArray(d?.przegladarki)) throw new Error('zły plik');
    } catch {
      return odzyskaj();
    }
    const lista = [];
    for (const w of d.przegladarki) {
      const nazwa = oczysc(w?.nazwa).slice(0, NAZWA_MAX);
      if (!idOk(w?.id) || !nazwa || lista.some((x) => x.id === w.id)) continue;
      lista.push(ustawPrywatna({ id: w.id, nazwa, kolor: KOLORY.includes(w.kolor) ? w.kolor : KOLORY[0] }, w.prywatna === true));
    }
    if (!lista.some((w) => w.id === GLOWNA)) lista.unshift(glowna());
    return { lista, usuwane: (Array.isArray(d.usuwane) ? d.usuwane : []).filter((id) => LOSOWE_ID.test(id)) };
  }

  function zapisz({ lista, usuwane }) {
    fs.mkdirSync(katalog, { recursive: true });
    const tymczasowy = `${plik}.${process.pid}.tmp`;
    fs.writeFileSync(tymczasowy, `${JSON.stringify({ wersja: 1, przegladarki: lista, usuwane }, null, 1)}\n`, { mode: 0o600 });
    fs.renameSync(tymczasowy, plik);
    pamiec = kopia({ lista, usuwane });
  }

  function kolorNajrzadszy(lista) {
    const ile = (k) => lista.filter((w) => w.kolor === k).length;
    return [...KOLORY].sort((a, b) => ile(a) - ile(b))[0]; // sort jest stabilny: przy remisie kolejność z KOLORY
  }

  function sprawdzNazwe(tekst, lista, id = null) {
    const nazwa = oczysc(tekst);
    if (!nazwa) throw new Error(bledy().podajNazwe);
    if (nazwa.length > NAZWA_MAX) throw new Error(bledy().dlugaNazwa(NAZWA_MAX));
    const taSama = (n) => doPorownania(n) === doPorownania(nazwa);
    // „Main” przy polskiej „Głównej” też odpada: po zmianie języka byłyby dwie takie same.
    const taka = lista.find((w) => w.id !== id && (taSama(w.nazwa) || (domyslnaGlowna(w) && NAZWY_GLOWNEJ.some(taSama))));
    if (taka) throw new Error(bledy().jestJuz(taka.nazwa));
    return nazwa;
  }

  function sprawdzKolor(kolor) {
    if (!KOLORY.includes(kolor)) throw new Error(bledy().nieMaKoloru(oczysc(kolor), KOLORY.join(', ')));
    return kolor;
  }

  const brak = (lista) => new Error(`nie ma takiej przeglądarki. Są: ${lista.map((w) => `„${w.nazwa}”`).join(', ')}. Wybierz jedną z nich albo dodaj nową`);

  return {
    lista: () => czytaj().lista,

    /** Kolor, który dostanie następna przeglądarka, gdy człowiek nie wybierze innego. */
    wolnyKolor: () => kolorNajrzadszy(czytaj().lista),

    /** Wpis o tym id. Nieznane albo usunięte: błąd z listą dostępnych, nigdy zamiana na inną przeglądarkę. */
    znajdz(id) {
      const { lista } = czytaj();
      const w = lista.find((x) => x.id === id);
      if (!w) throw brak(lista);
      return w;
    },

    dodaj({ nazwa, kolor, prywatna } = {}) {
      const d = czytaj();
      if (d.lista.length >= NAJWIECEJ) throw new Error(bledy().najwyzejPrzegladarek(NAJWIECEJ));
      const wpis = {
        id: crypto.randomBytes(16).toString('hex'),
        nazwa: sprawdzNazwe(nazwa, d.lista),
        kolor: kolor === undefined || kolor === null || kolor === '' ? kolorNajrzadszy(d.lista) : sprawdzKolor(kolor),
      };
      d.lista.push(ustawPrywatna(wpis, prywatna === true));
      zapisz(d);
      return wpis;
    },

    /** Nowa nazwa, kolor albo to, kto z niej korzysta. Logowania zostają, bo sesja zależy tylko od id. */
    zmien(id, { nazwa, kolor, prywatna } = {}) {
      const d = czytaj();
      const w = d.lista.find((x) => x.id === id);
      if (!w) throw brak(d.lista);
      if (nazwa !== undefined && nazwa !== null) w.nazwa = sprawdzNazwe(nazwa, d.lista, id);
      if (kolor !== undefined && kolor !== null) w.kolor = sprawdzKolor(kolor);
      if (typeof prywatna === 'boolean') ustawPrywatna(w, prywatna);
      zapisz(d);
      return w;
    },

    /** Zdejmuje przeglądarkę z listy. Katalog sesji znika przy następnym starcie (teraz może być otwarty). */
    usun(id) {
      const d = czytaj();
      if (!d.lista.some((w) => w.id === id)) throw brak(d.lista);
      if (id === GLOWNA) throw new Error(bledy().pierwsza);
      d.lista = d.lista.filter((w) => w.id !== id);
      d.usuwane = [...new Set([...d.usuwane, id])];
      zapisz(d);
    },

    /** „Usuń moje dane”: zostaje sama pierwsza przeglądarka, z domyślną nazwą. */
    wyzeruj() {
      const d = czytaj();
      const inne = [...d.lista.map((w) => w.id).filter((id) => id !== GLOWNA), ...naDysku()];
      zapisz({ lista: [glowna()], usuwane: [...new Set([...d.usuwane, ...inne])] });
    },

    /** Wszystkie id, które mogą mieć dane: z listy, usuwane i leżące na dysku. */
    wszystkieId() {
      const d = czytaj();
      return [...new Set([...d.lista.map((w) => w.id), ...d.usuwane, ...naDysku()])];
    },

    /** Na starcie, zanim ktoś otworzy sesję: kasuje katalogi usuniętych przeglądarek. Czego się nie da, zostaje na potem. */
    posprzataj() {
      const d = czytaj();
      if (!d.usuwane.length) return;
      const zostaly = d.usuwane.filter((id) => {
        if (d.lista.some((w) => w.id === id)) return false;
        try {
          fs.rmSync(path.join(partycje, `${PARTYCJA}-${id}`), { recursive: true, force: true });
          return false;
        } catch {
          return true;
        }
      });
      zapisz({ lista: d.lista, usuwane: zostaly });
    },
  };
}

module.exports = { utworz, partycja, GLOWNA, BARWY, KOLORY, NAJWIECEJ, NAZWA_MAX };
