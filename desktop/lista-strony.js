// Rozwijana lista (<select>) na stronie, na której człowiek pomaga z telefonu. System rysuje ją poza stroną, więc na
// obrazie dla telefonu jej nie widać. Zamiast w nią klikać, czytamy pozycje i telefon pokazuje je jako zwykłą listę.
// Działa na stronie i w ramkach tego samego adresu; w ramce cudzej strony zostaje zwykły klik.
// Ten sam kształt daje Kamil na serwerze (listy_strony.py).
const { randomBytes } = require('crypto');

const POZYCJI = 2000;
const ZNAKOW = 60_000;
const WIADOMOSC = 100_000; // tyle znaków mieści jedna wiadomość do telefonu
const TEKST = 160;

const WSPOLNE = `const czysc = (t) => (t || '').replace(/\\s+/g, ' ').trim().slice(0, ${TEKST});`;

const znajdz = (x, y) => `((x, y) => {
  let d = document, e = null;
  for (let i = 0; i < 20; i++) {
    e = d.elementFromPoint(x, y);
    while (e && e.shadowRoot) { const g = e.shadowRoot.elementFromPoint(x, y); if (!g || g === e) break; e = g; }
    if (!e || e.tagName !== 'IFRAME') break;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    x -= r.left + e.clientLeft + parseFloat(s.paddingLeft); y -= r.top + e.clientTop + parseFloat(s.paddingTop);
    try { d = e.contentDocument; } catch { d = null; }
    if (!d) return false;
  }
  const l = e && e.closest('select');
  if (!l || l.matches(':disabled') || l.multiple || l.size > 1) return false;
  l.focus();
  globalThis.__kamilLista = l;
  return true;
})(${x}, ${y})`;

const czytaj = (od) => `((od) => {
  ${WSPOLNE}
  const l = globalThis.__kamilLista;
  if (!l || !l.isConnected) return null;
  const podpis = l.labels && l.labels[0], opcje = [];
  let ile = 0, dalej = null;
  for (let i = od; i < l.options.length; i++) {
    const o = l.options[i], g = o.parentElement && o.parentElement.tagName === 'OPTGROUP' ? o.parentElement : null;
    if (o.hidden || (g && g.hidden)) continue;
    const tekst = czysc(o.label || o.text);
    ile += tekst.length;
    if (opcje.length >= ${POZYCJI} || ile > ${ZNAKOW}) { dalej = i; break; }
    const w = { nr: i, tekst };
    if (g) w.grupa = czysc(g.label);
    if (o.disabled || (g && g.disabled)) w.nie = true;
    if (o.selected) w.jest = true;
    opcje.push(w);
  }
  return { tekst: czysc(l.getAttribute('aria-label') || (podpis && podpis.innerText) || l.title), opcje, dalej };
})(${od})`;

// Napis, który człowiek widział: gdy strona podmieniła listę, sam numer mógłby wskazać coś innego.
const wybierz = (nr, napis) => `((nr, napis) => {
  ${WSPOLNE}
  const l = globalThis.__kamilLista, o = l && l.isConnected && l.options[nr];
  if (!o || o.disabled || czysc(o.label || o.text) !== napis) return false;
  if (l.selectedIndex !== nr) {
    l.selectedIndex = nr;
    for (const z of ['input', 'change']) l.dispatchEvent(new Event(z, { bubbles: true, composed: true }));
  }
  return true;
})(${nr}, ${JSON.stringify(napis)})`;

/** Otwarta lista siedzi na samej prośbie `p`, więc znika razem z nią. `wykonaj(kod)`: osobny świat strony. */
async function otworz(p, x, y, wykonaj) {
  p.lista = null;
  if ((await wykonaj(znajdz(x, y)).catch(() => false)) !== true) return false;
  p.lista = { id: randomBytes(4).toString('hex'), od: 0, napisy: new Map() };
  return true;
}

/** Czytana za każdym razem: strona nieraz wczytuje pozycje dopiero po otwarciu. */
async function otwarta(p, wykonaj) {
  const l = p.lista;
  if (!l) return null;
  const w = await wykonaj(czytaj(l.od)).catch(() => null);
  if (p.lista !== l) return null;
  if (!w || !Array.isArray(w.opcje)) {
    p.lista = null; // strona się zmieniła: listy już nie ma
    return null;
  }
  let { opcje, dalej } = w;
  while (JSON.stringify(opcje).length > WIADOMOSC) {
    const ile = Math.floor((opcje.length * 3) / 4);
    dalej = opcje[ile].nr;
    opcje = opcje.slice(0, ile);
  }
  l.napisy = new Map(opcje.filter((o) => !o.nie).map((o) => [o.nr, o.tekst]));
  return { id: l.id, typ: 'lista', tekst: w.tekst, opcje, od: l.od, dalej };
}

/** Odpowiedź człowieka: numer pozycji, `od:N` (dalszy kawałek) albo rezygnacja. */
async function odpowiedz(p, ok, tekst, wykonaj) {
  const l = p.lista;
  const od = /^od:(\d{1,9})$/.exec(tekst);
  if (ok && od) {
    l.od = Number(od[1]);
    return;
  }
  p.lista = null;
  if (!ok) return;
  const nr = /^\d{1,9}$/.test(tekst) ? Number(tekst) : -1;
  if (!l.napisy.has(nr) || (await wykonaj(wybierz(nr, l.napisy.get(nr)))) !== true) throw new Error('tej pozycji już nie ma na liście');
}

module.exports = { otworz, otwarta, odpowiedz };
