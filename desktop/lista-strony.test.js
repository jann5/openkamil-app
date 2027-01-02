const assert = require('assert/strict');
const { test } = require('node:test');
const vm = require('node:vm');
const lista = require('./lista-strony');

/** Strona z jedną listą pod punktem (10, 10). Kod idzie w tym samym świecie przy każdym wywołaniu. */
function strona(opcje) {
  const zdarzenia = [];
  const select = {
    tagName: 'SELECT', isConnected: true, multiple: false, size: 0, selectedIndex: 0, title: '', labels: [{ innerText: ' Kraj \n' }],
    options: opcje.map((o) => ({ label: o.t, text: o.t, disabled: !!o.nie, hidden: !!o.ukryta, parentElement: null })),
    closest: (s) => (s === 'select' ? select : null), matches: () => false, focus() {}, getAttribute: () => null,
    dispatchEvent: (z) => zdarzenia.push(z.typ),
  };
  const nic = { tagName: 'P', closest: () => null };
  const swiat = vm.createContext({ document: { elementFromPoint: (x) => (x === 10 ? select : nic) }, getComputedStyle: () => ({}), Event: class { constructor(typ) { this.typ = typ; } } });
  return { select, zdarzenia, wykonaj: async (kod) => vm.runInContext(kod, swiat) };
}

test('dotknięta lista wraca do telefonu z pozycjami, a wybór trafia na stronę', async () => {
  const s = strona([{ t: 'Polska +48' }, { t: 'Niemcy  +49' }, { t: 'Ukryta', ukryta: true }, { t: 'Nie ta', nie: true }]);
  const p = {};
  assert.equal(await lista.otworz(p, 500, 10, s.wykonaj), false);
  assert.equal(await lista.otwarta(p, s.wykonaj), null);
  assert.equal(await lista.otworz(p, 10, 10, s.wykonaj), true);
  const l = await lista.otwarta(p, s.wykonaj);
  assert.equal(l.typ, 'lista');
  assert.equal(l.tekst, 'Kraj');
  assert.deepEqual(JSON.parse(JSON.stringify(l.opcje)), [{ nr: 0, tekst: 'Polska +48' }, { nr: 1, tekst: 'Niemcy +49' }, { nr: 3, tekst: 'Nie ta', nie: true }]);
  await lista.odpowiedz(p, true, '1', s.wykonaj);
  assert.equal(s.select.selectedIndex, 1);
  assert.deepEqual(s.zdarzenia, ['input', 'change']);
  assert.equal(await lista.otwarta(p, s.wykonaj), null);
});

test('podmienionej, wyłączonej ani zmyślonej pozycji nie wybieramy', async () => {
  for (const zle of ['3', '7', '1); alert(1', '']) {
    const s = strona([{ t: 'A' }, { t: 'B' }, { t: 'C' }, { t: 'D', nie: true }]);
    const p = {};
    await lista.otworz(p, 10, 10, s.wykonaj);
    await lista.otwarta(p, s.wykonaj);
    await assert.rejects(lista.odpowiedz(p, true, zle, s.wykonaj));
    assert.equal(s.select.selectedIndex, 0);
  }
  const s = strona([{ t: 'A' }, { t: 'B' }]);
  const p = {};
  await lista.otworz(p, 10, 10, s.wykonaj);
  await lista.otwarta(p, s.wykonaj);
  s.select.options[1].label = 'Coś innego';
  await assert.rejects(lista.odpowiedz(p, true, '1', s.wykonaj));
  assert.equal(s.select.selectedIndex, 0);
});

test('długa lista idzie po kawałku, a rezygnacja ją zamyka', async () => {
  const s = strona(Array.from({ length: 2500 }, (_, i) => ({ t: `Miasto ${i}` })));
  const p = {};
  await lista.otworz(p, 10, 10, s.wykonaj);
  const l = await lista.otwarta(p, s.wykonaj);
  assert.ok(l.dalej > 0 && JSON.stringify(l.opcje).length <= 100_000);
  await lista.odpowiedz(p, true, `od:${l.dalej}`, s.wykonaj);
  const dalszy = await lista.otwarta(p, s.wykonaj);
  assert.equal(dalszy.id, l.id);
  assert.equal(dalszy.opcje[0].nr, l.dalej);
  await lista.odpowiedz(p, false, '', s.wykonaj);
  assert.equal(await lista.otwarta(p, s.wykonaj), null);
});
