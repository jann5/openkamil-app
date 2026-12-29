"""Co Kamil widzi na stronie i czego nie wolno mu kliknąć bez zgody.

Jedna funkcja JS (POMOCNIK) robi na stronie wszystkie odczyty: listę elementów do klikania, cel kliknięcia, pola
formularza. Wartości pól haseł, kodów jednorazowych i kart nie wychodzą ze strony nawet do serwera: JS oddaje tylko,
czy pole jest wypełnione. Python i tak maskuje je drugi raz.
"""

from __future__ import annotations

import hashlib
import json
import re

from openkamil import zgody
from openkamil.jezyk_okna import dwa, polacz, z_przekladem
from openkamil.przegladarka import zakup, zaplata
from openkamil.przegladarka.do_pdf_strony import DRUK
from openkamil.przegladarka.ruch_strony import RUCH
from openkamil.przegladarka.widok_strony import WIDOK
from openkamil.przegladarka.zakup import KWOTA

ATRYBUT = "data-kamil"  # numer elementu z ostatniego odczytu: "<znacznik odczytu>:<nr>"
MAKS_TEKST = 8000
MAKS_ELEMENTOW = 200
MASKA = "••••"

# Funkcja (op, a) => wynik. Wołana jednym Runtime.evaluate na operację; zwraca zwykły JSON.
POMOCNIK = r"""
(op, a) => {
  const ATR = "data-kamil";
  const SEL = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=tab],[role=menuitem],' +
    '[role=checkbox],[role=textbox],[role=combobox],[role=searchbox],[role=radio],[role=switch],[role=option],' +
    '[role=slider],[contenteditable=""],[contenteditable=true]';
  const czysc = (s) => (s || "").replace(/\s+/g, " ").trim();
  const widoczny = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return false;
    const s = getComputedStyle(el);
    return s.visibility !== "hidden" && s.display !== "none" && Number(s.opacity) !== 0;
  };
  // Strona bywa złożona z kilku części: ramek z tego samego serwisu (edytor maila, formularz w panelu) i gotowych
  // elementów z własnym wnętrzem (shadow DOM). Człowiek widzi całość, więc pomocnik też: `qs`, `blisko`, `zawiera`,
  // `rodzic` i `tekst` działają jak querySelectorAll, closest, contains, parentElement i innerText, ale przez te granice.
  // Ramka z innego serwisu jest dla strony zamknięta: odczyt podaje jej adres (`ramki`).
  const w_srodku = new Map(), z_wnetrzem = new Set();  // element -> jego wnętrze; elementy, w których jest coś takiego
  const dokument_ramki = (el) => {
    if (el.tagName !== "IFRAME" && el.tagName !== "FRAME") return null;
    try { return el.contentDocument && el.contentDocument.body ? el.contentDocument : null; } catch (e) { return null; }
  };
  const ramka_wokol = (el) => { const o = el.ownerDocument.defaultView; return o ? o.frameElement : null; };
  const gospodarz = (el) => { const k = el.getRootNode(); return k.host || (k.defaultView ? k.defaultView.frameElement : null); };
  const rodzic = (el) => el.parentElement || gospodarz(el);
  const na_ekranie_w = (el) => el.assignedSlot || rodzic(el);
  (function szukaj(korzen) {
    for (const el of korzen.querySelectorAll("*")) {
      const w = el.shadowRoot || dokument_ramki(el);
      if (!w || (!el.shadowRoot && !widoczny(el))) continue;
      w_srodku.set(el, w);
      for (const s of [el, ...(el.shadowRoot ? w.querySelectorAll("slot") : [])])
        for (let x = s; x && !z_wnetrzem.has(x); x = na_ekranie_w(x)) z_wnetrzem.add(x);
      szukaj(w);
    }
  })(document);
  const qs = (korzen, sel) => {
    if (!w_srodku.size || (korzen !== document && !z_wnetrzem.has(korzen))) return [...korzen.querySelectorAll(sel)];
    const wynik = [];
    const idz = (k) => {
      if (w_srodku.has(k)) idz(w_srodku.get(k));
      for (const el of k.querySelectorAll("*")) {
        if (el.matches(sel)) wynik.push(el);
        if (w_srodku.has(el)) idz(w_srodku.get(el));
      }
    };
    idz(korzen);
    return wynik;
  };
  const blisko = (el, sel) => {
    for (let x = el; x; x = gospodarz(x)) { const t = x.closest(sel); if (t) return t; }
    return null;
  };
  const zawiera = (a1, b1) => {
    for (let x = b1; x; x = gospodarz(x)) if (a1.contains(x)) return true;
    return false;
  };
  const dzieci = (el) => {
    const w = w_srodku.get(el);
    if (w) return w.body ? [w.body] : [...w.childNodes];
    const wlozone = el.tagName === "SLOT" ? el.assignedNodes({ flatten: true }) : [];
    return wlozone.length ? wlozone : [...el.childNodes];
  };
  const teksty = (korzen) => {  // kawałki tekstu w kolejności, w jakiej widać je na ekranie
    const wynik = [];
    const idz = (n) => {
      if (n.nodeType === Node.TEXT_NODE) wynik.push(n);
      else if (n.nodeType === Node.ELEMENT_NODE && z_wnetrzem.has(n)) dzieci(n).forEach(idz);
      else if (n.nodeType === Node.ELEMENT_NODE) {
        const w = document.createTreeWalker(n, NodeFilter.SHOW_TEXT);
        for (let t = w.nextNode(); t; t = w.nextNode()) wynik.push(t);
      }
    };
    idz(korzen);
    return wynik;
  };
  const surowy = (el) => z_wnetrzem.has(el) ? teksty(el).map((t) => t.data).join("") : el.textContent || "";
  const tekst = (el) => {
    if (!z_wnetrzem.has(el)) return el.innerText || el.textContent || "";
    let wynik = "";
    const idz = (n) => {
      if (n.nodeType === Node.TEXT_NODE) {
        if (n.parentElement && getComputedStyle(n.parentElement).visibility === "hidden") return;
        wynik += n.data.replace(/\s+/g, " ");
      }
      if (n.nodeType !== Node.ELEMENT_NODE || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(n.tagName)) return;
      const jak = getComputedStyle(n).display;
      if (jak === "none") return;
      const osobno = !/^(inline|contents)/.test(jak) || n.tagName === "BR";
      if (osobno) wynik += "\n";
      if (z_wnetrzem.has(n)) dzieci(n).forEach(idz); else wynik += n.innerText || "";
      if (osobno) wynik += "\n";
    };
    idz(el);
    return wynik.replace(/[ \t]+/g, " ").replace(/ ?\n\s*/g, "\n").trim();
  };
  // Położenie na całej karcie: ramka liczy swoje od własnego rogu.
  const poczatek_ramki = (f) => {
    const r = f.getBoundingClientRect(), s = getComputedStyle(f), skala = f.offsetWidth ? r.width / f.offsetWidth : 1;
    return { x: r.left + (f.clientLeft + (parseFloat(s.paddingLeft) || 0)) * skala,
      y: r.top + (f.clientTop + (parseFloat(s.paddingTop) || 0)) * skala, skala };
  };
  const na_karcie = (el, r) => {
    let w = { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
    for (let f = ramka_wokol(el); f; f = ramka_wokol(f)) {
      const p = poczatek_ramki(f);
      w = { left: p.x + w.left * p.skala, top: p.y + w.top * p.skala, right: p.x + w.right * p.skala,
        bottom: p.y + w.bottom * p.skala };
    }
    return Object.assign(w, { width: w.right - w.left, height: w.bottom - w.top });
  };
  const prostokat = (el) => na_karcie(el, el.getBoundingClientRect());
  const w_punkcie = (x, y) => {
    let el = document.elementFromPoint(x, y);
    while (el && w_srodku.has(el)) {
      const w = w_srodku.get(el);
      if (w.body) { const p = poczatek_ramki(el); x = (x - p.x) / p.skala; y = (y - p.y) / p.skala; }
      // Napis włożony z zewnątrz (<slot>) należy do gospodarza, więc strona wskazuje jego, a nie przycisk pod napisem.
      const glebiej = w.elementsFromPoint(x, y).find((e) => w.contains(e));
      if (!glebiej) break;
      el = glebiej;
    }
    return el;
  };
  const z_kursorem = () => {
    let el = document.activeElement;
    while (el && w_srodku.has(el) && w_srodku.get(el).activeElement) el = w_srodku.get(el).activeElement;
    return el;
  };
  const typ = (el) => (el.getAttribute("type") || "").toLowerCase();
  // Ładne pola zaznaczenia i „Wybierz plik” to często sama etykieta, a prawdziwe pole jest ukryte. Klika się etykietę.
  const ukryte_pole = (el) => {
    const p = el.tagName === "LABEL" ? el.control : null;
    return p && p.tagName === "INPUT" && ["checkbox", "radio", "file", "submit", "button", "image"].includes(typ(p)) &&
      !widoczny(p) ? p : null;
  };
  const rola = (el) => {
    if (ukryte_pole(el)) return rola(ukryte_pole(el));
    const r = (el.getAttribute("role") || "").toLowerCase().split(/\s+/)[0];
    if (r) return r;
    const t = el.tagName.toLowerCase();
    if (t === "a") return "link";
    if (t === "button" || t === "summary") return "button";
    if (t === "select") return "select";
    if (t === "textarea") return "textbox";
    if (t === "input") {
      const ty = typ(el);
      if (["submit", "button", "reset", "image"].includes(ty)) return "button";
      if (ty === "checkbox" || ty === "radio" || ty === "search" || ty === "file") return ty === "search" ? "searchbox" : ty;
      if (["range", "color"].includes(ty)) return ty;
      return "textbox";
    }
    if (el.isContentEditable) return "textbox";
    return "generic";
  };
  const tajne = (el) => {
    if (el.tagName === "INPUT" && typ(el) === "password") return true;
    const ac = (el.getAttribute("autocomplete") || "").toLowerCase();
    return /password|one-time-code|cc-number|cc-csc|cc-exp/.test(ac);
  };
  const kodowe = (el) => /one-time-code/.test((el.getAttribute("autocomplete") || "").toLowerCase());
  const pole = (el) => ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName) || el.isContentEditable;
  // Pola z własnym wybierakiem przeglądarki: tekst wpisany klawiszami do nich nie trafia, wartość wstawia „ustaw”.
  const USTAWIANE = ["date", "time", "datetime-local", "month", "week", "range", "color"];
  const ustawiane = (el) => el.tagName === "INPUT" && USTAWIANE.includes(typ(el)) ? typ(el) : "";
  // Klikalny wiersz albo kafelek: jego nazwa to treść bez napisów przycisków, które są w środku.
  const kawalki = (el) => teksty(el).filter((t) => {
    const e = t.parentElement, c = e && blisko(e, SEL);
    return e && !(c && zawiera(el, c)) && !/^(SCRIPT|STYLE|NOSCRIPT)$/.test(e.tagName) && widoczny(e);
  }).map((t) => czysc(t.data)).filter(Boolean);
  const sam_tekst = (el) => qs(el, SEL).length ? kawalki(el).join(" ") : tekst(el);
  const nazwa = (el) => {
    let n = el.getAttribute("aria-label") || "";
    const lb = el.getAttribute("aria-labelledby");
    if (!n && lb) n = lb.split(/\s+/).map((id) => el.getRootNode().getElementById(id)).filter(Boolean)
      .map(tekst).join(" ");
    if (!n && el.labels && el.labels.length) n = [...el.labels].map(tekst).join(" ");
    if (!n && el.tagName === "INPUT" && ["submit", "button", "reset"].includes(typ(el)))
      n = el.value || (typ(el) === "submit" ? "Submit" : "");
    if (!n && !pole(el)) n = rola(el) === "generic" ? sam_tekst(el) : tekst(el);
    if (!n) {
      const img = el.querySelector ? el.querySelector("img[alt]") : null;
      n = el.getAttribute("placeholder") || el.getAttribute("data-placeholder") || el.getAttribute("title") ||
        el.getAttribute("alt") || (img ? img.alt : "") || el.getAttribute("name") || "";
    }
    return czysc(n).slice(0, 120);
  };
  const wartosc = (el) => {
    if (ukryte_pole(el)) return wartosc(ukryte_pole(el));
    if (tajne(el)) return (el.value || "") ? "••••" : "";
    const r = rola(el);
    if (r === "checkbox" || r === "radio" || r === "switch")
      return (el.checked || el.getAttribute("aria-checked") === "true") ? "zaznaczone" : "niezaznaczone";
    if (el.tagName === "SELECT") return czysc(el.selectedOptions[0] ? el.selectedOptions[0].text : "");
    if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") return (el.value || "").slice(0, 300);
    if (el.isContentEditable) return czysc(el.innerText).slice(0, 300);
    if (r === "slider") return czysc(el.getAttribute("aria-valuetext") || el.getAttribute("aria-valuenow"));
    return "";
  };
  const wyszukiwarka = (el) => {
    const r = rola(el);
    if (r === "searchbox" || r === "combobox") return true;
    const opis = [nazwa(el), el.getAttribute("placeholder"), el.getAttribute("name"), el.id].join(" ");
    return /szuk|search/i.test(opis) || !!blisko(el, '[role=search],form[role=search]');
  };
  // Czy kliknięcie wyśle formularz (inny niż wyszukiwarka)? Wtedy to ostateczne działanie, jakkolwiek nazwany przycisk.
  const wysyla = (klikany) => {
    const el = ukryte_pole(klikany) || klikany;
    let f = null;
    if (el.tagName === "BUTTON" && (el.getAttribute("type") || "submit").toLowerCase() === "submit") f = el.form;
    if (el.tagName === "INPUT" && ["submit", "image"].includes(typ(el))) f = el.form;
    if (!f && !el.form && gospodarz(el) && (el.tagName === "BUTTON" || (el.tagName === "INPUT" && rola(el) === "button"))) {
      // Przycisk we wnętrzu gotowego elementu (<firma-przycisk type="submit">) wysyła formularz, w którym ten element stoi.
      const wokol = blisko(el, "form"), typy = [];
      for (let x = el; x && wokol && x.getRootNode() !== wokol.getRootNode(); x = gospodarz(x)) typy.push(typ(x), typ(gospodarz(x)));
      if (typy.includes("submit") || !typy.some((t) => t === "button" || t === "reset")) f = wokol;
    }
    if (!f) return false;
    if ((f.getAttribute("role") || "").toLowerCase() === "search" || blisko(f, "[role=search]")) return false;
    const pola = qs(f, "input,select,textarea")
      .filter((p) => !(p.tagName === "INPUT" && ["hidden", "submit", "button", "reset", "image"].includes(typ(p))));
    if (pola.length && pola.every(wyszukiwarka)) return false;
    // Formularz GET bez treści do wysłania (filtry, sortowanie, wybór daty) tylko zmienia adres strony: to nie wysyłka.
    const metoda = ((el.getAttribute("formmethod") || f.getAttribute("method") || "get") + "").toLowerCase();
    const tresc = pola.some((p) => p.tagName === "TEXTAREA" || ["email", "tel", "password", "file"].includes(typ(p))) ||
      [...f.elements].some((p) => p.tagName.includes("-") && !w_srodku.has(p));  // pole, do którego nie da się zajrzeć
    return !(metoda === "get" && !tresc);
  };
  // Dokąd idzie link albo formularz tego elementu; pusto: donikąd, decyduje skrypt strony.
  const dokad = (el) => {
    const l = blisko(el, "a[href]"), f = el.form || blisko(el, "form");
    try { return l ? l.href : f ? new URL(el.getAttribute("formaction") || f.getAttribute("action") || "", f.baseURI).href : ""; }
    catch (e) { return "?"; }
  };
  const info = (el) => {
    const p = ukryte_pole(el) || el;
    return {
      rola: rola(el), nazwa: nazwa(el), wartosc: wartosc(el), haslo: tajne(p), kod: kodowe(p), szukaj: wyszukiwarka(el),
      wysyla: wysyla(el), pole: pole(p), wylaczony: !!(p.disabled || el.getAttribute("aria-disabled") === "true"),
      tylko_odczyt: !!p.readOnly, ustawiane: ustawiane(p) || undefined, dokad: dokad(el), przeciagalny: przeciagalny(el) || undefined,
      kawalki: rola(el) === "generic" ? kawalki(el).map((x) => x.slice(0, 200)).slice(0, 60) : undefined,
    };
  };
  const punkt = (el) => {
    const r = prostokat(el);
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    const t = w_punkcie(x, y);
    const lab = t && t.closest ? blisko(t, "label") : null;
    let w_nim = t;
    while (w_nim && w_nim !== el) w_nim = na_ekranie_w(w_nim);
    const ok = !!t && (w_nim === el || el.contains(t) || (lab && el.labels && [...el.labels].includes(lab)));
    return { x, y, zaslonieto: !ok };
  };
  // Wiele stron nie ma <form>: okienko wpisu albo wiadomości to zwykły blok. Bierzemy najbliższy, w którym jest wpisana
  // treść, żeby człowiek zobaczył na karcie, co dokładnie pójdzie.
  const blok = (el) => {
    for (let r = rodzic(el), i = 0; r && r !== document.body && i < 12; r = rodzic(r), i++) {
      const tresc = qs(r, "textarea,[contenteditable=true],[contenteditable='']");
      if (tresc.some((p) => widoczny(p) && !wyszukiwarka(p) && wartosc(p).trim())) return r;
      if (r.matches("dialog,[role=dialog],main")) return null;
    }
    return null;
  };
  const w_formularzu = (el) => (ukryte_pole(el) || el).form || blisko(el, "form");
  // Element, który już widać, zostaje na miejscu: przesunięcie strony zamknęłoby menu otwarte najechaniem myszą.
  const srodek = (el) => {
    const teraz = punkt(el);
    if (!teraz.zaslonieto) return teraz;
    el.scrollIntoView({ block: "center", inline: "center" });
    return punkt(el);
  };
  // Do karty zgody: cała wpisana treść (odczyt strony ją skraca) i nazwa grupy, do której należy pole zaznaczenia
  // albo opcja („Rozmiar”: „Mała”). Grupa liczy się tylko wtedy, gdy są w niej same takie pola.
  const cala = (el) => {
    if (tajne(el)) return wartosc(el);
    if (el.tagName === "TEXTAREA" || (el.tagName === "INPUT" && rola(el) !== "checkbox" && rola(el) !== "radio" &&
      rola(el) !== "switch")) return (el.value || "").slice(0, 20000);
    if (el.isContentEditable) return (el.innerText || "").trim().slice(0, 20000);
    return wartosc(el);
  };
  const grupa = (el) => {
    if (!["checkbox", "radio", "switch"].includes(rola(el))) return "";
    const g = blisko(el, "fieldset,[role=radiogroup],[role=group]");
    if (!g || qs(g, "input,select,textarea").some((p) => widoczny(p) &&
      !["checkbox", "radio", "switch"].includes(rola(p)))) return "";
    const l = g.querySelector(":scope > legend") ||
      g.getRootNode().getElementById((g.getAttribute("aria-labelledby") || "").split(/\s+/)[0]);
    return czysc(g.getAttribute("aria-label") || (l ? tekst(l) : "")).slice(0, 120);
  };
  const formularz = (el) => {
    const f = w_formularzu(el) || blok(el);
    if (!f) return [];
    return qs(f, "input,select,textarea,[contenteditable=true],[contenteditable='']")
      .filter((p) => !(p.tagName === "INPUT" && ["hidden", "submit", "button", "reset", "image"].includes(typ(p))))
      .filter((p) => widoczny(p) || [...(p.labels || [])].some((l) => ukryte_pole(l) === p && widoczny(l)))
      .map((p) => ({ nazwa: nazwa(p), wartosc: cala(p), haslo: tajne(p), rola: rola(p), grupa: grupa(p) }));
  };
  // Okno pisania maila na stronie poczty (`a.poczta`): zwykle bez <form>, a odbiorcy są w nim kafelkami, nie w polach.
  // Bierzemy najbliższy blok wokół przycisku z polem odbiorców i treścią. Kafelek bez adresu (samo imię) albo tekst,
  // którego nie rozumiemy, wraca w `bez_adresu`: wtedy nie zgadujemy, do kogo to pójdzie.
  const ADRESY = /[\w.+'-]+@[\w-]+(?:\.[\w-]+)+/g;
  const DO_KOGO = new RegExp("^\\W*(do|to|dw|udw|cc|bcc|an|à|para|aan|till|til|komu|kopie|cci|cco|ccn|кому|копія|копия)\\W*$|" +
    "odbiorc|adresat|recipient|empfänger|destinat|ontvanger|mottagare|modtager|příjemc|príjemc|одержувач|получател", "i");
  const KAFELEK = '[data-hovercard-id],[email],[role=option],[role=listitem],[title*="@"],[aria-label*="@"]';
  const do_wpisania = (x) => ["INPUT", "TEXTAREA"].includes(x.tagName) || x.isContentEditable;
  const pola_odbiorcow = (r) => {
    const p = qs(r, '[name=to],[name=cc],[name=bcc],input,textarea,[contenteditable=true],' +
      "[contenteditable='']").filter((x) => /^(to|cc|bcc)$/.test(x.getAttribute("name") || "") || DO_KOGO.test(nazwa(x)))
      .filter((x) => !(x.parentElement && x.parentElement.isContentEditable));  // cytat w treści to nie pole odbiorców
    return p.filter((x) => !p.some((y) => y !== x && zawiera(y, x)));
  };
  const pole_tresci = (r, odb) => {
    const rozmiar = (x) => { const s = x.getBoundingClientRect(); return s.width * s.height; };
    return qs(r, "textarea,[contenteditable=true],[contenteditable='']")
      .filter((x) => widoczny(x) && !odb.some((o) => o === x || zawiera(o, x)))
      .sort((x, y) => rozmiar(y) - rozmiar(x))[0] || null;
  };
  const wiersz = (pole, odb, tresc) => {
    if (!do_wpisania(pole) || typ(pole) === "hidden") return pole;
    let w = pole;
    for (let i = 0; i < 8 && rodzic(w); i++) {
      const wyzej = rodzic(w);
      if (zawiera(wyzej, tresc) || odb.some((o) => o !== pole && zawiera(wyzej, o))) break;
      if (qs(wyzej, "input,textarea,[contenteditable=true]")
        .some((x) => x !== pole && typ(x) !== "hidden" && !pole.contains(x))) break;
      w = wyzej;
    }
    return w;
  };
  const odbiorcy_pola = (pole, odb, tresc) => {
    const w = wiersz(pole, odb, tresc), adresy = new Set(), bez = [];
    const zbierz = (t) => { const m = (t || "").match(ADRESY) || []; m.forEach((x) => adresy.add(x.toLowerCase())); return m.length; };
    const reszta = (t) => {  // co zostaje po „Imię <adres>, adres”; sama nazwa pola to nie odbiorca
      const x = czysc((t || "").replace(/[^,;<>\n]*<\s*[^<>\s]+@[^<>\s]+\s*>/g, " ").replace(ADRESY, " ").replace(/[,;]+/g, " "));
      return !/[\p{L}\p{N}]/u.test(x) || DO_KOGO.test(x) ? "" : x;
    };
    const wszystko = [w, ...qs(w, "*")];
    const wprost = (x) => x !== w && x !== pole && !do_wpisania(x) || (x.isContentEditable && x !== pole && x !== w);
    let kafelki = wszystko.filter((x) => wprost(x) && x.matches(KAFELEK));
    kafelki = kafelki.filter((x) => !kafelki.some((y) => y !== x && y.contains(x)));
    for (const k of kafelki) {
      let ile = 0;
      for (const x of [k, ...k.querySelectorAll("*")]) {
        for (const n of ["data-hovercard-id", "email", "aria-label", "title", "value"]) ile += zbierz(x.getAttribute(n));
        // Każdy kawałek tekstu osobno: „jan@firma.pl” sklejone z „Usuń” dałoby adres, którego nie ma.
        for (const t of x.childNodes) if (t.nodeType === Node.TEXT_NODE) ile += zbierz(t.data);
      }
      if (!ile) bez.push(czysc(k.getAttribute("aria-label") || k.textContent).slice(0, 80) || "?");
    }
    for (const x of wszystko.filter((x) => ["INPUT", "TEXTAREA"].includes(x.tagName))) {
      zbierz(x.value);
      if (typ(x) !== "hidden" && !kafelki.some((k) => k.contains(x)) && reszta(x.value)) bez.push(reszta(x.value).slice(0, 80));
    }
    const widac = widoczny(w);
    for (const t of teksty(w)) {
      const e = t.parentElement, z = t.ownerDocument.createRange();
      if (!e || e.closest("script,style,textarea") || kafelki.some((k) => k.contains(e))) continue;
      z.selectNodeContents(t);
      if (widac && !z.getClientRects().length) continue;
      zbierz(t.data);
      if (reszta(t.data)) bez.push(reszta(t.data).slice(0, 80));
    }
    return { adresy: [...adresy], bez };
  };
  const okno_maila = (el) => {
    const takie = wszystkie().filter((x) => x !== el && rola(x) === rola(el) && nazwa(x) === nazwa(el));
    for (let r = rodzic(el); r && r !== document.documentElement; r = rodzic(r)) {
      if (takie.some((x) => zawiera(r, x))) return null;  // to już dwa okna pisania: nie wiadomo, czyi są odbiorcy
      const odb = pola_odbiorcow(r), tresc = odb.length ? pole_tresci(r, odb) : null;
      if (tresc) return { r, odb, tresc };
    }
    return null;
  };
  const NAZWY = { to: "Do", cc: "DW", bcc: "UDW" };
  const PLIK = /[^\s\/:*?"<>|@]+\.(?:pdf|docx?|xlsx?|pptx?|odt|ods|csv|txt|rtf|zip|rar|7z|png|jpe?g|gif|heic|svg|mp[34]|mov|ics|xml|json|html?)(?![\w.])/gi;
  const mail = (el) => {
    const o = okno_maila(el);
    if (!o) return null;
    const wewnatrz = (x) => o.odb.some((y) => y === x || zawiera(y, x) || zawiera(wiersz(y, o.odb, o.tresc), x));
    const odbiorcy = [], bez = [], pola = {}, nasze = new Set();  // nasze: nazwa od programu, nie ze strony
    for (const p of o.odb) {
      const k = odbiorcy_pola(p, o.odb, o.tresc), stala = NAZWY[p.getAttribute("name")], n = stala || nazwa(p);
      if (stala) nasze.add(n);
      odbiorcy.push(...k.adresy);
      bez.push(...k.bez);
      pola[n] = [...new Set([...(pola[n] || []), ...k.adresy, ...k.bez])];
    }
    const inne = qs(o.r, "input,select,textarea,[contenteditable=true],[contenteditable='']")
      .filter((p) => !(p.tagName === "INPUT" && ["hidden", "submit", "button", "reset", "image", "file"].includes(typ(p))))
      .filter((p) => widoczny(p) && !wewnatrz(p) && !(p.parentElement && p.parentElement.isContentEditable));
    const caly = tekst_strony(o.r), pliki = [...new Set(caly.match(PLIK) || [])];
    const lista = Object.entries(pola).map(([n, w]) => ({ nazwa: n, wartosc: w.join(", "), haslo: false, rola: "textbox", grupa: "", nasza: nasze.has(n) }))
      .concat(inne.map((p) => ({ nazwa: nazwa(p), wartosc: cala(p), haslo: tajne(p), rola: rola(p), grupa: grupa(p) })));
    if (pliki.length) lista.push({ nazwa: "Załączniki", wartosc: pliki.join(", "), haslo: false, rola: "textbox", grupa: "", nasza: true });
    return { pola: lista, tekst: caly, mail: { odbiorcy: [...new Set(odbiorcy)], bez_adresu: [...new Set(bez)], pliki,
      temat: inne.filter((p) => p.tagName === "INPUT" && rola(p) === "textbox").map((p) => p.value || "").join(" ").trim(),
      tresc: cala(o.tresc) } };
  };
  // Widoczny tekst formularza bez tego, co wpisano w polach: kwota w treści wpisu to nie cena na stronie.
  const tekst_strony = (r) => {
    const czesci = [];
    for (const t of teksty(r)) {
      const e = t.parentElement, z = t.ownerDocument.createRange();
      if (!e || e.isContentEditable || e.closest("script,style,textarea")) continue;
      z.selectNodeContents(t);
      if (e.closest("option") || (z.getClientRects().length && getComputedStyle(e).visibility !== "hidden"))
        czesci.push(t.data);
    }
    return czysc(czesci.join(" ")).slice(0, 100000);
  };
  // Do klikania jest też to, co wygląda i działa jak przycisk, choć strona go tak nie nazwała: kafelek, wiersz listy albo
  // własny przycisk z <div>. Poznajemy je po obsłudze kliknięcia i po kursorze z łapką (tylko tam, gdzie się zaczyna).
  // Rzeczy do przeciągania (karta na tablicy, wiersz listy): strona oznacza je atrybutem, opisem albo kursorem.
  const przeciagalny = (el) => el.getAttribute("draggable") === "true" || el.hasAttribute("data-rbd-draggable-id") ||
    el.hasAttribute(ATR + "-ruch") || /sortable|draggable|przeci/i.test(el.getAttribute("aria-roledescription") || "") ||
    (getComputedStyle(el).cursor === "grab" && !!rodzic(el) && getComputedStyle(rodzic(el)).cursor !== "grab");
  const lapka = (el) => getComputedStyle(el).cursor === "pointer";
  const klikalny = (el) => {
    if (ukryte_pole(el)) return widoczny(el);
    if (/^(HTML|BODY|LABEL|IFRAME|FRAME|OPTION|SCRIPT|STYLE)$/.test(el.tagName) || el.namespaceURI !== document.body.namespaceURI)
      return false;
    const g = rodzic(el);
    if (!el.onclick && !el.hasAttribute("onclick") && !(lapka(el) && g && !lapka(g)) && !przeciagalny(el)) return false;
    if (!widoczny(el) || w_srodku.has(el) || blisko(el, SEL + ",label")) return false;
    const r = el.getBoundingClientRect();
    if (r.width * r.height > innerWidth * innerHeight / 2 && qs(el, SEL).length) return false;  // cała strona, nie przycisk
    return /[\p{L}\p{N}]/u.test(nazwa(el));
  };
  let spis = null;
  const wszystkie = () => spis || (spis = qs(document, "*").filter((el) => el.matches(SEL) ? widoczny(el) : klikalny(el)));
  // Okienka (modale): przycisk pod otwartym okienkiem modalnym nie dostanie kliknięcia, więc go pomijamy. Ta sama
  // nazwa na stronie i w okienku („Delete Project” dwa razy) to nie dwa kandydaty, tylko jeden do kliknięcia.
  const OKNA = "dialog[open],[role=dialog],[role=alertdialog],[aria-modal=true]";
  const modalne = () => qs(document, OKNA).filter((d) => {
    if (!widoczny(d)) return false;
    if (d.getAttribute("aria-modal") === "true") return true;
    try { return d.tagName === "DIALOG" && d.matches(":modal"); } catch (e) { return false; }
  });
  const w_okienku = (el) => { const d = blisko(el, OKNA); return !!d && widoczny(d); };
  const pod_okienkiem = (el, m) => {
    if (blisko(el, '[inert],[aria-hidden="true"]')) return true;
    // Okienko w ramce zasłania tylko tę ramkę, a okienko strony także wszystkie ramki pod nim.
    const nad = new Set([el.ownerDocument]);
    for (let f = ramka_wokol(el); f; f = ramka_wokol(f)) nad.add(f.ownerDocument);
    const gora = m.filter((d) => nad.has(d.ownerDocument)).pop();
    return !!gora && !zawiera(gora, el);
  };
  // Tekst największego bloku wokół elementu, w którym nie ma innego elementu o tej samej nazwie (np. wiersz tabeli
  // z nazwą projektu): po nim rozpoznajemy, który z kilku przycisków „Usuń” wskazano.
  const kontekst = (el, pasuje) => {
    let k = el;
    while (rodzic(k) && rodzic(k) !== document.body &&
      !pasuje.some((x) => x !== el && zawiera(rodzic(k), x))) k = rodzic(k);
    return k === el ? "" : czysc(tekst(k)).slice(0, 200);
  };
  const nr_odczytu = (el) => {
    const v = (el.getAttribute(ATR) || "").split(":");
    return v[0] === a.znacznik && v[1] ? Number(v[1]) : null;
  };
  const pasujace = (r, n) => wszystkie().filter((el) => rola(el) === r && nazwa(el) === n);
  const dostepny = (el, m) => !pod_okienkiem(el, m) && !srodek(el).zaslonieto;
  // Czym zapłaci zakup: zaznaczone opcje, wybrane pozycje list, wypełnione pola i ramki na dane karty. Same nazwy, bez
  // tego, co wpisano. Czy to zapłata, ocenia program (zaplata.py).
  const wybrane = (el) => {
    const f = w_formularzu(el);
    const widac = (e) => [e, rodzic(e), ...(e.labels || [])].some((x) => x && widoczny(x));
    const wynik = [];
    for (const e of qs(document, "input,select,iframe,[role=radio],[aria-selected=true],[aria-pressed=true]")) {
      const t = typ(e), co = e.tagName, zaznaczone = e.getAttribute("aria-checked") === "true";
      let rodzaj = "", opis = "";
      if (co === "IFRAME") [rodzaj, opis] = [w_srodku.has(e) ? "" : "ramka", e.title];
      else if (co === "SELECT") [rodzaj, opis] = ["wybor", e.value ? wartosc(e) : ""];
      else if (co === "INPUT" && t === "radio") [rodzaj, opis] = [e.checked ? "wybor" : "", nazwa(e)];
      else if (co !== "INPUT") [rodzaj, opis] = [e.getAttribute("role") !== "radio" || zaznaczone ? "wybor" : "", nazwa(e)];
      else if (!["hidden", "checkbox", "submit", "button", "reset", "image", "file"].includes(t) && e.value)
        [rodzaj, opis] = ["pole", nazwa(e)];
      if (!rodzaj || !widac(e)) continue;
      wynik.push({ rodzaj, nazwa: opis, w_formularzu: !!f && zawiera(f, e),
        pole: czysc([e.getAttribute("name"), e.id, e.getAttribute("autocomplete"), co === "SELECT" ? nazwa(e) : ""].join(" ")) });
    }
    return wynik.slice(0, 80);
  };
  // Największy przycisk w swoim formularzu, okienku albo na stronie (bez nagłówka, stopki i rozwijanych części).
  const glowny = (el) => {
    const pow = (e) => { const r = prostokat(e); return r.width * r.height; };
    const gdzie = w_formularzu(el) || blisko(el, OKNA) || document;
    return !qs(gdzie, "button,[role=button],input[type=submit],input[type=button]").some((e) => e !== el &&
      widoczny(e) && !blisko(e, "header,footer,nav") && !e.hasAttribute("aria-expanded") &&
      !e.hasAttribute("aria-haspopup") && pow(e) > pow(el) * 1.05);
  };
  // Gdzie stoi przycisk: tekst okienka, najbliższy blok i cała strona (skutek kliknięcia i kwota na karcie zgody).
  // Napisy samych przycisków okienka pomijamy: „Usuń” obok „OK” nie znaczy, że „OK” usuwa.
  // Przyciski stojące obok siebie dają jedną linię („AnulujTak, usuń”), więc odejmujemy je po kolei, od najdłuższego.
  const bez_napisow = (t, przyciski) => {
    const napisy = [...new Set(przyciski.map((x) => czysc(tekst(x))))].filter(Boolean)
      .sort((x, y) => y.length - x.length);
    return t.split("\n").filter((w) => /[\p{L}\p{N}]/u.test(napisy.reduce((r, n) => r.split(n).join(" "), czysc(w))))
      .join("\n").slice(0, 3000);
  };
  const miejsce = (el) => {
    const napis = (x) => tekst(x).trim();
    const d = blisko(el, OKNA);
    let okienko = "";
    if (d && widoczny(d)) {
      okienko = bez_napisow(napis(d), qs(d, "button,[role=button],a[href]"));
    }
    let k = el;
    while (rodzic(k) && rodzic(k) !== document.body && napis(rodzic(k)).length <= 600) k = rodzic(k);
    // Zwykły link na inny adres tylko tam przechodzi; „?action=delete” albo link obsługiwany skryptem już nie.
    const l = blisko(el, "a[href]");
    let przejscie = false;
    if (l && /^https?:/.test(l.href) && !["onclick", "data-method", "data-turbo-method", "data-confirm", "download"]
      .some((n) => l.hasAttribute(n)))
      przejscie = l.href.split("#")[0] !== l.ownerDocument.location.href.split("#")[0] &&
        !/delete|remove|usun|cancel|destroy|[?&](action|do|op|cmd)=/i.test(l.pathname + l.search);
    return { okienko, okolica: k === el ? "" : napis(k), strona: document.body ? napis(document.body).slice(0, 60000) : "",
      otwiera: ["true", "dialog", "menu", "listbox"].includes(el.getAttribute("aria-haspopup") || ""), przejscie,
      wybrane: wybrane(el), glowny: glowny(el),
      wlasne_pola: formularz(el).some((p) => !["checkbox", "radio", "switch"].includes(p.rola)) };
  };
  const po_nr = () => {
    const sel = "[" + ATR + '="' + a.znacznik + ":" + a.nr + '"]';
    for (const k of [document, ...w_srodku.values()]) { const el = k.querySelector(sel); if (el) return el; }
    return null;
  };

  // Przewijanie: cała strona albo jej część z własnym paskiem (lista, tabela, okienko).
  const cala_strona = document.scrollingElement || document.documentElement;
  const caly_dokument = (el) => el === (el.ownerDocument.scrollingElement || el.ownerDocument.documentElement);
  const przewija_sie = (el, poziomo) => {
    if ((poziomo ? el.scrollWidth - el.clientWidth : el.scrollHeight - el.clientHeight) < 4) return false;
    const os = (e) => { const s = getComputedStyle(e); return poziomo ? s.overflowX : s.overflowY; };
    if (!caly_dokument(el)) return /auto|scroll|overlay/.test(os(el)) && el.clientHeight > 20 && el.clientWidth > 20;
    const b1 = el.ownerDocument.body, o = os(el) === "visible" && b1 ? os(b1) : os(el);
    return o !== "hidden" && o !== "clip";
  };
  const okno_na = (el) => {
    let w = { left: 0, top: 0, right: innerWidth, bottom: innerHeight };
    if (!el) return w;
    const przytnij = (r) => { w = { left: Math.max(w.left, r.left), top: Math.max(w.top, r.top),
      right: Math.min(w.right, r.right), bottom: Math.min(w.bottom, r.bottom) }; };
    for (let f = ramka_wokol(el); f; f = ramka_wokol(f)) przytnij(prostokat(f));
    if (!caly_dokument(el)) przytnij(prostokat(el));
    return w;
  };
  const pole_okna = (el) => {
    const r = okno_na(el);
    return Math.max(0, r.right - r.left) * Math.max(0, r.bottom - r.top);
  };
  const w_oknie = (r, o) => r.right > o.left + 1 && r.left < o.right - 1 && r.bottom > o.top + 1 && r.top < o.bottom - 1;
  const czesci = (korzen, poziomo) => qs(korzen, "*").filter((e) => e !== cala_strona &&
    e !== e.ownerDocument.body && przewija_sie(e, poziomo) && widoczny(e));
  const wybierz_obszar = (poziomo) => {
    for (let e = a.nr ? po_nr() : null; e; e = rodzic(e)) if (przewija_sie(e, poziomo)) return e;
    const m = modalne().pop();
    const najwieksza = (l) => l.sort((x, y) => pole_okna(y) - pole_okna(x))[0];
    if (m) {
      const w = [...(przewija_sie(m, poziomo) ? [m] : []), ...czesci(m, poziomo)];
      if (w.length) return najwieksza(w);
    }
    return przewija_sie(cala_strona, poziomo) ? cala_strona : najwieksza(czesci(document, poziomo)) || null;
  };
  const obszar = () => { const e = window.__kamilObszar; return e && e.isConnected ? e : cala_strona; };
  const miara = (el, poziomo) => {
    const o = okno_na(el);
    return { strona: el === cala_strona, x: (o.left + o.right) / 2, y: (o.top + o.bottom) / 2,
      od: Math.round(Math.abs(poziomo ? el.scrollLeft : el.scrollTop)),
      widac: poziomo ? el.clientWidth : el.clientHeight, calosc: poziomo ? el.scrollWidth : el.scrollHeight,
      tresc: surowy(el).length,
      laduje: qs(el, '[aria-busy=true],[role=progressbar],progress')
        .some((e) => widoczny(e) && w_oknie(prostokat(e), o)) };
  };
  const tekst_w_oknie = (korzen, o) => {
    const linie = [], okna = new Map();  // ramka przewija się osobno: liczy się to, co w niej teraz widać
    const okno_dokumentu = (d) => { if (!okna.has(d)) okna.set(d, okno_na(d.scrollingElement || d.documentElement)); return okna.get(d); };
    let blok = null;
    for (const n of teksty(korzen)) {
      const p = n.parentElement;
      if (!p || !n.data.trim() || /^(SCRIPT|STYLE|NOSCRIPT|TEXTAREA|OPTION)$/.test(p.tagName)) continue;
      const zakres = n.ownerDocument.createRange();
      zakres.selectNodeContents(n);
      const r = na_karcie(p, zakres.getBoundingClientRect());
      if (r.width < 1 || r.height < 1 || !w_oknie(r, o) || !w_oknie(r, okno_dokumentu(n.ownerDocument)) || !widoczny(p)) continue;
      let b = p;
      while (b !== korzen && rodzic(b) && /^inline|^table-cell|^contents/.test(getComputedStyle(b).display)) b = rodzic(b);
      if (b === blok) linie[linie.length - 1] += " " + n.data; else linie.push(n.data);
      blok = b;
    }
    return linie.map(czysc).join("\n");
  };

  if (op === "obszar") {
    // Co się przewija: część z elementem nr, otwarte okienko, cała strona albo największa przewijana część.
    if (a.nr && !po_nr()) return null;
    const el = wybierz_obszar(a.poziomo);
    window.__kamilObszar = el;
    return el ? miara(el, a.poziomo) : { ...miara(cala_strona, a.poziomo), nic: true };
  }
  if (op === "przewin") {
    if (window.__kamilObszar === null) return null; // przewijanie tej strony jest zablokowane (np. przez okienko)
    const el = obszar(), ruch = a.ile * (a.poziomo ? el.clientWidth : el.clientHeight);
    const cel = a.dokad === "koniec" ? 1e9 : a.dokad === "poczatek" ? -1e9 : ruch;
    el.scrollBy({ [a.poziomo ? "left" : "top"]: cel, behavior: "instant" });
    return miara(el, a.poziomo);
  }
  if (op === "miara") return miara(obszar(), a.poziomo);
  if (op === "pokaz_tekst") {
    // Najgłębszy widoczny element z tym tekstem (także rozbitym na kilka znaczników) na środek okna.
    const szukany = czysc(a.tekst).toLowerCase();
    const ma = (e) => czysc(surowy(e)).toLowerCase().includes(szukany);
    const wglab = (e) => {
      if (/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(e.tagName) || !ma(e)) return null;
      for (const d of dzieci(e).filter((n) => n.nodeType === Node.ELEMENT_NODE)) { const x = wglab(d); if (x) return x; }
      return widoczny(e) ? e : null;
    };
    const o = obszar(), el = wglab(o === cala_strona ? document.body : o);
    if (!el || el === document.body || el === o) return null;
    el.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
    return miara(o, false);
  }

  // Czy na tej stronie ktoś jest zalogowany: „Wyloguj” (także w zwiniętym menu) albo menu konta bez „Zaloguj”.
  // Strona logowania: pole hasła albo adres logowania. Bez wyraźnego znaku nie zgadujemy (oba pola false).
  const stan_konta = () => {
    const WYLOGUJ = /^(wyloguj( się| mnie)?|log ?out|sign ?out|log ?off|abmelden|ausloggen|cerrar sesión|(se )?déconnexion|se déconnecter|esci|logga ut|odhlásit( se)?|odhlásiť( sa)?|uitloggen|вийти|выйти)$/i;
    const DO_WYLOGOWANIA = /(^|[\/?&=._-])(wyloguj|wylogowanie|log[-_]?out|sign[-_]?out|log[-_]?off|signoutoptions)($|[\/?&=._-])/i;
    const ZALOGUJ = /^(zaloguj( się)?|logowanie|log ?in|sign ?in|anmelden|einloggen|iniciar sesión|connexion|se connecter|accedi|увійти|войти)$/i;
    const MENU = /\b(account|user|profile)\b.*\b(menu|switcher|navigation)\b|\bmenu\b.*\b(account|user|konta|profilu|użytkownika)(?![\wąćęłńóśźż])|^(google account|konto google)\b/i;
    const EMAIL = /[\w.+-]+@[\w-]+(?:\.[\w-]+)+/;
    const napis = (el) => czysc(el.getAttribute("aria-label") || el.getAttribute("title") ||
      (["submit", "button"].includes(typ(el)) && el.tagName === "INPUT" ? el.value : el.textContent)).slice(0, 160);
    // „Konto: biuro@firma.pl [Wyloguj]”: adres stoi obok przycisku, w tym samym pasku. Gdy adresów jest kilka, nie zgadujemy.
    const obok = (el) => {
      for (let e = el.parentElement, i = 0; e && i < 4 && !/^(BODY|MAIN|HTML)$/.test(e.tagName); e = e.parentElement, i++) {
        const t = e.textContent || "", adresy = new Set(t.match(new RegExp(EMAIL.source, "g")) || []);
        if (t.length > 400 || adresy.size > 1) return "";
        if (adresy.size) return [...adresy][0];
      }
      return "";
    };
    let wyloguj = false, menu = false, zaloguj = false, login = "";
    for (const el of qs(document, "a[href],button,input[type=submit],[role=button],[role=link],[role=menuitem]")) {
      const n = napis(el);
      let cel = "";
      try { if (el.tagName === "A") { const u = new URL(el.href); if (/^https?:$/.test(u.protocol)) cel = u.pathname + u.search.slice(0, 80); } }
      catch (e) { cel = ""; }
      // Sam adres nie wystarczy przy długim zdaniu: to artykuł o wylogowaniu, nie przycisk.
      const stad = WYLOGUJ.test(n) || (DO_WYLOGOWANIA.test(cel) && (n.length <= 30 || MENU.test(n)));
      const konto = MENU.test(n);
      wyloguj = wyloguj || stad;
      menu = menu || (konto && widoczny(el));
      zaloguj = zaloguj || (ZALOGUJ.test(n) && widoczny(el));
      if (!login && (stad || konto)) login = (n.match(EMAIL) || [""])[0] || (stad ? obok(el) : "");
    }
    const zalogowano = wyloguj || (menu && !zaloguj);
    const adres_logowania = /^(login|signin|logowanie|accounts?|auth|sso)\./i.test(location.hostname) ||
      /(^|\/)(log[-_]?in|sign[-_]?in|logowanie|zaloguj)(\.\w+)?($|\/)/i.test(location.pathname);
    const haslo = qs(document, "input[type=password]").some(widoczny);
    return { zalogowano, login, logowanie: !zalogowano && (haslo || adres_logowania) };
  };

  if (op === "odczyt") {
    qs(document, "[" + ATR + "]").forEach((e) => e.removeAttribute(ATR));
    const czesc = a.widok ? obszar() : null, widok = a.widok ? okno_na(czesc) : null;
    const w_widoku = (el) => (czesc === cala_strona || zawiera(czesc, el)) && w_oknie(prostokat(el), widok) &&
      w_oknie(prostokat(el), okno_na(el.ownerDocument.scrollingElement || el.ownerDocument.documentElement));
    // Klikalne kafelki nie wypychają z listy prawdziwych przycisków i pól.
    const lista = widok ? wszystkie().filter(w_widoku) : wszystkie();
    let miejsca = Math.max(40, 200 - lista.filter((el) => rola(el) !== "generic").length);
    const els = lista.filter((el) => rola(el) !== "generic" || miejsca-- > 0).slice(0, a.maks || 400);
    const elementy = els.map((el, i) => {
      el.setAttribute(ATR, a.znacznik + ":" + (i + 1));
      return Object.assign({ nr: i + 1 }, info(el));
    });
    const widac = widok ? tekst_w_oknie(czesc === cala_strona ? document.body : czesc, widok) :
      (document.body ? tekst(document.body) : "").replace(/[ \t]+/g, " ").replace(/\n\s*\n+/g, "\n");
    // Części z własnym paskiem, w których jest coś jeszcze niżej: numer elementu w środku wystarczy, żeby je przewinąć.
    const inne = czesci(document, false).filter((e) => e !== czesc && pole_okna(e) > 0 &&
      e.scrollTop + e.clientHeight < e.scrollHeight - 4)
      .map((e) => { const x = qs(e, "[" + ATR + "]")[0]; return x ? nr_odczytu(x) : null; }).filter(Boolean);
    const pow = (f) => { const r = prostokat(f); return r.width * r.height; };
    const ramki = qs(document, "iframe,frame").filter((f) => !dokument_ramki(f) && /^https?:/.test(f.src) && widoczny(f) &&
      pow(f) >= 20000 && (!widok || w_widoku(f))).sort((x, y) => pow(y) - pow(x)).slice(0, 3)
      .map((f) => ({ nazwa: czysc(f.title || f.getAttribute("aria-label")).slice(0, 120), adres: f.src }));
    return { tytul: document.title, adres: location.href, tekst: widac.slice(0, 60000), elementy, ramki, konto: stan_konta(),
      przewijane: [...new Set(inne)].slice(0, 5) };
  }
  if (op === "cel") {
    const el = po_nr();
    if (!el) return null;
    return Object.assign(info(el), srodek(el), miejsce(el), { adres: location.href });
  }
  if (op === "formularz") {
    const el = po_nr();
    if (!el) return null;
    const f = w_formularzu(el), wokol = f || blok(el);
    return Object.assign(info(el), miejsce(el), { adres: location.href, tytul: document.title, pola: formularz(el), luzem: !f,
      tekst: wokol ? tekst_strony(wokol) : "" }, a.poczta ? mail(el) : null);
  }
  if (op === "wskaz") {
    // Który to element wśród elementów o tej samej roli i nazwie: w okienku czy na stronie, przy jakim tekście
    // i który z kolei. To idzie do szkicu; po zgodzie „znajdz” odszuka ten sam element.
    const el = po_nr();
    if (!el) return null;
    const m = modalne();
    const pasuje = pasujace(rola(el), nazwa(el));
    const opis = (x) => ({ nr: nr_odczytu(x), w_okienku: w_okienku(x), pod_okienkiem: pod_okienkiem(x, m),
      zaslonieto: srodek(x).zaslonieto });
    const opisy = pasuje.map(opis);
    const ja = pasuje.indexOf(el);
    const moj = ja >= 0 ? opisy[ja] : opis(el);
    let grupa = pasuje.filter((x, i) => !opisy[i].pod_okienkiem && !opisy[i].zaslonieto &&
      opisy[i].w_okienku === moj.w_okienku);
    const kont = grupa.length > 1 && grupa.includes(el) ? kontekst(el, pasuje) : "";
    if (kont) grupa = grupa.filter((x) => kontekst(x, pasuje) === kont);
    const inne = pasuje.map((x, i) => Object.assign({}, opisy[i], { kontekst: kontekst(x, pasuje) }))
      .filter((x, i) => i !== ja).slice(0, 10);
    srodek(el);
    return Object.assign(moj, { kolejny: grupa.indexOf(el), ile: grupa.length, kontekst: kont,
      wszystkich: pasuje.length, inne });
  }
  if (op === "znajdz") {
    // Po zgodzie: ten sam element co w szkicu. Pomija duplikaty pod okienkiem i zasłonięte; reszta musi się zgadzać
    // (okienko, tekst wokół, liczba takich samych), inaczej nic nie wybiera i nic się nie kliknie.
    const m = modalne();
    const pasuje = pasujace(a.rola, a.nazwa);
    let grupa = pasuje.filter((x) => dostepny(x, m));
    if (typeof a.w_okienku === "boolean") grupa = grupa.filter((x) => w_okienku(x) === a.w_okienku);
    if (a.kontekst) grupa = grupa.filter((x) => kontekst(x, pasuje) === a.kontekst);
    const ile = a.ile || 1, kolejny = a.kolejny || 0;
    if (grupa.length !== ile || !grupa[kolejny])
      return { znaleziono: false, ile: grupa.length, wszystkich: pasuje.length, adres: location.href };
    const el = grupa[kolejny];
    return Object.assign({ znaleziono: true, ile: grupa.length, adres: location.href, tytul: document.title,
      pola: formularz(el) }, info(el), srodek(el), miejsce(el), a.poczta ? mail(el) : null);
  }
  if (op === "fokus") {
    const el = po_nr();
    if (!el) return null;
    el.focus();
    if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") {
      if (a.dopisz) { const n = (el.value || "").length; try { el.setSelectionRange(n, n); } catch (e) {} }
      else { try { el.select(); } catch (e) {} }
    } else if (el.isContentEditable) {
      const z = el.ownerDocument.createRange(); z.selectNodeContents(el); if (a.dopisz) z.collapse(false);
      const k = el.getRootNode(), s = k.getSelection ? k.getSelection() : el.ownerDocument.getSelection();
      s.removeAllRanges(); s.addRange(z);
    }
    return Object.assign(info(el), { fokus: z_kursorem() === el });
  }
  if (op === "lista") {
    // Rozwinięta lista rysuje się poza stroną, na ekranie człowieka. Strona dostaje kliknięcie (nieraz dopiero wtedy
    // wczytuje pozycje), a pozycje czytamy z niej. Tak samo rozpoznaje listę listy_strony.py.
    const el = po_nr();
    if (!el || el.tagName !== "SELECT" || el.multiple || el.size > 1 || getComputedStyle(el).appearance === "base-select")
      return null;
    if (a.kliknij) {
      el.focus();
      for (const z of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"])
        el.dispatchEvent(new (z.startsWith("p") ? PointerEvent : MouseEvent)(z, { bubbles: true, cancelable: true, composed: true, view: window }));
      return true;
    }
    const widac = [...el.options].filter((x) => !x.hidden && !x.disabled && !x.closest("optgroup[hidden],optgroup[disabled]"));
    return { ile: widac.length, opcje: widac.slice(0, 200).map((x) => czysc(x.label || x.text).slice(0, 160)) };
  }
  if (op === "wybierz") {
    const el = po_nr();
    if (!el || el.tagName !== "SELECT") return null;
    const szukana = czysc(a.tekst).toLowerCase();
    const o = [...el.options].find((x) => czysc(x.text).toLowerCase() === szukana) ||
      [...el.options].find((x) => czysc(x.text).toLowerCase().includes(szukana));
    if (!o) return { wybrano: "", opcje: [...el.options].map((x) => czysc(x.text)).slice(0, 50) };
    el.value = o.value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    return { wybrano: czysc(o.text) };
  }
  if (op === "karta_zgody") {
    // Czy ten element leży na karcie zgody samego Kamila: w najbliższym otoczeniu stoi jej tytuł razem z nagłówkiem albo
    // przyciskiem. Pole do pisania i dłuższy tekst kończą szukanie, więc „Wyślij” pod kartą dalej działa.
    const litery = (t) => (t || "").normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
    let el = a.nr ? po_nr() : a.x !== undefined ? w_punkcie(a.x, a.y) : z_kursorem();
    if (!el) return false;
    const napis = litery(nazwa(el) || tekst(el)), POLE = "textarea,[contenteditable=true],[contenteditable=''],[role=textbox]";
    // Cała karta, z tytułem i swoim przyciskiem, stoi obok: ten element na niej nie leży.
    const cala = (w, k) => k.tytuly.some((x) => litery(tekst(w)).includes(x)) &&
      qs(w, "button,[role=button]").some((b) => k.przyciski.includes(litery(nazwa(b) || tekst(b))));
    let obok = [], skad = null;
    for (; el && el !== el.ownerDocument.documentElement; skad = el, el = rodzic(el)) {
      const t = litery(tekst(el));
      obok = [...obok, ...a.karty.filter((k) => !obok.includes(k) && t.length <= k.ile && k.tytuly.some((x) => t.includes(x)) &&
        [...el.children].some((w) => skad && !w.contains(skad) && cala(w, k)))];
      const zostaly = a.karty.filter((k) => t.length <= k.ile && !obok.includes(k));
      if (!zostaly.length) return false;
      if (zostaly.some((k) => k.tytuly.some((x) => t.includes(x)) && k.znaki.some((x) => t.includes(x)))) return true;
      if (!zostaly.some((k) => k.przyciski.includes(napis)) && (el.matches(POLE) || qs(el, POLE).length)) return false;
    }
    return false;
  }
  if (op === "ustaw") {
    // Data, godzina, suwak, kolor: wartość jak z wybieraka, razem ze zdarzeniami, na które czeka strona.
    const el = po_nr();
    if (!el || !ustawiane(el)) return null;
    el.focus();
    Object.getOwnPropertyDescriptor(el.ownerDocument.defaultView.HTMLInputElement.prototype, "value").set.call(el, a.tekst);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    return { wartosc: el.value, od: el.min, do: el.max, co: el.step };
  }
  if (op === "odszukaj") {
    // Element po nazwie (kroki.py): strona pokazała go dopiero po wcześniejszym kroku albo narysowała od nowa. Dostaje
    // wolny numer w tym samym odczycie, więc dalej idzie tą samą drogą co element z odczytu. Kilka pasujących: żaden.
    const norm = (s) => czysc(s).toLowerCase().replace(/[\s:*]+/g, " ").trim(), n = norm(a.nazwa), m = modalne();
    const do_zaznaczania = ["checkbox", "radio", "switch"];
    const dobra = (el) => a.rodzaj === "zaznacz" ? do_zaznaczania.includes(rola(el)) : a.rodzaj !== "wpisz" ||
      ["textbox", "searchbox", "combobox", "select"].includes(rola(el)) || !!ustawiane(el);
    let pasuje = (a.rola ? pasujace(a.rola, a.nazwa) : wszystkie().filter(dobra)).filter((el) => !pod_okienkiem(el, m));
    if (!a.rola) {
      const nazwy = new Map(pasuje.map((el) => [el, [nazwa(el), grupa(el) + " " + nazwa(el)].map(norm)]));
      const proby = [(x) => x === n, (x) => x.startsWith(n), (x) => x.includes(n)];
      const trafione = proby.map((t) => pasuje.filter((el) => nazwy.get(el).some(t))).find((x) => x.length);
      pasuje = trafione || [];
      pasuje = pasuje.filter((el) => !pasuje.some((x) => x !== el && zawiera(el, x)));  // wiersz i przycisk w nim: przycisk
    }
    if (pasuje.length !== 1)
      return { ile: pasuje.length, takie: pasuje.slice(0, 6).map((el) => Object.assign(info(el), { nr: nr_odczytu(el), obok: kontekst(el, pasuje) })) };
    const el = pasuje[0];
    let nr = nr_odczytu(el);
    if (!nr) {
      nr = a.nr || a.wolny;
      el.setAttribute(ATR, a.znacznik + ":" + nr);
    }
    return Object.assign({ ile: 1, nr }, info(el));
  }
  if (op === "braki") {
    // Pola, których strona jeszcze nie przyjmie: wymagane i puste albo ze złą treścią. Z powodem od przeglądarki.
    const grupy = new Set();
    return qs(document, "input,select,textarea,[aria-invalid=true]").filter((el) => {
      const zle = el.getAttribute("aria-invalid") === "true" || (el.willValidate && !el.validity.valid);
      if (!zle || !(widoczny(el) || [...(el.labels || [])].some(widoczny))) return false;
      if (typ(el) !== "radio" || !el.name) return true;
      return !grupy.has(el.name) && !!grupy.add(el.name);
    }).slice(0, 15).map((el) => ({ nr: nr_odczytu(el) || [...(el.labels || [])].map(nr_odczytu).find(Boolean) || null,
      nazwa: (typ(el) === "radio" && grupa(el)) || nazwa(el), powod: czysc(el.validationMessage).slice(0, 160) }));
  }
  if (op === "aktywny") {
    const el = z_kursorem();
    if (!el || (el === el.ownerDocument.body && !el.isContentEditable) || el === el.ownerDocument.documentElement)
      return { rola: "brak" };
    if (el.tagName === "IFRAME") return { rola: "ramka", nazwa: el.title || "" };
    return Object.assign(info(el), miejsce(el));
  }
  if (op === "komunikaty") {
    // Co strona sama ogłasza („Wysłano wiadomość”, „Osiągnięto limit”), a nie treść maili.
    return qs(document, "[role=alert],[role=alertdialog],[role=status],[aria-live=assertive],[aria-live=polite]")
      .filter((x) => widoczny(x) && !x.isContentEditable && !x.querySelector("[contenteditable=true]"))
      .map((x) => czysc(tekst(x)).slice(0, 300)).filter(Boolean).slice(0, 20);
  }
  if (op === "okienka") {
    // Okienka widoczne na stronie: oznaczone (dialog, role, popover) i te z samego stylu, czyli blok przypięty nad stroną.
    // `a.zapamietaj` zaznacza je przed kliknięciem, więc po nim wiadomo, które się właśnie otworzyły.
    const BYLO = ATR + "-bylo";
    const kand = qs(document, OKNA).filter(widoczny);
    try { kand.push(...qs(document, "[popover]:popover-open").filter(widoczny)); } catch (e) { /* brak */ }
    const PRZYCISKI = "button,[role=button],input[type=submit],input[type=button],a[href]";
    for (const [px, py] of [[0.5, 0.5], [0.5, 0.3], [0.5, 0.15], [0.3, 0.3], [0.5, 0.85], [0.85, 0.85]]) {
      let x = w_punkcie(innerWidth * px, innerHeight * py), przypiety = null;
      for (; x && x !== document.body && x !== document.documentElement; x = rodzic(x))
        if (getComputedStyle(x).position === "fixed") przypiety = x;
      if (przypiety && qs(przypiety, PRZYCISKI).length && tekst(przypiety).length <= 3000 &&
        !kand.some((k) => zawiera(k, przypiety) || zawiera(przypiety, k))) kand.push(przypiety);
    }
    const okna = kand.filter((k, i) => kand.indexOf(k) === i && !kand.some((d) => d !== k && zawiera(k, d)));
    // Okienko, które zmieniło treść („Usuń” zamienione w „Na pewno?”), to nowe pytanie.
    const skrot = (d) => String([...czysc(tekst(d))].reduce((h, c) => (h * 31 + c.codePointAt(0)) | 0, 7));
    const byloJuz = (d) => d.hasAttribute(BYLO) && (!d.matches(OKNA) || d.getAttribute(BYLO) === skrot(d));
    if (a.zapamietaj) {
      qs(document, "[" + BYLO + "]").forEach((e) => e.removeAttribute(BYLO));
      okna.forEach((d) => d.setAttribute(BYLO, skrot(d)));
    }
    return okna.map((d) => {
      const guziki = qs(d, PRZYCISKI).filter(widoczny);
      return {
        bylo: byloJuz(d),
        tekst: bez_napisow(tekst(d), guziki),
        pola: qs(d, "input,select,textarea,[contenteditable=true]")
          .filter((p) => widoczny(p) && !["hidden", "submit", "button", "reset", "image"].includes(typ(p))).length,
        przyciski: guziki.slice(0, 12).map((x) => Object.assign(info(x), miejsce(x), srodek(x))),
      };
    });
  }
  if (op === "lista_maili") {
    // Lista maili na dowolnej stronie poczty: wiersze jednego rodzaju, z których każdy ma datę i coś poza nią. Data
    // i stan „nieprzeczytany” zmieniają się same, więc do tekstu wiersza nie wchodzą.
    const slowa = new Set(["am", "pm", "r", "o", "at"]), dni = new Set();
    const dodaj = (gdzie, t) => (t.toLowerCase().match(/\p{L}+/gu) || []).forEach((s) => gdzie.add(s));
    for (const j of [document.documentElement.lang, navigator.language, "pl", "en"]) {
      try {
        for (const ile of ["short", "long"]) {
          const f = new Intl.DateTimeFormat(j, { weekday: ile, day: "numeric", month: ile, hour: "numeric" });
          for (let i = 0; i < 12; i++) for (const d of [1, 2, 3, 4, 5, 6, 7]) dodaj(slowa, f.format(new Date(2024, i, d, 2 * i)));
        }
        const f = new Intl.RelativeTimeFormat(j, { numeric: "auto" });
        [-2, -1, 0].forEach((d) => { const t = f.format(d, "day"); if (!/\d/.test(t)) dodaj(dni, t); });
      } catch (e) { /* strona podała zły kod języka */ }
    }
    const data = (t) => {
      const s = t.toLowerCase().match(/\p{L}+/gu) || [];
      if (t.length > 40 || !s.every((x) => slowa.has(x) || dni.has(x))) return false;
      return /\d/.test(t) ? s.length > 0 || /\d\s*[:./-]\s*\d/.test(t) : s.some((x) => dni.has(x));
    };
    const rodzaje = new Map(), wzietych = new Set(), pierwszy = new Map();
    for (const el of qs(document, "tr,li,[role=row],[role=option],[role=listitem]").slice(0, 600).reverse()) {
      if (wzietych.has(el) || !widoczny(el)) continue;
      const t = teksty(el).filter((n) => n.parentElement && widoczny(n.parentElement)).map((n) => czysc(n.data)).filter(Boolean);
      const tresc = t.filter((x) => !data(x));
      if (!tresc.length || tresc.length === t.length) continue;
      for (let x = rodzic(el); x; x = rodzic(x)) wzietych.add(x);  // liczy się wiersz, a nie tabela, w której stoi
      const id = [], maile = new Set();
      for (const x of [el, ...qs(el, "*")]) for (const { name, value } of x.attributes) {
        if (/message-?id$/i.test(name) && value) id.push([name, value]);
        if (value.length < 200) (value.match(/[\w.+-]+@[\w-]+(\.[\w-]+)+/g) || []).forEach((m) => maile.add(m.toLowerCase()));
      }
      const wersja = id.find(([n]) => /non-?draft/i.test(n)) || id[0];
      const rodzaj = el.tagName + (el.getAttribute("role") || "");
      if (!rodzaje.has(rodzaj)) { rodzaje.set(rodzaj, []); pierwszy.set(rodzaje.get(rodzaj), el); }
      rodzaje.get(rodzaj).unshift({ id: wersja ? wersja[1] : "", tekst: tresc.join(" ").slice(0, 400), maile: [...maile] });
    }
    const wiersze = [...rodzaje.values()].sort((x, y) => y.length - x.length)[0] || [];
    // Lista podzielona na dwie karty („Priorytetowe” i „Inne”): para kart, która stoi najbliżej listy.
    const KARTY = ATR + "-karty", lista = pierwszy.get(wiersze), karty_w = (x) => qs(x, "[role=tab]").filter(widoczny);
    const wspolny = (x) => {
      while (x && !zawiera(x, lista)) x = rodzic(x);
      let ile = 0;
      for (; x; x = rodzic(x)) ile++;
      return ile;
    };
    const pary = qs(document, "[role=tablist]").filter((x) => karty_w(x).length === 2 && !(lista && zawiera(lista, x)));
    const para = pary.find((x) => x.hasAttribute(KARTY)) || (lista && pary.sort((x, y) => wspolny(y) - wspolny(x))[0]);
    if (para && a.przelacz !== undefined) { para.setAttribute(KARTY, ""); karty_w(para)[a.przelacz].click(); }
    const karty = para ? karty_w(para).map((x) => x.getAttribute("aria-selected") === "true") : [];
    return { adres: location.href, wiersze: wiersze.slice(0, 50), karty };
  }
  if (op === "adres_kalendarza") {
    // Tajny adres iCal ze strony ustawień kalendarza (kalendarz_adres.py): z pola, z linku albo z tekstu.
    const wzor = /(?:https|webcal):\/\/(?:calendar\.google\.com\/calendar\/ical\/[^\s"'<>]+\/private-[^\s"'<>]+\/basic\.ics|outlook\.(?:office|office365|live)\.com\/owa\/calendar\/[^\s"'<>]+\/calendar\.ics)/g;
    const teksty = [
      ...qs(document, "input,textarea").map((e) => e.value || ""),
      ...qs(document, "a[href]").map((e) => e.href),
      ...[document, ...w_srodku.values()].map((d) => { const k = d.body || d; return k.innerText || k.textContent || ""; }),
    ];
    return [...new Set(teksty.flatMap((t) => t.match(wzor) || []))].slice(0, 10);
  }
  if (op === "czekanie") {
    // Jedno spojrzenie dla czekania (czekanie.py). Tekst bez odstępów, bo strona dzieli słowa na kawałki; nazwy osobno,
    // bo przycisk z samą ikoną ma tylko nazwę. Wpisane treści się nie liczą. Odcisk obejmuje też obrazy, dźwięk i film.
    const scisk = (s) => (s || "").toLowerCase().replace(/\s+/g, "");
    const caly = document.body ? tekst_strony(document.body) : "", elementy = wszystkie();
    const nazwy = elementy.map((el) => nazwa(el) + (info(el).wylaczony ? "\u0001" : ""));
    const gdzie = [caly, ...nazwy].map(scisk).join("\u0000"), jest = (s) => gdzie.includes(scisk(s));
    const znajdz_element = (e) => {
      a.znacznik = e.znacznik; a.nr = e.nr;
      const el = po_nr();
      return el && widoczny(el) ? el : e.nazwa ? elementy.find((x) => rola(x) === e.rola && nazwa(x) === e.nazwa) || null : null;
    };
    const w = a.wlacza ? znajdz_element(a.wlacza) : null;
    const media = qs(document, "img,video,audio,source").map((m) => m.currentSrc || m.src || "").join("\u0000");
    let odcisk = 0;
    for (const z of gdzie + media) odcisk = (odcisk * 31 + z.codePointAt(0)) | 0;
    return { tytul: document.title, adres: location.href, teksty: a.teksty.map(jest), odcisk, koniec: caly.slice(-500),
      jest: a.znika ? !!znajdz_element(a.znika) : a.zniknie ? jest(a.zniknie) : null, wlaczony: w ? !info(w).wylaczony : null };
  }
  if (op === "stan") {
    // `siec`: czy strona się wczytała i co odpowiedział serwer (po_kliknieciu.py).
    const n = performance.getEntriesByType("navigation")[0] || {}, blad = location.protocol === "chrome-error:";
    const siec = {
      adres: location.href, dokument: performance.timeOrigin, czas: performance.now(), odpowiedz: n.responseStatus || 0,
      kod_bledu: blad ? ((document.body?.innerText || "").match(/\bERR_[A-Z0-9_]+|\bHTTP ERROR \d+/) || [""])[0] : "",
      prosby: performance.getEntriesByType("resource").filter((r) => /^(fetch|xmlhttprequest)$/.test(r.initiatorType)).slice(-40)
        .map((r) => ({ adres: r.name.slice(0, 300), od: r.startTime, odpowiedz: r.responseStatus || 0, swoj: r.name.startsWith(location.origin + "/") })),
      pliki: qs(document, "input[type=file]").flatMap((e) => [...e.files].map((f) => f.name)),
    };
    return { tytul: document.title, adres: location.href, gotowe: document.readyState, siec };
  }
  if (op === "link") {
    const el = po_nr();
    if (!el) return null;
    const a2 = blisko(el, "a[href]");
    return Object.assign(info(el), { link: a2 ? a2.href : "", nazwa_pliku: a2 ? a2.getAttribute("download") || "" : "" });
  }
  if (op === "pulapka_pliku") {
    // Kamil dołącza plik: kliknięcie „Załącz” nie otwiera okna wyboru pliku na komputerze, tylko zapamiętuje pole
    // wyboru pliku, w które Kamil zaraz wstawi plik zlecenia. Działa do następnego odczytu pola (POLE_Z_PULAPKI).
    const st = window.__kamilPlik || (window.__kamilPlik = { el: null, on: false, okna: new WeakSet() });
    for (const okno of [window, ...[...w_srodku.values()].filter((w) => w.body).map((w) => w.defaultView)]) {
      if (!okno || st.okna.has(okno)) continue;
      st.okna.add(okno);
      const lap = (el) => st.on && el && el.tagName === "INPUT" && typ(el) === "file" ? ((st.el = el), true) : false;
      const pole_okna = okno.HTMLInputElement.prototype, klik = pole_okna.click, pokaz = pole_okna.showPicker;
      pole_okna.click = function () { if (!lap(this)) return klik.call(this); };
      if (pokaz) pole_okna.showPicker = function () { if (!lap(this)) return pokaz.call(this); };
      okno.document.addEventListener("click", (e) => { if (lap(e.composedPath()[0])) e.preventDefault(); }, true);
    }
    st.el = null;
    st.on = true;
    return true;
  }
  if (op === "media") {
    // Większe obrazy, nagrania, filmy i rysunki (canvas) na stronie; z `rysunek` treść jednego rysunku jako PNG.
    const rysunki = qs(document, "canvas");
    if (a.rysunek !== undefined) {
      try { return rysunki[a.rysunek].toDataURL("image/png"); } catch (e) { return ""; }
    }
    const wynik = [], byly = new Set();
    for (const el of qs(document, "img,video,audio,canvas")) {
      const t = el.tagName, obraz = t === "IMG";
      if (t !== "AUDIO" && !widoczny(el)) continue;
      const szer = el.naturalWidth || el.videoWidth || (t === "CANVAS" ? el.width : 0) || 0;
      const wys = el.naturalHeight || el.videoHeight || (t === "CANVAS" ? el.height : 0) || 0;
      if ((obraz || t === "CANVAS") && (szer < 200 || wys < 200)) continue;  // ikony i awatary
      const zrodlo = el.querySelector("source[src]");
      const adres = t === "CANVAS" ? "" : el.currentSrc || el.src || (zrodlo ? zrodlo.src : "");
      if (t !== "CANVAS" && (!adres || byly.has(adres))) continue;
      byly.add(adres);
      const s = Number.isFinite(el.duration) ? Math.round(el.duration * 10) / 10 : 0;
      wynik.push({
        rodzaj: obraz ? "obraz" : t === "VIDEO" ? "film" : t === "AUDIO" ? "dzwiek" : "rysunek", adres, szer, wys,
        sekund: s, opis: czysc(el.getAttribute("alt") || el.getAttribute("aria-label") || el.title).slice(0, 120),
        ktory: rysunki.indexOf(el),
      });
    }
    return wynik.slice(0, 60);
  }
  if (op === "pole_pliku") {
    // Zwraca element, nie dane: pole o numerze z odczytu (także ukryte pod etykietą) albo ostatnie na stronie.
    if (!a.nr) return qs(document, "input[type=file]").filter((e) => !e.disabled).pop() || null;
    const el = po_nr(), p = el && (ukryte_pole(el) || el);
    return p && p.tagName === "INPUT" && typ(p) === "file" ? p : null;
  }
  /* tu dochodzą operacje ruch_* z ruch_strony.py */
  return null;
}
"""

