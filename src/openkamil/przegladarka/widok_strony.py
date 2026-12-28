"""Operacje pomocnika strony do widoku telefonu, tabletu i kolorów (widok.py): co na tym ekranie jest nie tak."""

from __future__ import annotations

WIDOK = r"""
  if (op === "widok_stan") {
    const e = document.scrollingElement || document.documentElement;
    return { ua: navigator.userAgent, szer: document.documentElement.clientWidth, wys: innerHeight, x: scrollX, y: scrollY,
      calosc_szer: e.scrollWidth, calosc_wys: e.scrollHeight };
  }
  if (op === "widok_ocena") {
    const krotko = (el) => {
      const t = czysc(nazwa(el) || el.innerText || el.getAttribute("alt") || "").slice(0, 60);
      return t || el.getAttribute("id") || (el.getAttribute("class") || "").split(/\s+/)[0] || el.tagName.toLowerCase();
    };
    const doc = document.documentElement, szer = screen.width && a.mobilny ? Math.min(screen.width, doc.clientWidth) : doc.clientWidth;
    const w = { szer, tytul: document.title, adres: location.href };
    const meta = document.querySelector("meta[name=viewport]");
    w.nieprzygotowana = !!a.mobilny && !(meta && /device-width/i.test(meta.content || ""));
    // Co wystaje poza ekran w bok, jeśli strona się przez to przewija w poziomie. Element przycięty przez rodzica się nie liczy.
    const e = document.scrollingElement || doc;
    w.za_szeroka = !w.nieprzygotowana && e.scrollWidth > szer + 2 ? e.scrollWidth : 0;
    if (w.za_szeroka) {
      const przyciety = (el) => {
        for (let x = rodzic(el); x && x !== document.body && x !== doc; x = rodzic(x))
          if (getComputedStyle(x).overflowX !== "visible") return true;
        return false;
      };
      const poza = qs(document.body, "*").filter((el) => {
        const r = el.getBoundingClientRect();
        return r.right + scrollX > szer + 2 && r.width > 1 && widoczny(el) && !przyciety(el);
      });
      // Winny jest najgłębszy element, który sam jest za szeroki albo zaczyna się za daleko.
      const winne = poza.filter((el) => !poza.some((x) => x !== el && zawiera(el, x)));
      w.wystaje = [...new Set(winne.map(krotko))].slice(0, 4);
    }
    const klikalne = a.dotyk ? wszystkie().filter((el) => widoczny(el)) : [];
    const w_zdaniu = (el) => el.tagName === "A" && getComputedStyle(el).display === "inline";
    const male = klikalne.filter((el) => {
      const pole = blisko(el, "label") || el, r = pole.getBoundingClientRect();
      return !w_zdaniu(el) && r.height < 24;
    });
    w.male = male.length; w.male_nazwy = [...new Set(male.map(krotko))].slice(0, 4);
    // Kolor tekstu na tle, które pod nim naprawdę jest. Tło ze zdjęcia albo gradientu: nie oceniamy.
    const plotno = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
    const pamiec = new Map();
    const kolor = (s) => {
      if (!pamiec.has(s)) {
        plotno.clearRect(0, 0, 1, 1); plotno.fillStyle = "#000"; plotno.fillStyle = s; plotno.fillRect(0, 0, 1, 1);
        const d = plotno.getImageData(0, 0, 1, 1).data; pamiec.set(s, [d[0], d[1], d[2], d[3] / 255]);
      }
      return pamiec.get(s);
    };
    const jasnosc = (k) => {
      const [r, g, b] = k.slice(0, 3).map((x) => { x /= 255; return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const nalozony = (g, d) => [0, 1, 2].map((i) => g[i] * g[3] + d[i] * (1 - g[3])).concat(1);
    const ciemny = getComputedStyle(doc).colorScheme.includes("dark") && matchMedia("(prefers-color-scheme: dark)").matches;
    const puste = ciemny ? [18, 18, 18, 1] : [255, 255, 255, 1];
    const tlo = (el) => {
      const warstwy = [];
      for (let x = el; x; x = na_ekranie_w(x)) {
        const s = getComputedStyle(x);
        if (s.backgroundImage !== "none") return null;
        const k = kolor(s.backgroundColor);
        if (k[3] > 0) warstwy.push(k);
        if (k[3] > 0.98) break;
        if (s.position === "fixed" || s.position === "absolute" || Number(s.opacity) < 1) { if (k[3] < 0.98) return null; }
      }
      return warstwy.reduceRight((d, g) => nalozony(g, d), puste);
    };
    const zle = [], drobne = new Set();
    let ile = 0;
    for (const t of teksty(document.body)) {
      const el = t.parentElement, napis = czysc(t.data);
      if (!el || napis.length < 2 || !widoczny(el) || /^(SCRIPT|STYLE|NOSCRIPT|OPTION|TEXTAREA)$/.test(el.tagName)) continue;
      if (++ile > 1500) break;
      const s = getComputedStyle(el), px = parseFloat(s.fontSize);
      if (a.dotyk && px < 11 && napis.length > 3) drobne.add(napis.slice(0, 60));
      if (el.closest("[disabled],[aria-disabled=true]")) continue;
      const d = tlo(el);
      if (!d) continue;
      const j1 = jasnosc(nalozony(kolor(s.color), d)), j2 = jasnosc(d);
      const kontrast = (Math.max(j1, j2) + 0.05) / (Math.min(j1, j2) + 0.05);
      if (kontrast < 2.5) zle.push([kontrast, napis.slice(0, 60)]);
    }
    zle.sort((x, y) => x[0] - y[0]);
    w.nieczytelne = zle.length; w.nieczytelne_teksty = [...new Set(zle.map((x) => x[1]))].slice(0, 4);
    w.drobne = drobne.size; w.drobne_teksty = [...drobne].slice(0, 3);
    const strony = [document.body, doc].map((x) => tlo(x)).find((x) => x);
    w.jasne_tlo = strony ? jasnosc(strony) > 0.4 : null;
    return w;
  }
"""
