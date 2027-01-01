'use strict';
// Dostęp Kamila do tego Maca, raz i o wszystko naraz: Sterowanie (Dostępność), Dysk, Ekran, Kalendarz, Kontakty, Mikrofon.
// O część zgód macOS pyta zwykłym okienkiem. Dostępność, dysk i nagrywanie ekranu włącza się tylko w Ustawieniach
// systemowych, więc otwieramy właściwą listę, a obok okienko, które pokazuje, co zrobić (zgody-maca-okno.js). Na listy
// Dostępności i dysku macOS dopisuje OpenKamil sam, więc wystarczy przełącznik; na listę ekranu przeciąga się ikonę.
// Po włączeniu dysku i ekranu macOS chce otworzyć aplikację od nowa: przejście zapisuje, gdzie było, i samo wraca.
// Bez Electrona: okno, dysk i polecenia systemu podaje wywołujący, żeby przebieg dało się sprawdzić testem.

const PRYWATNOSC = 'x-apple.systempreferences:com.apple.preference.security?Privacy_';

/** Kolejność przełączników: na końcu dysk i ekran, bo po nich macOS otwiera aplikację od nowa. */
const ZGODY = {
  sterowanie: { jak: 'przelacznik', adres: `${PRYWATNOSC}Accessibility`, usluga: 'Accessibility' },
  dysk: { jak: 'przelacznik', adres: `${PRYWATNOSC}AllFiles`, usluga: 'SystemPolicyAllFiles' },
  ekran: { jak: 'przeciagnij', adres: `${PRYWATNOSC}ScreenCapture`, usluga: 'ScreenCapture' },
  kalendarz: { jak: 'okienko', adres: `${PRYWATNOSC}Calendars` },
  kontakty: { jak: 'okienko', adres: `${PRYWATNOSC}Contacts` },
  mikrofon: { jak: 'okienko', adres: `${PRYWATNOSC}Microphone` },
  // Bez wiersza na ekranie: o zaproszenia pytamy razem z kalendarzem, a pojedyncze foldery zastępuje dysk.
  zaproszenia: { jak: 'okienko', adres: `${PRYWATNOSC}Automation` },
  pliki: { jak: 'okienko', adres: `${PRYWATNOSC}FilesAndFolders` },
};
const NAZWY = Object.keys(ZGODY);
const TYLKO_USTAWIENIA = NAZWY.filter((id) => ZGODY[id].jak !== 'okienko');
// Zgody, które da się sprawdzić po cichu, więc wiemy, w której wersji ostatnio działały.
const PAMIETANE = NAZWY.filter((id) => id !== 'pliki' && id !== 'zaproszenia');

// Stan zgód widziany przez świeży proces: w aplikacji, która już działa, macOS trzyma starą odpowiedź o nagrywaniu ekranu.
// Program uruchomiony przez OpenKamil ma jego zgody, więc osascript odpowiada za aplikację.
// Tylko ciche funkcje: czytamy to przy starcie i co sekundę w trakcie przejścia. AXIsProcessTrusted bez zgody pokazuje
// okno macOS „chce sterować tym Makiem”, a CGPreflightPostEventAccess odpowiada z tej samej zgody i o nic nie pyta.
const JXA_STAN = `
ObjC.import('CoreGraphics'); ObjC.import('EventKit'); ObjC.import('Contacts');
ObjC.bindFunction('CGPreflightPostEventAccess', ['bool', []]);
ObjC.bindFunction('CGPreflightScreenCaptureAccess', ['bool', []]);
function dysk() {
  try {
    ObjC.bindFunction('dlopen', ['void *', ['char *', 'int']]);
    $.dlopen('/System/Library/PrivateFrameworks/TCC.framework/TCC', 1);
    ObjC.bindFunction('TCCAccessPreflight', ['int', ['id', 'id']]);
    return $.TCCAccessPreflight($('kTCCServiceSystemPolicyAllFiles'), $()) === 0;
  } catch (e) {
    // Ten folder jest chroniony, ale macOS o niego nie pyta: bez zgody po prostu go nie pokazuje.
    return $.NSFileManager.defaultManager.contentsOfDirectoryAtPathError($('~/Library/Safari').stringByExpandingTildeInPath, $()).js !== undefined;
  }
}
JSON.stringify({
  dysk: dysk(),
  sterowanie: Boolean($.CGPreflightPostEventAccess()),
  ekran: Boolean($.CGPreflightScreenCaptureAccess()),
  kalendarz: Number($.EKEventStore.authorizationStatusForEntityType(0)),
  kontakty: Number($.CNContactStore.authorizationStatusForEntityType(0)),
});`;