# Pole wyboru pliku dla DOM.setFileInputFiles: wyrażenia zwracają element (nie JSON), więc idą bez returnByValue.
POLE_Z_PULAPKI = (
    "(() => { const s = window.__kamilPlik; if (!s) return null; s.on = false; "
    "return s.el && s.el.isConnected ? s.el : null; })()"
)


# Operacje, które coś na stronie ruszają (przewijają, przenoszą kursor, zmieniają pole). Reszta tylko czyta.
RUSZA = frozenset(
    {"przewin", "pokaz_tekst", "cel", "wskaz", "znajdz", "fokus", "lista", "wybierz", "ustaw"}
    | {"ruch_od", "ruch_cel", "ruch_lap", "ruch_nad", "ruch_upusc", "ruch_plik", "ruch_fokus"}
    | {"druk_przewin", "druk_rozwin", "druk_cofnij"}
)


DODATKI = {"ruch_": RUCH, "widok_": WIDOK, "druk_": DRUK}
MIEJSCE_NA_RUCH = "  /* tu dochodzą operacje ruch_* z ruch_strony.py */\n"


def wyrazenie(op: str, **argumenty: object) -> str:
    dodatek = next((d for poczatek, d in DODATKI.items() if op.startswith(poczatek)), "")
    pomocnik = POMOCNIK.replace(MIEJSCE_NA_RUCH, dodatek) if dodatek else POMOCNIK
    return f"({pomocnik})({json.dumps(op)}, {json.dumps(argumenty, ensure_ascii=False)})"


