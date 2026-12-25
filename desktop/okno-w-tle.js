'use strict';
// Windows nie rysuje strony, której okno jest schowane albo zminimalizowane: liczniki stają, a klik i zrzut nie dostają
// odpowiedzi. Kamil pracuje właśnie wtedy, więc jego karty przechodzą na ten czas do osobnego okna: otwartego, ale
// zupełnie przezroczystego, przepuszczającego mysz, bez fokusu i bez śladu na pasku zadań i w Alt+Tab.
// Gdy człowiek otworzy przeglądarkę, karty wracają do niej. Mac rysuje schowane okno sam i tego nie potrzebuje.

/** `okno()`: okno przeglądarki albo null; `widac()`: czy człowiek je teraz widzi; `rozmiar()`: [szerokość, wysokość] jego
 * wnętrza; `konczymy()`: aplikacja się zamyka. */
function utworz({ BaseWindow, okno, widac, rozmiar, konczymy, potrzebne = process.platform === 'win32' }) {
  let tlo = null;
  const jest = (o) => Boolean(o && !o.isDestroyed());
  const ma = (o, v) => jest(o) && o.contentView.children.includes(v);

  function oknoTla() {
    if (jest(tlo)) return tlo;
    const nowe = new BaseWindow({
      show: false,
      type: 'toolbar', // nie ma go w Alt+Tab
      frame: false,
      transparent: true,
      hasShadow: false,
      focusable: false,
      skipTaskbar: true,
      resizable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
    });
    nowe.setIgnoreMouseEvents(true);
    nowe.setOpacity(0);
    nowe.on('close', (e) => !konczymy() && e.preventDefault()); // z kartami w środku nie zamyka go nic poza końcem pracy
    nowe.on('closed', () => tlo === nowe && (tlo = null));
    tlo = nowe;
    return nowe;
  }

  const dom = () => (potrzebne && !widac() ? oknoTla() : okno());

  function wyjmij(v) {
    for (const o of [okno(), tlo]) if (ma(o, v)) o.contentView.removeChildView(v);
  }

  /** Wkłada kartę do okna, w którym strona się teraz rysuje; `indeks` 0: pod wszystko inne. */
  function osadz(v, indeks) {
    const cel = dom();
    if (!ma(cel, v)) wyjmij(v);
    if (indeks === undefined) cel.contentView.addChildView(v);
    else cel.contentView.addChildView(v, indeks);
    if (cel === tlo) uloz();
  }

  /** Okno w tle ma ten sam rozmiar co okno przeglądarki, więc strona nie układa się od nowa przy każdym otwarciu. */
  function uloz() {
    if (!jest(tlo) || !jest(okno())) return;
    if (!tlo.contentView.children.length) return tlo.hide();
    const { x, y } = okno().getNormalBounds();
    const [width, height] = rozmiar();
    const teraz = tlo.getBounds();
    if (teraz.x !== x || teraz.y !== y || teraz.width !== width || teraz.height !== height) tlo.setBounds({ x, y, width, height });
    if (!tlo.isVisible()) tlo.showInactive();
  }

  /** Po otwarciu, schowaniu, zminimalizowaniu i przywróceniu okna: karty (w kolejności od spodu) idą tam, gdzie się rysują. */
  function przenies(karty) {
    if (!potrzebne || konczymy() || !jest(okno())) return;
    const cel = dom();
    const zle = karty.filter((v) => (ma(okno(), v) || ma(tlo, v)) && !ma(cel, v));
    zle.forEach((v, i) => {
      wyjmij(v);
      cel.contentView.addChildView(v, i); // na spód: pasek i okienko haseł zostają nad stroną
    });
    uloz();
  }

  return { osadz, wyjmij, uloz, przenies };
}

module.exports = { utworz };
