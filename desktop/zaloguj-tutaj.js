// „Zaloguj się tutaj”: to okno pokazuje Kamila z innego komputera, a człowiek loguje się na prawdziwej stronie przy swoim.
// Strona otwiera się w tymczasowym profilu (logowanie_osobne.js). Po „Udostępnij Kamilowi” zalogowanie jest szyfrowane
// już tutaj, kluczem na jedną wysyłkę od tamtego Kamila: okno aplikacji dostaje sam szyfrogram i przekazuje go dalej.
// Druga strona: src/openkamil/przegladarka/logowanie_z_telefonu.py (krok „zalogowanie”).
'use strict';

const crypto = require('node:crypto');
const { doWyslania } = require('./logowanie_osobne');

const MAKS_PACZKI = 320 * 1024; // bajtów przed zaszyfrowaniem; zwykłe zalogowanie ma kilka–kilkadziesiąt KB
const CZESC = 120_000; // znaków szyfrogramu w jednej wiadomości (przekaźnik przyjmuje do 256 KB)
const NA_WYSYLKE_MS = 3 * 60 * 1000;
const NAJDLUZEJ_MS = 30 * 60 * 1000; // tyle czeka prośba Kamila
const TUTEJSZE = /^(?:localhost|.*\.localhost|127(?:\.\d{1,3}){3}|0\.0\.0\.0|\[.*\])$/i;

/** Adres, który wolno otworzyć: https, bez loginu w środku i nie usługa na tym komputerze. Inny: null. */
function adresStrony(tekst) {
  try {
    const u = new URL(typeof tekst === 'string' && tekst.length <= 8192 ? tekst : '');
    return u.protocol === 'https:' && !u.username && !u.password && !TUTEJSZE.test(u.hostname) ? u : null;
  } catch {
    return null;
  }
}

/** Jedna strona i nic więcej. Gdy za dużo, odpadają największe wpisy localStorage (zapisane dane, nie zalogowanie). */
function zapakuj({ ciastka, magazyn, cel }, host, domenaGlowna) {
  const d = { ciastka: doWyslania(ciastka, host, domenaGlowna), cel: cel || '' };
  const wpisy = [...(magazyn?.wpisy || [])];
  if (!d.ciastka.length && !wpisy.length) return null;
  const tresc = () => Buffer.from(JSON.stringify(wpisy.length ? { ...d, magazyn: { zrodlo: magazyn.zrodlo, wpisy } } : d), 'utf8');
  let b = tresc();
  while (b.length > MAKS_PACZKI && wpisy.length) {
    const ile = wpisy.map(([k, v]) => k.length + v.length);
    wpisy.splice(ile.indexOf(Math.max(...ile)), 1);
    b = tresc();
  }
  return b.length > MAKS_PACZKI ? null : b;
}

/** To samo szyfrowanie co hasła z telefonu (web/aplikacja/src/app/logowanieZdalnie.ts). */
function zaszyfruj({ pokoj, urz, bilet, nr, klucz }, adres, tresc) {
  const moja = crypto.createECDH('prime256v1');
  moja.generateKeys();
  const sekret = moja.computeSecret(Buffer.from(klucz, 'base64url'));
  const k = Buffer.from(crypto.hkdfSync('sha256', sekret, nr, `openkamil-logowanie|${pokoj}|${urz}|${bilet}`, 32));
  const iv = crypto.randomBytes(12);
  const c = crypto.createCipheriv('aes-256-gcm', k, iv);
  c.setAAD(Buffer.from(`${nr}|${adres}|zalogowanie`, 'utf8'));
  const dane = Buffer.concat([iv, c.update(tresc), c.final(), c.getAuthTag()]).toString('base64url');
  const czesci = [];
  for (let i = 0; i < dane.length; i += CZESC) czesci.push(dane.slice(i, i + CZESC));
  return { klucz: moja.getPublicKey('base64url'), czesci };
}