POLE_NA_STRONIE = wyrazenie("pole_pliku")


def pole_nr(znacznik: str, nr: int) -> str:
    """Pole wyboru pliku o numerze z odczytu (gdy strona pokazuje je wprost albo pod etykietą „Wybierz plik”)."""
    return wyrazenie("pole_pliku", znacznik=znacznik, nr=int(nr))


# --- jak element wygląda dla modelu -----------------------------------------------------------------------------------
ROLE = {
    "button": "przycisk",
    "link": "link",
    "textbox": "pole",
    "searchbox": "pole wyszukiwania",
    "combobox": "pole wyboru",
    "select": "lista",
    "checkbox": "pole zaznaczenia",
    "radio": "opcja",
    "switch": "przełącznik",
    "tab": "zakładka",
    "menuitem": "pozycja menu",
    "option": "opcja",
    "file": "wybór pliku",
    "range": "suwak",
    "slider": "suwak",
    "color": "wybór koloru",
    "generic": "do kliknięcia",
}


# Pola z wybierakiem przeglądarki: nazwa dla modelu i postać, w jakiej przyjmują wartość.
USTAWIANE = {
    "date": "pole daty",
    "time": "pole godziny",
    "datetime-local": "pole daty i godziny",
    "month": "pole miesiąca",
    "week": "pole tygodnia",
}
POSTAC = {
    "date": "RRRR-MM-DD",
    "time": "GG:MM",
    "datetime-local": "RRRR-MM-DD GG:MM",
    "month": "RRRR-MM",
    "week": "RRRR-Wnn",
    "range": "liczba",
    "color": "#rrggbb",
}
_DATA_PL = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")
_MIESIAC_PL = re.compile(r"\b(\d{1,2})[./-](\d{4})\b")
_GODZINA = re.compile(r"\b(\d{1,2})[:.](\d{2})\b")


