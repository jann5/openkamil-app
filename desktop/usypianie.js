// Usypianie nieużywanych kart: karta zostaje w pasku z adresem i zalogowaniem, a jej strona zwalnia pamięć. Następne
// użycie (człowieka albo Kamila) wczytuje ją od nowa. Tu są same decyzje, bez Electrona, żeby sprawdził je zwykły test;
// usypia i budzi przegladarka.js.
'use strict';

const CZASY = {
  dlugoMs: 15 * 60 * 1000, // tak długo nieużywana karta zasypia zawsze
  krotkoMs: 5 * 60 * 1000, // tak długo, gdy wczytanych i nieużywanych jest więcej niż `naraz`
  naraz: 3,
  // Karty Kamila, na których nie działał człowiek. Czytanych przy porównaniu bywa kilkanaście, a każda to 100–400 MB.
  ciasnoMs: 10 * 1000, // ponad limitem pamięci: karta tylko przeczytana, poza `naraz` ostatnio używanymi
  ciasnoRuszanaMs: 2 * 60 * 1000, // ponad limitem pamięci: karta, na której Kamil klikał (rozwinięte listy przepadną)
  poPracyMs: 60 * 1000, // Kamil skończył wszystkie zlecenia: karta tylko przeczytana, bez względu na pamięć
  coIleMs: 10 * 1000,
};
const TRZYMAJ_MS = 24 * 60 * 60 * 1000; // karta z krokiem czekającym na zgodę człowieka nie zasypia przez dobę

/** Ile pamięci (MB) mogą naraz zająć strony, zanim zaczną zasypiać: dziesiąta część pamięci komputera. */
const limitStron = (ramMB) => Math.round(Math.min(3200, Math.max(700, ramMB / 10)));

/** Które karty uśpić, od najdawniej używanej. `karty`: [{ id, uzyta (ms), zajeta, spi, kamila, ruszana, mb }].
 * `zajete` i `limit`: ile strony zajmują teraz i ile mogą (MB); `poPracy`: Kamil nic już nie robi. */
function doUspienia(karty, teraz, czasy = CZASY, { zajete = 0, limit = Infinity, poPracy = false } = {}) {
  const { dlugoMs, krotkoMs, naraz } = czasy;
  const wolne = karty.filter((k) => !k.zajeta && !k.spi).sort((a, b) => a.uzyta - b.uzyta);
  const nadmiar = wolne.length - naraz;
  const wynik = wolne.filter((k, i) => teraz - k.uzyta >= dlugoMs || (i < nadmiar && teraz - k.uzyta >= krotkoMs));
  let ponad = zajete - limit - wynik.reduce((s, k) => s + (k.mb || 0), 0);
  // Do ostatnich kart Kamil zaraz wróci: porównuje je ze sobą, więc uśpione tylko by się w kółko wczytywały.
  const ostatnie = new Set([...karty].filter((k) => !k.spi).sort((a, b) => b.uzyta - a.uzyta).slice(0, naraz));
  const kamila = wolne.filter((k) => k.kamila && !wynik.includes(k));
  for (const k of [...kamila.filter((x) => !x.ruszana), ...kamila.filter((x) => x.ruszana)]) {
    const stoi = teraz - k.uzyta;
    const ciasno = ponad > 0 && !ostatnie.has(k) && stoi >= (k.ruszana ? czasy.ciasnoRuszanaMs : czasy.ciasnoMs);
    if (!ciasno && !(poPracy && !k.ruszana && stoi >= czasy.poPracyMs)) continue;
    wynik.push(k);
    ponad -= k.mb || 0;
  }
  return wynik.map((k) => k.id);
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

module.exports = { doUspienia, limitStron, NIEZAPISANE, CZASY, TRZYMAJ_MS };