// Dopisuje OpenKamil do listy Dostępności, wyłączone. macOS może przy tym pokazać swoje okno, dlatego tylko po
// kliknięciu człowieka i raz na przejście.
const JXA_DOPISZ = `
ObjC.import('ApplicationServices');
ObjC.bindFunction('AXIsProcessTrustedWithOptions', ['bool', ['id']]);
Boolean($.AXIsProcessTrustedWithOptions($({ AXTrustedCheckOptionPrompt: false })));`;

const CZEKAJ = `
var t = 0;
while (!k && t++ < 1800) $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(0.1));`;
const JXA_PROSBA = {
  kalendarz: `ObjC.import('EventKit'); var s = $.EKEventStore.alloc.init, k = false;
s.requestFullAccessToEventsWithCompletion(function () { k = true; });${CZEKAJ}`,
  kontakty: `ObjC.import('Contacts'); var s = $.CNContactStore.alloc.init, k = false;
s.requestAccessForEntityTypeCompletionHandler(0, function () { k = true; });${CZEKAJ}`,
  zaproszenia: `Application('com.apple.iCal').calendars.length;`,
};

// Gdzie stoi okno Ustawień: linia JSON po każdej zmianie, null, gdy okna nie ma. Kończy się sam, gdy zniknie aplikacja.
const JXA_OKNO = `
ObjC.import('CoreGraphics'); ObjC.import('AppKit');
ObjC.bindFunction('getppid', ['int', []]);
var wyjscie = $.NSFileHandle.fileHandleWithStandardOutput, ostatnie = '';
function okno() {
  var a = $.NSRunningApplication.runningApplicationsWithBundleIdentifier('com.apple.systempreferences');
  if (!a.count) return null;
  var pid = a.objectAtIndex(0).processIdentifier;
  var w = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(17, 0))).filter(function (o) {
    return o.kCGWindowOwnerPID === pid && o.kCGWindowLayer === 0 && o.kCGWindowBounds.Width > 400 && o.kCGWindowBounds.Height > 300;
  })[0];
  if (!w) return null;
  var b = w.kCGWindowBounds;
  return { x: b.X, y: b.Y, width: b.Width, height: b.Height };
}
for (var i = 0; i < 4500 && $.getppid() !== 1; i++) {
  var l = JSON.stringify(okno());
  if (l !== ostatnie) {
    ostatnie = l;
    wyjscie.writeData($(l + '\\n').dataUsingEncoding(4));
  }
  $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(0.15));
}`;

/** Kalendarz: 3 pełny dostęp, 4 tylko dodawanie. Kontakty: 3 wszystkie, 4 wybrane osoby. 0 jeszcze nie pytano. */
const zNumeru = (n, dobre) => (dobre.includes(n) ? 'jest' : n === 0 ? 'pytaj' : 'zablokowane');
const NIE_WOLNO_STEROWAC = /-1743\b/; // „Nie zezwalaj” na sterowanie programem
const zMikrofonu = (s) => (s === 'granted' ? 'jest' : s === 'not-determined' ? 'pytaj' : 'zablokowane');

/** Aplikacja uruchomiona prosto z obrazu dysku: zgoda dana takiej kopii przepada, więc najpierw folder Aplikacje. */
const doPrzeniesienia = (pakiet) => pakiet.startsWith('/Volumes/') || pakiet.includes('/AppTranslocation/');

const ZAKLADKA = 26; // tyle okienko zachodzi na Ustawienia: czubek strzałki leży na ich oknie
const BOK_USTAWIEN = 230; // lista kategorii po lewej; zgody są na prawo od niej

