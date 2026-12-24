// Łapka Kamila na ekranie „Nowa karta”: dłoń wycięta ze znaku OpenKamil i długie, miękkie ramię, które wyłania się z tła.
// Kolor bierzemy z CSS (--lapka, odrobinę jaśniejszy/ciemniejszy od tła), więc łapka jest spokojna, nie krzyczy.
// Rysujemy w SVG, bez obrazków z zewnątrz.
// Dwa układy: „znak” (domyślny: duża łapka ze znaku wychyla się z lewego dolnego rogu) i „dol” (długie ramię wyrasta
// z lewego dolnego rogu i sięga do pola wyszukiwania).
'use strict';

(() => {
  // Znak OpenKamil, współrzędne viewBox 124 129.5 734 734.
  const ZNAK = 'M 452.4 137.9 C 451 138.1, 448.5 138.3, 446.8 138.3 C 438.6 138.4, 422.3 142.1, 411.9 146.2 C 350.1 170.4, 317.8 237.9, 338.2 300.5 C 342.3 313.3, 347.9 325.2, 367.8 362.8 C 409.2 441.3, 418.9 473.3, 402.8 478.1 C 395.4 480.3, 385.4 469.8, 370.6 444.6 C 368.2 440.5, 365.7 436.3, 365 435.2 C 364.3 434.1, 363 431.8, 362.1 430 C 355.6 417, 336.1 385.8, 328.3 375.7 C 287.6 323.6, 233.4 309.5, 183.5 337.9 C 134.9 365.6, 112.4 424.7, 131.8 473.7 C 150.1 520.1, 193.8 543.9, 249.8 538.3 C 261.1 537.1, 275.1 535.6, 282.1 534.7 C 285.4 534.3, 291 533.7, 294.7 533.3 C 298.3 533, 302 532.6, 303 532.5 C 333.5 528.8, 362.3 532.9, 371.6 542.3 C 385.5 556, 369.3 574.3, 329.5 589.6 C 327.6 590.3, 322.4 592.4, 318 594.1 C 313.6 595.8, 305.3 599, 299.6 601.1 C 290.4 604.5, 274.3 610.7, 258.2 617.1 C 210.9 635.8, 180.6 659.6, 162 692.5 C 130.7 748, 147.1 811.3, 200.4 840.6 C 242.1 863.5, 293.9 852.2, 333.3 811.5 C 353 791.3, 371.9 757.6, 385.5 718.5 C 386.6 715.3, 389.2 708.1, 391.2 702.4 C 393.2 696.7, 396.4 687.3, 398.3 681.6 C 414.9 632.6, 427.7 612.8, 443.1 612.8 C 453.6 612.8, 462.2 621, 474.8 643.2 C 477 647, 479.5 651.3, 480.3 652.7 C 482.7 656.6, 509.5 705.2, 511.8 709.7 C 512.4 710.9, 514.2 714.2, 515.7 716.9 C 517.3 719.6, 520.7 725.7, 523.3 730.3 C 537.8 756.1, 558.2 785.7, 570.6 798.9 C 572.4 800.9, 575.5 804.2, 577.5 806.3 C 604.1 835.6, 643.7 854.6, 680.1 855.5 C 754.8 857.6, 814.3 787.3, 798.6 715.5 C 790.2 677.1, 761.6 646.5, 719.5 630.8 C 709.1 627, 688.4 621.3, 661.5 615 C 546.8 588.2, 509.9 571.9, 513.9 550 C 515.2 543.2, 521.6 536.7, 534.1 529.8 C 539.8 526.7, 590.7 501.9, 604.9 495.4 C 607.6 494.1, 611.6 492.2, 613.7 491.2 C 666.7 464.7, 711.9 452.2, 751.2 453.3 C 807.6 454.9, 833.6 447.4, 840 427.5 C 844 415.3, 836.3 401.8, 824 399.5 C 816.4 398.1, 810.2 399.4, 791.7 406.3 C 771.9 413.7, 766.4 414.6, 762.8 411 C 755.2 403.5, 770.6 393.4, 800.6 386.2 C 836.4 377.6, 843.5 375.2, 850.3 369.7 C 862.2 360.1, 860 340.5, 846.2 333.2 C 833.5 326.6, 820 330.2, 785.7 349.6 C 761.1 363.4, 753.7 365.6, 750.9 360 C 748.1 354.6, 753.8 349.6, 778.5 336 C 821.2 312.5, 827 308.3, 829.5 298.4 C 834.7 278.6, 813.5 263.2, 794.2 272.9 C 787.6 276.3, 776.3 285.6, 762.5 299 C 736.1 324.8, 731.4 328.3, 727.1 324.9 C 722 320.9, 726.3 314.4, 751.4 289.1 C 769.9 270.4, 774.3 265.2, 777.1 259 C 786.4 238.4, 761.1 218.3, 741.5 230.9 C 733.2 236.3, 724.3 249.1, 701.4 288.1 C 688.3 310.6, 683.3 316.5, 678.4 315.6 C 673.7 314.7, 673 311, 675.4 299.6 C 679.7 280, 679.4 269.5, 674.5 260.6 C 665.8 245, 645.3 242.3, 632.5 255 C 624.9 262.5, 622.9 273.3, 624.8 296.7 C 627.7 332.5, 614.6 364.7, 579.7 408.3 C 567.4 423.6, 553.6 437.7, 535.7 453.4 C 511.5 474.5, 495.3 482.3, 485.4 477.4 C 474.4 472.1, 477 453.6, 492.8 424.4 C 502.6 406.4, 504.1 403.8, 523.9 371.2 C 554 321.8, 562.9 303.9, 568.5 281.3 C 578.9 240, 568 195.3, 541.4 169.6 C 527.7 156.4, 509 146.5, 489.2 141.8 C 476.7 138.8, 459.3 137, 452.4 137.9';
  // Nadgarstek w układzie znaku: środek, szerokość i kierunek „do palców”; obszar dłoni z kciukiem.
  const NADGARSTEK = { x: 603, y: 439, szer: 100, kier: Math.atan2(-0.6, 0.8) };
  const DLON = 'M 562 386 L 594 300 L 612 196 L 884 196 L 884 524 L 652 524 L 644 494 Z';
  const NS = 'http://www.w3.org/2000/svg';

  function el(nazwa, atr = {}, rodzic) {
    const e = document.createElementNS(NS, nazwa);
    for (const [k, v] of Object.entries(atr)) e.setAttribute(k, v);
    if (rodzic) rodzic.appendChild(e);
    return e;
  }

  function bezier(p, t) {
    const [a, b, c, d] = p;
    const m = 1 - t;
    const x = m * m * m * a[0] + 3 * m * m * t * b[0] + 3 * m * t * t * c[0] + t * t * t * d[0];
    const y = m * m * m * a[1] + 3 * m * m * t * b[1] + 3 * m * t * t * c[1] + t * t * t * d[1];
    const dx = 3 * m * m * (b[0] - a[0]) + 6 * m * t * (c[0] - b[0]) + 3 * t * t * (d[0] - c[0]);
    const dy = 3 * m * m * (b[1] - a[1]) + 6 * m * t * (c[1] - b[1]) + 3 * t * t * (d[1] - c[1]);
    return { x, y, kat: Math.atan2(dy, dx) };
  }

  /** Obrys ramienia wzdłuż krzywej do u=koniec, szerokość szer(u). */
  function ramie(p, szer, koniec, n = 120) {
    const lewa = [];
    const prawa = [];
    for (let i = 0; i <= n; i++) {
      const u = (i / n) * koniec;
      const q = bezier(p, u);
      const w = szer(u) / 2;
      const nx = -Math.sin(q.kat);
      const ny = Math.cos(q.kat);
      lewa.push([q.x + nx * w, q.y + ny * w]);
      prawa.push([q.x - nx * w, q.y - ny * w]);
    }
    const f = (pt) => `${pt[0].toFixed(1)} ${pt[1].toFixed(1)}`;
    const w0 = szer(0) / 2;
    let d = `M ${f(lewa[0])} ${lewa.slice(1).map((pt) => `L ${f(pt)}`).join(' ')}`;
    d += ` ${prawa.reverse().map((pt) => `L ${f(pt)}`).join(' ')}`;
    d += ` A ${w0} ${w0} 0 0 1 ${f(lewa[0])} Z`;
    return d;
  }

  function transformDloni(x, y, kat, szerN) {
    const s = szerN / NADGARSTEK.szer;
    const obrot = ((kat - NADGARSTEK.kier) * 180) / Math.PI;
    return `translate(${x.toFixed(1)} ${y.toFixed(1)}) rotate(${obrot.toFixed(2)}) scale(${s.toFixed(4)}) translate(${-NADGARSTEK.x} ${-NADGARSTEK.y})`;
  }

  /**
   * Krzywa ramienia dla układu i rozmiaru ekranu. `cel` to prostokąt pola wyszukiwania (współrzędne ekranu startowego):
   * łapka sięga do jego lewego brzegu.
   */
  function krzywa(W, H, cel) {
    const sz = Math.max(40, Math.min(62, Math.min(W, H) * 0.064)); // szerokość nadgarstka
    const kx = Math.max(sz * 1.8, cel.x - sz * 1.45);
    const ky = cel.y + cel.h * 0.62;
    return {
      sz,
      p: [[Math.max(sz, W * 0.07), H + sz * 2.2], [W * 0.015, H * 0.52], [kx - sz * 3.4, ky + sz * 0.9], [kx, ky]],
    };
  }

  /** Płynna zmiana liczby (rAF, ease-out); bez ruchu od razu do celu. */
  function animator(ustaw, start, ruch) {
    let teraz = start;
    let id = 0;
    const idz = (do_, ms) => {
      cancelAnimationFrame(id);
      if (!ruch) { teraz = do_; return ustaw(do_); }
      const od = teraz;
      const t0 = performance.now();
      const krok = (t) => {
        const x = Math.min(1, (t - t0) / ms);
        teraz = od + (do_ - od) * (1 - Math.pow(1 - x, 3));
        ustaw(teraz);
        if (x < 1) id = requestAnimationFrame(krok);
      };
      id = requestAnimationFrame(krok);
    };
    return { idz, ustaw: (v) => { teraz = v; ustaw(v); }, stop: () => cancelAnimationFrame(id) };
  }

  /**
   * Układ „znak”: duża łapka ze znaku OpenKamil wychyla się z lewego dolnego rogu, palcami w stronę pola wyszukiwania.
   * Wejście: wysuwa się zza rogu; przy kliknięciu w pole wychyla się odrobinę dalej.
   */
  function rysujZnak(svg, W, H, cel, ruch) {
    const R = Math.max(360, Math.min(H * 0.95, W * 0.62));
    const s = R / 734;
    // Środek znaku przy lewym dolnym rogu; obrót tak, żeby palce (w znaku: w prawo do góry) celowały w lewy koniec pola.
    const cx = Math.min(W * 0.04, cel.x - R * 0.3) - R * 0.07;
    const cy = H + R * 0.06;
    const kat = Math.atan2(cel.y + cel.h / 2 - cy, cel.x - cx) * 180 / Math.PI + 37;
    const g = el('g', { class: 'reka reka-znak' }, svg);
    const ruchG = el('g', {}, g);
    const dlon = el('g', { class: 'dlon' }, ruchG);
    el('path', { d: ZNAK, transform: `rotate(${kat.toFixed(1)}) scale(${s.toFixed(4)}) translate(-491 -496.5)` }, dlon);
    dlon.style.transformOrigin = '0px 0px';
    const kier = Math.atan2(cel.y - cy, cel.x - cx);
    const a = animator((v) => {
      const d = (v - 1) * R * 0.9;
      ruchG.setAttribute('transform', `translate(${(cx + Math.cos(kier) * d).toFixed(1)} ${(cy + Math.sin(kier) * d).toFixed(1)})`);
    }, 1, ruch);
    a.ustaw(1);
    return {
      wejdz: (ms = 1100) => { a.ustaw(0.72); a.idz(1, ms); },
      siegnij: (ile = 1, ms = 520) => a.idz(ile, ms),
      stop: a.stop,
    };
  }

  /**
   * Rysuje tło ekranu startowego w `svg`: ramię z dłonią w kolorze --lapka. Ramię zaczyna się przezroczyste (wyłania się z tła)
   * i nabiera koloru w stronę dłoni.
   * Zwraca `{ wejdz, siegnij(ile), stop }`: ile 1 = spoczynek, >1 = ramię wyciąga się dalej (np. przy kliknięciu w pole).
   */
  function rysuj(svg, { wariant = 'znak', cel, ruch = true } = {}) {
    const W = svg.clientWidth || 1;
    const H = svg.clientHeight || 1;
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.replaceChildren();
    const defs = el('defs', {}, svg);
    if (wariant === 'znak') return rysujZnak(svg, W, H, cel, ruch);
    const klip = el('clipPath', { id: 'lapka-dlon' }, defs);
    el('path', { d: DLON }, klip);

    // Ramię i dłoń. Ramię wyciąga się (koniec > 1) wzdłuż tej samej krzywej, dłoń jedzie razem z nim.
    const { p, sz } = krzywa(W, H, cel);
    const srodekRamienia = bezier(p, 0.55);
    const grad = el('linearGradient', {
      id: 'lapka-ramie', gradientUnits: 'userSpaceOnUse',
      x1: p[0][0], y1: p[0][1], x2: srodekRamienia.x, y2: srodekRamienia.y,
    }, defs);
    el('stop', { offset: '0', class: 'reka-start' }, grad);
    el('stop', { offset: '1', class: 'reka-pelna' }, grad);
    const szer = (u) => sz * (1.08 - 0.08 * Math.min(u, 1));
    const reka = el('g', { class: `reka reka-${wariant}` }, svg);
    const sciezka = el('path', { class: 'reka-cialo', style: 'fill: url(#lapka-ramie)' }, reka);
    const dlonG = el('g', {}, reka);
    const dlon = el('g', { class: 'dlon' }, dlonG);
    el('path', { d: ZNAK, 'clip-path': 'url(#lapka-dlon)' }, dlon);
    // Punkt obrotu dłoni (nadgarstek) dla delikatnego ruchu palców w CSS.
    dlon.style.transformOrigin = `${NADGARSTEK.x}px ${NADGARSTEK.y}px`;

    // Ramię wchodzi odrobinę pod dłoń, żeby na nadgarstku nie było szwu.
    const a = animator((koniec) => {
      sciezka.setAttribute('d', ramie(p, szer, koniec + 0.012));
      const k = bezier(p, koniec);
      dlonG.setAttribute('transform', transformDloni(k.x, k.y, k.kat, szer(koniec)));
    }, 1, ruch);
    a.ustaw(1);
    return {
      /** Wejście: ramię wysuwa się zza krawędzi. */
      wejdz: (ms = 1100) => { a.ustaw(0.35); a.idz(1, ms); },
      siegnij: (ile = 1, ms = 520) => a.idz(ile, ms),
      stop: a.stop,
    };
  }

  /** Mała ikona znaku jako tekst SVG (karta „Nowa karta”, przycisk zmiany łapki). */
  const ikonaZnaku = (kolor = 'currentColor') =>
    `<svg viewBox="124 129.5 734 734" aria-hidden="true" style="fill:${kolor};stroke:none"><path d="${ZNAK}"/></svg>`;

  window.Lapka = { rysuj, ikonaZnaku };
})();
