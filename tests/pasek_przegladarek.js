// Pasek z kilkoma przeglądarkami w prawdziwym (ukrytym) oknie: `electron pasek_przegladarek.js <dane> <adres strony> [zrzuty]`.
// Klika to, co człowiek: „Dodaj przeglądarkę”, menu, zmianę nazwy i usuwanie. Uruchamia go test_przegladarki_na_zywo.py.
'use strict';
const assert = require('node:assert');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { app, BrowserWindow, Menu, dialog, webContents } = require('electron');

const [dane, strona, zrzuty] = process.argv.slice(process.argv.findIndex((a) => a.endsWith('pasek_przegladarek.js')) + 1);
app.setPath('userData', dane);
app.setPath('downloads', dane);
fs.writeFileSync(path.join(dane, 'jezyk.json'), '{"jezyk":"pl"}'); // niezależnie od języka systemu
const przegladarka = require('../desktop/przegladarka');
const { ustawJezyk } = require('../desktop/teksty-aplikacji');
przegladarka.przygotuj();
app.on('window-all-closed', () => {});
// Bez tego nieobsłużony błąd w Electronie pokazuje okienko i czeka na człowieka.
const zle = (e) => {
  process.stdout.write(`${e?.stack || e}\n`);
  app.exit(1);
};
process.on('uncaughtException', zle);
process.on('unhandledRejection', zle);
let krok = 'start';
setTimeout(() => zle(new Error(`próba stanęła na: ${krok}`)), 40000);

let menu = null; // menu systemowego nie da się kliknąć z testu: bierzemy to, co miało się pokazać
let pytanie = null;
let odpowiedz = 0;
dialog.showMessageBox = async (_okno, p) => { pytanie = p; return { response: odpowiedz }; };

const spij = (ms) => new Promise((r) => setTimeout(r, ms));
async function az(co, f, ms = 8000) {
  krok = co;
  const koniec = Date.now() + ms;
  for (;;) {
    const w = await f();
    if (w) return w;
    if (Date.now() > koniec) throw new Error(`nie doczekaliśmy się: ${co}\n${await uklad().catch(String)}`);
    await spij(50);
  }
}

/** Do dziennika nieudanej próby: gdzie okno położyło widoki, a jaki rozmiar i widoczność znają same strony. */
async function uklad() {
  const o = BrowserWindow.getAllWindows()[0];
  const widoki = o.contentView.children.map(async (v) => {
    const strona = v.webContents && (await v.webContents.executeJavaScript('[innerWidth, innerHeight, visibilityState].join()', true));
    return `${v.webContents?.getURL().split('/').pop().slice(0, 40)}: widok ${JSON.stringify(v.getBounds())}, strona ${strona}`;
  });
  return [`okno ${o.getContentSize()}, widać: ${o.isVisible()}`, ...(await Promise.all(widoki))].join('\n');
}

