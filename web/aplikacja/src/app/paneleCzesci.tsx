/* Części wspólne panelu (Panele.tsx) i karty klienta (KartaKlienta.tsx). */
import { useState, type FormEvent } from 'react';
import type { KafelekPanelu } from '../onboarding/apiAi';
import { ArrowUp } from '../ui/ikony';
import { T } from '../i18n';
import { glownaKolumna, kolumnaTytulu, tabela } from './paneleDane';
import { useSzerokosc } from './WykresPanelu';

const t = T.panele;
const WIERSZY = 10;

/** Pole na dole ekranu: zdanie idzie od razu do Kamila. */
export function PoleProsby({ podpowiedz, etykieta, onWyslij }: { podpowiedz: string; etykieta: string; onWyslij: (tekst: string) => void }) {
  const [tekst, setTekst] = useState('');
  const wyslij = (e: FormEvent) => {
    e.preventDefault();
    if (tekst.trim()) onWyslij(tekst.trim());
  };
  return (
    <form className="kpn-zmiana" onSubmit={wyslij}>
      <div>
        <input value={tekst} onChange={(e) => setTekst(e.target.value)} placeholder={podpowiedz} aria-label={etykieta} enterKeyHint="send" />
        <button type="submit" className="ka-csend" disabled={!tekst.trim()} aria-label={t.wyslijZmiane}>
          <ArrowUp size={18} />
        </button>
      </div>
    </form>
  );
}

/** Tabela na szerokim ekranie, spis na wąskim. */
export function TabelaPanelu({ nazwa, dane, jednostka }: { nazwa: string; dane: NonNullable<Extract<KafelekPanelu, { rodzaj: 'tabela' }>['dane']>; jednostka: string }) {
  const [ref, szer] = useSzerokosc<HTMLDivElement>();
  const [wszystkie, setWszystkie] = useState(false);
  const { kolumny, wiersze, suma } = tabela(dane, jednostka);
  if (!wiersze.length) return <p className="kpn-pusto">{t.pustaTabela}</p>;
  const dluga = wiersze.length > WIERSZY + 2;
  const pokazane = wszystkie || !dluga ? wiersze : wiersze.slice(0, WIERSZY);
  const poza = dane.razem - wiersze.length; // tych serwer nie przysłał
  const waska = szer > 0 && kolumny.length > 2 && szer < Math.max(440, kolumny.length * 96);
  const glowna = glownaKolumna(kolumny);
  const tytul = kolumnaTytulu(kolumny, dane.kolumny.map((x) => x.typ), wiersze);
  const obok = (nr: number, v: string) => nr !== tytul && nr !== glowna && !!v;
  // Data ani numer faktury nie łamią się w pół, zawija się nazwa z pierwszej kolumny i dłuższy tekst.
  const krotkie = kolumny.map((_, nr) => nr > 0 && wiersze.every((w) => w[nr].length <= 16));
  const klasa = (nr: number) => (kolumny[nr].liczbowa ? 'is-liczba' : krotkie[nr] ? 'is-krotka' : undefined);
  return (
    <div ref={ref} className="kpn-tabela">
      {waska ? (
        <ul className="kpn-spis">
          {glowna > 0 && (
            <li className="is-naglowek" aria-hidden="true">
              <span>{kolumny[tytul].nazwa}</span>
              <b>{kolumny[glowna].nazwa}</b>
            </li>
          )}
          {pokazane.map((w, i) => (
            <li key={i}>
              <span>{w[tytul]}</span>
              {glowna > 0 && (
                <b>
                  <span className="ka-sr">{kolumny[glowna].nazwa} </span>
                  {w[glowna]}
                </b>
              )}
              <small>
                {w.map((v, nr) => (obok(nr, v) ? <span key={nr}>{kolumny[nr].liczbowa || /^[\d.,\s]+$/.test(v) ? `${kolumny[nr].nazwa.toLowerCase()} ${v}` : v}</span> : null))}
              </small>
            </li>
          ))}
          {suma && (
            <li className="is-suma">
              <span>{suma[0] || t.razem}</span>
              {glowna > 0 && <b>{suma[glowna]}</b>}
              <small>{suma.map((v, nr) => (nr > 0 && nr !== glowna && v ? <span key={nr}>{`${kolumny[nr].nazwa.toLowerCase()} ${v}`}</span> : null))}</small>
            </li>
          )}
        </ul>
      ) : (
        <table>
          <caption className="ka-sr">{nazwa}</caption>
          <thead>
            <tr>
              {kolumny.map((x, nr) => (
                <th key={x.nazwa} scope="col" className={klasa(nr)}>
                  {x.nazwa}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pokazane.map((w, i) => (
              <tr key={i}>
                {w.map((v, nr) => (
                  <td key={nr} className={klasa(nr)}>
                    {v}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
          {suma && (
            <tfoot>
              <tr>
                {suma.map((v, nr) => (
                  <td key={nr} className={klasa(nr)}>
                    {v}
                  </td>
                ))}
              </tr>
            </tfoot>
          )}
        </table>
      )}
      {dluga && (
        <button type="button" className="kpn-link" onClick={() => setWszystkie(!wszystkie)}>
          {wszystkie ? t.mniej : t.pokazWszystkie(wiersze.length)}
        </button>
      )}
      {(wszystkie || !dluga) && (poza > 0 || dane.wiecej) && <p className="kpn-pusto">{poza > 0 ? t.reszta(poza, !!dane.wiecej) : t.resztaBezLiczby}</p>}
    </div>
  );
}