def do_wybieraka(rodzaj: str, tekst: str) -> str:
    """Wartość w postaci, jaką przyjmuje pole z wybierakiem: „5.01.2027” to dla niego 2027-01-05."""
    t = tekst.strip()
    if rodzaj in ("date", "datetime-local"):
        t = _DATA_PL.sub(lambda m: f"{m[3]}-{int(m[2]):02}-{int(m[1]):02}", t)
    if rodzaj == "month":
        t = _MIESIAC_PL.sub(lambda m: f"{m[2]}-{int(m[1]):02}", t)
    if rodzaj == "time":
        t = _GODZINA.sub(lambda m: f"{int(m[1]):02}:{m[2]}", t) if _GODZINA.search(t) else f"{t.zfill(2)}:00"
    if rodzaj == "datetime-local" and " " in t:
        dzien, _, godzina = t.partition(" ")
        t = f"{dzien}T{do_wybieraka('time', godzina.replace('godz.', ''))}"
    return (
        t.replace(",", ".").replace("%", "").replace(" ", "")
        if rodzaj == "range"
        else t.lower()
        if rodzaj == "color"
        else t
    )


def wartosc_jawna(el: dict) -> str:
    """Wartość pola do pokazania modelowi albo człowiekowi. Pola haseł, kodów i kart: tylko czy coś w nich jest."""
    if el.get("haslo"):
        return MASKA if el.get("wartosc") else ""
    return str(el.get("wartosc") or "")


