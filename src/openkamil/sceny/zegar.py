"""Czas strony, którą nagrywamy. Skrypt wchodzi przed kodem strony i zastępuje jej zegar.

Animacja strony idzie zwykle za zegarem komputera, więc wolna klatka to zgubiony ruch. Tutaj strona dostaje czas z
numeru klatki: requestAnimationFrame, performance.now, Date, setTimeout, animacje CSS i Web Animations przesuwają się
dokładnie o jedną klatkę, niezależnie od tego, ile trwało jej narysowanie. Math.random daje stałe wyniki, żeby ta sama
klatka wyglądała tak samo w podglądzie i w filmie.
"""

SKRYPT = r"""(() => {
  if (window.__zegar || location.pathname === '/__ramka') return; // ramka wokół sceny idzie prawdziwym czasem
  const czekaj = window.setTimeout.bind(window);
  const usun = window.clearTimeout.bind(window), teraz0 = performance.now.bind(performance), D = Date;
  const raf0 = window.requestAnimationFrame.bind(window);
  const start = Date.UTC(2026, 0, 1, 12);
  let t = 0, nr = 0, ladowanie = true, wToku = 0, bylKrok = false;
  let klatki = new Map(), zegary = new Map();
  const zglos = (e) => { try { reportError(e); } catch { console.error(e); } };

  // --- zegary
  performance.now = () => t;
  window.Date = class extends D {
    constructor(...a) { if (a.length) super(...a); else super(start + t); }
    static now() { return start + t; }
  };
  window.requestAnimationFrame = (f) => { klatki.set(++nr, f); return nr; };
  window.cancelAnimationFrame = (n) => { klatki.delete(n); };
  const zegar = (co, ms, co_ile, a) => {
    const f = typeof co === 'function' ? co : () => (0, eval)(String(co));
    ms = Math.max(0, Number(ms) || 0);
    const n = ++nr;
    // Biblioteki doczytują pliki krótkimi odstępami: dopóki strona się wczytuje, takie zegary idą naprawdę.
    if (ladowanie && !co_ile && ms <= 50) {
      zegary.set(n, { prawdziwy: czekaj(() => { zegary.delete(n); f(...a); }, ms) });
    } else zegary.set(n, { f, a, kiedy: t + ms, co_ile: co_ile ? Math.max(1, ms) : 0 });
    return n;
  };
  window.setTimeout = (f, ms, ...a) => zegar(f, ms, false, a);
  window.setInterval = (f, ms, ...a) => zegar(f, ms, true, a);
  window.clearTimeout = window.clearInterval = (n) => {
    const z = zegary.get(n);
    if (z?.prawdziwy) usun(z.prawdziwy);
    zegary.delete(n);
  };
  let ziarno = 0x9e3779b9;
  Math.random = () => {
    ziarno = (ziarno + 0x6d2b79f5) | 0;
    let x = Math.imul(ziarno ^ (ziarno >>> 15), 1 | ziarno);
    x = (x + Math.imul(x ^ (x >>> 7), 61 | x)) ^ x;
    return ((x ^ (x >>> 14)) >>> 0) / 4294967296;
  };

  // --- napisy: co i gdzie widać, żeby program mógł zmierzyć, czy da się to przeczytać
  const zrodla = [], pisma = new WeakMap();
  let mierz = true, klatkaNr = -1;
  const C = CanvasRenderingContext2D.prototype;
  const kartka = (c) => {
    let z = pisma.get(c.canvas);
    if (!z) pisma.set(c.canvas, (z = { nr: -1, t: [] }));
    if (z.nr !== klatkaNr) Object.assign(z, { nr: klatkaNr, t: [] }); // nowa klatka zaczyna się od czystej kartki
    return z.t;
  };
  for (const n of ['clearRect', 'fillRect', 'drawImage', 'putImageData']) {
    const f = C[n];
    C[n] = function (...a) { if (mierz) kartka(this); return f.apply(this, a); };
  }
  for (const n of ['fillText', 'strokeText']) {
    const f = C[n];
    C[n] = function (tekst, x, y, ...r) {
      const l = mierz && this.canvas.isConnected ? kartka(this) : null;
      if (l && l.length < 600 && String(tekst).trim()) {
        const m = this.measureText(tekst), p = this.getTransform(), k = Number(/([\d.]+)px/.exec(this.font)?.[1]) || 10;
        const xs = [x - m.actualBoundingBoxLeft, x + m.actualBoundingBoxRight], ys = [y - m.actualBoundingBoxAscent, y + m.actualBoundingBoxDescent];
        const q = xs.flatMap((a) => ys.map((b) => [p.a * a + p.c * b + p.e, p.b * a + p.d * b + p.f]));
        const a = Math.min(...q.map((v) => v[0])), b = Math.min(...q.map((v) => v[1]));
        const styl = this[n === 'fillText' ? 'fillStyle' : 'strokeStyle'], prz = typeof styl === 'string' && /^rgba\(.*,\s*([\d.]+)\)$/.exec(styl);
        const o = { t: String(tekst), x: a, y: b, s: Math.max(...q.map((v) => v[0])) - a, w: Math.max(...q.map((v) => v[1])) - b, r: k * Math.hypot(p.c, p.d), k: this.globalAlpha * (prz ? Number(prz[1]) : 1) };
        if (!l.some((d) => d.t === o.t && Math.abs(d.x - o.x) + Math.abs(d.y - o.y) < o.r / 2)) l.push(o); // cień i obrys to ten sam napis
      }
      return f.call(this, tekst, x, y, ...r);
    };
  }
  const wszystkoKlikalne = new CSSStyleSheet();
  wszystkoKlikalne.replaceSync('*{pointer-events:auto!important}');
  const krycie = (e) => {
    let k = 1;
    for (let x = e; x; x = x.parentElement) {
      const s = getComputedStyle(x);
      if (s.display === 'none' || (x === e && s.visibility !== 'visible')) return 0;
      k *= Number(s.opacity);
      if (k < 0.05) return 0;
    }
    return k;
  };
  const pelne = (e) => {
    if (e instanceof HTMLImageElement || e instanceof HTMLVideoElement) return krycie(e) > 0.8;
    const m = /^rgba?\(([^)]+)\)$/.exec(getComputedStyle(e).backgroundColor)?.[1].split(',');
    return Boolean(m) && (m.length < 4 || Number(m[3]) > 0.8) && krycie(e) > 0.8;
  };
  const opis = () => {
    const wynik = [], zakres = document.createRange();
    const it = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, wszystkoKlikalne];
    try {
      for (let n; wynik.length < 400 && (n = it.nextNode());) {
        const e = n.parentElement;
        if (!n.data.trim() || !e || /^(SCRIPT|STYLE|TITLE|NOSCRIPT|TEMPLATE|DESC)$/i.test(e.tagName)) continue;
        const k = krycie(e);
        if (k < 0.1) continue;
        zakres.selectNodeContents(n);
        const st = getComputedStyle(e), m = e instanceof SVGElement ? e.getScreenCTM?.() : null;
        const skala = m ? Math.hypot(m.c, m.d) : e.offsetHeight ? e.getBoundingClientRect().height / e.offsetHeight : 1;
        const kolor = /^rgba\(.*,\s*([\d.]+)\)$/.exec(st.color)?.[1]; // np. sam obrys albo litery z tła
        // Wiersze osobno: długi akapit to kilka prostokątów.
        const rzedy = [];
        for (const p of zakres.getClientRects()) {
          const o = rzedy.find((q) => Math.abs(q.y - p.y) < p.height / 2);
          if (!o) rzedy.push({ x: p.x, y: p.y, p: p.right, d: p.bottom }); else { o.x = Math.min(o.x, p.x); o.p = Math.max(o.p, p.right); }
        }
        if (!rzedy.length) continue;
        const x = Math.min(...rzedy.map((q) => q.x)), y = rzedy[0].y, p = Math.max(...rzedy.map((q) => q.p)), d = rzedy.at(-1).d;
        if (p <= 0 || d <= 0 || x >= innerWidth || y >= innerHeight) continue;
        let widac = 0, zakryte = 0, sprawdzone = 0;
        for (const r of rzedy.slice(0, 3)) for (const u of [0.1, 0.5, 0.9]) {
          const px = r.x + (r.p - r.x) * u, py = (r.y + r.d) / 2;
          if (px < 0 || py < 0 || px >= innerWidth || py >= innerHeight) continue;
          sprawdzone++;
          const stos = document.elementsFromPoint(px, py), i = stos.findIndex((q) => q === e || e.contains(q));
          if (i < 0) continue; // ucięte maską albo przycięte
          widac++;
          if (stos.slice(0, i).some((q) => !q.contains(e) && pelne(q))) zakryte++;
        }
        if (!widac) continue;
        wynik.push({ t: n.data.replace(/\s+/g, ' ').trim(), x, y, s: p - x, w: d - y, r: parseFloat(st.fontSize) * skala, c: zakryte / sprawdzone, k: k * (kolor === '0' && !/text/.test(st.webkitBackgroundClip) && !parseFloat(st.webkitTextStrokeWidth) ? 0 : 1), l: rzedy.length });
      }
    } finally {
      document.adoptedStyleSheets = document.adoptedStyleSheets.filter((x) => x !== wszystkoKlikalne);
    }
    for (const c of document.querySelectorAll('canvas')) {
      const z = pisma.get(c), k = z?.t.length ? krycie(c) : 0;
      if (!k) continue;
      const p = c.getBoundingClientRect(), a = p.width / c.width, b = p.height / c.height;
      for (const o of z.t) {
        const w = { ...o, x: p.x + o.x * a, y: p.y + o.y * b, s: o.s * a, w: o.w * b, r: o.r * b, k: o.k * k, c: 0 };
        if (w.x < innerWidth && w.y < innerHeight && w.x + w.s > 0 && w.y + w.w > 0) wynik.push(w);
      }
    }
    for (const f of zrodla) try { wynik.push(...f().map((o) => ({ k: 1, c: 0, ...o }))); } catch (e) { console.warn(e); }
    return wynik.slice(0, 800);
  };

  // --- co się jeszcze wczytuje
  const fetch0 = window.fetch?.bind(window);
  const czekamNa = async (f) => { wToku++; try { return await f(); } finally { czekaj(() => wToku--, 0); } };
  if (fetch0) window.fetch = (...a) => czekamNa(() => fetch0(...a));
  for (const n of ['arrayBuffer', 'blob', 'json', 'text']) {
    const f = Response.prototype[n];
    Response.prototype[n] = function () { return czekamNa(() => f.call(this)); };
  }
  const send0 = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function (...a) {
    wToku++;
    this.addEventListener('loadend', () => czekaj(() => wToku--, 0), { once: true });
    return send0.apply(this, a);
  };
  const obraz = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'src');
  Object.defineProperty(HTMLImageElement.prototype, 'src', { ...obraz, set(v) {
    obraz.set.call(this, v);
    if (this.complete) return;
    wToku++;
    let raz = () => { raz = () => {}; czekaj(() => wToku--, 0); };
    this.addEventListener('load', () => raz(), { once: true });
    this.addEventListener('error', () => raz(), { once: true });
  } });

  // --- animacje CSS i Web Animations
  const animacje = new WeakMap();
  const przesunAnimacje = () => {
    for (const a of document.getAnimations()) {
      let s = animacje.get(a);
      if (!s) {
        if (a.playState !== 'running') continue;
        s = { od: t, baza: 0 };
        animacje.set(a, s);
        a.pause();
      }
      if (s.koniec) continue;
      const teraz = s.baza + (t - s.od) * (a.playbackRate || 1);
      const kres = a.effect?.getComputedTiming().endTime ?? Infinity;
      if (teraz >= kres || teraz < 0) { s.koniec = true; try { a.finish(); } catch { a.currentTime = teraz; } } else a.currentTime = teraz;
    }
  };

  // --- filmy i dźwięk na stronie: obraz z czasu klatki, bez dźwięku (ten dodaje narzędzie)
  const filmy = new WeakMap();
  const play0 = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () { filmy.set(this, { od: t, baza: this.currentTime }); return Promise.resolve(); };
  const pause0 = HTMLMediaElement.prototype.pause;
  HTMLMediaElement.prototype.pause = function () { filmy.delete(this); pause0.call(this); };
  const skocz = (v, gdzie) => new Promise((ok) => {
    // „seeked” mówi, że klip jest w tym miejscu, a obraz przychodzi chwilę później: czekamy na obraz.
    v.requestVideoFrameCallback?.(ok);
    v.addEventListener('seeked', () => czekaj(ok, v.requestVideoFrameCallback ? 400 : 0), { once: true });
    czekaj(ok, 3000);
    v.currentTime = gdzie;
  });
  const przesunFilmy = async () => {
    const czekam = [], nowe = [];
    for (const v of document.querySelectorAll('video')) {
      if (v.autoplay && !filmy.has(v) && !v.__byl) { v.__byl = true; v.autoplay = false; pause0.call(v); filmy.set(v, { od: t, baza: 0 }); }
      const s = filmy.get(v);
      if (!(v.duration > 0) || (!s && v.__kadr)) continue;
      let gdzie = s ? s.baza + (t - s.od) / 1000 * v.playbackRate : v.currentTime;
      gdzie = v.loop ? gdzie % v.duration : Math.min(gdzie, Math.max(0, v.duration - 0.001));
      if (v.__kadr && Math.abs(v.currentTime - gdzie) < 0.0005) continue;
      if (!v.__kadr) nowe.push([v, gdzie]);
      else czekam.push(skocz(v, gdzie));
      v.__kadr = true;
    }
    await Promise.all(czekam);
    // Pierwszy obraz klipu potrafi nie dojść do strony, a skok w to samo miejsce nic nie rysuje. Dlatego dwa razy,
    // o ułamek klatki obok: także klip, który jeszcze nie ruszył, ma być widoczny.
    for (const o of nowe.length ? [0.001, 0.002] : []) {
      await Promise.all(nowe.map(([v, gdzie]) => skocz(v, Math.min(gdzie + o, v.duration))));
      await new Promise((ok) => czekaj(ok, 60));
    }
    if (nowe.length) for (let i = 0; i < 3; i++) await new Promise((ok) => raf0(ok));
  };

  const gotowe = async (limit) => {
    const kres = teraz0() + limit;
    const zostalo = () => kres - teraz0();
    const zLimitem = (p) => Promise.race([p, new Promise((ok) => czekaj(() => ok('czas'), Math.max(0, zostalo())))]);
    let spokoj = 0;
    while (spokoj < 3 && zostalo() > 0) {
      await new Promise((ok) => czekaj(ok, 30));
      spokoj = wToku > 0 || document.readyState !== 'complete' ? 0 : spokoj + 1;
    }
    const uwagi = [];
    if (spokoj < 3) uwagi.push('strona nadal coś wczytuje');
    if (window.gotowe !== undefined) {
      const w = await zLimitem(Promise.resolve(typeof window.gotowe === 'function' ? window.gotowe() : window.gotowe));
      if (w === 'czas') uwagi.push('window.gotowe nie skończyło się na czas');
    }
    // Canvas nie czeka na krój: pierwsza klatka miałaby zastępczy. Te z zestawu są małe i lokalne, więc wczytujemy je od razu.
    const zestaw = new Set(['Inter', 'Space Grotesk', 'Fraunces', 'Bebas Neue', 'Caveat', 'JetBrains Mono', 'Great Vibes', 'Outfit', 'Unbounded']);
    await zLimitem(Promise.all([...document.fonts].filter((x) => zestaw.has(x.family.replace(/["']/g, ''))).map((x) => x.load().catch(() => {}))));
    await zLimitem(document.fonts.ready);
    await zLimitem(Promise.all([...document.images].map((x) => x.decode().catch(() => {}))));
    await zLimitem(Promise.all([...document.querySelectorAll('video')].map((v) => new Promise((ok) => {
      if (v.readyState >= 2 || v.error || !(v.currentSrc || v.src || v.querySelector('source'))) return ok();
      v.addEventListener('loadeddata', ok, { once: true });
      v.addEventListener('error', ok, { once: true });
      if (v.preload !== 'auto') v.preload = 'auto';
    }))));
    ladowanie = false;
    return uwagi;
  };

  // Jedna klatka: najpierw zegary, które do tej chwili minęły, potem requestAnimationFrame, klatka(t) i animacje.
  const krok = async (ms, numer, opisz) => {
    mierz = Boolean(opisz) || !bylKrok;
    klatkaNr = numer;
    if (bylKrok && ms < t) throw new Error('czas sceny nie może się cofnąć');
    bylKrok = true;
    for (let i = 0; i < 10000; i++) {
      let n = null, z = null;
      for (const [k, x] of zegary) if (x.f && x.kiedy <= ms && (!z || x.kiedy < z.kiedy)) { n = k; z = x; }
      if (!z) break;
      t = Math.max(t, z.kiedy);
      if (z.co_ile) z.kiedy += z.co_ile; else zegary.delete(n);
      try { z.f(...z.a); } catch (e) { zglos(e); }
    }
    t = ms;
    const teraz = klatki;
    klatki = new Map();
    for (const f of teraz.values()) try { f(t); } catch (e) { zglos(e); }
    if (typeof window.klatka === 'function') await window.klatka(t / 1000, numer);
    przesunAnimacje();
    await przesunFilmy();
  };
  Object.defineProperty(window, '__zegar', { value: Object.freeze({ gotowe, krok, opis, opisz: (f) => { zrodla.push(f); }, czekamNa, zCzasu: () => typeof window.klatka === 'function' }) });
})();
"""
