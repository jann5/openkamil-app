// Logowanie z telefonu: człowiek wpisuje login, hasło albo kod na telefonie, a ta część wpisuje je w pola na karcie Kamila.
// Dane przychodzą raz, żyją tylko w pamięci i nie wracają w żadnej odpowiedzi: telefon i Kamil dostają sam krok („strona chce
// kodu”, „odrzucone”, „zalogowano”). Adres na karcie pochodzi z prawdziwej karty przeglądarki; sprawdzamy go jeszcze raz
// tuż przed wpisaniem i przed każdym znakiem. Od wpisania do zniknięcia pól Kamil nie czyta tej karty i nie robi jej zrzutów.
// Zagadek „udowodnij, że jesteś człowiekiem” ani kluczy dostępu nie obchodzimy: wtedy telefon pokazuje obraz strony.
'use strict';

const CZASY = {
  spokojMs: 1500, // tyle nowa strona bez pól musi postać, zanim powiemy „zalogowano”
  spokojTejSamejMs: 4000, // a tyle, gdy po wysłaniu nie zmienił się adres ani dokument: pola mogły zniknąć tylko na chwilę
  reakcjaMs: 12000, // tyle czekamy, aż strona odpowie na wysłany formularz
  nieznaneMs: 6000, // po tylu sekundach bez pewnego wyniku człowiek dostaje obraz strony
  poczatekMs: 5000, // strona bez pól tuż po prośbie może się jeszcze rysować
  drugiKrokMs: 45000, // najpierw mail, potem hasło: tyle hasło czeka w pamięci na swoje pole
  coIleMs: 250,
  zakrywajMs: 10 * 60 * 1000, // tyle po logowaniu zakrywamy hasło w odpowiedziach dla Kamila
  zakrywajKodMs: 2 * 60 * 1000,
  naZapisMs: 2 * 60 * 1000,
};
const PO_PRZENIESIENIU_MS = 5000; // tyle strona ma na wpuszczenie po wczytaniu z przeniesionym zalogowaniem
const WCZYTANIE_MS = 20000; // a tyle na samo wczytanie
const DLUGOSC = { login: 1024, haslo: 4096, kod: 64 };