def opis_elementu(el: dict) -> str:
    rola = ROLE.get(el.get("rola") or "", el.get("rola") or "element")
    if el.get("haslo"):
        rola = "pole kodu" if el.get("kod") else "pole hasła"
    rola = USTAWIANE.get(el.get("ustawiane") or "", rola)
    tekst = f"{rola} „{el.get('nazwa') or ''}”"
    w = wartosc_jawna(el)
    if (el.get("pole") or el.get("rola") == "slider") and w:
        tekst += f" = „{w}”"
    if el.get("haslo") and not el.get("swoje"):
        tekst += " (wpisuje tylko człowiek)"
    if el.get("wylaczony"):
        tekst += " (nieaktywny)"
    if el.get("przeciagalny"):
        tekst += " (da się przeciągnąć)"
    return tekst


def tekst_odczytu(d: dict, szukaj: str | None = None, *, widok: bool = False) -> str:
    szukaj = (szukaj or "").casefold().strip()
    linie = [x.strip() for x in str(d.get("tekst") or "").splitlines() if x.strip()]
    elementy = d.get("elementy") or []
    if szukaj:
        linie = [x for x in linie if szukaj in x.casefold()]
        elementy = [e for e in elementy if szukaj in opis_elementu(e).casefold()]
    tresc = "\n".join(linie)
    if len(tresc) > MAKS_TEKST:
        tresc = (
            tresc[:MAKS_TEKST].rstrip() + "\n(…tekst skrócony; resztę znajdziesz przez przegladarka_odczyt z szukaj)"
        )
    wynik = [f"Strona: {d.get('tytul') or '(bez tytułu)'}", f"Adres: {d.get('adres') or ''}", ""]
    naglowek = "Widać teraz:" if widok else "Tekst strony:"
    wynik += [naglowek + (f" (tylko linie z „{szukaj}”)" if szukaj else ""), tresc or "(brak)", ""]
    wynik.append("Elementy (numery ważne do następnego odczytu):")
    wynik += [f"[{e['nr']}] {opis_elementu(e)}" for e in elementy[:MAKS_ELEMENTOW]]
    if len(elementy) > MAKS_ELEMENTOW:
        wynik.append(
            f"(…i jeszcze {len(elementy) - MAKS_ELEMENTOW}; zawęź przez szukaj albo przewiń: przegladarka_przewin)"
        )
    if not elementy:
        wynik.append("(brak)")
    if d.get("przewijane"):
        numery = ", ".join(f"[{x}]" for x in d["przewijane"])
        wynik.append(f"Osobno przewija się część strony z: {numery} (przegladarka_przewin z tym nr pokaże resztę).")
    if ramki := d.get("ramki"):
        wynik += [
            "",
            "Osadzone z innej strony (stąd ich nie widać; otwórz adres przez przegladarka_otworz w nowej karcie):",
        ]
        wynik += [f"- „{r.get('nazwa') or 'bez nazwy'}”: {r['adres']}" for r in ramki]
    return "\n".join(wynik)


