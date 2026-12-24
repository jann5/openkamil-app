'use strict';
// Chowanie okna po kliknięciu X: aplikacja i Kamil pracują dalej w tle, okno tylko znika.
// Na Macu schowanie okna w trybie pełnoekranowym zostawia czarny, martwy ekran (osobne biurko bez okna),
// którego nie da się zamknąć. Dlatego najpierw wychodzimy z pełnego ekranu, a chowamy dopiero po animacji wyjścia.

const ZAPAS_MS = 1500; // gdyby system nie dał znać o wyjściu z pełnego ekranu

function schowajOkno(win) {
  if (!win || win.isDestroyed()) return;
  if (win.__chowamKamila) return; // drugie kliknięcie X w trakcie wychodzenia z pełnego ekranu
  if (win.isSimpleFullScreen?.()) win.setSimpleFullScreen(false);
  if (!win.isFullScreen()) {
    win.hide();
    return;
  }
  win.__chowamKamila = true;
  let zegar = null;
  const schowaj = () => {
    clearTimeout(zegar);
    win.off('leave-full-screen', schowaj);
    win.__chowamKamila = false;
    // macOS kończy animację chwilę po zdarzeniu: schowanie od razu potrafiło zostawić czarny ekran.
    setTimeout(() => {
      if (!win.isDestroyed() && !win.isFullScreen()) win.hide();
    }, 100);
  };
  win.once('leave-full-screen', schowaj);
  zegar = setTimeout(schowaj, ZAPAS_MS);
  win.setFullScreen(false);
}

module.exports = { schowajOkno };
