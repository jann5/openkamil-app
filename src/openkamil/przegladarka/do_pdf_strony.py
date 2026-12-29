"""Operacje pomocnika strony do zapisu karty w PDF (do_pdf.py).

Wydruk pokazuje tylko to, co strona pokazałaby na kartce: część z własnym paskiem przewijania jest ucięta, obrazy, do
których nikt nie doszedł, są puste, a przyklejone paski zasłaniają tekst na każdej kartce. Przed zapisem strona się
więc doczytuje i rozwija, a po nim wraca do poprzedniego wyglądu. Style zmieniamy pojedynczo (`style.setProperty`), bo
całego atrybutu `style` wiele stron nie pozwala podmienić (Content-Security-Policy)."""

from __future__ import annotations

DRUK = r"""
  const druk = window.__kamilDruk || (window.__kamilDruk = { cofnij: [] });
  const dokument_w = (e) => { try { return e.contentDocument; } catch { return null; } };
  const szeroki = (el) => prostokat(el).width >= innerWidth * 0.45;
  const ramki = () => qs(document, "iframe,frame").filter((f) => widoczny(f) && szeroki(f));
  const stan_stylu = (x) => {
    const r = rodzic(x), g = r && getComputedStyle(r);
    return { pozycja: getComputedStyle(x).position,
      w_kolumnie: !!g && /flex/.test(g.display) && g.flexDirection.startsWith("column") };
  };
  // Kilka kawałków tekstu z tego, co widać na ekranie: po zapisie wiadomo z nich, czy PDF ma całą stronę.
  const probka = (el) => {
    const r = caly_dokument(el) ? { left: 0, top: 0, width: innerWidth, height: innerHeight } : prostokat(el);
    const wynik = [];
    for (const y of [0.2, 0.4, 0.6, 0.8]) for (const x of [0.03, 0.08, 0.15, 0.3, 0.5, 0.7, 0.9]) {
      const e = w_punkcie(r.left + r.width * x, r.top + r.height * y);
      if (!e || /^(SCRIPT|STYLE|IFRAME|OPTION|SELECT|TEXTAREA)$/.test(e.tagName)) continue;
      const t = [...e.childNodes].find((n) => n.nodeType === Node.TEXT_NODE && czysc(n.data).length > 3);
      if (t) wynik.push(czysc(t.data).slice(0, 60));
    }
    return wynik;
  };
  if (op === "druk_start") {
    const plik = qs(document, "embed,object,iframe").find((e) => {
      const r = prostokat(e), typ = e.getAttribute("type") || dokument_w(e)?.contentType || "";
      return r.width * r.height > innerWidth * innerHeight * 0.3 && widoczny(e) &&
        (/^application\/(x-)?pdf/.test(typ) || /\.pdf([?#]|$)/i.test(e.src || e.data || ""));
    });
    return { tytul: document.title, adres: location.href, typ: document.contentType,
      tresc: document.body ? surowy(document.body).trim().length : 0, plik: plik ? plik.src || plik.data || "" : "",
      obce: ramki().filter((f) => !dokument_ramki(f)).length };
  }
  // Tabela z kwotami ucięta przez własną ramkę („overflow: hidden”) wygląda na kartce na całą, więc trzeba to zmierzyć.
  const DANE = "table,pre,[role=table],[role=grid],[role=treegrid]";
  const ucina = (e) => e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0 && !caly_dokument(e) &&
    e !== e.ownerDocument.body && /hidden|clip/.test(getComputedStyle(e).overflowX);
  const ma_dane = (e) => !!e.closest(DANE) || !!e.querySelector(DANE) || /\d/.test(surowy(e));
  // Rząd kafelków do przesuwania palcem: rozwinięty zmniejszyłby całą stronę, więc na kartce jest jego początek.
  const tasma = (e) => !e.querySelector(DANE) && !e.closest(DANE) && przewija_sie(e, true) &&
    (!/^(none)?$/.test(getComputedStyle(e).scrollSnapType) || e.querySelectorAll("img,picture,video").length > 2);
  if (op === "druk_przewin") {
    // Ekran po ekranie do końca: strony doczytują obrazy i dalsze części dopiero, gdy ktoś do nich dojdzie.
    if (!druk.pasek) {
      druk.pasek = wybierz_obszar(false) || cala_strona;
      druk.bylo = druk.pasek.scrollTop;
      druk.ekran = innerWidth;
      druk.uciete = new Set(qs(document, "*").filter(ucina)); // tak jest też na ekranie, więc to nie wina kartki
      // Menu wysunięte za prawą krawędź, do którego nie da się przewinąć: człowiek go nie widzi, kartka też nie ma.
      const w_bok = czesci(document, true);
      druk.za_ekranem = przewija_sie(cala_strona, true) ? [] : qs(document, "*").filter((e) =>
        prostokat(e).left >= innerWidth - 1 && /^(fixed|absolute)$/.test(getComputedStyle(e).position) &&
        !w_bok.some((c) => c.contains(e)));
      for (const e of qs(document, "img[loading=lazy],iframe[loading=lazy]")) e.loading = "eager";
    }
    const e = druk.pasek;
    e.scrollTo({ top: a.krok * e.clientHeight * 0.9, behavior: "instant" });
    return { koniec: e.scrollTop + e.clientHeight >= e.scrollHeight - 4 };
  }
  if (op === "druk_probka") return druk.pasek ? probka(druk.pasek) : [];
  if (op === "druk_obrazy")
    return qs(document, "img").filter((i) => !i.complete && (i.currentSrc || i.src) && widoczny(i)).length;
  const przyklejony = (e) => /^(fixed|sticky)$/.test(getComputedStyle(e).position);
  if (op === "druk_waskie") {
    // Strona ma teraz szerokość kartki: paski, które na szerokim ekranie nie są przyklejone, na kartce już by były.
    druk.waskie = qs(document, "*").filter(przyklejony);
    return druk.waskie.length;
  }
  const ustaw = (el, style) => {
    const s = el.style;
    for (const [k, v] of Object.entries(style)) {
      const bylo = [s.getPropertyValue(k), s.getPropertyPriority(k)];
      druk.cofnij.push(() => (bylo[0] ? s.setProperty(k, bylo[0], bylo[1]) : s.removeProperty(k)));
      s.setProperty(k, v, "important");
    }
  };
  const BEZ_MIEJSCA = { top: "auto", right: "auto", bottom: "auto", left: "auto" };
  if (op === "druk_szerokosc") {
    // Ile miejsca w poziomie potrzebuje strona przy obecnej szerokości: z tego wychodzi zmniejszenie na kartce.
    for (const e of qs(document, "*").filter(przyklejony)) ustaw(e, { position: "relative", ...BEZ_MIEJSCA });
    for (const f of ramki().filter(dokument_ramki)) {
      const trzeba = dokument_ramki(f).documentElement.scrollWidth;
      if (trzeba > f.clientWidth + 1) ustaw(f, { width: trzeba + 2 + "px", "max-width": "none" });
    }
    const d = document.documentElement, b = document.body;
    const pelna = Math.max(d.scrollWidth, b ? b.scrollWidth : 0);
    // Tabela potrafi wyjść poza stronę razem z odstępem, którego przeglądarka już nie liczy.
    const odstep = pelna > innerWidth && b ? parseFloat(getComputedStyle(b).paddingRight) || 0 : 0;
    const brak = Math.max(0, ...qs(document, "*").filter((e) => ucina(e) && !druk.uciete?.has(e) && ma_dane(e))
      .map((e) => e.scrollWidth - e.clientWidth));
    const litery = new Map();
    for (const e of qs(document, "*").slice(0, 6000)) {
      const n = [...e.childNodes].reduce((x, t) => x + (t.nodeType === Node.TEXT_NODE ? czysc(t.data).length : 0), 0);
      if (!n || /^(SCRIPT|STYLE)$/.test(e.tagName) || !widoczny(e)) continue;
      const r = Math.round(parseFloat(getComputedStyle(e).fontSize)) || 14;
      litery.set(r, (litery.get(r) || 0) + n);
    }
    let polowa = [...litery.values()].reduce((x, y) => x + y, 0) / 2, litera = 14;
    for (const [r, n] of [...litery].sort((x, y) => x[0] - y[0])) if ((polowa -= n) <= 0) { litera = r; break; }
    return { okno: innerWidth, trzeba: Math.ceil(Math.max(pelna + odstep, brak ? innerWidth + brak + 1 : 0)),
      tylko_uciete: brak > 0 && pelna <= innerWidth, ekran: druk.ekran || 0, litera, tasmy: druk.tasmy || 0 };
  }
  if (op === "druk_rozwin") {
    const W_TEKSCIE = { position: "static", transform: "none", ...BEZ_MIEJSCA };
    for (const e of druk.za_ekranem || []) ustaw(e, { display: "none" });
    const tasmy = new Set(czesci(document, true).filter(tasma));
    druk.tasmy = tasmy.size;
    for (const e of tasmy) { ustaw(e, { "overflow-x": "hidden" }); druk.uciete?.add(e); }
    const paski = new Set([wybierz_obszar(false), ...czesci(document, false), ...czesci(document, true)]
      .filter((e) => e && !tasmy.has(e) && !caly_dokument(e) && (szeroki(e) || e === druk.pasek)));
    const wokol = new Map(); // element -> jego styl sprzed zmian
    const ze_srodkiem = ramki().filter(dokument_ramki);
    for (const e of [...paski, ...ze_srodkiem])
      for (let x = e; x; x = rodzic(x) || ramka_wokol(x)) if (!wokol.has(x)) wokol.set(x, { ...stan_stylu(x) });
    const przyklejone = qs(document, "*").filter((e) => !wokol.has(e) && przyklejony(e));
    // Schowane teraz (menu za krawędzią, pasek tylko na wąski ekran) mogą pokazać się na wąskiej kartce: najwyżej raz.
    const schowane = new Set(przyklejone.filter((e) => {
      const r = prostokat(e);
      return !widoczny(e) || r.right <= 1 || r.left >= innerWidth - 1 ||
        (getComputedStyle(e).position === "fixed" && (r.bottom <= 1 || r.top >= innerHeight - 1));
    }));
    const puste = przyklejone.filter((e) => !schowane.has(e) && !surowy(e).trim() && !e.querySelector("img,svg,canvas"));
    for (const [x, s] of wokol) {
      if (x.tagName === "IFRAME" || x.tagName === "FRAME") continue;
      ustaw(x, { "overflow-x": "visible", "overflow-y": "visible", contain: "none", "max-height": "none",
        height: x.tagName === "TEXTAREA" ? x.scrollHeight + "px" : "auto" });
      if (/^(fixed|absolute|sticky)$/.test(s.pozycja)) ustaw(x, W_TEKSCIE);
      if (s.w_kolumnie) ustaw(x, { "flex-shrink": "0", "flex-basis": "auto" });
    }
    for (const e of przyklejone) ustaw(e, schowane.has(e) ? { position: "absolute" } :
      puste.includes(e) ? { display: "none" } : W_TEKSCIE);
    for (const e of druk.waskie || [])
      if (!wokol.has(e) && !przyklejone.includes(e)) ustaw(e, { position: "relative", ...BEZ_MIEJSCA });
    // Ramka ma stałą wysokość, a na kartce jest węższa niż na ekranie, więc jej tekst potrzebuje więcej miejsca.
    for (const f of ze_srodkiem) {
      const d = dokument_ramki(f).documentElement, szer = f.clientWidth || 1;
      ustaw(f, { "max-height": "none", height: Math.ceil(d.scrollHeight * Math.max(1, szer / 700)) + "px" });
      if (/^(fixed|absolute)$/.test(wokol.get(f).pozycja)) ustaw(f, W_TEKSCIE);
    }
    return { rozwiniete: paski.size };
  }
  if (op === "druk_cofnij") {
    for (const f of druk.cofnij.reverse()) f();
    if (druk.pasek) druk.pasek.scrollTo({ top: druk.bylo, behavior: "instant" });
    delete window.__kamilDruk;
    return true;
  }
"""

# Strona sama chce drukować („Drukuj potwierdzenie”). Bez człowieka przy oknie systemowe okienko drukarki tylko
# zatrzymałoby kartę, więc zostaje po tym znak, a Kamil dowiaduje się, że wydruk zrobi sam. Okno w aplikacji ma to
# w strona_preload.js, a przeglądarka człowieka drukuje po swojemu.
BEZ_OKIENKA_DRUKU = """(() => {
  if (window.__kamilDrukuj !== undefined) return;
  Object.defineProperty(window, "__kamilDrukuj", { value: 0, writable: true, enumerable: false });
  window.print = new Proxy(window.print, { apply() {
    window.__kamilDrukuj = 1;
    try { window.top.__kamilDrukuj = 1; } catch { /* ramka z innej strony */ }
  } });
})()"""
CHCIALA_DRUKOWAC = "window.__kamilDrukuj === 1 && !(window.__kamilDrukuj = 0) ? location.hostname : null"