def pola_formularza(pola: list[dict]) -> list[str]:
    return [f"{p.get('nazwa') or '(pole bez nazwy)'} = {wartosc_jawna(p) or '(puste)'}" for p in pola]


def odcisk(pola: list[dict]) -> str:
    """Skrót stanu formularza (z maskowaniem). Inny przy wykonaniu niż przy podglądzie: strona się zmieniła."""
    return hashlib.sha256("\n".join(pola_formularza(pola)).encode()).hexdigest()[:16]


def _wylicz(nazwy: list[str], ile: int = 8) -> str:
    n = list(dict.fromkeys(nazwy))
    return polacz(polacz(*n[:ile], sep=", "), *([dwa(" i jeszcze {}", len(n) - ile)] if len(n) > ile else []))


# Nazwy pól maila dopisuje program, nie strona. Samo „Do” ma w słowniku kart inne znaczenie (data „do kiedy”).
_POLA_MAILA = {"Do": "To", "DW": "Cc", "UDW": "Bcc", "Załączniki": "Attachments"}


def pola_na_karcie(pola: list[dict], nazwy: dict | None = None) -> str:
    """Formularz dla człowieka, który ma się zgodzić: co jest wpisane, a na końcu, co zostaje puste. `nazwy`: tłumaczenie
    obcych nazw od Kamila; nazwa ze strony zostaje obok, więc zawsze widać, które to pole."""

    def czysta(n: object) -> str:
        return " ".join(str(n or "").split()).strip(" :*")[:80]

    tlumaczenia = {czysta(k).casefold(): czysta(v) for k, v in (nazwy or {}).items() if isinstance(v, str)}

    def po_ludzku(n: object) -> str:
        n = czysta(n)
        inna = tlumaczenia.get(n.casefold())
        return f"{inna} ({n})" if n and inna and inna.casefold() != n.casefold() else n or dwa("pole bez nazwy")

    wpisane: dict[str, list[str]] = {}  # „nazwa” -> wartości; w grupie opcji jest ich kilka
    puste: list[str] = []
    odznaczone: list[str] = []
    grupy = {str(p["grupa"]) for p in pola if p.get("grupa") and p.get("wartosc") == "zaznaczone"}
    for p in pola:
        w = wartosc_jawna(p).strip()
        if p.get("rola") in ("checkbox", "radio", "switch"):
            g = str(p.get("grupa") or "")
            if w == "zaznaczone":
                wpisane.setdefault(po_ludzku(g) if g else dwa("Zaznaczone"), []).append(po_ludzku(p.get("nazwa")))
            elif g and g not in grupy:
                puste.append(po_ludzku(g))
            elif not g and p.get("rola") != "radio":
                odznaczone.append(po_ludzku(p.get("nazwa")))
            continue
        nazwa = po_ludzku(p.get("nazwa"))
        if p.get("nasza"):
            nazwa = z_przekladem(nazwa, _POLA_MAILA.get(nazwa, nazwa))
        if not w:
            puste.append(nazwa)
            continue
        if p.get("rola") == "file":  # przeglądarka podaje „C:\\fakepath\\cv.pdf”
            w = w.rsplit("\\", 1)[-1]
        wpisane.setdefault(nazwa, []).append("\n" * ("\n" in w) + w)
    czesci = []
    if wpisane:
        czesci.append(dwa("W formularzu:"))
        for n, w in wpisane.items():
            czesci.append(polacz("• ", n, ":" if w[0].startswith("\n") else ": ", polacz(*w, sep=", ")))
    if odznaczone:
        czesci.append(dwa("Niezaznaczone: {}", _wylicz(odznaczone)))
    if puste:
        czesci.append(dwa("Puste zostają: {}", _wylicz(puste)))
    return polacz(*czesci, sep="\n")


# --- bramka zgody -----------------------------------------------------------------------------------------------------
# Nazwy przycisków i linków z ostatecznym skutkiem na zewnątrz (wysyłka, płatność, usunięcie, publikacja, umowa):
# kliknąć je można tylko przez przegladarka_zatwierdz_klik. Jedno źródło dla zwykłego klikania i dla zgody na całe
# zadanie (zakres_strona.py). Zwykłe „Zapisz”, „Akceptuj” (ciasteczka), „Zastosuj” (filtry), „Anuluj” (okienko),
# „Do koszyka”, „Moje zamówienia” czy „Przejdź do płatności” przechodzą; liczą się dopiero w parze, niżej.
def _slowa(*wyrazy: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w)({'|'.join(wyrazy)})(?!\w)", re.I)


PLACI = _slowa(
    "zapłać|zaplac|zapłacić|zapłacę|płacę|opłać|oplac|opłacić|opłacam|wykup|wykupić|wykupuję|wykupuje|kup|kupić|kupuję|kupuje|kupię|zamów|zamow|zamawiam|"
    r"zamówić|przelej|przelać|wpłać|wplac|wypłać|wyplac|doładuj|doladuj|licytuj|zalicytuj|obowiązk\w+\s+zapłaty|"
    r"obowiazk\w+\s+zaplaty",
    r"(wyślij|wyslij|wysyłam|prześlij|przeslij|przekaż|przekaz|zainwestuj|zasil\w*)\s+(\w+\s+)?(pieniądze|pieniadze|środki|"
    r"srodki|gotówkę|konto|portfel|saldo)",
    r"pay|buy|purchase|order|transfer|donate|top\s+up|(place|submit)\s+(a\s+|my\s+|your\s+)?(bid|bet)|"
    r"(send|wire|add|invest)\s+(\w+\s+)?(money|funds|cash)",
    r"geld\s+(senden|überweisen)|envoyer\s+de\s+l['’]argent|enviar\s+dinero|invia(re)?\s+denaro",
    r"kaufen|bestellen|bezahlen|zahlungspflichtig\w*|überweisen|spenden",
    r"acheter|commander|payer|passer\s+(la\s+)?commande",
    r"comprar|pagar|(realizar|hacer|tramitar|finalizar)\s+(el\s+|la\s+)?(pedido|compra)|encomendar",
    r"acquista|compra|paga|ordina(?!\s+per)",
    r"kopen|betalen|bestelling\s+plaatsen|köp|köpa|köb|køb|kjøp|beställ|bestil|bestill|betala|betal",
    "koupit|objednat|zaplatit|kúpiť|objednať|zaplatiť",
    r"купити|купить|замовити|заказать|оформ\w+\s+за(мовлення|каз)|оплатити|оплатить|сплатити|заплатить",
)
USUWA = _slowa(
    "usuń|usun|usunąć|skasuj|wykasuj|delete|remove|erase|wipe|purge|destroy|löschen|loeschen|supprimer|résilier|kündigen|"
    r"eliminar|borrar|excluir|apagar|elimina|cancella|verwijderen|ta\s+bort|radera|slet|slett|smazat|odstranit|vymazať|"
    "odstrániť|видалити|удалить",
    # Zamknięcie i odwołanie: samo „Anuluj” zamyka okienko, a „Anuluj subskrypcję” już nie.
    r"(deaktywuj|dezaktywuj|zamknij|zlikwiduj|anuluj|odwołaj|odwolaj|wypowiedz|rozwiąż|rozwiaz|zakończ|zakoncz|zrezygnuj\s+z|"
    r"rezygnuję\s+z|cancel|close|deactivate|disable|terminate|end|revoke)\s+((swoje|swoją|moje|moją|to|tę|te|my|your|the|"
    r"this)\s+){0,2}(kont[oa]|umow|umów|subskrypcj|abonament|członkostw|zamówien|zamowien|rezerwacj|wizyt|spotkani|account|"
    r"subscription|membership|contract|agreement|order|booking|reservation|appointment|meeting)\w*(?!\s+menu)",
    r"(opróżnij|oproznij|empty)\s+(the\s+|this\s+|ten\s+)?(kosz|folder|spam|trash|bin|junk)",
)
# Wysłanie, publikacja i zgłoszenie: z samej nazwy wiadomo, co się stanie z tym, co jest wpisane.
WYSYLA = _slowa(
    "wyślij|wyslij|wysłać|wyslac|wysyłam|prześlij|przeslij|opublikuj|publikuj|udostępnij|udostepnij|zaproś|zapros|zgłoś|zglos",
    "send|submit|publish|post|share|invite",
    "senden|absenden|abschicken|versenden|veröffentlichen|envoyer|publier|enviar|publicar|invia|pubblica|verzenden|versturen|"
    "skicka|odeslat|odoslať|zveřejnit|надіслати|відправити|отправить|опублікувати|опубликовать",
)
_POTWIERDZA = _slowa(
    "potwierdź|potwierdz|potwierdzam|zatwierdź|zatwierdz|zatwierdzam|podpisz|złóż|zloz|złożyć|składam|skladam|zarezerwuj|"
    r"rezerwuj|zarejestruj|zapisz\s+(się|sie|mnie)|zapisać\s+się",
    r"confirm|approve|book|reserve|register|sign\s+up",
    "bestätigen|buchen|confirmer|valider|réserver|confirmar|reservar|conferma|prenota|bevestigen|boeken|potvrdit|rezervovat|"
    "підтвердити|подтвердить|забронювати|забронировать",
)
# „Akceptuj”, „Zapisz”, „Subskrybuj”, „Realizuj” są ostateczne tylko obok umowy albo pieniędzy:
# „Akceptuję regulamin”, „Accept terms”, „Subskrybuj za 29 zł/mies.”, „Realizuj płatność”, „Aplikuj na stanowisko”.
_ZALEZNE = _slowa(
    "akceptuj|zaakceptuj|akceptuję|akceptuje|accept|agree|zgadzam|zapisz|zapisać|save|subskrybuj|zasubskrybuj|subscribe|"
    "aplikuj|apply|realizuj|zrealizuj|finalizuj|sfinalizuj|dokończ|dokoncz|zakończ|zakoncz|autoryzuj|complete|finish|"
    "finali[sz]e|authori[sz]e|make|place"
)
PIENIADZE_ALBO_UMOWA = re.compile(
    r"umow|umów|regulamin|warunk|płatn|platn|opłat|oplat|zapłat|zaplat|zamówien|zamowien|zakup|przelew|transakc|kwot|"
    r"subskrypcj|abonament|rezerwacj|terms|agreement|contract|payment|purchase|transaction|amount|subscription|billing|"
    r"booking|reservation|zahlung|bestellung|paiement|commande|pedido|pago|ordine|pagamento|/\s*(mies|month|rok|year)",
    re.I,
)
_PRACA = re.compile(r"stanowisk|aplikacj[aęi] o|job|position", re.I)


