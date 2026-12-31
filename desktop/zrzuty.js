// Zrzut karty, który nie zamknie całej aplikacji. Silnik przeglądarki ma błąd: gdy strona zniknie (padnie albo zaśnie)
// w trakcie `Page.captureScreenshot`, sięga po jej nieistniejący już widok i pada razem z OpenKamil (sprawdzone na
// silniku 142 i 156; ponowne wczytanie strony w `render-process-gone` na 156 jest już za późne). Dlatego zwykły zrzut
// idzie przez `capturePage`, która ten sam obraz oddaje bez tej drogi. DevTools zostaje dla wycinków i udawanego
// ekranu oraz na wypadek, gdy pierwsza droga nic nie odda, a karta z takim zrzutem w toku nie zasypia (`wToku`).
'use strict';

const { wyslijDoStrony } = require('./miedzy-stronami');

const KLATKA_MS = 1000; // tyle najwyżej czekamy, aż strona narysuje to, co się na niej zmieniło
const POWIERZCHNIA_MS = 1500; // świeżo wczytana strona w ukrytym oknie ma obraz dopiero po około sekundzie
const CO_MS = 25;
// Bez tego zrzut zaraz po kliknięciu pokazuje czasem stronę sprzed kliknięcia.
const NARYSUJ = 'new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(() => ok(true))))';

const przezDevTools = new WeakMap(); // webContents -> zbiór zrzutów, których silnik jeszcze nie skończył
const czekaj = (ms) => new Promise((r) => setTimeout(r, ms));

/** Zrzut przez DevTools jeszcze trwa: strony nie wolno teraz uśpić. Liczy się koniec w silniku, nie nasz limit czasu. */
const wToku = (wc) => (przezDevTools.get(wc)?.size || 0) > 0;

/** Nowa strona albo koniec procesu: starych zrzutów już nie ma, choć silnik nie zawsze na nie odpowiada. */
function pilnuj(wc) {
  const zapomnij = () => przezDevTools.delete(wc);
  wc.on('did-navigate', zapomnij);
  wc.on('render-process-gone', zapomnij);
}

async function narysowana(wc, ms) {
  let zegar;
  try {
    return await Promise.race([
      wc.mainFrame.executeJavaScript(NARYSUJ),
      new Promise((ok) => {
        zegar = setTimeout(() => ok(false), ms);
      }),
    ]);
  } catch {
    return false;
  } finally {
    clearTimeout(zegar);
  }
}

/** To, co widać na karcie, albo null, gdy strona nie ma jeszcze obrazu. */
async function widok(wc, { klatkaMs = KLATKA_MS, powierzchniaMs = POWIERZCHNIA_MS, coMs = CO_MS } = {}) {
  if ((await narysowana(wc, klatkaMs)) !== true) return null;
  const koniec = Date.now() + powierzchniaMs;
  while (!wc.isDestroyed() && !wc.isCrashed()) {
    const obraz = await wc.capturePage(undefined, { stayHidden: true, stayAwake: true }).catch(() => null);
    if (obraz && !obraz.isEmpty()) return obraz;
    if (Date.now() >= koniec) return null;
    await czekaj(coMs);
  }
  return null;
}

/** Zamiennik `Page.captureScreenshot` dla jednej karty. `innyEkran`: strona udaje telefon, tablet albo inny rozmiar. */
async function zrzut(wc, parametry, najdluzejMs, { innyEkran = false, ...czasy } = {}) {
  const { format = 'png', quality, clip, captureBeyondViewport } = parametry;
  if (!innyEkran && !clip && !captureBeyondViewport && ['png', 'jpeg'].includes(format)) {
    const obraz = await widok(wc, czasy);
    if (obraz) return { data: (format === 'jpeg' ? obraz.toJPEG(quality ?? 80) : obraz.toPNG()).toString('base64') };
  }
  if (wc.isDestroyed() || wc.isCrashed()) throw new Error('strona zniknęła w trakcie zrzutu');
  const trwajace = przezDevTools.get(wc) || new Set();
  przezDevTools.set(wc, trwajace);
  const ten = Symbol('zrzut');
  trwajace.add(ten);
  try {
    return await wyslijDoStrony(wc, 'Page.captureScreenshot', parametry, najdluzejMs);
  } finally {
    trwajace.delete(ten);
  }
}

module.exports = { zrzut, wToku, pilnuj };
