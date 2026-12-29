"""Operacje pomocnika strony do przeciągania (przeciaganie.py). Dokleja je `strona.wyrazenie` tylko do operacji `ruch_*`.

Strony przeciągają na dwa sposoby. Jedne same śledzą mysz: im wystarczą prawdziwe ruchy myszy. Drugie używają
przeciągania z przeglądarki (dragstart, dragover, drop). Prawdziwe przeciąganie zajęłoby mysz człowieka i na Macu nie
działa w oknie w tle, więc gdy strona je zaczyna, przejmujemy je: strona dostaje te same zdarzenia z tymi samymi danymi,
a system nie widzi niczego."""

from __future__ import annotations

RUCH = r"""
  const R = window.__kamilRuch || (window.__kamilRuch = {});
  const norm = (s) => czysc(s).toLowerCase();
  const NIE_TU = /^(SCRIPT|STYLE|NOSCRIPT|OPTION|HEAD|TITLE|HTML|BODY)$/;
  const podobne = (el) => (x) => x.tagName === el.tagName && x.className === el.className;
  const pokrewne = (el) => (x) => x.tagName === el.tagName && (x.className === el.className ||
    [...x.classList].some((k) => el.classList.contains(k)));
  // Tekst strony do porównania przed i po, bez niewidocznych komunikatów dla czytnika („Upuszczono element”).
  const tresc_strony = () => {
    let t = czysc(document.body.innerText);
    for (const x of qs(document, "[aria-live],[role=status],[role=alert],[role=log]")) {
      const r = x.getBoundingClientRect(), n = czysc(x.innerText);
      if (n && (r.width <= 2 || r.height <= 2)) t = t.replace(n, "");
    }
    return czysc(t);
  };
  const pole_r = (r) => r.width * r.height;
  // Element po tekście, który widać: najmniejszy, w którym ten tekst jest cały. Nazwy z aria-label też.
  const po_tekscie = (szukany, poza) => {
    const n = norm(szukany), m = modalne();
    if (!n) return [];
    const nazwane = new Map(wszystkie().map((el) => [el, norm(nazwa(el))]));
    const tresc = (el) => el.childElementCount || el.childNodes.length ? norm(surowy(el)) : "";
    const kand = qs(document, "*").filter((el) => !NIE_TU.test(el.tagName) &&
      ((nazwane.get(el) || "").includes(n) || tresc(el).includes(n)) && widoczny(el) && !(poza && zawiera(poza, el)) &&
      !pod_okienkiem(el, m));
    const proby = [(t) => t === n, (t) => t.startsWith(n), (t) => t.includes(n)];
    for (const p of proby) {
      const w = kand.filter((el) => p(tresc(el)) || p(nazwane.get(el) || ""));
      const same = w.filter((el) => !w.some((x) => x !== el && zawiera(el, x)));
      if (same.length) return same;
    }
    return [];
  };
  const RZECZ = "li,tr,[role=listitem],[role=row],[role=option],[class*=card i],[class*=item i],[class*=tile i]";
  // Rzecz, którą się przeciąga, gdy wskazano napis w niej.
  const cala_rzecz = (el) => {
    for (let k = el, i = 0; k && k !== document.body && i < 8; k = rodzic(k), i++) if (przeciagalny(k)) return k;
    const r = blisko(el, RZECZ);
    return r && r !== document.body && pole_r(prostokat(r)) < innerWidth * innerHeight / 3 ? r : el;
  };
  const UCHWYT = /handle|grip|thumb|knob|uchwyt|slider-?(btn|button)|drag(ger|-?icon|-?btn|-?button)/i;
  const uchwyt = (el) => {
    if (przeciagalny(el) && el.draggable) return el;
    const w = qs(el, "*").filter(widoczny);
    return w.find((x) => UCHWYT.test(x.getAttribute("class") || "") || UCHWYT.test(x.getAttribute("aria-label") || "") ||
      x.hasAttribute("data-rbd-drag-handle-draggable-id") || x.hasAttribute("data-drag-handle")) ||
      w.find((x) => /^(grab|move|[ns]s-resize|[ew]{2}-resize)$/.test(getComputedStyle(x).cursor)) || el;
  };
  // „Przesuń, aby…”: napis na torze, a chwyta się gałkę obok niego, zwykle bez nazwy i bez klasy, która by coś mówiła.
  const galka = (el, zawsze) => {
    for (let k = el, i = 0; k && k !== document.body && i < 3; k = rodzic(k), i++) {
      const t = prostokat(k);
      if (t.width < t.height * 2.5 || t.height > 160 || !(zawsze || /przesu|przeci|slide|swipe|drag/i.test(tekst(k)))) continue;
      const w = qs(k, "*").filter((x) => { const r = prostokat(x);
        return widoczny(x) && x.namespaceURI === document.body.namespaceURI && r.width >= 14 && r.width < t.width * .45 &&
          r.height > t.height * .4 && czysc(surowy(x)).length < 3 && getComputedStyle(x).position !== "static"; });
      if (w.length) return w[0];
    }
    return null;
  };
  // Własne dane przeciągania: te z `new DataTransfer()` nie pozwalają ustawić dozwolonego działania, a strony je czytają.
  const paczka = (dozwolone) => {
    const d = new DataTransfer();
    for (const [n, w] of [["effectAllowed", dozwolone], ["dropEffect", "none"]])
      Object.defineProperty(d, n, { value: w, writable: true, configurable: true, enumerable: true });
    return d;
  };
  // Za co chwycić: środek, chyba że jest tam przycisk albo pole, bo na nich większość stron nie zaczyna przeciągania.
  const chwyt = (el) => {
    const r = prostokat(el), WNETRZE = "button,a[href],input,select,textarea,[contenteditable=true],[role=button]";
    let zapas = null;
    for (const [fx, fy] of [[.5, .5], [.5, .2], [.2, .5], [.5, .85], [.85, .5], [.1, .15], [.9, .9]]) {
      const x = r.left + r.width * fx, y = r.top + r.height * fy, t = w_punkcie(x, y);
      if (!t || !(t === el || zawiera(el, t))) continue;
      zapas = zapas || { x, y };
      const w = blisko(t, WNETRZE);
      if (!w || w === el || !zawiera(el, w)) return { x, y };
    }
    return zapas ? Object.assign(zapas, { zapas: true }) : { x: r.left + r.width / 2, y: r.top + r.height / 2, zaslonieto: true };
  };
  // Tor suwaka: najbliższy przodek wyraźnie szerszy albo wyższy od uchwytu.
  const tor = (el) => {
    const r = prostokat(el);
    for (let k = rodzic(el), i = 0; k && k !== document.body && i < 5; k = rodzic(k), i++) {
      const t = prostokat(k), poziomo = t.width >= t.height;
      if (poziomo ? t.width >= r.width * 2.5 && t.height < 160 : t.height >= r.height * 2.5 && t.width < 160)
        return { el: k, r: t, poziomo };
    }
    return null;
  };
  const suwak = (el) => {
    const l = (n) => { const v = parseFloat(el.getAttribute(n)); return Number.isFinite(v) ? v : null; };
    const t = tor(el), r = prostokat(el);
    return { od: l("aria-valuemin"), do: l("aria-valuemax"), jest: l("aria-valuenow"), tekst: el.getAttribute("aria-valuetext") || "",
      pion: el.getAttribute("aria-orientation") === "vertical", x: r.left + r.width / 2, y: r.top + r.height / 2,
      tor: t ? { left: t.r.left, top: t.r.top, width: t.r.width, height: t.r.height } : null };
  };
  const NAGLOWEK = "h1,h2,h3,h4,h5,h6,[role=heading],legend,caption,summary,[class*=title i],[class*=header i]";
  // Gdzie rzecz teraz jest: pod jakim nagłówkiem, która z kolei i w którym punkcie strony.
  const polozenie = (el) => {
    let w = "";
    for (let k = rodzic(el), i = 0; k && k !== document.body && !w && i < 6; k = rodzic(k), i++) {
      const przed = qs(k, NAGLOWEK).filter((x) => !zawiera(el, x) && widoczny(x) &&
        (x.compareDocumentPosition(el) & 4) && !blisko(x, RZECZ));
      if (przed.length) w = czysc(tekst(przed[przed.length - 1])).slice(0, 60);
    }
    let w1 = el, dz = [el];  // rzecz bywa sama w opakowaniu, a kolejne na liście są opakowania
    for (let i = 0; i < 4 && dz.length < 2 && w1.parentElement && w1.parentElement !== document.body; i++, w1 = w1.parentElement) {
      if (i && w1.parentElement.children.length === 1) continue;
      const m1 = w1;
      dz = [...w1.parentElement.children].filter((x) => x === m1 || widoczny(x) && pokrewne(m1)(x));
      if (dz.length > 1) break;
      if (i === 0 && w1.parentElement.children.length > 1) break;
    }
    const r = prostokat(el), p = document.scrollingElement || document.documentElement;
    return { w, ktory: dz.findIndex((x) => zawiera(x, el)) + 1, z: dz.length, x: Math.round(r.left + p.scrollLeft), y: Math.round(r.top + p.scrollTop),
      szer: Math.round(r.width), wys: Math.round(r.height), wartosc: wartosc(el) || el.getAttribute("aria-valuetext") ||
      el.getAttribute("aria-valuenow") || "" };
  };
  // Kilka pasujących: każdy dostaje numer i opis miejsca, żeby dało się wskazać właściwy.
  const zbite = (el) => surowy(el).replace(/\s+/g, "");
  const kilka = (l) => {
    let wolny = a.wolny || 0;
    return { ile: l.length, takie: l.slice(0, 12).map((el) => {
      let nr = nr_odczytu(el);
      if (!nr && wolny) { nr = wolny++; el.setAttribute(ATR, a.znacznik + ":" + nr); }
      const m = polozenie(cala_rzecz(el));
      return Object.assign(info(el), { nr, nazwa: czysc(nazwa(el) || tekst(el)).slice(0, 80), pod: m.w, ktory: m.ktory, z: m.z });
    }) };
  };
  const wzgledem = (s, c) => !s || !c || !s.isConnected || !c.isConnected || s === c || zawiera(c, s) || zawiera(s, c) ? "" :
    s.parentElement !== c.parentElement ? "" : (s.compareDocumentPosition(c) & 4) ? "przed" : "za";
  const obok_siebie = (s, c) => s.nextElementSibling === c || c.nextElementSibling === s;
  const wiersze = (el) => {  // czy sąsiedzi leżą jeden pod drugim
    const s = el.nextElementSibling || el.previousElementSibling;
    if (!s) return true;
    const a1 = prostokat(el), b1 = prostokat(s);
    return Math.min(a1.right, b1.right) - Math.max(a1.left, b1.left) > Math.min(a1.width, b1.width) / 2;
  };

  if (op === "ruch_od") {
    let el;
    if (a.rola) el = pasujace(a.rola, a.nazwa).find((x) => { const r = prostokat(x);
      return a.x >= r.left - 1 && a.x <= r.right + 1 && a.y >= r.top - 1 && a.y <= r.bottom + 1; });
    else if (a.nr) el = po_nr();
    else {
      const l = po_tekscie(a.tekst);
      if (l.length !== 1) return kilka(l);
      el = l[0];
    }
    if (!el) return { ile: 0, takie: [] };
    const rzecz = ["range", "slider"].includes(rola(el)) || a.wartosc ? el : cala_rzecz(el);
    let za = uchwyt(rzecz);
    if (za === rzecz && rola(el) !== "slider" && !rzecz.draggable) za = galka(rzecz, a.koniec) || za;
    let nazwany = rzecz;
    for (let i = 0; nazwany && !nazwa(nazwany) && i < 3; i++) nazwany = rodzic(nazwany);
    nazwany = nazwany && nazwany !== document.body ? nazwany : rzecz;
    let nr = nr_odczytu(nazwany);
    if (!nr && a.wolny) { nr = a.wolny; nazwany.setAttribute(ATR, a.znacznik + ":" + nr); }
    nazwany.setAttribute(ATR + "-ruch", "1");  // po zgodzie ma się dać odnaleźć jak każdy element do kliknięcia
    if (chwyt(za).zaslonieto) za.scrollIntoView({ block: "center", inline: "center" });
    const t = tor(za);
    window.__kamilRuch = { s: rzecz, za, przed: polozenie(rzecz), slowo: czysc(tekst(rzecz)), zbite: zbite(rzecz), strona: tresc_strony() };
    return Object.assign({ ile: 1, nr }, info(nazwany), miejsce(nazwany), chwyt(za), { adres: location.href,
      przeciagalny: przeciagalny(rzecz), tor: t ? czysc(tekst(t.el)).slice(0, 120) : "", link: za.tagName === "A" || !!blisko(za, "a[href]"),
      slowo: czysc(tekst(rzecz)).slice(0, 80), suwak: rola(rzecz) === "slider" ? suwak(rzecz) : null });
  }
  if (op === "ruch_cel") {
    const s = R.s;
    if (a.koniec) {
      const t = R.za && tor(R.za), u = R.za && prostokat(R.za);
      if (!t) return { ile: 0, takie: [], bez_toru: true };
      return { ile: 1, nazwa: czysc(tekst(t.el)).slice(0, 80), punkty: [t.poziomo ? { x: t.r.right - u.width / 2 + 4, y: u.top + u.height / 2 }
        : { x: u.left + u.width / 2, y: t.r.top + u.height / 2 - 4 }] };
    }
    let el;
    if (a.dalej && R.c && R.c.isConnected) el = R.c;
    else if (a.nr) el = po_nr();
    else {
      let l = po_tekscie(a.tekst, s);
      if (l.length > 1 && !a.gdzie) {  // „do kolumny BMO”: nagłówek, a nie karta, w której też jest to słowo
        const g = l.filter((x) => blisko(x, NAGLOWEK) && !blisko(x, RZECZ)); if (g.length === 1) l = g;
      }
      if (l.length !== 1) return kilka(l);
      el = l[0];
    }
    if (!el) return { ile: 0, takie: [] };
    if (s && (el === s || zawiera(s, el))) return { ile: 1, to_samo: true };
    R.c = el;
    const taka = s ? podobne(s) : () => false;
    let karta = null;  // cel jest rzeczą z tej samej listy albo tablicy
    for (let k = el, i = 0; k && k !== document.body && i < 8 && !karta; k = rodzic(k), i++)
      if (!(s && zawiera(k, s)) && (przeciagalny(k) || taka(k))) karta = k;
    // Kolumnę też nieraz da się przeciągać; upuszczenie „na nią” znaczy wtedy: do jej listy.
    if (karta && s && !a.gdzie && !taka(karta) && (pole_r(prostokat(karta)) > 4 * pole_r(prostokat(s)) ||
      qs(karta, "*").some((x) => przeciagalny(x) || taka(x)))) karta = null;
    const wys = (e) => { if (punkt(e).zaslonieto) e.scrollIntoView({ block: "center", inline: "center" }); };
    const wzdluz = (e, ile) => { const r = prostokat(e);
      return wiersze(e) ? { x: r.left + r.width / 2, y: r.top + r.height * ile } : { x: r.left + r.width * ile, y: r.top + r.height / 2 }; };
    const srodki = (e) => { const r = prostokat(e); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; };
    let punkty, gdzie = a.gdzie || "", stoi = false;
    const podpis = { nazwa: czysc(nazwa(el) || tekst(el)).slice(0, 80), rola: rola(el),
      klasy: [el, rodzic(el)].map((x) => x ? (x.getAttribute("class") || "") + " " + (x.id || "") : "").join(" ").slice(0, 200) };
    if (karta && !a.srodkiem) {
      R.c = karta;
      const rel = wzgledem(s, karta);
      let nad = karta, ile = gdzie === "przed" ? .15 : gdzie === "za" ? .85 : .5;
      // Listy, które układają się w trakcie, wstawiają rzecz po tej stronie, z której nadjeżdża. Żeby stanęła przed
      // celem, gdy jedzie z góry, trzeba więc wjechać na sąsiada przed celem.
      if (rel === "przed" && gdzie === "przed") { nad = karta.previousElementSibling; ile = .85; }
      if (rel === "za" && gdzie === "za") { nad = karta.nextElementSibling; ile = .15; }
      if (nad === s || !nad) { stoi = true; nad = karta; }
      wys(nad);
      punkty = [wzdluz(nad, ile)];
    } else if (gdzie) {
      wys(el);
      punkty = [wzdluz(el, gdzie === "przed" ? .15 : .85)];
    } else {
      let k = el;  // nagłówek kolumny: upuszcza się w kolumnie pod nim
      for (let p = rodzic(k); p && p !== document.body && !(s && zawiera(p, s)) && qs(p, "*").filter(podobne(el)).length <= 1;
        p = rodzic(k)) k = p;
      const rzeczy = qs(k, "*").filter((x) => x !== el && widoczny(x) && !zawiera(x, el) && (przeciagalny(x) || taka(x)));
      const puste = qs(k, "*").filter((x) => widoczny(x) && !czysc(surowy(x)) && !zawiera(el, x) && x.getBoundingClientRect().height >= 10 &&
        x.getBoundingClientRect().width > prostokat(k).width / 2).sort((x, y) => pole_r(prostokat(y)) - pole_r(prostokat(x)))[0];
      const na = rzeczy[rzeczy.length - 1] || puste || el;
      wys(na);
      const r = prostokat(na), w = prostokat(k);
      punkty = na === el ? [srodki(el)] : rzeczy.length ? [wzdluz(na, .85), { x: r.left + r.width / 2, y: Math.min(r.bottom + 8, w.bottom - 4) }]
        : [srodki(na)];
      punkty.push(srodki(k), srodki(el));
    }
    punkty = punkty.filter((q) => q.x >= 0 && q.y >= 0 && q.x < innerWidth && q.y < innerHeight);
    const od = R.za && R.za.isConnected ? chwyt(R.za) : null;
    return Object.assign(podpis, { ile: 1, punkty, stoi, wylaczony: info(el).wylaczony, wysyla: wysyla(el),
      od: od && !od.zaslonieto ? od : null, relacja: wzgledem(s, R.c), blisko: !!s && obok_siebie(s, R.c) });
  }
  if (op === "ruch_lap") {
    // Nasłuch na początek przeciągania przeglądarki. Dane, które strona dołącza, da się czytać tylko w trakcie zdarzenia.
    const st = Object.assign(R, { start: null, d: null, nad: null, zakaz: false });
    const okna = [window]; for (const w of w_srodku.values()) if (w.defaultView) okna.push(w.defaultView);
    const sel = getSelection(); if (sel) sel.removeAllRanges();  // zaznaczony tekst przeciągnąłby się zamiast rzeczy
    const zlap = (e) => {
      if (st.d) return;
      if (e.defaultPrevented) { st.zakaz = true; return; }
      const d = paczka(e.dataTransfer.effectAllowed);
      for (const t of e.dataTransfer.types) if (t !== "Files") try { d.setData(t, e.dataTransfer.getData(t)); } catch (x) {}
      e.preventDefault();
      const zrodlo = e.composedPath()[0];
      Object.assign(st, { d, start: zrodlo.nodeType === 1 ? zrodlo : zrodlo.parentElement });
      const cicho = (z) => { z.stopImmediatePropagation(); z.preventDefault(); };
      st.cicho = [];
      for (const o of okna) for (const n of ["mouseup", "pointerup", "click"]) {
        o.addEventListener(n, cicho, true); st.cicho.push(() => o.removeEventListener(n, cicho, true));
      }
    };
    const przed = (e) => { for (const n of ["stopPropagation", "stopImmediatePropagation"]) {
      const byl = e[n]; e[n] = function () { byl.call(e); queueMicrotask(() => zlap(e)); }; } };
    st.posprzataj = [];
    for (const o of okna) {
      o.addEventListener("dragstart", przed, true); o.addEventListener("dragstart", zlap);
      st.posprzataj.push(() => { o.removeEventListener("dragstart", przed, true); o.removeEventListener("dragstart", zlap); });
    }
    return true;
  }
  const zdarzenie = (co, el, x, y, d, zwiazany) => {
    let px = x, py = y;
    const ramki = []; for (let f = ramka_wokol(el); f; f = ramka_wokol(f)) ramki.unshift(f);
    for (const f of ramki) { const p = poczatek_ramki(f); px = (px - p.x) / p.skala; py = (py - p.y) / p.skala; }
    const o = el.ownerDocument.defaultView;
    const e = new o.DragEvent(co, { bubbles: true, cancelable: co !== "dragend" && co !== "dragleave", composed: true,
      dataTransfer: d, clientX: px, clientY: py, screenX: o.screenX + px, screenY: o.screenY + py, view: o, buttons: 1,
      relatedTarget: zwiazany || null });
    return !el.dispatchEvent(e);
  };
  const nad = (x, y, d) => {
    const el = w_punkcie(x, y) || document.body, byl = R.nad;
    if (el !== byl) {
      zdarzenie("dragenter", el, x, y, d, byl);
      if (byl && byl.isConnected) zdarzenie("dragleave", byl, x, y, d, el);
      R.nad = el;
    }
    d.dropEffect = ["move", "link"].includes(d.effectAllowed) ? d.effectAllowed : /ove/.test(d.effectAllowed) ? "move" : "copy";
    const przyjal = zdarzenie("dragover", el, x, y, d);
    return przyjal && d.dropEffect !== "none";
  };
  if (op === "ruch_stan") return { przejete: !!R.d, zakaz: !!R.zakaz };
  if (op === "ruch_nad") {
    if (R.start && R.start.isConnected) zdarzenie("drag", R.start, a.x, a.y, R.d);
    const przyjmuje = nad(a.x, a.y, R.d);
    return { przyjmuje, relacja: wzgledem(R.s, R.c), blisko: !!R.s && !!R.c && obok_siebie(R.s, R.c) };
  }
  const koniec = (x, y, upusc) => {
    const el = R.nad && R.nad.isConnected ? R.nad : w_punkcie(x, y) || document.body, d = R.d;
    if (upusc) zdarzenie("drop", el, x, y, d);
    else if (R.nad) zdarzenie("dragleave", el, x, y, d);
    if (!upusc) d.dropEffect = "none";
    if (R.start) zdarzenie("dragend", R.start, x, y, d);
  };
  if (op === "ruch_upusc") { koniec(a.x, a.y, a.tak); return true; }
  if (op === "ruch_pole") {
    const w = document.createElement("input"); w.type = "file"; w.multiple = true; R.pole = w; return w;
  }
  if (op === "ruch_plik") {
    if (!R.pole || !R.pole.files.length) return null;
    if (!R.d) { R.d = paczka("all"); for (const f of R.pole.files) R.d.items.add(f); R.nad = null; }
    return { przyjmuje: nad(a.x, a.y, R.d) };
  }
  if (op === "ruch_po") {
    for (const f of [...(R.posprzataj || []), ...(R.cicho || [])]) f();
    R.posprzataj = R.cicho = R.d = R.pole = null;
    let s = R.s, c = R.c;
    const inny = s && s.isConnected && R.slowo && czysc(tekst(s)) !== R.slowo;
    if (s && (!s.isConnected || inny)) {  // strona narysowała listę od nowa albo zamieniła treść miejsc
      const taki = R.zbite ? qs(document, s.tagName).filter((x) => zbite(x) === R.zbite && widoczny(x)) : [];
      let l = taki.filter((x) => !taki.some((y) => y !== x && zawiera(x, y)));
      if (!l.length) l = po_tekscie(a.tekst || "");
      s = l.length === 1 ? cala_rzecz(l[0]) : inny ? s : null;
      if (c && !c.isConnected) c = null;
    }
    return s ? { jest: true, przed: R.przed, po: polozenie(s), relacja: wzgledem(s, c), suwak: rola(s) === "slider" ? suwak(s) : null,
      zmiana: tresc_strony() !== R.strona } :
      { jest: false, przed: R.przed };
  }
  if (op === "ruch_fokus") { const e = R.za || R.s; if (e) e.focus(); return !!e; }
"""