/**
 * `otworz({ adres, host, udostepnij })`: okno z logowanie_osobne.js. `domenaGlowna(host)`.
 * Okno aplikacji (`wc`) dostaje zdarzenia „zaloguj-tutaj” { id, co: 'udostepnij' | 'zamkniete', udane }.
 */
function utworz({ otworz, domenaGlowna, naUdostepnijMs = NA_WYSYLKE_MS, najdluzejMs = NAJDLUZEJ_MS }) {
  let teraz = null; // jedno okno naraz

  function zamknij(id) {
    if (teraz && (id === undefined || teraz.id === id)) teraz.okienko.zamknij();
  }

  /** Zwraca { id } albo { blad: 'adres' }. */
  function zacznij(wc, strona) {
    const u = adresStrony(strona);
    if (!u) return { blad: 'adres' };
    zamknij();
    const t = { id: crypto.randomUUID(), adres: u.origin, host: u.hostname, zbierz: null, odpowiedz: null };
    const powiedz = (co, reszta = {}) => !wc.isDestroyed() && wc.send('zaloguj-tutaj', { id: t.id, co, ...reszta });
    t.okienko = otworz({
      adres: u.href,
      host: u.hostname,
      udostepnij: (zbierz) =>
        new Promise((gotowe) => {
          const zegar = setTimeout(() => t.odpowiedz?.({ ok: false }), naUdostepnijMs);
          t.zbierz = zbierz;
          t.odpowiedz = (w) => {
            clearTimeout(zegar);
            t.zbierz = t.odpowiedz = null;
            gotowe(w);
          };
          powiedz('udostepnij');
        }),
    });
    teraz = t;
    // Okno aplikacji wczytane od nowa albo zamknięte nie dokończy wysyłki, więc tymczasowy profil nie może na nie czekać.
    const koniec = () => t.okienko.zamknij();
    const nowaStrona = (_e, _url, wMiejscu, glowna) => glowna && !wMiejscu && koniec();
    wc.on('destroyed', koniec);
    wc.on('render-process-gone', koniec);
    wc.on('did-start-navigation', nowaStrona);
    const zegar = setTimeout(koniec, najdluzejMs);
    zegar.unref?.();
    t.okienko.wynik.then((w) => {
      clearTimeout(zegar);
      t.odpowiedz?.({ ok: false });
      if (teraz === t) teraz = null;
      if (wc.isDestroyed()) return;
      wc.off('destroyed', koniec);
      wc.off('render-process-gone', koniec);
      wc.off('did-start-navigation', nowaStrona);
      powiedz('zamkniete', { udane: w.ok === true });
    });
    return { id: t.id };
  }

  /** Czyta zalogowanie i szyfruje je kluczem od tamtego Kamila. Tylko po kliknięciu „Udostępnij Kamilowi”. */
  async function paczka(id, k) {
    const t = teraz;
    if (!t || t.id !== id || !t.zbierz) return { blad: 'zamkniete' };
    if (!k || !['pokoj', 'urz', 'bilet', 'nr', 'klucz'].every((x) => typeof k[x] === 'string' && k[x] && k[x].length <= 300)) return { blad: 'klucz' };
    const tresc = zapakuj(await t.zbierz(), t.host, domenaGlowna);
    if (!tresc) return { blad: 'puste' };
    try {
      return zaszyfruj(k, t.adres, tresc);
    } catch {
      return { blad: 'klucz' };
    } finally {
      tresc.fill(0);
    }
  }

  function wynik(id, w) {
    if (teraz?.id === id) teraz.odpowiedz?.({ ok: w?.ok === true, tekst: typeof w?.tekst === 'string' ? w.tekst.slice(0, 200) : '' });
  }

  return { zacznij, paczka, wynik, zamknij, pokaz: (id) => teraz?.id === id && teraz.okienko.pokaz() };
}

module.exports = { utworz, adresStrony, zapakuj, zaszyfruj, MAKS_PACZKI, CZESC };