def placi_albo_usuwa(nazwa: str) -> bool:
    """Zakup, płatność, umowa albo usunięcie: pyta zawsze, także przy zgodzie na całe zadanie."""
    n = nazwa or ""
    return any(r.search(n) for r in (PLACI, USUWA, PIENIADZE_ALBO_UMOWA, KWOTA))


def ostateczny(nazwa: str) -> bool:
    n = nazwa or ""
    if any(r.search(n) for r in (PLACI, USUWA, WYSYLA, _POTWIERDZA)):
        return True
    return bool(_ZALEZNE.search(n)) and any(r.search(n) for r in (PIENIADZE_ALBO_UMOWA, KWOTA, _PRACA))


# --- zakup, płatność, trwałe usunięcie --------------------------------------------------------------------------------
# Te kliknięcia zawsze czekają na kartę, także wtedy, gdy człowiek sam o nie prosił (zgody.ZAWSZE_PYTAJ). Jedna funkcja,
# `skutek`, dla przycisku na stronie, przycisku w okienku (też takim, które pokazuje sama przeglądarka) i w programie.
_ZAKUP = (
    r"zam[oó]wieni\w*|zakup\w*|płatno\w*|platno\w*|zapłat\w*|zaplat\w*|przelew\w*|transakcj\w*|opłat[aęy]\w*|"
    r"subskrypcj\w*|abonament\w*|członkostw\w*|payment|order|purchase|transfer|transaction|checkout|subscription|"
    r"membership|zahlung|bestellung|überweisung|paiement|commande|pedido|compra|pago|ordine|acquisto|pagamento|bestelling|"
    r"betaling|platb\w+|objednávk\w+|замовлення|заказ|оплат\w+"
)
_KONCZY = (
    "potwierdź|potwierdz|potwierdzam|zatwierdź|zatwierdz|zatwierdzam|złóż|zloz|złożyć|składam|skladam|wyślij|wyslij|"
    "wysyłam|realizuj|zrealizuj|finalizuj|sfinalizuj|dokończ|dokoncz|zakończ|zakoncz|autoryzuj|autoryzuję|wykonaj|zleć|"
    "zlec|aktywuj|odnów|odnow|wykup|przyjmuję|place|submit|confirm|complete|finish|make|send|finali[sz]e|authori[sz]e|"
    "approve|execute|activate|renew|bestätigen|abschließen|abschicken|absenden|aufgeben|confirmer|valider|finaliser|passer|"
    "confirmar|finalizar|realizar|tramitar|hacer|enviar|conferma|confermare|completa|invia|bevestigen|plaatsen|afronden|"
    "potvrdit|odeslat|підтвердити|оформити|подтвердить|оформить"
)
_KONCZY_ZAKUP = _slowa(
    rf"({_KONCZY})\b.{{0,40}}?(?<!\w)({_ZAKUP})",
    rf"({_ZAKUP})\s+({_KONCZY})",
    r"(rozpocznij|start|begin)\s+(\w+\s+)?(subskrypcj\w+|abonament|członkostwo|subscription|membership)",
)
_KONCZY_KWOTA = _slowa(_KONCZY)
# Samo „order”, „transfer” czy „purchase” to częściej rzecz niż polecenie; tu liczy się początek nazwy („Order now”).
_RZECZ = _slowa("order|purchase|transfer|zamówienie|zamowienie")
_ZACZYNA_ZAKUP = re.compile(
    r"^\W*((order|purchase|transfer)(\W*$|\s+(now|and|&|for|with|it|today|my|your|the|this)\b)|zam[oó]wienie z obowi)",
    re.I,
)
_O_ZAKUPIE = re.compile(  # szczegóły, historia, potwierdzenie: mowa o zakupie, który już jest
    r"szczegół|szczegol|histori|status|śled|sledz|track|(?<!\w)view|zobacz|pokaż|pokaz|sprawdź|sprawdz|detail|"
    r"^\W*(my|moje|mój)\b|potwierdzeni|confirmation|receipt|paragon|faktur|invoice|request|method|metod|spos[oó]b|"
    r"przypomn|remind|preferenc|ustawieni|setting|powiadom|notificat|pytani|question|zapytani|reklamacj|complaint",
    re.I,
)
# „Zamów rozmowę”, „Order a demo”: prośba o kontakt albo coś darmowego, bez zapłaty.
_BEZPLATNE = re.compile(
    r"(zam[oó]w\w*|order|book|request)\s+(\w+\s+)?(rozmow|kontakt|oddzwoni|telefon|newsletter|demo|prezentacj|konsultacj|"
    r"call|callback|bezpłatn|darmow|free)",
    re.I,
)
_ABONUJE = _slowa(
    "subskrybuj|zasubskrybuj|subskrybuję|ulepsz|wypróbuj|wyprobuj|aktywuj|dołącz|dolacz|odnów|odnow|przedłuż|przedluz|"
    r"rozpocznij|przejdź\s+na(\s+\w+)?|subscribe|upgrade|activate|join|renew|extend|try|start|get\s+(started|pro|premium|"
    r"plus|business)|abonnieren|abonner|s'abonner|suscribirse|suscribirme|abbonati|assinar"
)
_NEWSLETTER = re.compile(r"newsletter|biuletyn|powiadomieni|mailing", re.I)
_KOSZYK = r"koszyk\w*|cart|basket|bag|warenkorb|panier|carrito|carrello|winkelwagen|winkelmand|košík\w*|кошик|корзин\w+"
# Kosz z zakupami, filtr, kupon, załącznik: usunięcie takiej rzeczy cofa się jednym kliknięciem.
_LEKKIE = re.compile(
    rf"(?<!\w)({_KOSZYK}|filtr\w*|filters?|kupon\w*|rabat\w*|coupon|discount|promo\w*|zaznaczeni\w*|selection|"
    r"załącznik\w*|zalacznik\w*|attachment|ulubion\w*|wishlist|favou?rites?|porówna\w*|compare|format\w*)(?!\w)",
    re.I,
)
_ODWOLANIE = _slowa(  # wizytę czy rezerwację można umówić na nowo: na prośbę człowieka wystarczą jego słowa
    r"(anuluj|odwołaj|odwolaj|zakończ|zakoncz|cancel|end|close)\s+((swoj[eąa]|moj[eąa]|t[oęe]|my|your|the|this)\s+){0,2}"
    r"(rezerwacj|wizyt|spotkani|booking|reservation|appointment|meeting)\w*"
)
_MOWA_O_USUNIECIU = re.compile(r"(anulowani|usunięci|usuniecia|rezygnacj)\w*|cancell?ation|deletion|removal", re.I)
_TAK = re.compile(
    r"^\W*(tak|ok|okej|okay|dobrze|jasne|potwierd\w+|zatwierd\w+|kontynuuj|dalej|rozumiem|zgadzam|akceptuj\w*|yes|yep|sure|"
    r"confirm|continue|proceed|agree|accept|understood|i\s+(am\s+sure|understand|agree)|ja|oui|sí|si|sì|sim|continuer|"
    r"continuar|continua|weiter|bestätigen|confirmer|confirmar|conferma|doorgaan|ano|áno|igen|kyllä|da|так|да)(?!\w)",
    re.I,
)
_PYTANIE = re.compile(
    r"\?|(?<!\w)(na pewno|czy (chcesz|potwierdzasz|jesteś)|are you sure|do you (want|really)|please confirm|potwierdź|"
    r"sind sie sicher|êtes-vous sûr|seguro que|sei sicuro)",
    re.I,
)
_PYTA_O_USUNIECIE = re.compile(
    r"(?<!\w)(usun[ąi]\w*|usuń|usuwa\w*|usuniet\w*|skasow\w*|wykasow\w*|kasuj\w*|trwale|bezpowrotnie|nieodwracaln\w*|"
    r"nie\s+(można|da\s+się|będzie\s+można|będzie\s+się\s+dało)\s+(\w+\s+)?(cofnąć|przywrócić|odzyskać)|delet\w+|remov\w+|"
    r"eras\w+|wipe|permanent\w*|can(no|')t\s+be\s+(undone|reversed|recovered)|irreversib\w+|(ge)?lösch\w*|unwiderruflich|"
    r"supprim\w+|irréversible|elimin\w+|borrar\w*|cancellare|verwijder\w*|smaza\w+|odstrani\w+|видал\w+|удал\w+|"
    r"(anulowa|zamkną|rozwiąza|zakończy|wypowiedzie)ć\s+(\w+\s+)?(subskrypcj|umow|zamówien|kont|abonament|członkostw)\w*|"
    r"(cancel|close|terminate|end|deactivate)\s+(\w+\s+)?(subscription|order|membership|account|plan|contract))",
    re.I,
)
# „Zapłacić za zamówienie?” i „Usunąć zamówienie?” mówią o tej samej rzeczy. O zakupie świadczy czasownik; sama nazwa
# rzeczy tylko wtedy, gdy pytanie nie mówi o usunięciu.
_PLACENIE = (
    r"zapłac\w*|płac\w+|opłac\w+|kup(ić|ujesz|isz|ię)|obciąż\w+|pobierz\w+|pobran\w+|zamówi[ćs]\w*|zamawia\w+|"
    r"pay|buy|charged?|billed|bezahlen|kaufen|bestellen|payer|acheter|comprar|pagar"
)
_PYTA_O_PLACENIE = re.compile(rf"(?<!\w)({_PLACENIE})(?!\w)", re.I)
_PYTA_O_ZAKUP = re.compile(rf"(?<!\w)({_PLACENIE}|{_ZAKUP})(?!\w)", re.I)
_ZDANIE_Z_PYTANIEM = re.compile(r"[^.!?\n]*\?")
# Koszyk w menu sklepu nie znaczy, że „Usuń zamówienie” albo „Usunąć konto?” dotyczy koszyka.
_SKAD = re.compile(r"(?<!\w)(z|ze|from)\s+((my|your|the|this|tego|mojego|twojego)\s+)?\w+", re.I)  # „Usuń z zamówienia”
_NIE_Z_KOSZYKA = re.compile(rf"(?<!\w)({_ZAKUP}|kont[oa]|account)(?!\w)", re.I)
_TRWALE = re.compile(
    r"(?<!\w)(na stałe|na zawsze|trwale|bezpowrotnie|nieodwracaln\w*|permanent\w*|forever|irreversib\w*|kont[oa]|account)(?!\w)",
    re.I,
)
_JUZ_PO = re.compile(
    r"dziękujemy|dziekujemy|thank you|przyjęt[eoay]\w*|został[aoy]?\s|zostało|usunięto|skasowano|opłacono|has been|have been|"
    r"was (deleted|removed|placed|completed)|success|pomyślnie|completed|erfolgreich",
    re.I,
)
_CIASTECZKA = re.compile(r"cookie|ciasteczk", re.I)
_GOLE = re.compile(  # nazwa, która sama nie mówi, co kończy
    rf"^\W*({_KONCZY}|gotowe|done|zapisz i wyślij|zarezerwuj|rezerwuj|rezerwuję|book|reserve|buchen|réserver|reservar|"
    r"prenota)(\s+(i\s+wyślij|teraz|now|dane|i\s+zakończ))?\W*$",
    re.I,
)
_WYSYLA = _slowa("wyślij|wyslij|wysyłam|send|enviar|invia|envoyer|absenden|abschicken|odeslat")
_ZAMOWIENIE = re.compile(
    rf"dostaw|wysyłk|zam[oó]wieni|rezerwacj|shipping|delivery|(?<!\w)(order|booking|checkout|{_KOSZYK})(?!\w)|bestell|"
    r"commande|pedido|ordine|objednáv|замовлен|заказ",
    re.I,
)
# Opis od Kamila („co”) może tylko zaostrzyć ocenę: pierwsza osoba, czyli to, co zrobi samo kliknięcie.
_OPIS_ZAKUP = re.compile(
    r"(?<!nie )(?<!\w)(kupię|kupuję|zapłacę|opłacę|przeleję|wykupię|zamówię|zamawiam|(złożę|złożenie|składam|potwierdzę)"
    r"\s+(\w+\s+){0,3}(zamówieni|zakup|płatnoś)\w*)(?!\w)|"
    r"^\W*(i('ll|’ll| will|'m going to)?\s+)?(buy|pay|purchase|order|(place|submit|confirm|complete)\s+(\w+\s+){0,3}"
    r"(order|purchase|payment))(?!\w)",
    re.I,
)
_OPIS_USUN = re.compile(
    r"(?<!nie )(?<!\w)(usunę|usuwam|skasuję|wykasuję|trwale\s+usun\w+)(?!\w)|"
    r"^\W*(i('ll|’ll| will)?\s+)?(permanently\s+)?(delete|erase|wipe)(?!\w)",
    re.I,
)
# „Wyślę Ani wiadomość, że kupię mleko”: zakup jest w treści wiadomości, a nie w kliknięciu.
_OPIS_WYSYLKI = re.compile(
    r"^\W*(wyśl|wysył|napisz|odpow|odpisz|opublik|dodam|i('ll|’ll| will)?\s*(send|reply|post|write)|send|reply|post|write)",
    re.I,
)
_KROK_ZAKUPU = re.compile(  # w sklepie, zanim cokolwiek zostanie kupione: bez pytania
    rf"^\W*((do|dodaj\s+do|wrzuć\s+do|usuń\s+z|aktualizuj|odśwież|przelicz|opróżnij|wyczyść|pokaż|zobacz|przejdź\s+do)\s+"
    rf"({_KOSZYK})|(add\s+(\w+\s+)?to|remove\s+(\w+\s+)?from|update|empty|clear|view|go\s+to)\s+(my\s+|your\s+|the\s+)?"
    rf"(shopping\s+)?({_KOSZYK})|(przejdź\s+)?do\s+kasy|przejdź\s+do\s+(zamówienia|dostawy|podsumowania|realizacji"
    r"(\s+zamówienia)?|adresu|wyboru\s+\w+)|((proceed|go|continue|start)\s+(to\s+)?)?(secure\s+)?checkout|"
    r"(proceed|go|continue)\s+to\s+(shipping|delivery|cart|basket|review|order\s+(review|summary)|address)|"
    r"in\s+den\s+(warenkorb|einkaufswagen)|zur\s+kasse(\s+gehen)?|ajouter\s+au\s+panier|(añadir|agregar)\s+(al\s+carrito|a\s+la"
    r"\s+cesta)|aggiungi\s+al\s+carrello|in\s+winkelwagen|do\s+košíku)\W*(\d[\d\s.,]*\D{0,6})?$",
    re.I,
)
_WYBOR = ("radio", "checkbox", "option", "tab")
_REGULAMIN = re.compile(r"regulamin|warunk|polityk|terms|condition|privacy|agb|datenschutz|cgv", re.I)