async function proba() {
  Menu.buildFromTemplate = (pozycje) => ({ popup: () => { menu = pozycje; } });
  const most = await przegladarka.wlacz();
  const kamil = async (trasa, cialo) => {
    const r = await fetch(most.adres + trasa, { method: cialo ? 'POST' : 'GET', headers: { 'x-klucz': most.klucz, 'content-type': 'application/json' }, body: cialo && JSON.stringify(cialo) });
    const d = await r.json();
    assert.ok(r.ok, `${trasa}: ${JSON.stringify(d)}`);
    return d;
  };
  await kamil('/nowa', { adres: 'about:blank' });
  const pasek = await az('pasek', () => webContents.getAllWebContents().find((w) => w.getURL().includes('/pasek.html') && !w.isLoading()));
  const js = (kod) => pasek.executeJavaScript(kod, true);
  // Człowiek klika w pasku tylko pokazanego okna. Windows układa na nowo stronę dopiero w pokazanym; na Macu zostaje
  // ukryte, żeby nie przeszkadzać komuś, kto właśnie pracuje.
  if (process.platform === 'win32') BrowserWindow.getAllWindows()[0].showInactive();
  const widac = (id) => js(`document.getElementById('${id}').checkVisibility({ visibilityProperty: true })`);
  const tekst = (id) => js(`document.getElementById('${id}').textContent`);
  const kliknij = (id) => js(`document.getElementById('${id}').click()`);
  const wysokosc = () => js('innerHeight');
  const pelna = BrowserWindow.getAllWindows()[0].getContentSize()[1];
  const zrzut = async (nazwa) => {
    if (!zrzuty) return;
    const o = BrowserWindow.getAllWindows()[0];
    o.showInactive();
    await spij(700);
    execFileSync('/usr/sbin/screencapture', ['-x', '-o', `-l${o.getMediaSourceId().split(':')[1]}`, path.join(zrzuty, `${nazwa}.png`)]);
  };
  const wpisz = async (nazwa, kolor) => {
    await js(`document.getElementById('fp-nazwa').value = ${JSON.stringify(nazwa)}; ${kolor ? `document.querySelector('#fp-kolory [value=${kolor}]').checked = true;` : ''} document.getElementById('fp').requestSubmit()`);
  };
  const wybierz = async (poczatek) => {
    menu = null;
    await kliknij('przegladarka');
    await az('menu', () => menu);
    menu.find((p) => p.label?.startsWith(poczatek)).click();
  };
  const aktywna = async () => {
    const d = await kamil('/karty');
    return d.karty.find((k) => k.id === d.aktywna);
  };

  // Jedna przeglądarka: nic nowego poza cichym przyciskiem na Nowej karcie.
  await az('Nowa karta', () => widac('dodaj-przegladarke'));
  assert.strictEqual(await widac('przegladarka'), false);
  assert.strictEqual(await tekst('powitanie-tekst'), 'Przeglądarka Kamila');
  await zrzut('1-jedna');

  await kliknij('dodaj-przegladarke');
  await az('formularz', () => widac('fp-nazwa'));
  await zrzut('2-dodaj');
  await wpisz('główna');
  await az('błąd o powtórzonej nazwie', async () => /już jest/.test(await tekst('fp-blad')));
  await wpisz('Firma B', 'pomaranczowy');
  await az('nowa przeglądarka', () => widac('przegladarka'));
  assert.strictEqual(await tekst('przegladarka'), 'Firma B');
  assert.strictEqual(await tekst('powitanie-tekst'), 'Firma B');
  await az('koniec formularza', async () => !(await widac('fp-nazwa')));
  const [glowna, firma] = (await kamil('/przegladarki')).przegladarki;
  assert.deepStrictEqual([firma.nazwa, firma.kolor, firma.kart, glowna.kart], ['Firma B', 'pomaranczowy', 1, 1]);
  assert.strictEqual((await aktywna()).przegladarka, firma.id);
  await zrzut('3-nowa');

  // Człowiek wpisuje adres: strona otwiera się w wybranej przeglądarce. Potem wraca do pierwszej i z powrotem.
  await js(`kamilPasek.idz(${JSON.stringify(strona)})`);
  const wFirmie = await az('strona w Firmie B', async () => { const k = await aktywna(); return k.adres === strona && !k.laduje && k; });
  await az('sam pasek nad stroną', async () => (await wysokosc()) < 200);
  await wybierz('Główna');
  await az('powrót do pierwszej', async () => (await aktywna()).przegladarka === glowna.id);
  await wybierz('Firma B');
  await az('ta sama karta', async () => (await aktywna()).id === wFirmie.id);
  await zrzut('4-strona');

  // Strona pyta w okienku z polem, którego Electron nie ma: człowiek odpowiada w pasku, a strona dostaje jego tekst.
  const wStronie = (kod) => webContents.getAllWebContents().find((w) => w.getURL() === strona).executeJavaScript(kod, true);
  const przyciskPaska = (nazwa) => js(`[...document.querySelectorAll('#prosba button')].find((b) => b.textContent === '${nazwa}').click()`);
  const zPytaniem = () => js("document.querySelector('#prosba input')?.value");
  assert.match(await wStronie('Function.prototype.toString.call(prompt)'), /native code/);
  await wStronie("setTimeout(() => { window.odp = [prompt('Jak nazwać nowy folder?', 'Nowy')]; }, 0); 1");
  await az('pole w pasku', async () => (await zPytaniem()) === 'Nowy');
  await zrzut('4a-pole');
  await js("document.querySelector('#prosba input').value = 'Faktury 2027'");
  await przyciskPaska('OK');
  assert.deepStrictEqual(await wStronie('window.odp'), ['Faktury 2027']);
  await wStronie("setTimeout(() => { window.odp = [prompt('Jeszcze raz?')]; }, 0); 1");
  await az('puste pole w pasku', async () => (await zPytaniem()) === '');
  await przyciskPaska('Anuluj');
  assert.deepStrictEqual(await wStronie('window.odp'), [null]);
  await az('koniec pytania', async () => !(await widac('prosba')));

  // Formularz nad otwartą stroną: pasek zajmuje na chwilę całe okno, a strona zostaje pod spodem.
  await wybierz('Zmień');
  await az('formularz nad stroną', () => widac('fp-nazwa'));
  await az('pasek na całe okno', async () => (await wysokosc()) === pelna);
  assert.strictEqual(await js("document.getElementById('fp-nazwa').value"), 'Firma B');
  await zrzut('5-zmien');
  await wpisz('Kancelaria');
  await az('nowa nazwa', async () => (await tekst('przegladarka')) === 'Kancelaria');
  await az('znów sam pasek', async () => (await wysokosc()) < 200);
  assert.strictEqual((await aktywna()).id, wFirmie.id);

  // Usuwanie: „Anuluj” nic nie zmienia, zgoda usuwa kartę i przeglądarkę, a pasek wygląda jak na początku.
  await wybierz('Usuń');
  await az('pytanie', () => pytanie);
  assert.match(pytanie.message, /„Kancelaria”/);
  await spij(200);
  assert.strictEqual((await kamil('/przegladarki')).przegladarki.length, 2);
  odpowiedz = 1;
  await wybierz('Usuń');
  await az('jedna przeglądarka', async () => (await kamil('/przegladarki')).przegladarki.length === 1);
  await az('pasek bez przełącznika', async () => !(await widac('przegladarka')));
  assert.ok((await kamil('/karty')).karty.every((k) => k.przegladarka === glowna.id));

  // Zmiana języka w oknie aplikacji: otwarty pasek, menu, formularz i jego błąd od razu po angielsku, bez utraty karty.
  const przedZmiana = (await aktywna()).id;
  ustawJezyk('en');
  przegladarka.odswiezJezyk();
  await az('angielski pasek', async () => (await js('document.documentElement.lang')) === 'en');
  await js('kamilPasek.nowa()');
  await az('angielska Nowa karta', () => widac('dodaj-przegladarke'));
  assert.strictEqual(await tekst('powitanie-tekst'), 'Kamil’s browser');
  await zrzut('6-en-nowa');
  await kliknij('dodaj-przegladarke');
  await az('angielski formularz', () => widac('fp-nazwa'));
  await wpisz('main');
  await az('błąd po angielsku', async () => /already a browser “Main”/.test(await tekst('fp-blad')));
  await zrzut('7-en-dodaj');
  // Tylko to, co widać: ukryty przycisk ma stary podpis do chwili, gdy pasek znów go pokaże.
  const napisyPaska = await js(`[...document.querySelectorAll('*')].filter((e) => e.checkVisibility()).flatMap((e) => ['title', 'aria-label', 'placeholder'].map((a) => e.getAttribute(a))
    .concat([...e.childNodes].filter((n) => n.nodeType === 3 && !/^(SCRIPT|STYLE)$/.test(e.tagName)).map((n) => n.data))).filter(Boolean)`);
  assert.deepStrictEqual(napisyPaska.filter((n) => /[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]|undefined/.test(n)), []);
  await wpisz('Company B', 'zielony');
  await az('przeglądarka po angielsku', () => widac('przegladarka'));
  menu = null;
  await kliknij('przegladarka');
  await az('angielskie menu', () => menu);
  assert.deepStrictEqual(menu.map((m) => m.label).filter(Boolean), ['Main', 'Company B', 'Add Browser…', 'Edit “Company B”…', 'Delete “Company B”…']);
  await zrzut('8-en-dwie');
  assert.ok((await kamil('/karty')).karty.some((k) => k.id === przedZmiana));
}

app.whenReady().then(async () => {
  app.dock?.hide();
  let kod = 0;
  try {
    await proba();
    process.stdout.write('OK\n');
  } catch (e) {
    kod = 1;
    process.stdout.write(`${e.stack}\n`);
  }
  przegladarka.koniec();
  app.exit(kod);
});
