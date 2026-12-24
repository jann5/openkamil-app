// Okienka stron: alert, confirm, prompt i „opuścić stronę?”. Takie okienko zatrzymuje całą stronę, a w ukrytym oknie nikt
// go nie widzi. Gdy na karcie pracuje Kamil: komunikat zamyka się sam, a Kamil dostaje jego treść; pytanie czeka na niego
// (jego polecenia wracają od razu z treścią pytania) i na człowieka (pasek z OK i Anuluj). Gdy klikał człowiek, okienko
// wygląda i działa jak zwykle; pole do wpisania pokazuje pasek, bo Electron nie ma takiego okienka. Tu są decyzje i stan, bez Electrona, żeby sprawdził je zwykły test.
'use strict';

const MAKS_TEKST = 1000;
const MAKS_KOMUNIKATOW = 10;
const CZLOWIEK_MS = 60 * 1000; // tyle okienko otwarte przez człowieka należy tylko do niego
const WYJSCIE_MS = 60 * 1000; // po „Wyjdź ze strony” karta przez tyle może wyjść bez pytania
const ZALEW = { ile: 10, wMs: 5000, zwlokaMs: 1000 }; // strona, która pokazuje komunikaty w kółko, zwalnia
const TYPY = { alert: 'komunikat', confirm: 'pytanie', prompt: 'pole' };

/** Polecenie Kamila zatrzymane przez okienko: 423 z jego treścią albo 409, gdy odpowiada na nie człowiek. */
class Zatrzymane extends Error {
  constructor(kod, tekst, okienko = null) {
    super(tekst);
    this.kod = kod;
    this.okienko = okienko;
  }
}

const opis = ({ id, typ, tekst, domyslny, strona }) => ({ id, typ, tekst, domyslny, strona });
const przytnij = (t) => String(t ?? '').slice(0, MAKS_TEKST);
const domena = (adres) => {
  try {
    return new URL(adres).hostname;
  } catch {
    return '';
  }
};

/** `czlowiekPrzy(karta)`: człowiek patrzy na tę kartę i sam na niej działa. `przejeta(karta)`: Kamil oddał ją człowiekowi.
 * `prosba(karta, okienko, odpowiedz(ok, tekst))` pokazuje pasek i zwraca jego numer. `wyjsc(karta)`: pyta człowieka „opuścić
 * stronę?” i czeka na odpowiedź. */