/**
 * Gdzie postawić okienko z ikoną i w którą stronę ma pokazywać strzałka. Najchętniej pod Ustawieniami, potem obok,
 * a gdy zajmują cały ekran, na ich dolnej krawędzi. Bez okna Ustawień: na dole ekranu.
 */
function uklad(ustawienia, obszar, rozmiar) {
  const wciag = (x, y) => ({
    x: Math.round(Math.min(Math.max(x, obszar.x), obszar.x + obszar.width - rozmiar.width)),
    y: Math.round(Math.min(Math.max(y, obszar.y), obszar.y + obszar.height - rozmiar.height)),
  });
  const dol = obszar.y + obszar.height;
  if (!ustawienia) return { ...wciag(obszar.x + (obszar.width - rozmiar.width) / 2, dol - rozmiar.height), strzalka: 'gora' };
  const u = ustawienia;
  const nadLista = u.x + BOK_USTAWIEN + (u.width - BOK_USTAWIEN - rozmiar.width) / 2;
  const pod = u.y + u.height - ZAKLADKA;
  if (pod + rozmiar.height <= dol) return { ...wciag(nadLista, pod), strzalka: 'gora' };
  const srodek = u.y + (u.height - rozmiar.height) / 2;
  const zPrawej = u.x + u.width - ZAKLADKA;
  if (zPrawej + rozmiar.width <= obszar.x + obszar.width) return { ...wciag(zPrawej, srodek), strzalka: 'lewo' };
  const zLewej = u.x + ZAKLADKA - rozmiar.width;
  if (zLewej >= obszar.x) return { ...wciag(zLewej, srodek), strzalka: 'prawo' };
  return { ...wciag(nadLista, dol - rozmiar.height), strzalka: 'gora' };
}

/**
 * Całe przejście przez zgody.
 *  skrypt(jxa, ms)         → tekst z osascript
 *  mikrofon.stan() / .popros()
 *  foldery()               → foldery systemu, które wymagają zgody, a są udostępnione Kamilowi
 *  zajrzyj(folder)         → true, gdy da się go wylistować (macOS pyta przy pierwszym razie i czeka na odpowiedź)
 *  zapomnij(usluga)        → usuwa stary wpis OpenKamil z listy (tccutil); tylko w zbudowanej aplikacji
 *  wpiszDysk()             → próba odczytu chronionego folderu: po niej macOS ma OpenKamil na liście dysku
 *  otworz(adres)           → Ustawienia systemowe na właściwej liście; false, gdy się nie otworzyły
 *  okienko(opis)           → { stan(s), zamknij(), zamkniete: Promise } (zgody-maca-okno.js)
 *  pamiec.czytaj() / .zapisz(dane), wydanie
 *  przyMacu()              → ktoś teraz używa tego komputera; prośba z zadania czeka, aż wróci
 *  konczySie()             → aplikacja właśnie się zamyka (macOS otwiera ją od nowa po włączeniu zgody)
 *  znacznik(stan, zgody)   → dla Kamila: „okno” (człowiek włącza), „czeka” (prośba czeka na człowieka), „koniec”
 *  dziala(id)              → zgoda działa: Kamil nie ma już mówić, że przepadła po aktualizacji (slady-zgod.js)
 */