/** Skrypty w osobnym świecie karty (strona ich nie widzi). `polaJs`: wspólne rozpoznawanie pól z przegladarka.js. */
function skrypty(polaJs) {
  const SZUKAJ = `${polaJs}
const wszystkie = (co) => {
  const wynik = [];
  const zbierz = (korzen) => {
    wynik.push(...korzen.querySelectorAll(co));
    for (const e of korzen.querySelectorAll('*')) if (e.shadowRoot) zbierz(e.shadowRoot);
  };
  zbierz(document);
  return wynik;
};
// Widoczne dla człowieka: z rozmiarem, nieschowane i nieodsunięte poza stronę (niektóre strony tak trzymają pole na później).
const widac = (e, w = 24, h = 12) => {
  const r = e.getBoundingClientRect();
  if (r.width < w || r.height < h || r.right + scrollX <= 0 || r.bottom + scrollY <= 0) return false;
  for (let x = e; x; x = x.parentElement || (x.getRootNode() instanceof ShadowRoot ? x.getRootNode().host : null)) {
    const s = getComputedStyle(x);
    if (s.display === 'none' || Number(s.opacity) < 0.1 || x.getAttribute('aria-hidden') === 'true') return false;
    if (x === e && s.visibility === 'hidden') return false;
  }
  return true;
};
const opisKrotki = (e) => [e.getAttribute('autocomplete'), e.name, e.id, e.getAttribute('aria-label'), e.placeholder].join(' ').toLowerCase();
const znajdz = () => {
  const pola = wszystkie('input').filter((e) => !e.disabled && !e.readOnly && widac(e));
  // „Kod klienta” w banku to login, nie kod jednorazowy.
  const naKod = (e) => (jakiKod(e) !== 'nie' && !/klient|customer|client|user|login/.test(opisKrotki(e)))
    || (typPola(e) === 'password' && /one-time-code|(^|[^a-z])(otp|totp|2fa|mfa|sms|passcode|verification|kod)([^a-z]|$)/.test(opisKrotki(e)));
  // Kod w osobnych kratkach: kilka pól po jednym znaku obok siebie.
  const kratki = pola.filter((e) => e.maxLength === 1 && ['text', 'tel', 'number', 'password'].includes(typPola(e)));
  const kody = kratki.length >= 4 && kratki.length <= 10 ? kratki : pola.filter(naKod).slice(0, 1);
  const noweHaslo = (e) => (e.getAttribute('autocomplete') || '').includes('new-password');
  let hasla = pola.filter((e) => !kody.includes(e) && rodzajPola(e) === 'haslo');
  // Logowanie i rejestracja obok siebie (częste w sklepach): bierzemy formularz, który się tak nazywa.
  if (hasla.length > 1) {
    const napisy = (f) => [...f.querySelectorAll('button, input[type=submit]')].map((b) => b.innerText || b.value || '').join(' ');
    const same = hasla.filter((e) => e.form && !noweHaslo(e) && hasla.filter((x) => x.form === e.form).length === 1 && /zaloguj|log ?in|sign ?in/i.test(napisy(e.form)));
    if (same.length === 1) hasla = same;
  }
  const nowe = hasla.length > 1 || hasla.some(noweHaslo);
  const tekstowe = pola.filter((e) => !kody.includes(e) && !hasla.includes(e) && ['text', 'email', 'tel'].includes(typPola(e)));
  const nieLogin = (e) => /search|szukaj|query|newsletter|promo|coupon|kupon/.test(opisKrotki(e));
  const naLogin = (e) => !nieLogin(e) && (typPola(e) === 'email' || /user|login|e-?mail|identifier|konto|account|nick|phone|telefon|klient|customer|identyfik/.test(opisPola(e)));
  const haslo = nowe ? null : hasla[0] || null;
  let login = null;
  if (haslo) {
    const przed = tekstowe.filter((e) => !nieLogin(e) && (!haslo.form || !e.form || e.form === haslo.form) && (e.compareDocumentPosition(haslo) & Node.DOCUMENT_POSITION_FOLLOWING || e.getRootNode() !== haslo.getRootNode()));
    login = przed.filter(naLogin).at(-1) || (przed.length === 1 ? przed[0] : null);
  } else if (!nowe && !kody.length) {
    const naStronie = /log|sign|auth|account|konto|zaloguj|identifier|session|sso/i.test(location.host + location.pathname);
    const k = tekstowe.filter(naLogin);
    if (k.length === 1 && (naStronie || /zaloguj|log ?in|sign ?in/i.test(document.title + ' ' + (k[0].form ? k[0].form.innerText : '')))) login = k[0];
  }
  return { haslo, login, kody: haslo ? [] : kody, nowe };
};`;

  const ROZPOZNAJ = `(() => { ${SZUKAJ}
  const p = znajdz();
  const tekst = (document.body ? document.body.innerText || '' : '').replace(/\\s+/g, ' ').trim();
  const poczatek = tekst.slice(0, 3000).toLowerCase();
  // Komunikat strony dla człowieka (złe hasło, zły kod, blokada konta).
  const alerty = wszystkie('[role=alert], [role=alertdialog], [aria-live=assertive], [aria-live=polite], [class*=error i], [id*=error i], [class*=alert i], [class*=invalid i]')
    .filter((e) => widac(e, 8, 8) && !e.querySelector('input'))
    .map((e) => (e.innerText || '').replace(/\\s+/g, ' ').trim())
    .filter((t) => t.length > 3 && t.length <= 300);
  const pole = p.haslo || p.login || p.kody[0];
  const opisane = pole && pole.getAttribute('aria-invalid') === 'true'
    ? (pole.getAttribute('aria-errormessage') || pole.getAttribute('aria-describedby') || '').split(/\\s+/).filter(Boolean)
      .map((id) => pole.getRootNode().getElementById?.(id)).filter(Boolean).map((e) => (e.innerText || '').trim()).filter((t) => t && t.length <= 300)
    : [];
  const zle = /incorrect|invalid|wrong (password|code|user)|doesn.t match|try again|nieprawidłow|błędn|niepoprawn|nie pasuje|spróbuj ponownie/;
  const komunikat = [...opisane, ...alerty].sort((a, b) => zle.test(b.toLowerCase()) - zle.test(a.toLowerCase()))[0] || '';
  // Nierozwiązana zagadka „udowodnij, że jesteś człowiekiem”; sama odznaka w rogu się nie liczy.
  const odpowiedzi = wszystkie('textarea[name=g-recaptcha-response], textarea[name=h-captcha-response], input[name=cf-turnstile-response]');
  const rozwiazana = odpowiedzi.length > 0 && odpowiedzi.some((e) => e.value);
  const zagadka = !rozwiazana && (wszystkie('iframe').some((e) => {
    const s = e.src || '';
    return /recaptcha|hcaptcha|turnstile|challenges\\.cloudflare|arkoselabs|funcaptcha|captcha/i.test(s) && !/size=invisible/i.test(s) && widac(e, 100, 50);
  }) || wszystkie('img').some((e) => /captcha/i.test((e.src || '').slice(0, 300) + ' ' + e.alt + ' ' + e.id) && widac(e, 40, 20)));
  const puste = !p.haslo && !p.login && !p.kody.length;
  const wTelefonie = /check your (phone|device)|open the .{1,40}app|approve (the )?(sign|login|request|notification)|tap yes|we sent a notification|waiting for (approval|confirmation)|confirm (it.s you )?on your (phone|device)|sprawdź (swój )?telefon|otwórz aplikację|zatwierdź (logowanie|w aplikacji|powiadomienie|na telefonie)|potwierdź (logowanie |to )?(w aplikacji|na telefonie|na swoim)|czekamy na (potwierdzenie|zatwierdzenie)|wysłaliśmy powiadomienie|kliknij „?tak/;
  const potwierdz = puste && !p.nowe && wTelefonie.test(poczatek);
  let numer = '';
  if (potwierdz) {
    const liczby = wszystkie('*').filter((e) => !e.children.length && /^\\s*\\d{1,3}\\s*$/.test(e.textContent) && parseFloat(getComputedStyle(e).fontSize) >= 20 && widac(e, 4, 8));
    if (liczby.length === 1) numer = liczby[0].textContent.trim();
  }
  // „Zaloguj się” na stronie bez pól: nadal nikt nie jest zalogowany (np. logowanie otwierane w okienku na stronie głównej).
  const wejscie = puste && wszystkie('a, button, [role=button]').some((e) => (e.textContent || '').length < 60
    && /^(zaloguj( się)?|log ?in|sign ?in|anmelden|einloggen|se connecter|connexion|iniciar sesión|acceder|accedi)$|^(zaloguj się|zaloguj|log ?in|sign ?in|anmelden|einloggen|se connecter|iniciar sesión|accedi) (przez|z|za pomocą|with|via|using|mit|über|avec|con) |^(kontynuuj|continue|weiter|continuer|continuar|continua) .{1,12} (google|apple|microsoft|facebook|github|slack|linkedin|sso)$/i.test((e.innerText || e.textContent).trim()) && widac(e));
  const kod = p.kody[0];
  const wokol = kod ? tekstWokol(kod) : '';
  // Kod, który nie loguje, tylko potwierdza płatność, przelew albo usunięcie konta: człowiek musi widzieć kwotę i całą stronę.
  const kwota = /\\d[\\d\\s.,]*\\s?(zł|pln|eur|usd|gbp|chf|czk|€|\\$|£)(?![a-ząćęłńóśźż])|(^|[^a-z])(pln|eur|usd|gbp|chf|€|\\$|£)\\s?\\d/;
  const oPlatnosci = /płatno|zapła|przelew|transakcj|zakup|sprzedawc|odbiorc|kwot|payment|purchase|transaction|transfer|merchant|recipient|amount/;
  const wprost = /3-?d ?secure|verified by visa|identity check|(zatwierd|potwierd|autoryz)\\S* (tę |te |swoją )?(płatno|przelew|transakcj|zakup)|(confirm|authori[sz]e|approve|verify) (your |this |the )?(payment|purchase|transaction|transfer)|(usunąć|usunięci\\S*) (swoje |swojego )?konta?|(delete|close) (your |this |my )?account/;
  const inneNizLogowanie = Boolean(kod) && (wprost.test(wokol) || (kwota.test(wokol) && oPlatnosci.test(wokol)));
  const znanyLogin = p.login ? '' : (wszystkie('input[autocomplete~=username], input[type=email], input[name=username], input[name=email], input[name=identifier]')
    .map((e) => e.value).find((v) => v && v.length < 300) || '');
  return {
    adres: location.origin, sciezka: location.pathname.slice(0, 500), dokument: performance.timeOrigin,
    gotowa: document.readyState !== 'loading',
    haslo: Boolean(p.haslo), login: Boolean(p.login), nowe: p.nowe,
    wpisane: Boolean((p.haslo && p.haslo.value) || p.kody.some((e) => e.value)),
    znanyLogin,
    kod: p.kody.length, dlugosc: p.kody.length > 1 ? p.kody.length : kod && kod.maxLength >= 4 && kod.maxLength <= 10 ? kod.maxLength : 0,
    cyfry: Boolean(kod) && !(/liter|letters|alfanum|alphanum/.test(wokol) && !['tel', 'number'].includes(typPola(kod)) && kod.inputMode !== 'numeric'),
    skad: !kod ? '' : /authenticator|uwierzytelniaj|aplikacj\\S* uwierz|authy|totp/.test(wokol) ? 'aplikacja'
      : /sms|text message|wiadomo\\S* tekstow|telefon|phone/.test(wokol) ? 'sms' : /e-?mail|skrzynk/.test(wokol) ? 'mail' : '',
    wejscie, inneNizLogowanie, zagadka, potwierdz, numer, komunikat: komunikat.slice(0, 200), zle: zle.test(komunikat.toLowerCase()) || (puste && tekst.length < 600 && zle.test(poczatek)),
  };
})()`;

  // Ustawia kursor we wskazanym polu. Zwraca adres strony, na której pole naprawdę stoi.
  const USTAW = (co) => `(() => { ${SZUKAJ}
  const p = znajdz();
  const e = ${JSON.stringify(co)} === 'kod' ? p.kody[0] : p[${JSON.stringify(co)}];
  if (!e) return null;
  e.scrollIntoView({ block: 'center', behavior: 'instant' });
  e.focus();
  e.select?.();
  window.kamilPole = e;
  window.kamilKody = p.kody;
  if (${JSON.stringify(co)} === 'haslo') window.kamilHasla = [...(window.kamilHasla || []), e];
  return aktywny() === e ? { adres: location.origin } : null;
})()`;

  // Przed każdym znakiem: ta sama strona i kursor w tym samym polu (kod w kratkach sam przechodzi dalej).
  const PILNUJ = (co, adres) => `(() => { ${polaJs}
  const e = aktywny();
  if (!e || location.origin !== ${JSON.stringify(adres)}) return false;
  return ${co === 'kod' ? '(window.kamilKody || []).includes(e)' : `e === window.kamilPole && rodzajPola(e) === '${co === 'haslo' ? 'haslo' : 'tekst'}'`};
})()`;

  const WARTOSC = (co) => `(() => {
  const pola = ${co === 'kod' ? '(window.kamilKody || [])' : '[window.kamilPole]'}.filter((e) => e && e.isConnected);
  return pola.length ? pola.map((e) => e.value).join('') : null;
})()`;

  // Czyści hasło i kod, które zostały w polach (człowiek anulował, czas minął). Zwraca, czy na stronie nic nie zostało.
  // Pole po „pokaż hasło” jest zwykłym tekstem, a strona mogła je też podmienić na nowe. Dlatego pamiętamy pole, w które
  // wpisaliśmy hasło, i szukamy samej treści (`teksty`) w każdym polu, bez względu na jego obecny rodzaj.
  const WYCZYSC = (teksty) => `(() => { ${SZUKAJ}
  const teksty = ${JSON.stringify(teksty)};
  // Krótki kod bywa przypadkiem kawałkiem długiego żetonu w ukrytym polu strony, a tego czyścić nie wolno.
  const zTrescia = (e) => e.value && teksty.some((t) => e.value === t || (t.length >= (e.type === 'hidden' ? 9 : 4) && e.value.includes(t)));
  const pola = new Set([...wszystkie('input').filter((e) => rodzajPola(e) === 'haslo'), ...wszystkie('input, textarea').filter(zTrescia),
    ...znajdz().kody, ...(window.kamilKody || []), ...(window.kamilHasla || [])]);
  const ustaw = (e, v) => Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), 'value').set.call(e, v);
  for (const e of pola) if (e.value) {
    ustaw(e, '');
    e.dispatchEvent(new Event('input', { bubbles: true }));
  }
  for (const e of wszystkie('input, textarea')) if (zTrescia(e)) pola.add(e);
  return ![...pola].some((e) => e.isConnected && e.value);
})()`;

  return { ROZPOZNAJ, USTAW, PILNUJ, WARTOSC, WYCZYSC };
}

