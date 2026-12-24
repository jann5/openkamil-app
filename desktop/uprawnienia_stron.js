// Uprawnienia stron w przeglądarce Kamila (schowek, mikrofon, kamera, położenie…).
// Nic nie jest odrzucane po cichu: to, co nie wychodzi poza komputer (zapis do schowka, pełny ekran, ciasteczka
// osadzonej strony), działa od razu; mikrofon, kamera, odczyt schowka i położenie czekają na „Pozwól” człowieka
// w pasku okna; reszta jest zablokowana, ale Kamil dostaje notatkę z powodem i drogą dalej.
'use strict';

const fs = require('node:fs');
const { t: napisy } = require('./teksty-aplikacji');

// Działa bez pytania: nie zdradza niczego o człowieku i nie wychodzi poza komputer.
const BEZ_PYTANIA = new Set([
  'clipboard-sanitized-write',
  'storage-access',
  'top-level-storage-access',
  'fullscreen',
  'pointerLock',
  'keyboardLock',
  'mediaKeySystem',
  'speaker-selection',
]);
// Czeka na człowieka (pasek okna): strona dostałaby głos, obraz, schowek albo położenie człowieka.
const PYTAJ = new Set(['media', 'clipboard-read', 'geolocation']);
const CZEKA_MS = 5 * 60 * 1000;
const NOTATEK = 20;
const ZAPAMIETANYCH = 200;

function strona(adres) {
  try {
    const u = new URL(adres);
    return u.protocol === 'https:' || u.protocol === 'http:' ? u.origin : '';
  } catch {
    return '';
  }
}

/** Co strona chce dostać, w dopełniaczu („mikrofonu i kamery”), plus klucze do zapamiętania zgody. */
function opis(uprawnienie, szczegoly = {}) {
  if (uprawnienie === 'media') {
    const typy = new Set(szczegoly.mediaTypes || []);
    const co = [];
    if (typy.has('audio') || !typy.size) co.push('mikrofonu');
    if (typy.has('video') || !typy.size) co.push('kamery');
    return { co: co.join(' i '), klucze: [...(typy.size ? typy : ['audio', 'video'])].map((t) => `media:${t}`) };
  }
  const NAZWY = {
    'clipboard-read': 'schowka (odczyt tego, co skopiowano na komputerze)',
    geolocation: 'położenia komputera',
    notifications: 'powiadomień systemowych',
    'display-capture': 'nagrywania ekranu',
    midi: 'urządzeń MIDI',
    midiSysex: 'urządzeń MIDI',
    'idle-detection': 'informacji, czy człowiek jest przy komputerze',
    fileSystem: 'plików na dysku',
    'window-management': 'układu okien i ekranów',
    openExternal: 'innej aplikacji na komputerze',
  };
  return { co: NAZWY[uprawnienie] || `uprawnienia „${uprawnienie}”`, klucze: [uprawnienie] };
}

/** To samo co `co`, ale dla człowieka, w języku aplikacji (pytamy tylko o uprawnienia z PYTAJ). */
function dlaCzlowieka(klucze) {
  const T = napisy().przegladarka.prosby;
  if (klucze.includes('geolocation')) return T.polozenie;
  if (klucze.includes('clipboard-read')) return T.schowek;
  if (klucze.length > 1) return T.mikrofonIKamera;
  return klucze[0] === 'media:video' ? T.kamera : T.mikrofon;
}

// Czemu reszta jest zablokowana i co Kamil może zrobić zamiast tego.
const ZAMIAST = {
  notifications: 'powiadomień nikt by nie zobaczył (okno pracuje w tle); sprawdzaj stronę odczytem',
  'display-capture': 'strona nagrałaby cały pulpit człowieka bez jego wiedzy; zrób zrzut strony (przegladarka_zrzut)',
  fileSystem: 'pliki dołączasz przez przegladarka_dolacz_plik, a pobierasz przez przegladarka_pobierz',
};

/**
 * `prosba({ karta, rodzaj, tytul, opis, przyciski, wybierz })` pokazuje pasek z przyciskami i zwraca jego id,
 * `koniecProsby(id)` go chowa. `dostepSystemu(typ)` (Mac): pyta system o mikrofon/kamerę i zwraca Promise<boolean>.
 * `moznaMedia(typ)`: aplikacja ma w Info.plist opis użycia (bez niego macOS zamknąłby aplikację).
 */
