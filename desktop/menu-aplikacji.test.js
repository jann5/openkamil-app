'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const m = require('./menu-aplikacji');
const { SLOWNIKI } = require('./teksty-aplikacji');

const akcje = { sprawdzAktualizacje() {}, coNowego() {}, oknoInternetowe() {}, hasla() {}, pokazOkno() {}, zapiszRaport() {}, pokazDziennik() {} };
const pozycje = (szablon) => szablon.flatMap((p) => [p, ...(p.submenu ? pozycje(p.submenu) : [])]);

test('menu na Macu: każda pozycja ma własny polski napis, bez gotowych angielskich menu Electrona', () => {
  const szablon = m.szablonMenuMac({ akcje, menuPlikow: { label: 'Pliki na Macu', submenu: [] } });
  for (const p of pozycje(szablon)) {
    if (p.type === 'separator') continue;
    assert.ok(typeof p.label === 'string' && p.label.length > 0, `bez napisu: ${JSON.stringify(p)}`);
    assert.ok(!['fileMenu', 'editMenu', 'viewMenu', 'windowMenu', 'appMenu'].includes(p.role), `angielskie menu: ${p.role}`);
  }
  const napisy = pozycje(szablon).map((p) => p.label).filter(Boolean);
  for (const ang of ['File', 'Edit', 'View', 'Window', 'Help', 'Undo', 'Copy', 'Paste', 'Reload', 'Quit']) {
    assert.ok(!napisy.includes(ang), ang);
  }
  assert.deepStrictEqual(szablon.map((p) => p.label), ['OpenKamil', 'Plik', 'Pliki na Macu', 'Edycja', 'Widok', 'Okno', 'Pomoc']);
});

test('narzędzia deweloperskie tylko poza wydaniem, okno internetowe tylko gdy działa', () => {
  const role = (s) => pozycje(s).map((p) => p.role);
  assert.ok(!role(m.szablonMenuMac({ akcje })).includes('toggleDevTools'));
  assert.ok(role(m.szablonMenuMac({ akcje, deweloper: true })).includes('toggleDevTools'));
  const bezMostu = pozycje(m.szablonMenuMac({ akcje: { ...akcje, oknoInternetowe: null } })).map((p) => p.label);
  assert.ok(!bezMostu.includes(SLOWNIKI.pl.menu.oknoInternetowe));
});

test('menu po angielsku: te same pozycje z angielskimi napisami', () => {
  const pol = pozycje(m.szablonMenuMac({ akcje, menuPlikow: { label: 'x', submenu: [] } }));
  const ang = pozycje(m.szablonMenuMac({ akcje, menuPlikow: { label: 'x', submenu: [] }, t: SLOWNIKI.en.menu }));
  assert.deepStrictEqual(ang.map((p) => p.role), pol.map((p) => p.role));
  const glowne = m.szablonMenuMac({ akcje, menuPlikow: { label: 'Files on This Mac', submenu: [] }, t: SLOWNIKI.en.menu });
  assert.deepStrictEqual(glowne.map((p) => p.label), ['OpenKamil', 'File', 'Files on This Mac', 'Edit', 'View', 'Window', 'Help']);
  for (const p of ang) assert.doesNotMatch(String(p.label ?? ''), /[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]/);
});

test('autostart: najpierw pytanie, bez włączania po cichu przy pierwszym uruchomieniu', () => {
  assert.match(m.pytanieAutostart().message, /razem z komputerem\?/);
  assert.strictEqual(m.pytanieAutostart().cancelId, 1);
  assert.match(m.pytanieAutostart(SLOWNIKI.en.start).message, /when your computer starts\?/);
  const main = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
  // Jedyne włączenia: odpowiedź na pytanie, ręczne przełączenie w menu ikony i „Ten Mac pracuje całą dobę” (cala-dobe.js).
  const wlaczenia = main.match(/setLoginItemSettings\(\{ openAtLogin: [^,]+/g) ?? [];
  assert.deepStrictEqual(wlaczenia.sort(), ['setLoginItemSettings({ openAtLogin: wlacz', 'setLoginItemSettings({ openAtLogin: i.checked', 'setLoginItemSettings({ openAtLogin: response === menu.AUTOSTART_TAK'].sort());
});

test('„Znajdź…” w menu Edycja ze skrótem ⌘F', () => {
  let ile = 0;
  for (const j of ['pl', 'en']) {
    const edycja = m.szablonMenuMac({ akcje: { ...akcje, znajdz: () => ile++ }, t: SLOWNIKI[j].menu }).find((p) => p.label === SLOWNIKI[j].menu.edycja);
    const poz = edycja.submenu.find((p) => p.label === SLOWNIKI[j].menu.znajdz);
    assert.strictEqual(poz.accelerator, 'CmdOrCtrl+F');
    poz.click();
  }
  assert.strictEqual(ile, 2);
});

test('prawy przycisk: menu systemu tylko w polu i na odnośniku, bez martwych pozycji', () => {
  const zrobione = [];
  const akcje = { kopiujOdnosnik: (x) => zrobione.push(x), popraw: (x) => zrobione.push(x) };
  const puste = m.szablonPrawegoPrzycisku({ isEditable: false, linkURL: '' }, akcje, SLOWNIKI.pl.menu);
  assert.deepStrictEqual(puste, []);
  assert.deepStrictEqual(m.szablonPrawegoPrzycisku({ linkURL: 'javascript:1' }, akcje, SLOWNIKI.pl.menu), []);
  for (const j of ['pl', 'en']) {
    const pole = m.szablonPrawegoPrzycisku({ isEditable: true, editFlags: { canPaste: true }, dictionarySuggestions: ['umowa'] }, akcje, SLOWNIKI[j].menu);
    assert.ok(pole.every((p) => p.type === 'separator' || p.label));
    assert.deepStrictEqual(pole.filter((p) => p.role === 'cut' || p.role === 'paste').map((p) => p.enabled), [false, true]);
    pole[0].click();
    const [link] = m.szablonPrawegoPrzycisku({ linkURL: 'mailto:ala@example.com' }, akcje, SLOWNIKI[j].menu);
    assert.ok(link.label);
    link.click();
  }
  assert.deepStrictEqual(zrobione, ['umowa', 'ala@example.com', 'umowa', 'ala@example.com']);
});
