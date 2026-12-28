// Pobieranie plików w przeglądarce Kamila. Pobranie to nie skutek na zewnątrz (nic nie wychodzi z komputera), więc
// rusza od razu, także gdy nikt nie siedzi przy oknie: plik trafia do Pobrane/Kamil (bezpieczna, niepowtarzalna nazwa).
// Limity: 4 pobrania naraz, 30 na minutę, 2 GB na plik, 5 minut bez postępu = przerwane. Kamil dostaje krótkie
// notatki („zapisano …”, „przerwano: powód”), a pobranie na jego prośbę (przegladarka_pobierz) idzie prosto do zlecenia.
'use strict';

const fs = require('node:fs');
const path = require('node:path');

const NAJWIECEJ_NARAZ = 4;
const NAJWIEKSZY = 2 * 1024 ** 3;
const ZASTOJ_MS = 5 * 60 * 1000;
const WZNOWIEN = 3; // tyle razy próbujemy dokończyć plik po zerwanym połączeniu
const NA_MINUTE = 30; // strona, która zapisuje plik za plikiem, nie zapcha dysku
const MINUTA_MS = 60 * 1000;
const NOTATEK = 20;
const CZESC = '.czesc'; // plik w trakcie pobierania

/** Nazwa pliku bez ścieżek, znaków sterujących i znaków zakazanych w systemach plików; najwyżej 120 znaków. */
function bezpiecznaNazwa(nazwa) {
  let n = String(nazwa || '')
    .normalize('NFC')
    .replace(/[\u0000-\u001f\u007f<>:"/\\|?*‎‏‪-‮⁦-⁩]/g, '_')
    .replace(/^[\s.]+|[\s.]+$/g, '');
  if (/^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$/i.test(n)) n = `_${n}`;
  if (!n) n = 'plik';
  if (n.endsWith(CZESC)) n = `${n}_`;
  if (n.length > 120) {
    const ext = path.extname(n).slice(0, 16);
    n = n.slice(0, 120 - ext.length) + ext;
  }
  return n;
}

/** Ścieżka w `katalog`, której jeszcze nie ma: „raport.pdf”, potem „raport (1).pdf”… */
function wolnaSciezka(katalog, nazwa, istnieje = fs.existsSync) {
  const ext = path.extname(nazwa);
  const baza = nazwa.slice(0, nazwa.length - ext.length);
  for (let i = 0; i < 1000; i += 1) {
    const p = path.join(katalog, i ? `${baza} (${i})${ext}` : nazwa);
    if (!istnieje(p) && !istnieje(p + CZESC)) return p;
  }
  throw new Error('za dużo plików o tej nazwie');
}

function rozmiarTekst(b) {
  if (!(b > 0)) return '';
  if (b < 1024 * 1024) return `${Math.max(1, Math.round(b / 1024))} KB`;
  if (b < 1024 ** 3) return `${(b / 1024 ** 2).toFixed(1).replace('.', ',')} MB`;
  return `${(b / 1024 ** 3).toFixed(1).replace('.', ',')} GB`;
}

function zrodlo(adres) {
  try {
    const u = new URL(adres);
    return u.protocol === 'https:' || u.protocol === 'http:' ? u.origin : '';
  } catch {
    return '';
  }
}

/** Rozszerzenie z typu pliku, gdy strona nie podała nazwy (np. faktura z `blob:` bez nazwy). */
const ROZSZERZENIA = {
  'application/pdf': '.pdf',
  'text/csv': '.csv',
  'text/plain': '.txt',
  'text/html': '.html',
  'application/json': '.json',
  'application/zip': '.zip',
  'application/xml': '.xml',
  'text/xml': '.xml',
  'image/png': '.png',
  'image/jpeg': '.jpg',
  'image/gif': '.gif',
  'image/webp': '.webp',
  'image/avif': '.avif',
  'image/svg+xml': '.svg',
  'audio/wav': '.wav',
  'audio/wave': '.wav',
  'audio/x-wav': '.wav',
  'audio/vnd.wave': '.wav',
  'audio/mpeg': '.mp3',
  'audio/mp3': '.mp3',
  'audio/mp4': '.m4a',
  'audio/x-m4a': '.m4a',
  'audio/aac': '.aac',
  'audio/ogg': '.ogg',
  'audio/opus': '.opus',
  'audio/flac': '.flac',
  'audio/webm': '.webm',
  'video/webm': '.webm',
  'video/mp4': '.mp4',
  'video/quicktime': '.mov',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': '.xlsx',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document': '.docx',
  'application/vnd.ms-excel': '.xls',
  'application/msword': '.doc',
};

function zRozszerzeniem(nazwa, typ) {
  if (path.extname(nazwa)) return nazwa;
  const ext = ROZSZERZENIA[String(typ || '').split(';')[0].trim().toLowerCase()];
  return ext ? bezpiecznaNazwa(nazwa + ext) : nazwa;
}

/**
 * Menedżer pobrań. `przyjmij(item, karta, adresStrony, zamowienie?)` wołamy z zdarzenia „will-download” sesji
 * przeglądarki Kamila. Pobranie to nie skutek na zewnątrz, więc rusza od razu, bez pytania człowieka.
 * `zamowienie` (przegladarka_pobierz): { cel, maks, gotowe(wynik) }: plik idzie prosto do `cel` (plik zlecenia Kamila).
 */
function utworz({ katalog, teraz = Date.now, zegary = true, wznowPoMs = 2000 }) {
  const pobrania = new Map(); // id -> d
  const notatki = [];
  const ostatnie = []; // czasy startu pobrań (limit na minutę)
  let licznik = 0;

  const notuj = (d, stan, extra = {}) => {
    notatki.push({ karta: d.karta, nazwa: d.nazwa, strona: d.host, stan, ...extra });
    if (notatki.length > NOTATEK) notatki.shift();
  };
  const pracujace = () => [...pobrania.values()].filter((d) => d.stan === 'pobiera');

  function przerwij(d, powod) {
    if (d.stan === 'koniec') return;
    d.powod = powod;
    d.stan = 'przerywa';
    d.item.cancel(); // „done” z „cancelled” posprząta plik
  }

  /** Zerwane połączenie: Electron sam nie wznawia i nie kończy takiego pobrania, więc robimy to my. */
  function zerwane(d) {
    if (d.stan !== 'pobiera' || d.wznawia) return;
    d.wznowien = (d.wznowien || 0) + 1;
    if (d.wznowien > WZNOWIEN || !d.item.canResume()) {
      return przerwij(d, 'pobieranie się nie udało (strona przerwała albo zerwało się połączenie)');
    }
    d.wznawia = true;
    setTimeout(() => {
      d.wznawia = false;
      if (d.stan === 'pobiera') d.item.resume();
    }, wznowPoMs);
  }

  function przyjmij(item, karta, adresStrony, zamowienie = null) {
    const id = `d${++licznik}`;
    const z = zrodlo(adresStrony) || zrodlo(item.getURL());
    const host = z ? new URL(z).hostname : '';
    const nazwa0 = zRozszerzeniem(bezpiecznaNazwa(item.getFilename()), item.getMimeType?.());
    const d = { id, karta, nazwa: nazwa0, host, item, stan: 'pobiera', postep: teraz(), odebrano: 0 };
    const calosc = item.getTotalBytes();
    const limit = Math.min(NAJWIEKSZY, zamowienie?.maks > 0 ? zamowienie.maks : NAJWIEKSZY);
    const limitTekst = rozmiarTekst(limit);
    const t = teraz();
    while (ostatnie.length && t - ostatnie[0] > MINUTA_MS) ostatnie.shift();
    let cel;
    try {
      if (calosc > limit) throw new Error(`plik jest większy niż ${limitTekst}`);
      if (pracujace().length >= NAJWIECEJ_NARAZ) {
        throw new Error(`pobierają się już ${NAJWIECEJ_NARAZ} pliki; poczekaj, aż któryś się skończy, i spróbuj jeszcze raz`);
      }
      if (ostatnie.length >= NA_MINUTE) {
        throw new Error(`ta strona chciała zapisać ponad ${NA_MINUTE} plików w minutę; poczekaj chwilę i pobierz potrzebny plik jeszcze raz`);
      }
      if (zamowienie) cel = zamowienie.cel;
      else {
        fs.mkdirSync(katalog, { recursive: true });
        cel = wolnaSciezka(katalog, nazwa0);
      }
    } catch (e) {
      item.cancel();
      const powod = String(e?.message || e);
      if (zamowienie) zamowienie.gotowe({ stan: 'odrzucono', nazwa: nazwa0, powod });
      else notuj(d, 'odrzucono', { powod });
      return id;
    }
    ostatnie.push(t);
    pobrania.set(id, d);
    if (!zamowienie) d.nazwa = path.basename(cel);
    const czesc = zamowienie ? cel : cel + CZESC;
    item.setSavePath(czesc);
    item.on('updated', (_e, stan) => {
      const r = item.getReceivedBytes();
      if (r > limit) return przerwij(d, `plik jest większy niż ${limitTekst}`);
      if (stan === 'interrupted') return zerwane(d);
      if (r !== d.odebrano) {
        d.odebrano = r;
        d.postep = teraz();
      }
    });
    item.once('done', (_e, stan) => {
      const bylo = d.stan;
      d.stan = 'koniec';
      pobrania.delete(id);
      const rozmiar = rozmiarTekst(item.getReceivedBytes());
      if (stan === 'completed' && bylo === 'pobiera') {
        if (zamowienie) return zamowienie.gotowe({ stan: 'zapisano', nazwa: d.nazwa, typ: item.getMimeType?.() || '', rozmiar });
        try {
          fs.renameSync(czesc, cel);
          return notuj(d, 'zapisano', { plik: cel, rozmiar });
        } catch (e) {
          return notuj(d, 'przerwano', { powod: `nie udało się zapisać pliku: ${e?.message || e}` });
        }
      }
      fs.rm(czesc, { force: true }, () => {});
      const powod = d.powod || 'pobieranie się nie udało (strona przerwała albo zerwało się połączenie)';
      if (zamowienie) return zamowienie.gotowe({ stan: 'przerwano', nazwa: d.nazwa, powod });
      notuj(d, 'przerwano', { powod });
    });
    if (item.isPaused()) item.resume();
    if (zamowienie) zamowienie.przerwij = (powod) => przerwij(d, powod);
    return id;
  }

  /** Strona chciała coś wydrukować: zamiast drukarki zapisujemy PDF w Pobrane/Kamil (Kamil dostaje notatkę). */
  function zapiszWydruk(karta, adresStrony, tytul, dane) {
    const z = zrodlo(adresStrony);
    const d = { karta, host: z ? new URL(z).hostname : '', nazwa: '' };
    try {
      fs.mkdirSync(katalog, { recursive: true });
      const cel = wolnaSciezka(katalog, zRozszerzeniem(bezpiecznaNazwa(`${tytul || 'wydruk'}.pdf`), 'application/pdf'));
      d.nazwa = path.basename(cel);
      fs.writeFileSync(cel, dane);
      notuj(d, 'wydruk', { plik: cel, rozmiar: rozmiarTekst(dane.length) });
      return cel;
    } catch (e) {
      notuj(d, 'przerwano', { powod: `nie udało się zapisać wydruku jako PDF: ${e?.message || e}` });
      return null;
    }
  }

  // Pobranie bez postępu przez 5 minut przerywamy (zawieszony serwer nie trzyma miejsca w kolejce).
  const pilnuj = () => {
    for (const d of pracujace()) if (teraz() - d.postep > ZASTOJ_MS) przerwij(d, 'brak postępu przez 5 minut');
  };
  if (zegary) setInterval(pilnuj, 30000).unref?.();

  return {
    przyjmij,
    zapiszWydruk,
    pilnuj,
    /** Notatki dla Kamila od ostatniego razu (zabiera je). */
    notatki: () => notatki.splice(0),
    trwajace: (karta) =>
      pracujace()
        .filter((d) => !karta || d.karta === karta)
        .map((d) => ({ nazwa: d.nazwa, strona: d.host, odebrano: rozmiarTekst(d.odebrano) })),
  };
}

module.exports = { utworz, bezpiecznaNazwa, wolnaSciezka, rozmiarTekst, zRozszerzeniem, NAJWIECEJ_NARAZ, NAJWIEKSZY, NA_MINUTE };