function utworz({ czlowiekPrzy, przejeta, prosba, koniecProsby, wyjsc, zmiana = () => {}, teraz = Date.now }) {
  const otwarte = new Map(); // karta -> { ...okienko, odpowiedz(ok, tekst), czlowiek: od kiedy (0: Kamila), prosba, adres }
  const teksty = new Map(); // karta -> komunikaty, których Kamil jeszcze nie widział
  const czekaja = new Map(); // karta -> Set funkcji, które przerywają polecenia Kamila
  const wejscia = new Map(); // karta -> adres, pod który Kamil właśnie wchodzi
  const wolno = new Map(); // karta -> do kiedy może wyjść ze strony bez pytania
  const tempo = new Map(); // karta -> czasy ostatnich komunikatów
  let licznik = 0;

  const zdejmij = (karta) => {
    const o = otwarte.get(karta);
    if (!o) return null;
    otwarte.delete(karta);
    koniecProsby(o.prosba);
    zmiana(karta);
    return o;
  };

  /** Strona zniknęła albo wchodzi pod inny adres: pytania już nie ma. `porzuc` puszcza stronę, która na nie czeka. */
  const odrzuc = (karta) => zdejmij(karta)?.porzuc?.();

  const zapisz = (karta, tekst) => teksty.set(karta, [...(teksty.get(karta) || []), przytnij(tekst)].slice(-MAKS_KOMUNIKATOW));

  /** Czemu polecenie Kamila nie może teraz ruszyć na tej karcie. Null: może. */
  function przeszkoda(karta) {
    const o = otwarte.get(karta);
    if (!o) return null;
    const jego = przejeta(karta) || (o.czlowiek && teraz() - o.czlowiek < CZLOWIEK_MS);
    if (jego) {
      return new Zatrzymane(
        409,
        `strona pyta w okienku „${o.tekst}”, a na tej karcie działa teraz człowiek i to on odpowiada. Poczekaj chwilę i zrób przegladarka_odczyt`,
      );
    }
    if (o.typ === 'komunikat') {
      zapisz(karta, o.tekst);
      odpowiedz(karta, o.id, true);
      return null;
    }
    return new Zatrzymane(423, `strona czeka na odpowiedź w okienku „${o.tekst}”`, opis(o));
  }

  function otworz(karta, o) {
    zdejmij(karta);
    const nowe = { domyslny: '', strona: '', czlowiek: 0, prosba: null, ...o, id: `o${++licznik}`, tekst: przytnij(o.tekst) };
    otwarte.set(karta, nowe);
    if (nowe.typ === 'pole' || (!nowe.czlowiek && !przejeta(karta))) {
      nowe.prosba = prosba(karta, opis(nowe), (ok, t = nowe.domyslny) => odpowiedz(karta, nowe.id, ok, t));
    }
    zmiana(karta);
    const stop = przeszkoda(karta);
    if (stop) for (const f of czekaja.get(karta) || []) f(stop);
  }

  /** Odpowiedź na okienko. `powtorz`: strona pozwoli teraz wyjść, ale krok, który ją zamykał, trzeba powtórzyć. */
  function odpowiedz(karta, id, ok, tekst = '') {
    const o = otwarte.get(karta);
    if (!o || o.id !== id) return { jest: false, powtorz: false };
    zdejmij(karta);
    return { jest: true, powtorz: o.odpowiedz(Boolean(ok), przytnij(tekst)) === true };
  }

  function podlacz(karta, wc) {
    const systemowe = wc.listeners('-run-dialog');
    // Bez tego zdarzenia (inna wersja Electrona) okienka zostają systemowe, jak wcześniej.
    if (systemowe.length) {
      wc.removeAllListeners('-run-dialog');
      wc.on('-run-dialog', (info, gotowe) => {
        let bylo = false;
        const raz = (ok, t) => {
          if (bylo) return;
          bylo = true;
          gotowe(Boolean(ok), String(t ?? ''));
        };
        const typ = TYPY[info?.dialogType] || 'komunikat';
        const okienko = {
          typ,
          tekst: info?.messageText,
          domyslny: typ === 'pole' ? przytnij(info?.defaultPromptText) : '',
          strona: domena(info?.frame?.url || wc.getURL()),
        };
        if (typ !== 'pole' && czlowiekPrzy(karta)) {
          const odp = (ok, t) => {
            raz(ok, t);
            wc.emit('-cancel-dialogs'); // odpowiedział ktoś inny: systemowe okienko znika z ekranu
          };
          otworz(karta, { ...okienko, czlowiek: teraz(), odpowiedz: odp });
          const { id } = otwarte.get(karta);
          for (const f of systemowe) {
            f.call(wc, info, (ok, t) => {
              if (otwarte.get(karta)?.id === id) zdejmij(karta);
              raz(ok, t);
            });
          }
          return;
        }
        if (typ === 'komunikat') {
          zapisz(karta, info?.messageText);
          const t = teraz();
          const ostatnie = [...(tempo.get(karta) || []), t].filter((x) => t - x < ZALEW.wMs);
          tempo.set(karta, ostatnie);
          if (ostatnie.length > ZALEW.ile) setTimeout(() => raz(true, ''), ZALEW.zwlokaMs);
          else raz(true, '');
          return;
        }
        otworz(karta, { ...okienko, czlowiek: czlowiekPrzy(karta) ? teraz() : 0, odpowiedz: raz });
      });
      wc.on('-cancel-dialogs', () => odrzuc(karta));
    }
    wc.on('will-prevent-unload', (e) => {
      if ((wolno.get(karta) || 0) > teraz()) return e.preventDefault(); // tak: tu preventDefault znaczy „wyjdź mimo to”
      if (czlowiekPrzy(karta)) {
        if (wyjsc(karta)) e.preventDefault();
        return undefined;
      }
      const adres = wejscia.get(karta);
      otworz(karta, {
        typ: 'wyjscie',
        tekst: '',
        strona: domena(wc.getURL()),
        odpowiedz: (ok) => {
          if (!ok) return false;
          wolno.set(karta, teraz() + WYJSCIE_MS);
          if (!adres) return true;
          wc.loadURL(adres).catch(() => {});
          return false;
        },
      });
      return undefined;
    });
    for (const zd of ['did-navigate', 'render-process-gone']) {
      wc.on(zd, () => {
        wolno.delete(karta);
        odrzuc(karta);
      });
    }
  }

  /** `prompt` strony. Electron go nie ma, więc pyta strona_preload.js i czeka: `gotowe(tekst)` albo `gotowe(null)`. */
  function zapytaj(karta, { tekst, domyslny, adres }, gotowe) {
    let bylo = false;
    const raz = (ok, t) => {
      if (bylo) return;
      bylo = true;
      gotowe(ok ? String(t ?? '') : null);
    };
    otworz(karta, {
      typ: 'pole',
      tekst,
      domyslny: przytnij(domyslny),
      strona: domena(adres),
      czlowiek: czlowiekPrzy(karta) ? teraz() : 0,
      odpowiedz: raz,
      porzuc: () => raz(false),
    });
  }

  /** Polecenie Kamila na karcie; przerywa je okienko, które strona otworzyła w trakcie. `adres`: dokąd wchodzi. */
  async function wykonaj(karta, praca, adres = null) {
    const stoi = przeszkoda(karta);
    if (stoi) throw stoi;
    const zbior = czekaja.get(karta) || new Set();
    czekaja.set(karta, zbior);
    if (adres) wejscia.set(karta, adres);
    let przerwij;
    const okienko = new Promise((_, zle) => {
      przerwij = zle;
      zbior.add(zle);
    });
    try {
      const p = praca();
      p.catch(() => {}); // porzucone polecenie skończy się dopiero po odpowiedzi na okienko
      return await Promise.race([p, okienko]);
    } finally {
      zbior.delete(przerwij);
      if (adres && wejscia.get(karta) === adres) wejscia.delete(karta);
    }
  }

  return {
    podlacz,
    zapytaj,
    przeszkoda,
    wykonaj,
    odpowiedz,
    otwarte: (karta) => (otwarte.has(karta) ? opis(otwarte.get(karta)) : null),
    komunikaty: (karta) => {
      const t = teksty.get(karta) || [];
      teksty.delete(karta);
      return t;
    },
    porzuc: (karta) => {
      odrzuc(karta);
      for (const m of [teksty, czekaja, wejscia, wolno, tempo]) m.delete(karta);
    },
  };
}

module.exports = { utworz, Zatrzymane, MAKS_KOMUNIKATOW };