function utworz({ prosba, koniecProsby, plikZgod = '', dostepSystemu = null, moznaMedia = () => true, zegary = true }) {
  const notatki = [];
  const czekajace = new Map(); // id prośby -> { karta, strona, co, odpowiedzi: [fn], zegar }
  let zawsze = {}; // strona -> [klucze]
  try {
    if (plikZgod) zawsze = JSON.parse(fs.readFileSync(plikZgod, 'utf8')) || {};
  } catch {
    zawsze = {};
  }
  const zapisz = () => {
    if (!plikZgod) return;
    const strony = Object.keys(zawsze);
    if (strony.length > ZAPAMIETANYCH) for (const s of strony.slice(0, strony.length - ZAPAMIETANYCH)) delete zawsze[s];
    try {
      fs.writeFileSync(plikZgod, JSON.stringify(zawsze), { mode: 0o600 });
    } catch {
      /* brak zapisu: zgoda działa do zamknięcia aplikacji */
    }
  };
  const notuj = (n) => {
    notatki.push(n);
    if (notatki.length > NOTATEK) notatki.shift();
  };
  const zapamietane = (s, klucze) => klucze.every((k) => (zawsze[s] || []).includes(k));

  async function dajSystemowi(szczegoly) {
    if (!dostepSystemu) return true;
    for (const typ of szczegoly.mediaTypes || []) {
      const t = typ === 'video' ? 'camera' : 'microphone';
      if (!(await dostepSystemu(t))) return false;
    }
    return true;
  }

  /** Wywołanie z setPermissionRequestHandler sesji. `odpowiedz(bool)` dokładnie raz. */
  function obsluz(karta, adresStrony, uprawnienie, szczegoly, odpowiedz) {
    szczegoly = szczegoly || {};
    if (BEZ_PYTANIA.has(uprawnienie)) return odpowiedz(true);
    const s = strona(szczegoly.requestingUrl || adresStrony);
    const host = s ? new URL(s).hostname : '';
    const { co, klucze } = opis(uprawnienie, szczegoly);
    if (!PYTAJ.has(uprawnienie) || !s) {
      notuj({ karta, strona: host, co, stan: 'zablokowane', zamiast: ZAMIAST[uprawnienie] || '' });
      return odpowiedz(false);
    }
    if (uprawnienie === 'media') {
      const brak = (szczegoly.mediaTypes || []).find((t) => !moznaMedia(t === 'video' ? 'camera' : 'microphone'));
      if (brak) {
        notuj({ karta, strona: host, co, stan: 'brak_w_aplikacji' });
        return odpowiedz(false);
      }
    }
    if (zapamietane(s, klucze)) {
      if (uprawnienie !== 'media') return odpowiedz(true);
      return void dajSystemowi(szczegoly).then(odpowiedz, () => odpowiedz(false));
    }
    // Ta sama prośba tej strony już wisi w pasku: dokładamy się do niej, bez drugiego paska.
    for (const c of czekajace.values()) {
      if (c.karta === karta && c.strona === s && c.co === co) {
        c.odpowiedzi.push(odpowiedz);
        return undefined;
      }
    }
    const c = { karta, strona: s, co, odpowiedzi: [odpowiedz], zegar: null };
    const zakoncz = (id, decyzja) => {
      if (!czekajace.has(id)) return;
      czekajace.delete(id);
      if (c.zegar) clearTimeout(c.zegar);
      koniecProsby(id);
      const daj = (tak) => c.odpowiedzi.splice(0).forEach((f) => f(tak));
      if (decyzja === 'nie') {
        notuj({ karta, strona: host, co, stan: 'odmowa' });
        return daj(false);
      }
      if (decyzja === 'czas') {
        notuj({ karta, strona: host, co, stan: 'brak_decyzji' });
        return daj(false);
      }
      if (decyzja === 'zawsze') {
        const razem = [...new Set([...(zawsze[s] || []), ...klucze])];
        delete zawsze[s]; // świeży wpis na koniec: przy limicie najstarsze wypadają pierwsze
        zawsze[s] = razem;
        zapisz();
      }
      const systemu = uprawnienie === 'media' ? dajSystemowi(szczegoly) : Promise.resolve(true);
      systemu.then(
        (tak) => {
          notuj({ karta, strona: host, co, stan: tak ? 'pozwolono' : 'system_odmowil' });
          daj(tak);
        },
        () => daj(false),
      );
    };
    const T = napisy().przegladarka.prosby;
    const id = prosba({
      karta,
      rodzaj: 'uprawnienie',
      tytul: T.dostep(host, dlaCzlowieka(klucze)),
      opis: T.dostepOpis,
      przyciski: [
        { id: 'raz', etykieta: T.pozwol, glowny: true },
        { id: 'zawsze', etykieta: T.zawsze },
        { id: 'nie', etykieta: T.nie },
      ],
      wybierz: (wybor) => zakoncz(id, wybor),
    });
    czekajace.set(id, c);
    if (zegary) {
      c.zegar = setTimeout(() => zakoncz(id, 'czas'), CZEKA_MS);
      c.zegar.unref?.();
    }
    notuj({ karta, strona: host, co, stan: 'czeka' });
    return id;
  }

  return {
    obsluz,
    /** Notatki dla Kamila od ostatniego razu (zabiera je). */
    notatki: () => notatki.splice(0),
    czekajace: (karta) => [...czekajace.values()].filter((c) => !karta || c.karta === karta).map((c) => ({ co: c.co })),
    /** Karta zamknięta: jej prośby znikają z paska, strona dostaje „nie”. */
    zamknietaKarta(karta) {
      for (const [id, c] of czekajace) {
        if (c.karta !== karta) continue;
        czekajace.delete(id);
        if (c.zegar) clearTimeout(c.zegar);
        koniecProsby(id);
        c.odpowiedzi.splice(0).forEach((f) => f(false));
      }
    },
  };
}

module.exports = { utworz, opis, BEZ_PYTANIA, PYTAJ, CZEKA_MS };