const SCIEZKA_LOGOWANIA = /log-?in|sign-?in|logowanie|zaloguj|\bauth|sso|challenge|verif|2fa|mfa|otp|checkpoint|two-?factor|password|haslo/i;

/**
 * Co teraz pokazać człowiekowi. `o`: co widać na karcie (ROZPOZNAJ), `t`: trwająca próba albo null, `teraz`: zegar.
 * Czysta funkcja: w `t` zmienia tylko zegar spokoju (od kiedy strona stoi bez pól) i to, czy koniec pól znaczy logowanie.
 */
function ocen(o, t, teraz, od = 0) {
  const mija = t?.wyslano ? teraz - t.wyslano : Infinity;
  const czeka = { krok: 'czekam' };
  const pola = o.haslo || o.login || o.kod > 0 || o.potwierdz;
  // Komunikat sprzed wysłania (złe hasło z poprzedniej próby) chwilę jeszcze wisi i nie jest odpowiedzią na nową.
  const zle = o.zle && !(t?.komunikatPrzed && t.komunikatPrzed === o.komunikat && mija < 4000);
  const drugiRaz = (co) => (t?.niewpisane ? { niewpisane: true } : co ? { odrzucone: true, komunikat: o.komunikat } : null);
  if (t && (pola || !o.gotowa)) t.pusteOd = 0;
  // Zalogowanie z innego komputera: pola po wczytaniu mogą jeszcze zniknąć, a gdy zostają, strona go nie przyjęła.
  const przeniesione = t?.co === 'zalogowanie';
  if (przeniesione && mija < PO_PRZENIESIENIU_MS && (o.haslo || o.login || o.zagadka)) return czeka;
  // Ten sam formularz, jeszcze bez odpowiedzi strony na to, co przed chwilą wysłaliśmy.
  const jeszczeMysli = (co) => t && t.co === co && t.dokument === o.dokument && o.wpisane && !zle && !t.niewpisane && mija < CZASY.reakcjaMs;

  if (t?.zagadka && o.zagadka && (o.haslo || o.login)) return { krok: 'strona', powod: 'zagadka' };
  if (o.inneNizLogowanie) {
    if (t) t.hasloWpisane = false; // po tej stronie nie powiemy sami „zalogowano”: kończy człowiek
    return { krok: 'strona', powod: 'inna' };
  }
  if (o.kod > 0) {
    if (jeszczeMysli('kod')) return czeka;
    const kod = { ile: o.dlugosc, cyfry: o.cyfry, skad: o.skad };
    return { krok: 'kod', kod, ...(drugiRaz(t?.co === 'kod' && t.adres === o.adres) || (o.zle ? { komunikat: o.komunikat } : {})) };
  }
  if (o.haslo || o.login) {
    if (o.haslo && jeszczeMysli('haslo')) return czeka;
    // Sam login wysłany przed chwilą: strona szuka konta albo zaraz pokaże pole hasła.
    if (!o.haslo && t?.co === 'haslo' && !zle && !t.niewpisane && t.dokument === o.dokument && mija < CZASY.reakcjaMs) return czeka;
    const poHasle = t?.co === 'haslo' || t?.co === 'kod';
    const innyAdres = poHasle && t.adres !== o.adres;
    return {
      krok: 'haslo',
      pola: { login: o.login, haslo: true },
      ...(o.znanyLogin && !o.login ? { loginNaStronie: o.znanyLogin } : {}),
      ...(innyAdres ? { nowyAdres: true } : poHasle ? drugiRaz(true) : przeniesione ? { nieprzyjete: true } : {}),
    };
  }
  if (o.potwierdz) return { krok: 'potwierdz', numer: o.numer };
  if (o.nowe) return { krok: 'strona', powod: 'inna' };
  if (o.zagadka) return { krok: 'strona', powod: 'zagadka' };
  if (!o.gotowa) return czeka;
  if (przeniesione && o.wejscie) return { krok: 'strona', powod: 'inna', nieprzyjete: true }; // bez pól, ale nadal „Zaloguj się”
  if (t?.hasloWpisane) {
    if (!t.pusteOd) t.pusteOd = teraz;
    const stoi = teraz - t.pusteOd;
    const nowaStrona = t.http || t.dokument !== o.dokument || t.sciezka !== o.sciezka;
    if (!o.zle && stoi >= (nowaStrona ? CZASY.spokojMs : CZASY.spokojTejSamejMs) && (t.http || !SCIEZKA_LOGOWANIA.test(o.sciezka))) return { krok: 'zalogowano' };
    return stoi < CZASY.nieznaneMs ? czeka : { krok: 'strona', powod: 'inna' };
  }
  if (t && mija < CZASY.reakcjaMs) return czeka;
  return teraz - od < CZASY.poczatekMs ? czeka : { krok: 'strona', powod: 'inna' };
}

