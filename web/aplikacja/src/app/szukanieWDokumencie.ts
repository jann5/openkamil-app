/*
 * „Znajdź” w podglądzie Worda, Excela i prezentacji. Dokument stoi w zamkniętej ramce bez skryptów, więc okno nie może nic
 * w nim zaznaczyć po otwarciu. Znaczniki wstawiamy do treści, zanim trafi do ramki, a do kolejnego miejsca prowadzi
 * zwykła kotwica w adresie (#ka-3). Plik na dysku się nie zmienia.
 */
import { blokiTekstu, tekstDoSzukania, trafienia, type Odcinek } from './szukaneWRozmowie.ts';

/** Które to trafienie w swojej karcie arkusza. Dokument bez kart ma jedną. */
export type MiejsceWDokumencie = { karta: number; ktore: number };

const WYGLAD =
  '<style>mark{color:#1a1a1a;background:#ffe9a8;scroll-margin:25vh 48px}mark:target{background:#ffb12e}[data-ka]{scroll-margin:25vh 48px}</style>';

export const kotwica = (ktore: number) => `#ka-${ktore}`;

/** Kawałki tekstu z trafieniem: [który kawałek, od, do]. Słowo bywa rozcięte, bo część liter jest pogrubiona. */
export function kawalkiTrafienia(dlugosci: number[], [od, za]: Odcinek): [ktory: number, od: number, za: number][] {
  const out: [number, number, number][] = [];
  let przed = 0;
  dlugosci.forEach((d, i) => {
    const a = Math.max(od, przed);
    const b = Math.min(za, przed + d);
    if (a < b) out.push([i, a - przed, b - przed]);
    przed += d;
  });
  return out;
}

export function szukaczDokumentu(karty: { html: string }[]) {
  const strony: Document[] = [];
  const teksty: string[][] = [];
  const strona = (i: number) => (strony[i] ??= new DOMParser().parseFromString(karty[i].html, 'text/html'));
  const tekst = (i: number) => (teksty[i] ??= blokiTekstu(strona(i).body).map((b) => b.tekst));
  return {
    /** Czy w dokumencie jest w ogóle tekst. Prezentacja z samych zdjęć go nie ma. */
    maTekst: () => karty.some((_, i) => tekst(i).some((t) => t.trim())),
    znajdz: (q: string): MiejsceWDokumencie[] => karty.flatMap((_, karta) => trafienia(tekst(karta), q).map((_t, ktore) => ({ karta, ktore }))),
    /** Karta z zaznaczonymi miejscami. `tylko`: sama kotwica bez koloru, żeby po zamknięciu paska zostać w tym samym miejscu. */
    html(karta: number, q: string, tylko?: number): string {
      const dok = strona(karta).cloneNode(true) as Document;
      const bloki = blokiTekstu(dok.body);
      const wBlokach = trafienia(tekst(karta), tekstDoSzukania(q));
      let razem = '';
      // Od końca: wstawienie znacznika nie przesuwa wcześniejszych trafień w tym samym bloku.
      for (let nr = wBlokach.length - 1; nr >= 0; nr--) {
        if (tylko !== undefined && nr !== tylko) continue;
        const { wpis, miejsce } = wBlokach[nr];
        const { czesci, dlugosci } = bloki[wpis];
        const kawalki = kawalkiTrafienia(dlugosci, miejsce);
        kawalki.forEach(([i, od, za], k) => {
          const t = czesci[i];
          if (za < t.length) t.splitText(za);
          const srodek = od ? t.splitText(od) : t;
          const m = dok.createElement(tylko === undefined ? 'mark' : 'span');
          if (!k) m.id = kotwica(nr).slice(1);
          m.dataset.ka = String(nr);
          srodek.replaceWith(m);
          m.append(srodek);
        });
        if (kawalki.length > 1 && tylko === undefined) razem += `:root:has(${kotwica(nr)}:target) mark[data-ka="${nr}"]{background:#ffb12e}`;
      }
      // Bez <!doctype>, tak jak z serwera: szerokości z Szybkiego podglądu działają tylko w dawnym trybie strony.
      return dok.documentElement.outerHTML + WYGLAD + (razem && `<style>${razem}</style>`);
    },
  };
}
