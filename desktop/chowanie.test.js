'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { EventEmitter } = require('node:events');
const { schowajOkno } = require('./chowanie');

function okno({ pelny = false, prosty = false } = {}) {
  const w = new EventEmitter();
  w.pelny = pelny;
  w.prosty = prosty;
  w.ukryte = 0;
  w.isDestroyed = () => false;
  w.isFullScreen = () => w.pelny;
  w.isSimpleFullScreen = () => w.prosty;
  w.setSimpleFullScreen = (v) => (w.prosty = v);
  w.setFullScreen = (v) => {
    w.ustawPelny = v;
  };
  w.hide = () => w.ukryte++;
  return w;
}

const czekaj = (ms) => new Promise((r) => setTimeout(r, ms));

test('zwykłe okno chowa się od razu', () => {
  const w = okno();
  schowajOkno(w);
  assert.strictEqual(w.ukryte, 1);
});

test('pełny ekran: najpierw wyjście, schowanie dopiero po animacji', async () => {
  const w = okno({ pelny: true });
  schowajOkno(w);
  assert.strictEqual(w.ustawPelny, false);
  assert.strictEqual(w.ukryte, 0, 'nie chowamy okna w pełnym ekranie (czarny ekran na Macu)');
  schowajOkno(w); // drugie kliknięcie X w trakcie animacji nic nie psuje
  w.pelny = false;
  w.emit('leave-full-screen');
  await czekaj(150);
  assert.strictEqual(w.ukryte, 1);
});

test('prosty pełny ekran też najpierw wyłączony', () => {
  const w = okno({ prosty: true });
  schowajOkno(w);
  assert.strictEqual(w.prosty, false);
  assert.strictEqual(w.ukryte, 1);
});

test('zniszczone okno: nic się nie dzieje', () => {
  const w = okno();
  w.isDestroyed = () => true;
  schowajOkno(w);
  assert.strictEqual(w.ukryte, 0);
});
