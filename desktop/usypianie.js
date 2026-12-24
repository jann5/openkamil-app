// Usypianie nieużywanych kart: karta zostaje w pasku z adresem i zalogowaniem, a jej strona zwalnia pamięć. Następne
// użycie (człowieka albo Kamila) wczytuje ją od nowa. Tu są same decyzje, bez Electrona, żeby sprawdził je zwykły test;
// usypia i budzi przegladarka.js.
'use strict';

const CZASY = {
  dlugoMs: 15 * 60 * 1000, // tak długo nieużywana karta zasypia zawsze
  krotkoMs: 5 * 60 * 1000, // tak długo, gdy wczytanych i nieużywanych jest więcej niż `naraz`
  naraz: 3,
  coIleMs: 30 * 1000,
};
const TRZYMAJ_MS = 24 * 60 * 60 * 1000; // karta z krokiem czekającym na zgodę człowieka nie zasypia przez dobę

/** Które karty uśpić, od najdawniej używanej. `karty`: [{ id, uzyta (ms), zajeta, spi }]. */
function doUspienia(karty, teraz, { dlugoMs, krotkoMs, naraz } = CZASY) {
  const wolne = karty.filter((k) => !k.zajeta && !k.spi).sort((a, b) => a.uzyta - b.uzyta);
  const nadmiar = wolne.length - naraz;
  return wolne
    .filter((k, i) => teraz - k.uzyta >= dlugoMs || (i < nadmiar && teraz - k.uzyta >= krotkoMs))
    .map((k) => k.id);
}

// Czy uśpienie coś by zabrało: wpisany tekst, wybrany plik, zmieniona lista albo zaznaczenie. `ruszana`: na tej stronie
// ktoś już klikał lub pisał (bez tego wypełnione pola przysłał serwer i wrócą po wczytaniu).
const NIEZAPISANE = (ruszana) => `(() => {
  const ruszana = ${ruszana ? 'true' : 'false'};
  const bezTekstu = /^(hidden|submit|button|reset|image|checkbox|radio|file|range|color)$/;
  const pole = (e) => {
    if (e.tagName === 'SELECT') {
      const o = [...e.options];
      return e.multiple ? o.some((x) => x.selected !== x.defaultSelected)
        : e.selectedIndex > 0 && !o[e.selectedIndex].defaultSelected;
    }
    if (e.tagName === 'TEXTAREA') return e.value !== e.defaultValue || (ruszana && e.value.trim() !== '');
    if (e.tagName !== 'INPUT') return ruszana && e.isContentEditable && e.textContent.trim() !== '';
    const typ = (e.getAttribute('type') || 'text').toLowerCase();
    if (typ === 'file') return e.files.length > 0;
    if (typ === 'checkbox' || typ === 'radio') return e.checked !== e.defaultChecked;
    if (bezTekstu.test(typ)) return false;
    return e.value !== e.defaultValue || (ruszana && e.value.trim() !== '');
  };
  const szukaj = (korzen) => {
    for (const e of korzen.querySelectorAll('*')) {
      if ((/^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName) || e.hasAttribute('contenteditable')) && pole(e)) return true;
      if (e.shadowRoot && szukaj(e.shadowRoot)) return true;
    }
    return document.designMode === 'on';
  };
  return szukaj(document);
})()`;

module.exports = { doUspienia, NIEZAPISANE, CZASY, TRZYMAJ_MS };
