/*
 * Odpowiedź Kamila w aplikacji: prosty Markdown (pogrubienie, kursywa, kod, linki, listy, tabele, nagłówki) bez HTML-a z zewnątrz.
 * Model pisze „**Temat:** …”, a człowiek ma zobaczyć pogrubienie, nie gwiazdki. Wszystko składamy z elementów Reacta,
 * więc tekst od modelu nigdy nie trafia do strony jako HTML.
 */
import { useState, type ReactNode } from 'react';
import { bezZnacznikow } from '../app/drobiazgi';
import { T } from '../i18n';
import { bloki, type Blok } from './bloki';

const WSTAWKI = /(\*\*[^*\n]+?\*\*|__[^_\n]+?__|`[^`\n]+`|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"]|(?<![\w*])\*[^*\s][^*\n]*?\*(?![\w*]))/g;

/** Jedna linijka: pogrubienie, kursywa, `kod`, [link](adres) i gołe adresy. */
export function wLinii(tekst: string, klucz = ''): ReactNode[] {
  const wynik: ReactNode[] = [];
  let ostatni = 0;
  let i = 0;
  for (const m of tekst.matchAll(WSTAWKI)) {
    const t = m[0];
    const start = m.index ?? 0;
    if (start > ostatni) wynik.push(tekst.slice(ostatni, start));
    const k = `${klucz}-${i++}`;
    if (t.startsWith('**') || t.startsWith('__')) wynik.push(<strong key={k}>{wLinii(t.slice(2, -2), k)}</strong>);
    else if (t.startsWith('`')) wynik.push(<code key={k}>{t.slice(1, -1)}</code>);
    else if (t.startsWith('[')) {
      const [, etykieta, adres] = t.match(/^\[([^\]]+)\]\((.+)\)$/) ?? [];
      wynik.push(
        <a key={k} href={adres} target="_blank" rel="noopener noreferrer">
          {etykieta}
        </a>,
      );
    } else if (t.startsWith('http')) {
      wynik.push(
        <a key={k} href={t} target="_blank" rel="noopener noreferrer">
          {t}
        </a>,
      );
    } else wynik.push(<em key={k}>{t.slice(1, -1)}</em>);
    ostatni = start + t.length;
  }
  if (ostatni < tekst.length) wynik.push(tekst.slice(ostatni));
  return wynik;
}

/** Bloki z bloki.ts. Pojedyncze końce linii w akapicie zostają (white-space: pre-wrap w .ka-md p). */
function Bloki({ lista, klucz }: { lista: Blok[]; klucz: string }) {
  return (
    <>
      {lista.map((b, i) => {
        const k = `${klucz}${i}`;
        if (b.typ === 'naglowek') return <h3 key={k}>{wLinii(b.tekst, k)}</h3>;
        if (b.typ === 'linia') return <hr key={k} />;
        if (b.typ === 'kod')
          return (
            <pre key={k} tabIndex={0}>
              <code>{b.tekst}</code>
            </pre>
          );
        if (b.typ === 'lista') {
          const punkty = b.punkty.map((p, j) => (
            <li key={j}>
              <Bloki lista={p} klucz={`${k}-${j}-`} />
            </li>
          ));
          return b.od === null ? <ul key={k}>{punkty}</ul> : <ol key={k} start={b.od}>{punkty}</ol>;
        }
        if (b.typ === 'tabela') {
          const strona = (n: number) => (b.doPrawej[n] ? 'is-liczba' : undefined);
          return (
            <div key={k} className="ka-md-tabela" tabIndex={0} role="group" aria-label={T.ui.tabela}>
              <table>
                <thead>
                  <tr>
                    {b.naglowki.map((n, j) => (
                      <th key={j} scope="col" className={strona(j)}>
                        {wLinii(n, `${k}-n${j}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {b.wiersze.map((w, n) => (
                    <tr key={n}>
                      {w.map((c, j) => (
                        <td key={j} className={strona(j) ?? (c.length <= 12 ? 'is-krotka' : undefined)}>
                          {wLinii(c, `${k}-${n}-${j}`)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }
        return <p key={k}>{wLinii(b.tekst, k)}</p>;
      })}
    </>
  );
}

export function TekstKamila({ tekst }: { tekst: string }) {
  return <Bloki lista={bloki(tekst)} klucz="b" />;
}

/** „Kopiuj” pod odpowiedzią: kopiuje czysty tekst bez gwiazdek, np. szkic maila do wklejenia w poczcie. */
export function KopiujTekst({ tekst }: { tekst: string }) {
  const [stan, setStan] = useState<'' | 'ok' | 'blad'>('');
  const kopiuj = () => {
    const gotowe = () => {
      setStan('ok');
      window.setTimeout(() => setStan(''), 2000);
    };
    if (!navigator.clipboard) return setStan('blad');
    navigator.clipboard.writeText(bezZnacznikow(tekst)).then(gotowe, () => setStan('blad'));
  };
  return (
    <div className="ka-md-akcje">
      <button type="button" className="ka-pill is-ghost is-sm" onClick={kopiuj}>
        {stan === 'ok' ? T.wspolne.skopiowano : T.wspolne.kopiuj}
      </button>
      {stan === 'blad' && <span role="alert">{T.ui.nieSkopiowano}</span>}
    </div>
  );
}
