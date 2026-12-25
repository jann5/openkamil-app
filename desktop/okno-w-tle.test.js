'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { EventEmitter } = require('node:events');
const oknoWTle = require('./okno-w-tle');

class Okno extends EventEmitter {
  constructor(opcje = {}) {
    super();
    Object.assign(this, { opcje, widoczne: false, zniszczone: false, miejsce: { x: 0, y: 0, width: 0, height: 0 }, krycie: 1 });
    const children = [];
    this.contentView = {
      children,
      addChildView(v, i = children.length) {
        if (children.includes(v)) children.splice(children.indexOf(v), 1);
        children.splice(i, 0, v);
      },
      removeChildView: (v) => children.includes(v) && children.splice(children.indexOf(v), 1),
    };
    Okno.wszystkie.push(this);
  }
  isDestroyed() { return this.zniszczone; }
  isVisible() { return this.widoczne; }
  showInactive() { this.widoczne = true; }
  hide() { this.widoczne = false; }
  setIgnoreMouseEvents(v) { this.bezMyszy = v; }
  setOpacity(v) { this.krycie = v; }
  setBounds(b) { this.miejsce = b; }
  getBounds() { return this.miejsce; }
  getNormalBounds() { return { x: 5, y: 7, width: 1000, height: 700 }; }
}
Okno.wszystkie = [];

function przygotuj(potrzebne = true) {
  Okno.wszystkie = [];
  const okno = new Okno();
  const pasek = { nazwa: 'pasek' };
  okno.contentView.addChildView(pasek);
  const stan = { widac: false, konczymy: false };
  const g = oknoWTle.utworz({ BaseWindow: Okno, okno: () => okno, widac: () => stan.widac, rozmiar: () => [980, 660], konczymy: () => stan.konczymy, potrzebne });
  return { okno, pasek, stan, g, tlo: () => Okno.wszystkie[1] };
}

test('schowana przeglądarka: karta jest w otwartym, niewidocznym oknie, którego nie da się dotknąć', () => {
  const { okno, pasek, g, tlo } = przygotuj();
  const karta = {};
  g.osadz(karta);
  assert.deepStrictEqual(okno.contentView.children, [pasek]);
  assert.deepStrictEqual(tlo().contentView.children, [karta]);
  assert.strictEqual(tlo().widoczne, true);
  assert.strictEqual(tlo().krycie, 0);
  assert.strictEqual(tlo().bezMyszy, true);
  assert.strictEqual(tlo().opcje.focusable, false);
  assert.strictEqual(tlo().opcje.skipTaskbar, true);
  assert.deepStrictEqual(tlo().miejsce, { x: 5, y: 7, width: 980, height: 660 });
});

test('otwarcie i schowanie przeglądarki: karty idą za nią, pod pasek, w tej samej kolejności', () => {
  const { okno, pasek, stan, g, tlo } = przygotuj();
  const [a, b] = [{ n: 'a' }, { n: 'b' }];
  g.osadz(a);
  g.osadz(b, 0);
  stan.widac = true;
  g.przenies([b, a]);
  assert.deepStrictEqual(okno.contentView.children, [b, a, pasek]);
  assert.strictEqual(tlo().widoczne, false, 'puste okno w tle znika');
  stan.widac = false;
  g.przenies([b, a]);
  assert.deepStrictEqual(okno.contentView.children, [pasek]);
  assert.deepStrictEqual(tlo().contentView.children, [b, a]);
  assert.strictEqual(tlo().widoczne, true);
});

test('karta spoza okna (inna karta jest na wierzchu) nie wraca do niego przy otwarciu', () => {
  const { okno, pasek, stan, g } = przygotuj();
  const [a, odlozona] = [{}, {}];
  g.osadz(odlozona);
  g.wyjmij(odlozona);
  g.osadz(a);
  stan.widac = true;
  g.przenies([odlozona, a]);
  assert.deepStrictEqual(okno.contentView.children, [a, pasek]);
});

test('okna w tle nie zamyka nic poza końcem pracy aplikacji', () => {
  const { stan, g, tlo } = przygotuj();
  g.osadz({});
  let wstrzymane = 0;
  tlo().emit('close', { preventDefault: () => wstrzymane++ });
  assert.strictEqual(wstrzymane, 1);
  stan.konczymy = true;
  tlo().emit('close', { preventDefault: () => wstrzymane++ });
  assert.strictEqual(wstrzymane, 1);
});

test('na Macu karta zostaje w oknie przeglądarki, dodatkowe okno nie powstaje', () => {
  const { okno, pasek, g } = przygotuj(false);
  const karta = {};
  g.osadz(karta);
  g.przenies([karta]);
  assert.deepStrictEqual(okno.contentView.children, [pasek, karta]);
  assert.strictEqual(Okno.wszystkie.length, 1);
});
