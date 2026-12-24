'use strict';
// Pliki upuszczone na ikonę OpenKamil (Dock, pulpit) albo otwarte przez „Otwórz w programie”: trafiają do pola
// wiadomości, a człowiek dopisuje, co z nimi zrobić, i sam wysyła. Bez Electrona: main.js podaje tylko, jak pokazać okno.
// Zbieramy ścieżki, a treść czytamy dopiero, gdy ekran aplikacji po nią przyjdzie, więc nic nie ginie przed startem.

const fs = require('node:fs/promises');
const path = require('node:path');

/** Tyle treści naraz przechodzi do okna. Większe pliki okno wczyta samo, przez „Dodaj pliki”. */
const MAX_BAJTOW = 200 * 1024 * 1024;

/** Pliki systemu i ślady otwartych dokumentów, których człowiek w folderze nie widzi (tak samo w plikiDoPola.ts). */
const ukryty = (nazwa) => nazwa.startsWith('.') || nazwa.startsWith('~$') || /^(thumbs\.db|desktop\.ini)$/i.test(nazwa);

/** Pliki spod ścieżki, z folderów także to, co w środku. Kończy, gdy jest o jeden więcej niż `limit`. */
async function pliki(sciezka, zebrane, limit) {
  if (zebrane.length > limit) return;
  const s = await fs.stat(sciezka);
  if (s.isFile()) zebrane.push({ sciezka, rozmiar: s.size });
  if (!s.isDirectory()) return;
  // Dowiązań w folderze nie otwieramy: mogą prowadzić w kółko albo poza to, co człowiek upuścił.
  const wpisy = (await fs.readdir(sciezka, { withFileTypes: true })).filter((w) => !ukryty(w.name) && (w.isFile() || w.isDirectory()));
  wpisy.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  for (const w of wpisy) await pliki(path.join(sciezka, w.name), zebrane, limit);
}

/** `obudz`: pokazuje okno i mówi ekranowi, że są pliki do odebrania. Kilka plików naraz to jedno wołanie. */
function skrzynka({ obudz, poczekaj = (f) => setTimeout(f, 100), max = MAX_BAJTOW }) {
  let sciezki = []; // ścieżki, a od „Kawałka ekranu” gotowa treść: { nazwa, dane }
  let wlaczona = false;
  let umowione = false;
  const powiedz = () => {
    if (!wlaczona || umowione || !sciezki.length) return;
    umowione = true;
    poczekaj(() => {
      umowione = false;
      if (sciezki.length) obudz();
    });
  };
  return {
    dodaj(nowe) {
      sciezki = [...new Set([...sciezki, ...nowe])];
      powiedz();
    },
    /** Aplikacja wstała: okno można już pokazać. */
    wlacz() {
      wlaczona = true;
      powiedz();
    },
    /**
     * Oddaje ekranowi zebrane pliki i zapomina o nich: { pliki: [{ nazwa, dane }], nieWeszly: [nazwa], pusto }.
     * Plików jest najwyżej `limit` + 1: ten jeden mówi, że nie wszystkie się zmieszczą.
     */
    async odbierz(limit) {
      const moje = sciezki;
      sciezki = [];
      const wynik = { pliki: [], nieWeszly: [], pusto: false };
      const zebrane = [];
      for (const s of moje) {
        if (typeof s !== 'string') zebrane.push({ sciezka: s.nazwa, rozmiar: s.dane.length, gotowe: s.dane });
        else await pliki(s, zebrane, limit).catch(() => wynik.nieWeszly.push(path.basename(s)));
      }
      let razem = 0;
      for (const { sciezka, rozmiar, gotowe } of zebrane.slice(0, limit + 1)) {
        const nazwa = path.basename(sciezka);
        try {
          if (razem + rozmiar > max) throw new Error('za duży');
          const dane = gotowe ?? (await fs.readFile(sciezka));
          razem += dane.length;
          wynik.pliki.push({ nazwa, dane });
        } catch {
          wynik.nieWeszly.push(nazwa);
        }
      }
      wynik.pusto = moje.length > 0 && !wynik.pliki.length && !wynik.nieWeszly.length;
      return wynik;
    },
  };
}

/** Windows: plik upuszczony na skrót przychodzi jako argument programu. Pierwszy argument to sam program. */
const plikiZArgumentow = (argv) => argv.slice(1).filter((a) => path.isAbsolute(a));

module.exports = { skrzynka, plikiZArgumentow };
