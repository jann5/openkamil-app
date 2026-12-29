// Między starą a nową stroną silnik przez chwilę odrzuca polecenia. Nic wtedy nie wykonał, więc to samo polecenie
// może bezpiecznie iść jeszcze raz: Kamil nie dostaje błędu tylko dlatego, że trafił w tę chwilę.
const MIEDZY_STRONAMI = /Not attached to an active page/;

async function wyslijDoStrony(wc, metoda, parametry, najdluzejMs, coMs = 50) {
  const koniec = Date.now() + najdluzejMs;
  for (;;) {
    try {
      return await wc.debugger.sendCommand(metoda, parametry);
    } catch (e) {
      if (!MIEDZY_STRONAMI.test(e?.message || '') || Date.now() >= koniec || wc.isDestroyed()) throw e;
    }
    await new Promise((r) => setTimeout(r, coMs));
  }
}

module.exports = { wyslijDoStrony };