function zgodyMaca({
  skrypt, mikrofon, foldery, zajrzyj, zapomnij, wpiszDysk = async () => {}, otworz, okienko, pamiec, wydanie, pakiet,
  przyMacu = () => true, konczySie = () => false, znacznik = () => {}, dziala = () => {}, naZmiane = () => {}, naKoniec = () => {},
  czekaj, teraz = Date.now, co = 1000, limit = 10 * 60_000, brawo = 1100, powrot = 15 * 60_000,
}) {
  let trwa = false;
  let pytam = false;
  let obsluguje = false;
  let otwarte = null;
  let pokazane = []; // zgody z ostatniego przejścia: o te, których człowiek nie włączył, nie prosimy zaraz drugi raz

  const zapisz = (zmiany) => pamiec.zapisz({ ...pamiec.czytaj(), ...zmiany });

  async function odczyt() {
    try {
      return JSON.parse(await skrypt(JXA_STAN, 15_000));
    } catch {
      return null; // system nie odpowiedział: nie udajemy ani zgody, ani jej braku
    }
  }

  async function stanPlikow() {
    const lista = foldery();
    if (!lista.length || (await odczyt())?.dysk) return 'jest'; // nie ma o co pytać
    if (pamiec.czytaj().pliki !== wydanie) return 'pytaj'; // samo zajrzenie wywołałoby okienko macOS
    const wyniki = await Promise.all(lista.map(zajrzyj));
    return wyniki.every(Boolean) ? 'jest' : 'zablokowane';
  }

  /** Po odpowiedzi człowieka macOS już nie pyta, więc próba jest cicha. Przed nią sama wywołałaby okienko. */
  async function stanZaproszen() {
    if (pamiec.czytaj().zaproszenia === undefined) return 'pytaj';
    await popros('zaproszenia');
    return pamiec.czytaj().zaproszenia ? 'jest' : 'zablokowane';
  }

  function zapamietaj(wiersze, zapis) {
    const mial = { ...zapis.mial };
    for (const id of PAMIETANE) {
      if (wiersze.find((w) => w.id === id)?.stan !== 'jest') continue;
      mial[id] = wydanie;
      dziala(id);
    }
    if (JSON.stringify(mial) !== JSON.stringify(zapis.mial || {})) pamiec.zapisz({ ...zapis, mial });
  }

  async function wiersze() {
    const zapis = pamiec.czytaj();
    const s = await odczyt();
    const jest = (b) => (b === undefined ? 'nieznane' : b ? 'jest' : 'pytaj');
    const w = [
      { id: 'sterowanie', stan: jest(s?.sterowanie) },
      { id: 'dysk', stan: jest(s?.dysk) },
      { id: 'ekran', stan: jest(s?.ekran) },
      { id: 'kalendarz', stan: s ? zNumeru(s.kalendarz, [3]) : 'nieznane' },
      { id: 'kontakty', stan: s ? zNumeru(s.kontakty, [3, 4]) : 'nieznane' },
      { id: 'mikrofon', stan: zMikrofonu(mikrofon.stan()) },
    ];
    zapamietaj(w, zapis);
    return w;
  }

  const stan = async () => ({ wiersze: await wiersze(), przenies: doPrzeniesienia(pakiet), trwa });

  const stanZgody = async (id) => {
    if (id === 'pliki') return stanPlikow();
    if (id === 'zaproszenia') return stanZaproszen();
    return (await wiersze()).find((w) => w.id === id)?.stan;
  };

  /** Okienko macOS „Zezwól / Nie zezwalaj”; wraca, gdy człowiek odpowie. */
  async function popros(id) {
    if (id === 'mikrofon') return void (await mikrofon.popros());
    if (id === 'pliki') {
      for (const f of foldery()) await zajrzyj(f); // po kolei, żeby okienka nie nakładały się na siebie
      zapisz({ pliki: wydanie });
      return;
    }
    if (id === 'zaproszenia') {
      try {
        await skrypt(JXA_PROSBA[id], 200_000);
        zapisz({ zaproszenia: true });
      } catch (e) {
        if (NIE_WOLNO_STEROWAC.test(e.message)) zapisz({ zaproszenia: false });
      }
      return;
    }
    await skrypt(JXA_PROSBA[id], 200_000).catch(() => {});
    if (id === 'kalendarz' && pamiec.czytaj().zaproszenia === undefined && (await stanZgody(id)) === 'jest') await popros('zaproszenia');
  }

  /** Ustawienia i okienko obok, aż zgoda się pojawi. false: człowiek zamknął okienko albo minął czas. `naprawa`: zgoda
   *  jest, a macOS i tak odmawia, więc wpis usuwamy mimo to, a gotowe jest dopiero to, co włączono po usunięciu. */
  async function wUstawieniach(id, nr, ile, naprawa) {
    const z = ZGODY[id];
    const przed = await stanZgody(id); // od początku przejścia mogło minąć kilka minut
    if (przed === 'jest' && !naprawa) return true;
    // Wpis po starej wersji wygląda na włączony, a nie działa, więc go usuwamy. Na liście z przełącznikiem OpenKamil ma
    // być od nowa, wyłączone, zanim otworzą się Ustawienia.
    if (z.jak !== 'okienko' && (przed === 'pytaj' || naprawa)) {
      await zapomnij(z.usluga);
      if (id === 'dysk') await wpiszDysk();
      if (id === 'sterowanie') await skrypt(JXA_DOPISZ, 15_000).catch(() => {}); // bez tego zostaje przeciągnięcie
    }
    let zniknela = !naprawa || (await stanZgody(id)) === 'pytaj';
    const nieOtwarte = (await otworz(z.adres)) === false;
    otwarte ??= okienko();
    const o = otwarte;
    o.stan({ id, jak: z.jak, nr, ile, adres: z.adres, nieOtwarte, gotowe: false });
    let zamkniete = false;
    void o.zamkniete.then(() => (zamkniete = true));
    for (let t = 0; t < limit && !zamkniete; t += przyMacu() ? co : 0) {
      const s = await stanZgody(id);
      zniknela ||= s === 'pytaj';
      if (s === 'jest' && zniknela) {
        o.stan({ id, jak: z.jak, nr, ile, adres: z.adres, gotowe: true });
        naZmiane();
        await czekaj(brawo);
        return true;
      }
      await Promise.race([czekaj(co), o.zamkniete]);
    }
    return false;
  }

  /**
   * Bez listy: wszystko, czego brakuje, poza tym, na co człowiek wcześniej się nie zgodził. Z listą (przycisk przy jednej
   * zgodzie albo prośba Kamila): także to, wtedy przez Ustawienia, bo drugi raz macOS sam nie zapyta. `naprawa`: także
   * te, które są.
   */
  async function zalatw(lista = null, { naprawa = false } = {}) {
    if (trwa) return stan();
    trwa = true;
    pokazane = [];
    naZmiane();
    try {
      if (doPrzeniesienia(pakiet)) return { ...(await stan()), trwa: false };
      const wszystkie = await wiersze();
      if (lista) for (const id of ['zaproszenia', 'pliki']) if (lista.includes(id)) wszystkie.push({ id, stan: await stanZgody(id) });
      const brak = wszystkie.filter((w) => (lista ? lista.includes(w.id) && (naprawa || ['pytaj', 'zablokowane'].includes(w.stan)) : w.stan === 'pytaj'));
      pokazane = brak.map((w) => w.id);
      if (brak.length) znacznik('okno', pokazane);
      for (const w of brak) {
        if (ZGODY[w.id].jak !== 'okienko' || w.stan === 'zablokowane') continue;
        await popros(w.id);
        naZmiane();
      }
      const reczne = brak.filter((w) => ZGODY[w.id].jak !== 'okienko' || w.stan === 'zablokowane').map((w) => w.id);
      for (const [i, id] of reczne.entries()) {
        zapisz({ wToku: { zgody: reczne.slice(i), kiedy: teraz() } });
        if (!(await wUstawieniach(id, i + 1, reczne.length, naprawa))) break;
      }
    } finally {
      const pokazywane = Boolean(otwarte);
      otwarte?.zamknij();
      otwarte = null;
      trwa = false;
      if (!konczySie()) {
        if (pamiec.czytaj().wToku) zapisz({ wToku: undefined });
        znacznik('koniec', pokazane);
        naZmiane();
        naKoniec(pokazywane);
      }
    }
    return stan();
  }

  /**
   * Zgody z listy w Ustawieniach, które według macOS są, a nie działają. Usunięcie wpisu zabiera je do czasu ponownego
   * włączenia, a prosi o to także link, który może otworzyć każda strona, dlatego najpierw `zapytaj(które)`: kliknięcie
   * człowieka. Gdy zgód i tak nie ma, nie ma czego zabrać i to zwykłe przejście, bez pytania.
   */
  async function napraw(lista, zapytaj) {
    const ids = lista.filter((id) => TYLKO_USTAWIENIA.includes(id));
    if (!ids.length || trwa || pytam) return stan();
    pytam = true;
    try {
      const w = await wiersze();
      const zabiera = doPrzeniesienia(pakiet) ? [] : ids.filter((id) => w.find((x) => x.id === id).stan !== 'pytaj');
      if (zabiera.length) {
        znacznik('okno', ids);
        if (!(await zapytaj(zabiera))) {
          znacznik('koniec', ids);
          return await stan();
        }
      }
    } finally {
      pytam = false;
    }
    return zalatw(ids, { naprawa: true });
  }

  /**
   * Prośba Kamila z zadania. Gdy przy komputerze nikogo nie ma, czeka na człowieka (także przez ponowne uruchomienie), a
   * kolejne prośby dołączają do tej samej. Kto właśnie coś włącza, kończy to w spokoju.
   */
  async function poproszono(lista, { naprawa = false, zapytaj } = {}) {
    const { prosba = { zgody: [], naprawa: [] } } = pamiec.czytaj();
    const gdzie = naprawa ? 'naprawa' : 'zgody';
    zapisz({ prosba: { ...prosba, [gdzie]: [...new Set([...prosba[gdzie], ...lista])] } });
    await obsluz(zapytaj);
  }

  async function obsluz(zapytaj) {
    if (obsluguje) return;
    obsluguje = true;
    try {
      let wTrakcie = false;
      for (let p = pamiec.czytaj().prosba; p; p = pamiec.czytaj().prosba) {
        if (trwa || pytam) {
          wTrakcie = true;
          await czekaj(co);
          continue;
        }
        if (!przyMacu()) {
          znacznik('czeka', [...p.zgody, ...p.naprawa]);
          await czekaj(co);
          continue;
        }
        zapisz({ prosba: undefined });
        const nowe = (ids) => (wTrakcie ? ids.filter((id) => !pokazane.includes(id)) : ids);
        wTrakcie = false;
        const [zgody, naprawa] = [nowe(p.zgody), nowe(p.naprawa)];
        if (zgody.length) await zalatw(zgody);
        if (naprawa.length) await napraw(naprawa, zapytaj);
      }
    } finally {
      obsluguje = false;
    }
  }

  /** Start aplikacji: przejście przerwane ponownym otwarciem idzie dalej, a prośba, która czekała na człowieka, czeka. */
  async function dokoncz(zapytaj) {
    const { wToku, prosba } = pamiec.czytaj();
    if (!wToku && !prosba) return false;
    if (wToku && teraz() - wToku.kiedy < powrot) await zalatw(wToku.zgody);
    else if (wToku) zapisz({ wToku: undefined });
    await obsluz(zapytaj);
    return true;
  }

  /** Zgody, które działały w poprzedniej wersji, a po aktualizacji macOS ich nie uznaje. Każdą zgubę zgłaszamy raz: po
   *  „Później” nie wracamy z tym w kolejnych wersjach, dopóki zgoda znów nie zadziała i nie przepadnie. */
  async function zgubione() {
    const { mial = {}, przypomniane: byly = {} } = pamiec.czytaj(); // byly: zgoda → wersja, w której ostatnio działała, gdy o niej przypomnieliśmy
    if (doPrzeniesienia(pakiet)) return [];
    const w = await wiersze(); // także bez niczego do zgubienia: zapisuje, co działa w tej wersji
    const lista = PAMIETANE.filter((id) => mial[id] !== undefined && mial[id] !== wydanie && byly[id] !== mial[id] && w.find((x) => x.id === id).stan === 'pytaj');
    if (lista.length) pamiec.zapisz({ ...pamiec.czytaj(), przypomniane: { ...byly, ...Object.fromEntries(lista.map((id) => [id, mial[id]])) } });
    return lista;
  }

  /** Co napisać o zgubionych: `bezZapisu`, gdy choć jedna działała ostatnio w wersji, która zgód nie zapisywała. */
  function opisZgubionych(lista) {
    const { mial = {}, staly } = pamiec.czytaj();
    return { bezZapisu: lista.some((id) => mial[id] === 0), staly: Boolean(staly), zUstawien: lista.some((id) => TYLKO_USTAWIENIA.includes(id)), zOkienka: lista.some((id) => !TYLKO_USTAWIENIA.includes(id)) };
  }

  return { stan, zalatw, napraw, poproszono, dokoncz, zgubione, opisZgubionych };
}

module.exports = { zgodyMaca, uklad, doPrzeniesienia, ZGODY, NAZWY, JXA_STAN, JXA_DOPISZ, JXA_OKNO, JXA_PROSBA };