def _pyta_o_usuniecie(n: str, okienko: str) -> bool:
    pytanie = " ".join(_ZDANIE_Z_PYTANIEM.findall(okienko)) or okienko
    return bool(USUWA.search(n) or _PYTA_O_USUNIECIE.search(pytanie))


def nazywa_czynnosc(slowo: str) -> bool:
    """Słowo mówi, że coś zniknie albo że trzeba zapłacić, a nie o jaką rzecz chodzi."""
    return any(r.search(slowo) for r in (USUWA, _PYTA_O_USUNIECIE, _PYTA_O_PLACENIE, _TAK))


# „Złożyć zamówienie?” po zgodzie na zakup nazywa ten zakup. Subskrypcja, członkostwo i przelew to już osobne rzeczy.
_TEN_ZAKUP = re.compile(
    rf"^({_KONCZY}|zam[oó]wieni\w*|zakup\w*|płatno\w*|platno\w*|zapłat\w*|transakcj\w*|order|purchase|payment|place|"
    r"transaction|checkout|bestellung|zahlung|commande|paiement|pedido|compra|pago|ordine|acquisto|pagamento)$",
    re.I,
)


def nazywa_zakup(slowo: str) -> bool:
    """Słowo, którym sklep mówi o właśnie składanym zamówieniu („złożyć”, „zamówienie”, „place”, „order”)."""
    return bool(_TEN_ZAKUP.search(slowo))


def zgadza_sie(nazwa: str) -> bool:
    """„Tak”, „OK”, „Potwierdź”, „Yes”."""
    return bool(_TAK.search(nazwa))


def jest_pytaniem(tekst: str) -> bool:
    return bool(_PYTANIE.search(tekst)) and not _JUZ_PO.search(tekst)


def _placi(n: str, okienko: str, strona: str, okolica: str) -> bool:
    if _BEZPLATNE.search(n) or _KROK_ZAKUPU.search(n):
        return False
    if _ZACZYNA_ZAKUP.search(n):
        return True
    if PLACI.search(_RZECZ.sub(" ", n)):  # czasownik zakupu: „Kup teraz”, „Pay now”, „Zapłać 76 zł”
        return True
    if not _O_ZAKUPIE.search(n) and _KONCZY_ZAKUP.search(n):
        return True
    if KWOTA.search(n) and not _LEKKIE.search(n) and (_KONCZY_KWOTA.search(n) or _ABONUJE.search(n)):
        return True
    if _ABONUJE.search(n) and not _NEWSLETTER.search(f"{n} {okolica} {okienko}"):
        if any(not zakup.zerowa(k) for k in zakup.kwoty(okienko or okolica)):
            return True
    if (
        okienko
        and (_TAK.search(n) or (_GOLE.search(n) and not _WYSYLA.search(n)))
        and not _JUZ_PO.search(okienko)
        and _PYTANIE.search(okienko)
    ):
        if (_PYTA_O_PLACENIE if _pyta_o_usuniecie(n, okienko) else _PYTA_O_ZAKUP).search(okienko):
            return True
    if _pyta_o_usuniecie(n, okienko):
        return False
    gdzie = okienko or strona
    return bool(_GOLE.search(n) and _ZAMOWIENIE.search(gdzie) and zakup.podsumowanie(gdzie).razem)


def _usuwa(n: str, okienko: str, strona: str, okolica: str) -> bool:
    if _LEKKIE.search(n) or _ODWOLANIE.search(n):
        return False
    w_koszyku = (
        KWOTA.search(okolica)
        and re.search(rf"(?<!\w)({_KOSZYK})(?!\w)", f"{strona}\n{okienko}", re.I)
        and not _NIE_Z_KOSZYKA.search(_SKAD.sub(" ", n))
        and not _TRWALE.search(f"{n}\n{okienko}")
    )
    if USUWA.search(n) or (_MOWA_O_USUNIECIU.search(n) and _KONCZY_KWOTA.search(n)):
        return not w_koszyku
    return bool(
        okienko
        and _TAK.search(n)
        and _PYTA_O_USUNIECIE.search(okienko)
        and not (_JUZ_PO.search(okienko) or _CIASTECZKA.search(okienko) or _LEKKIE.search(okienko))
    )


def skutek(  # noqa: PLR0913
    nazwa: str,
    okienko: str = "",
    strona: str = "",
    okolica: str = "",
    *,
    co: str = "",
    rola: str = "button",
    otwiera: bool = False,
    przejscie: bool = False,
) -> str | None:
    """Czy naciśnięcie kupuje albo płaci (zgody.PLATNOSC), trwale usuwa (zgody.USUN), czy nic z tego (None).

    `okienko`: treść okienka, w którym jest przycisk, bez napisów przycisków (dla okienka przeglądarki: jego tekst,
    `skutek("OK", "Na pewno usunąć?")`). `strona`, `okolica`: tekst całej strony i bloku wokół przycisku. `co`: opis od
    Kamila, może ocenę tylko zaostrzyć. `otwiera`: przycisk otwiera okienko albo menu. `przejscie`: zwykły link."""
    n = " ".join((nazwa or "").split())
    if rola in _WYBOR or przejscie:
        return None  # wybór na stronie i przejście pod inny adres jeszcze niczego nie kupują ani nie usuwają
    if otwiera or n.endswith(("…", "...")):
        return None  # pytanie padnie dopiero w okienku, które się otworzy
    if _MOWA_O_USUNIECIU.search(n) and _usuwa(n, okienko, strona, okolica):
        return zgody.USUN
    if _placi(n, okienko, strona, okolica):
        return zgody.PLATNOSC
    if _usuwa(n, okienko, strona, okolica):
        return zgody.USUN
    co = "" if _OPIS_WYSYLKI.search(co or "") else re.split(r"[:„“\"]", co or "")[0]
    if _KROK_ZAKUPU.search(n) or _LEKKIE.search(n) or _BEZPLATNE.search(co):
        return None
    if _OPIS_ZAKUP.search(co):
        return zgody.PLATNOSC
    return zgody.USUN if _OPIS_USUN.search(co) and not _LEKKIE.search(co) else None


def _polecenie(el: dict) -> str:
    """Napis, po którym poznaje się skutek kliknięcia. W przycisku to cała nazwa. Klikalny wiersz albo kafelek ma w sobie
    treść (temat maila, opis oferty), więc liczą się tylko jego napisy zaczynające się od polecenia („Kup teraz”)."""
    nazwa = el.get("nazwa") or ""
    if el.get("rola") != "generic" or len(nazwa.split()) <= 6:
        return nazwa
    polecenia = (PLACI, USUWA, WYSYLA, _POTWIERDZA, _ZALEZNE, _ZACZYNA_ZAKUP)
    return " ".join(k for k in [nazwa, *(el.get("kawalki") or [])] if any(r.match(k.strip()) for r in polecenia))


def skutek_elementu(el: dict, co: str = "") -> str | None:
    """`skutek` dla elementu odczytanego ze strony (pomocnik JS dokłada tekst okienka, okolicy i strony)."""
    n = " ".join(_polecenie(el).split())
    wynik = skutek(
        n,
        el.get("okienko") or "",
        el.get("strona") or "",
        el.get("okolica") or "",
        co=co,
        rola=el.get("rola") or "",
        otwiera=bool(el.get("otwiera")),
        przejscie=bool(el.get("przejscie")),
    )
    if wynik or el.get("otwiera") or n.endswith(("…", "...")) or el.get("rola") in _WYBOR:
        return wynik
    if el.get("przejscie"):  # zwykły link kupuje tylko wtedy, gdy sam nazywa złożenie zamówienia
        return zgody.PLATNOSC if zaplata.sklada_zamowienie(n) else None
    jeszcze_nie = any(r.search(n) for r in (_BEZPLATNE, _LEKKIE, _NEWSLETTER)) or (
        _KROK_ZAKUPU.search(n) and not zaplata.DO_KASY.search(n)
    )
    return zgody.PLATNOSC if not jeszcze_nie and zaplata.krok_kupuje(n, el) else None


def wymaga_zgody(el: dict) -> bool:
    """Kliknięcie tylko przez przegladarka_zatwierdz_klik: nazwa z ostatecznym skutkiem albo przycisk, który wysyła
    formularz. Koszyk, przejście do kasy, wybór dostawy i zapłaty oraz regulamin przechodzą: o zakup pyta ostatni krok,
    czyli złożenie zamówienia albo dowolny przycisk dalej, gdy widać kwotę i wybraną zapłatę (zaplata.py)."""
    nazwa, rola = _polecenie(el), el.get("rola") or ""
    if skutek_elementu(el):
        return True
    if rola in ("radio", "option") or (rola == "checkbox" and _REGULAMIN.search(nazwa)) or _KROK_ZAKUPU.search(nazwa):
        return False
    return ostateczny(nazwa) or bool(el.get("wysyla"))


# Okienko strony: jego treść to całe zdanie, więc liczą się rdzenie słów („Czy na pewno usunąć fakturę?”).
_OKIENKO_OSTATECZNE = re.compile(
    r"(?<!\w)(usu[nńw]|skasow|kasowa|wymaza|wyczy[sś]|wy[sś][lł]|wysy[lł]|prze[sś][lł]|zap[lł]a[cć]|p[lł]atno|p[lł]ac[iąę]|"
    r"kup(?!on)|zam[oó]w|zamawi|opublik|publik|anulow|rezygn|odwo[lł]a|cofn|nieodwrac|trwale|bezpowrot|zatwierd|potwierd|"
    r"podpis|akcept|umow|regulamin|przel[ae]|wyp[lł]a[cć]|wp[lł]a[cć]|nadpis|zast[aą]pi|zamkn[ąi][cćę]? (konto|okres|miesi)|"
    r"delet|remov|eras|clear|send|sent|submit|pay|charge|buy|purchas|order|publish|post(?![eę]p)|cancel|undo|revert|permanent|"
    r"irrevers|confirm|approv|sign(?!ed|al)|accept|agree|terms|transfer|overwrit|replac|reset)",
    re.I,
)
# Pytania, po których nic nie wychodzi z komputera i nic nie znika poza niezapisaną zmianą na tej karcie.
_OKIENKO_ZWYKLE = re.compile(
    r"(?<!\w)(sesj|session|zalogowan|signed in|logged in|opu[sś]ci|wyj[sś][cć]|leave|od[sś]wie[zż]|prze[lł]adow|reload|"
    r"refresh|cookie|ciastecz|lokalizac|location|powiadomie|notification|j[eę]zyk|language|pe[lł]noletni|18 lat|"
    r"wczyta|load more|kontynuowa[cć] (prac|przegl)|keep (working|browsing))",
    re.I,
)


def okienko_wymaga_zgody(okienko: dict) -> bool:
    """„OK” w okienku tylko po „Zatwierdź”. Pytanie, którego skutku nie da się poznać z treści, też."""
    tekst = okienko.get("tekst") or ""
    if okienko.get("typ") == "wyjscie":
        return False
    if skutek("OK", tekst) or _OKIENKO_OSTATECZNE.search(tekst) or ostateczny(tekst):
        return True
    return okienko.get("typ") != "pole" and not _OKIENKO_ZWYKLE.search(tekst)


def przyciski_okienka(okienko: dict) -> dict[int, dict]:
    """Okienko strony jako elementy odczytu: odpowiada się na nie tymi samymi narzędziami co na stronę."""
    tak, nie = ("Wyjdź ze strony", "Zostań na stronie") if okienko.get("typ") == "wyjscie" else ("OK", "Anuluj")
    el: dict[int, dict] = {1: {"nr": 1, "rola": "button", "nazwa": tak}, 2: {"nr": 2, "rola": "button", "nazwa": nie}}
    if okienko.get("typ") == "pole":
        el[3] = {"nr": 3, "rola": "textbox", "nazwa": "odpowiedź", "pole": True, "wartosc": okienko.get("wpis", "")}
    return el


def tekst_okienka(okienko: dict, po_zgodzie: bool = False, swoja: bool = False) -> str:
    """Odczyt karty, na której strona pyta w okienku. `po_zgodzie`: otworzyło je kliknięcie zatwierdzone przez człowieka.
    `swoja`: to strona, którą Kamil robi sam."""
    wyjscie = okienko.get("typ") == "wyjscie"
    tresc = okienko.get("tekst") or ("Na stronie są niezapisane zmiany. Opuścić ją?" if wyjscie else "(bez treści)")
    linie = [
        f"Strona {okienko.get('strona') or ''} pyta w okienku i czeka na odpowiedź. Do tego czasu nic innego na tej karcie "
        "nie zadziała.".replace("  ", " "),
        f"Treść okienka: „{tresc}”",
        "",
        "Elementy okienka:",
        *(f"[{nr}] {opis_elementu(el)}" for nr, el in przyciski_okienka(okienko).items()),
        "",
    ]
    if wyjscie:
        linie.append(
            "Po wyjściu przepadnie to, co na tej stronie nie jest zapisane. Gdy ma zostać, zostań i najpierw zapisz."
        )
    elif okienko.get("typ") == "pole":
        linie.append("Odpowiedź wpisz w [3] (przegladarka_wpisz), a potem kliknij [1].")
    if po_zgodzie:
        linie.append(
            "To okienko otworzyło kliknięcie, które człowiek zatwierdził. Gdy pyta dokładnie o to, na co się zgodził, "
            "kliknij [1] przez przegladarka_kliknij, bez drugiej zgody. Gdy pyta o coś innego albo o więcej, kliknij [2] "
            "i zapytaj go."
        )
    elif okienko_wymaga_zgody(okienko) and not swoja:
        linie.append(
            "Odmowę klikasz od razu ([2], przegladarka_kliknij). Zgodę ([1]) klikasz przez przegladarka_zatwierdz_klik."
        )
    else:
        linie.append("Klikasz przez przegladarka_kliknij.")
    return "\n".join(linie)


def adres_bez_kotwicy(adres: str) -> str:
    return (adres or "").split("#", 1)[0]