/**
 * `deps`: polaJs, adresKarty(karta) → URL | null, laduje(karta), uruchom(karta, skrypt) → wynik w osobnym świecie karty,
 * klawiszami(karta, tekst, pilnuj), zatwierdz(karta), bezpieczna(URL), okienko(karta),
 * http(karta) → { origin } | null, odpowiedzHttp(karta, login, haslo), trwa(karta) → przejęcie | null,
 * sejf: { dziala(), zapisz(karta, { host, login, haslo }) }, teraz(), czekaj(ms).
 */
function utworz(deps) {
  const teraz = deps.teraz || Date.now;
  const czekaj = deps.czekaj || ((ms) => new Promise((r) => setTimeout(r, ms)));
  const S = skrypty(deps.polaJs);
  const proby = new Map(); // karta -> trwająca próba logowania z telefonu
  const widziane = new Map(); // id prośby -> od kiedy telefon na nią patrzy
  let tajneTelefonu = []; // { karta, teksty, do }

  const ogladaj = (karta) => deps.uruchom(karta, S.ROZPOZNAJ);

  function zapamietajTajne(karta, tekst, ms) {
    const wAdresie = new URLSearchParams({ x: tekst }).toString().slice(2); // tak samo, jak formularz wysyła go w adresie
    const wHtml = tekst.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const t = new Set([tekst, wAdresie, wAdresie.replace(/\+/g, '%20'), encodeURIComponent(tekst.toWellFormed()),
      wHtml, wHtml.replace(/"/g, '&quot;'), wHtml.replace(/"/g, '&quot;').replace(/'/g, '&#39;')]);
    // Krótszych niż 4 znaki nie zakrywamy: „123” zniknęłoby z każdej strony i Kamil nic by z niej nie przeczytał.
    tajneTelefonu.push({ karta, teksty: [...t].filter((x) => x.length >= 4), do: teraz() + ms });
  }

  /** Hasła i kody z telefonu do zakrycia w odpowiedziach dla Kamila. Gdy strona wstawiła je do adresu, do zamknięcia karty. */
  function tajne() {
    tajneTelefonu = tajneTelefonu.filter((w) => {
      const url = deps.adresKarty(w.karta)?.href || '';
      if (w.teksty.some((x) => url.includes(x))) w.wAdresie = true;
      return w.do > teraz() || (w.wAdresie && Boolean(url));
    });
    return tajneTelefonu.flatMap((w) => w.teksty);
  }

  function zapiszGdyTrzeba(karta, t, wynik) {
    const z = t?.doZapisu;
    if (!z) return;
    const przyjete = ['zalogowano', 'kod', 'potwierdz'].includes(wynik.krok);
    if (!przyjete && !wynik.odrzucone && teraz() < z.do) return;
    t.doZapisu = null;
    if (!przyjete) return;
    try {
      deps.sejf.zapisz(karta, { host: z.host, login: z.login, haslo: z.haslo });
      t.zapisano = true;
    } catch {
      t.zapisano = false; // logowanie się udało; człowiek dowiaduje się tylko, że hasła nie zapisano
    }
  }

  /** Stan karty dla telefonu: jeden krok i to, co trzeba do niego pokazać. Nigdy nie zawiera hasła ani kodu. */
  async function stan(p) {
    const { karta } = p;
    if (!widziane.has(p.id)) widziane.set(p.id, teraz());
    for (const k of widziane.keys()) if (widziane.size > 50 && k !== p.id) widziane.delete(k);
    const t = proby.get(karta)?.prosba === p.id ? proby.get(karta) : null;
    const u = deps.adresKarty(karta);
    const wynik = await krok(p, t, u);
    zapiszGdyTrzeba(karta, t, wynik);
    const h = deps.http(karta);
    const origin = h ? h.origin : u && deps.bezpieczna(u) ? u.origin : '';
    return {
      adres: origin,
      host: origin ? new URL(origin).host : '',
      do: p.do,
      tutaj: origin && !h && !deps.okienko(karta) ? deps.doOtwarcia(u) : '', // pełny adres; telefon.py nie wysyła go w stanie
      mozeZapisac: wynik.krok === 'haslo' && deps.sejf.dziala() && Boolean(wynik.pola.login || wynik.loginNaStronie),
      ...wynik,
      ...(t?.zapisano === undefined ? {} : { zapisano: t.zapisano }),
    };
  }

  async function krok(p, t, u) {
    const { karta } = p;
    if (t?.wTrakcie) return { krok: 'czekam' };
    if (deps.okienko(karta)) return { krok: 'strona', powod: 'inna' };
    if (deps.http(karta)) return { krok: 'haslo', rodzaj: 'http', pola: { login: true, haslo: true }, ...(t?.http ? { odrzucone: true, komunikat: '' } : {}) };
    if (deps.laduje(karta)) {
      if (t) t.pusteOd = 0;
      return { krok: 'czekam' };
    }
    if (!deps.bezpieczna(u)) return { krok: 'strona', powod: 'inna' };
    let o;
    try {
      o = await ogladaj(karta);
    } catch {
      o = null;
    }
    if (!o || o.adres !== u.origin) {
      if (teraz() - Math.max(widziane.get(p.id), t?.wyslano || 0) < CZASY.reakcjaMs) return { krok: 'czekam' };
      return { krok: 'strona', powod: 'inna' };
    }
    return ocen(o, t, teraz(), widziane.get(p.id));
  }

  /**
   * Przyjmuje login i hasło albo kod i od razu zaczyna je wpisywać. `adres`: to, co człowiek widział na karcie telefonu.
   * Zwraca { ok } albo { ok: false, powod }: 'trwa', 'zle_dane', 'inny_adres', 'inny_krok'.
   */
  async function zaloguj(p, d) {
    const { karta } = p;
    const tekst = (co) => (typeof d[co] === 'string' && d[co].length <= DLUGOSC[co] ? d[co] : '');
    const dane = { login: tekst('login').trim(), haslo: tekst('haslo'), kod: tekst('kod').replace(/[\s-]/g, '') };
    if (Boolean(dane.haslo) === Boolean(dane.kod) || /[\r\n\0]/.test(dane.login + dane.haslo + dane.kod)) return { ok: false, powod: 'zle_dane' };
    if (proby.get(karta)?.wTrakcie) return { ok: false, powod: 'trwa' };
    const h = deps.http(karta);
    if (h) {
      if (h.origin !== d.adres) return { ok: false, powod: 'inny_adres' };
      if (!dane.haslo || !dane.login) return { ok: false, powod: 'inny_krok' };
      const t = nowa(p, dane, h.origin, d.zapisz === true);
      Object.assign(t, { http: true, hasloWpisane: true, wTrakcie: false, wyslano: teraz() });
      deps.odpowiedzHttp(karta, dane.login, dane.haslo);
      return { ok: true };
    }
    // Rezerwacja przed pierwszym czekaniem: dwie wiadomości naraz nie mogą wpisywać w to samo pole.
    const poprzednia = proby.get(karta);
    const zajete = { prosba: p.id, wTrakcie: true, adres: d.adres };
    proby.set(karta, zajete);
    const oddaj = (powod) => {
      if (poprzednia) proby.set(karta, poprzednia);
      else proby.delete(karta);
      return { ok: false, powod };
    };
    const u = deps.adresKarty(karta);
    if (!deps.bezpieczna(u) || u.origin !== d.adres) return oddaj('inny_adres');
    const o = await ogladaj(karta).catch(() => null);
    if (!o) return oddaj('inny_krok');
    if (o.adres !== d.adres) return oddaj('inny_adres');
    if (dane.kod ? !o.kod || o.inneNizLogowanie : !(o.haslo || o.login) || (o.login && !dane.login)) return oddaj('inny_krok');
    if (!deps.trwa(karta)) return oddaj('inny_krok');
    const t = nowa(p, { ...dane, login: dane.login || o.znanyLogin }, d.adres, d.zapisz === true, poprzednia);
    Object.assign(t, { dokument: o.dokument, sciezka: o.sciezka, komunikatPrzed: o.komunikat });
    prowadz(karta, t, o, dane).catch(() => {});
    return { ok: true };
  }

  /**
   * Zalogowanie z innego komputera tej osoby. `d`: { adres, ciastka, magazyn, cel }. Odpowiada od razu, a wynik (czy strona
   * wpuściła) pokazuje `stan`: „zalogowano” dopiero, gdy karta wyszła z logowania.
   */
  async function przenies(p, d) {
    const { karta } = p;
    const poprzednia = proby.get(karta);
    if (poprzednia?.wTrakcie) return { ok: false, powod: 'trwa' };
    if (deps.http(karta) || deps.okienko(karta)) return { ok: false, powod: 'inny_krok' };
    const u = deps.adresKarty(karta);
    if (!deps.bezpieczna(u) || u.origin !== d.adres) return { ok: false, powod: 'inny_adres' };
    const z = deps.sprawdzZalogowanie(d, u);
    if (!z) return { ok: false, powod: 'zle_dane' };
    if (!deps.trwa(karta)) return { ok: false, powod: 'inny_krok' };
    const wPolach = poprzednia?.wPolach || [];
    const t = { prosba: p.id, adres: u.origin, co: 'zalogowanie', wTrakcie: true, wyslano: 0, pusteOd: 0, dokument: 0, sciezka: '', chroni: wPolach.length > 0, wPolach };
    proby.set(karta, t);
    wstaw(karta, t, z).catch(() => {});
    return { ok: true };
  }

  async function wstaw(karta, t, z) {
    try {
      const przed = await ogladaj(karta).catch(() => null);
      if (przed) Object.assign(t, { dokument: przed.dokument, sciezka: przed.sciezka });
      await deps.wstawZalogowanie(karta, z, t.adres);
      z.ciastka = z.magazyn = null;
      if (!deps.trwa(karta)) return;
      deps.odswiez(karta);
      // Część stron pokazuje formularz także zalogowanym. Wtedy sprawdzamy stronę, na której człowiek stanął po zalogowaniu.
      if (!(await wpuscila(karta)) && z.cel && deps.trwa(karta)) {
        deps.przejdz(karta, z.cel);
        await wpuscila(karta);
      }
      t.hasloWpisane = true; // od teraz strona bez pól znaczy „zalogowano”
    } catch {
      /* karta zniknęła albo strona nie przyjęła wpisu: stan pokaże, co na niej jest */
    } finally {
      t.wyslano = teraz() - PO_PRZENIESIENIU_MS; // na wpuszczenie już czekaliśmy
      t.wTrakcie = false;
      oddajKarte(karta).catch(() => {});
    }
  }

  /** Czeka, aż strona się wczyta i logowanie zniknie. Nie: stoi dalej, także jako same przyciski „Zaloguj przez…”. */
  async function wpuscila(karta) {
    const koniec = teraz() + WCZYTANIE_MS;
    let stoiOd = 0;
    await czekaj(CZASY.coIleMs);
    while (teraz() < koniec && deps.trwa(karta)) {
      const o = deps.laduje(karta) ? null : await ogladaj(karta).catch(() => null);
      if (!o?.gotowa) stoiOd = 0;
      else if (!(o.haslo || o.login || o.wejscie || SCIEZKA_LOGOWANIA.test(o.sciezka))) return true;
      else if (!stoiOd) stoiOd = teraz();
      else if (teraz() - stoiOd >= PO_PRZENIESIENIU_MS) return false;
      await czekaj(CZASY.coIleMs);
    }
    return false;
  }

  function nowa(p, dane, adres, zapisz, poprzednia = null) {
    const { karta } = p;
    const ta = poprzednia?.prosba === p.id ? poprzednia : null;
    const t = {
      prosba: p.id, adres, co: dane.kod ? 'kod' : 'haslo', wTrakcie: true, wyslano: 0, pusteOd: 0, dokument: 0, chroni: true,
      hasloWpisane: Boolean(dane.kod), zagadka: false, zapisano: ta?.zapisano,
      // Co mogło zostać w polach tej karty, także z poprzednich prób.
      wPolach: [...((poprzednia || proby.get(karta))?.wPolach || []), ...(deps.http(karta) ? [] : [dane.kod || dane.haslo])],
      doZapisu: dane.haslo && zapisz && dane.login ? { host: new URL(adres).hostname, login: dane.login, haslo: dane.haslo, do: teraz() + CZASY.naZapisMs } : null,
    };
    zapamietajTajne(karta, dane.kod || dane.haslo, dane.kod ? CZASY.zakrywajKodMs : CZASY.zakrywajMs);
    proby.set(karta, t);
    return t;
  }

  /** Wpisuje tekst w pole i sprawdza, czy doszedł cały. Adres sprawdzany tuż przed i przy każdym znaku. */
  async function wpisz(karta, t, co, tekst) {
    if (!deps.trwa(karta)) throw new Error('prośba jest już zamknięta');
    const u = deps.adresKarty(karta);
    const pole = u && u.origin === t.adres ? await deps.uruchom(karta, S.USTAW(co)) : null;
    if (!pole || pole.adres !== t.adres) throw new Error('inny adres');
    try {
      await deps.klawiszami(karta, tekst, S.PILNUJ(co, t.adres));
      const jest = await deps.uruchom(karta, S.WARTOSC(co)).catch(() => null);
      // Kod: strona mogła sama wysłać formularz po ostatniej cyfrze, więc brak pola jest dobry.
      if (jest !== null && jest !== undefined && jest.replace(co === 'kod' ? /[\s-]/g : /$^/g, '') !== tekst && co !== 'login') throw new Error('pole ma inną treść');
    } catch (e) {
      // Kod po ostatniej cyfrze potrafi od razu przenieść na następną stronę: to nie błąd.
      const po = await ogladaj(karta).catch(() => null);
      if (co === 'kod' && (!po || po.dokument !== t.dokument || !po.kod)) return;
      await deps.uruchom(karta, S.WYCZYSC(t.wPolach)).catch(() => {});
      throw e;
    }
  }

  async function prowadz(karta, t, o, dane) {
    try {
      if (dane.kod) {
        await wpisz(karta, t, 'kod', dane.kod);
        await czekaj(400); // strona często sama wysyła pełny kod
        const po = await ogladaj(karta).catch(() => null);
        if (po && po.kod && po.dokument === t.dokument && po.wpisane && !deps.laduje(karta)) await wyslij(karta, t);
        return;
      }
      if (o.login) await wpisz(karta, t, 'login', dane.login);
      if (!o.haslo) {
        if (o.zagadka) {
          t.zagadka = true;
          return;
        }
        await wyslij(karta, t);
        if (!(await czekajNaPoleHasla(karta, t))) return;
      }
      await wpisz(karta, t, 'haslo', dane.haslo);
      t.hasloWpisane = true;
      const po = await ogladaj(karta).catch(() => null);
      if (po) Object.assign(t, { dokument: po.dokument, sciezka: po.sciezka });
      // Zagadkę rozwiązuje człowiek w obrazie strony; pola są już wypełnione.
      if (po?.zagadka) t.zagadka = true;
      else await wyslij(karta, t);
    } catch {
      t.niewpisane = true; // stan karty pokaże te same pola jeszcze raz
    } finally {
      dane.haslo = '';
      dane.kod = '';
      if (!t.wyslano || t.hasloWpisane) t.wyslano = teraz();
      t.wTrakcie = false;
      oddajKarte(karta).catch(() => {}); // człowiek mógł w międzyczasie anulować
    }
  }

  async function wyslij(karta, t) {
    t.wyslano = teraz();
    await deps.zatwierdz(karta);
  }

  /** Logowanie w dwóch krokach: hasło czeka na swoje pole, ale tylko na tej samej stronie, którą człowiek widział. */
  async function czekajNaPoleHasla(karta, t) {
    const koniec = teraz() + CZASY.drugiKrokMs;
    const start = teraz();
    while (teraz() < koniec && deps.trwa(karta)) {
      await czekaj(CZASY.coIleMs);
      if (deps.http(karta) || deps.okienko(karta)) return false;
      if (deps.laduje(karta)) continue;
      const o = await ogladaj(karta).catch(() => null);
      if (!o) continue;
      if (o.haslo) {
        if (o.adres !== t.adres) return false;
        await czekaj(300); // pole często wjeżdża z ruchem
        return true;
      }
      if (o.kod || o.potwierdz || o.nowe || (o.zle && teraz() - start > 800)) return false;
      if (o.zagadka && !o.login) return false;
      if (o.login && teraz() - start > CZASY.reakcjaMs) return false;
    }
    return false;
  }

  /** Czemu Kamil nie może teraz czytać tej karty (w polach może stać hasło człowieka). Null: może. */
  function blokada(karta) {
    return proby.get(karta)?.chroni ? 'człowiek właśnie się tu loguje i w polach może być jego hasło, więc tej karty nie czytaj ani nie rób jej zrzutu' : null;
  }

  /** Po końcu prośby: czyści to, co zostało w polach, i dopiero wtedy oddaje kartę Kamilowi. */
  async function oddajKarte(karta) {
    const t = proby.get(karta);
    if (!t || deps.trwa(karta) || t.wTrakcie) return;
    if (!deps.adresKarty(karta)) {
      proby.delete(karta);
      return;
    }
    if (!t.wPolach.length || (await deps.uruchom(karta, S.WYCZYSC(t.wPolach)).catch(() => false))) proby.delete(karta);
  }

  return { stan, zaloguj, przenies, blokada, oddajKarte, tajne, zamknieta: (karta) => proby.delete(karta) };
}

module.exports = { utworz, ocen, skrypty, CZASY };
