/*
 * Wykres na panelu: linia, słupki albo paski poziome. Rysowany w prawdziwej szerokości kafelka, więc podpisy na telefonie
 * mają ten sam rozmiar co na komputerze. Palec, myszka i strzałki pokazują wartości; czytnik ekranu ma tabelę.
 */
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react';
import type { KafelekPanelu } from '../onboarding/apiAi';
import { T } from '../i18n';
import { liczba, miejsc, podpisy, podpisyOsi, podzialka } from './paneleDane';

const t = T.panele;
type Dane = NonNullable<Extract<KafelekPanelu, { rodzaj: 'wykres' }>['dane']>;

/** Szerokość elementu na bieżąco: od niej zależą podpisy osi i układ tabeli. */
export function useSzerokosc<E extends HTMLElement>() {
  const ref = useRef<E>(null);
  const [szer, setSzer] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    setSzer(el.clientWidth);
    const o = new ResizeObserver(() => setSzer(el.clientWidth));
    o.observe(el);
    return () => o.disconnect();
  }, []);
  return [ref, szer] as const;
}

/** Druga z dwóch serii to zwykle poprzedni okres: zostaje w tle, szara. */
const kolor = (nr: number, ile: number) => (ile === 2 && nr === 1 ? 'var(--kpn-tlo)' : `var(--kpn-${nr + 1})`);

function Legenda({ nazwy }: { nazwy: string[] }) {
  return (
    <ul className="kpn-legenda">
      {nazwy.map((n, i) => (
        <li key={n}>
          <i style={{ background: kolor(i, nazwy.length) }} aria-hidden="true" />
          {n}
        </li>
      ))}
    </ul>
  );
}

const TabelaDlaCzytnika = ({ nazwa, opisy, dane, wartosc }: { nazwa: string; opisy: string[]; dane: Dane; wartosc: (v: number | null) => string }) => (
  <table className="ka-sr">
    <caption>{nazwa}</caption>
    <thead>
      <tr>
        <td />
        {dane.serie.map((s) => (
          <th key={s.nazwa} scope="col">
            {s.nazwa}
          </th>
        ))}
      </tr>
    </thead>
    <tbody>
      {opisy.map((x, i) => (
        <tr key={i}>
          <th scope="row">{x}</th>
          {dane.serie.map((s) => (
            <td key={s.nazwa}>{wartosc(s.y[i])}</td>
          ))}
        </tr>
      ))}
    </tbody>
  </table>
);

export function WykresPanelu({ nazwa, dane, rodzaj, jednostka }: { nazwa: string; dane: Dane; rodzaj: 'linia' | 'slupki' | 'paski'; jednostka: string }) {
  const opisy = useMemo(() => podpisy(dane.x), [dane]);
  const wszystkie = dane.serie.flatMap((s) => s.y).filter((v) => v !== null);
  const ile = miejsc(wszystkie, jednostka);
  const wartosc = (v: number | null | undefined) => liczba(v, ile, jednostka);
  if (!dane.x.length || !wszystkie.length) return <p className="kpn-pusto">{t.pustyOkres}</p>;
  return (
    <>
      {dane.serie.length > 1 && <Legenda nazwy={dane.serie.map((s) => s.nazwa)} />}
      {rodzaj === 'paski' ? (
        <Paski opisy={opisy} dane={dane} wartosc={wartosc} />
      ) : (
        <>
          <Os nazwa={nazwa} opisy={opisy} dane={dane} slupki={rodzaj === 'slupki'} wartosc={wartosc} />
          <TabelaDlaCzytnika nazwa={nazwa} opisy={opisy} dane={dane} wartosc={wartosc} />
        </>
      )}
    </>
  );
}

const PASKOW = 12;

function Paski({ opisy, dane, wartosc }: { opisy: string[]; dane: Dane; wartosc: (v: number | null) => string }) {
  const [wszystkie, setWszystkie] = useState(false);
  const { serie } = dane;
  const gora = Math.max(...serie.flatMap((s) => s.y.map((v) => Math.abs(v ?? 0)))) || 1;
  const pokazane = wszystkie || opisy.length <= PASKOW + 2 ? opisy : opisy.slice(0, PASKOW);
  // Mała liczba ma zawsze widoczną kreskę, zero nie ma żadnej.
  const styl = (v: number | null, nr: number) => ({ width: `${(Math.max(0, v ?? 0) / gora) * 100}%`, background: kolor(nr, serie.length), ...((v ?? 0) <= 0 && { minWidth: 0 }) });
  return (
    <>
      <ul className="kpn-paski">
        {pokazane.map((x, i) => (
          <li key={i}>
            <span>{x}</span>
            {serie.length === 1 ? (
              <>
                <b>{wartosc(serie[0].y[i])}</b>
                <i style={styl(serie[0].y[i], 0)} aria-hidden="true" />
              </>
            ) : (
              serie.map((s, nr) => (
                <span key={s.nazwa} className="kpn-pasek">
                  <span className="ka-sr">{s.nazwa}</span>
                  <i style={styl(s.y[i], nr)} aria-hidden="true" />
                  <small>{wartosc(s.y[i])}</small>
                </span>
              ))
            )}
          </li>
        ))}
      </ul>
      {opisy.length > PASKOW + 2 && (
        <button type="button" className="kpn-link" onClick={() => setWszystkie(!wszystkie)}>
          {wszystkie ? t.mniej : t.pokazWszystkie(opisy.length)}
        </button>
      )}
    </>
  );
}

const WYS = 236;
const GORA = 10;
const DOL = 26;
const ZNAK = 6.6; // przybliżona szerokość znaku podpisu 12 px

function slupek(x: number, w: number, y0: number, y1: number): string {
  const r = Math.min(4, w / 2, Math.abs(y1 - y0));
  const k = y1 < y0 ? r : -r;
  return `M${x} ${y0}V${y1 + k}Q${x} ${y1} ${x + r} ${y1}H${x + w - r}Q${x + w} ${y1} ${x + w} ${y1 + k}V${y0}Z`;
}

function Os({ nazwa, opisy, dane, slupki, wartosc }: { nazwa: string; opisy: string[]; dane: Dane; slupki: boolean; wartosc: (v: number | null) => string }) {
  const [ref, szer] = useSzerokosc<HTMLDivElement>();
  const [wybrany, setWybrany] = useState<number | null>(null);
  const { serie } = dane;
  const n = opisy.length;

  const wartosci = serie.flatMap((s) => s.y).filter((v) => v !== null);
  const os = podzialka(Math.min(...wartosci), Math.max(...wartosci), wartosci.every(Number.isInteger));
  const napisy = podpisyOsi(os);
  const lewy = Math.max(...napisy.map((s) => s.length)) * ZNAK + 10;
  const pole = Math.max(40, szer - lewy - 8);
  const krok = slupki ? pole / n : pole / Math.max(1, n - 1);
  const x = (i: number) => lewy + (slupki ? krok * (i + 0.5) : n > 1 ? krok * i : pole / 2);
  const [dol, gora] = [os[0], os[os.length - 1]];
  const y = (v: number) => GORA + (WYS - GORA - DOL) * (1 - (v - dol) / (gora - dol));
  const co = Math.max(1, Math.ceil((Math.max(...opisy.map((s) => Math.min(s.length, 16))) * ZNAK + 14) / krok));

  const zPozycji = (e: PointerEvent<HTMLDivElement>) => {
    const px = e.clientX - e.currentTarget.getBoundingClientRect().left - lewy;
    setWybrany(Math.min(n - 1, Math.max(0, slupki ? Math.floor(px / krok) : Math.round(px / krok))));
  };
  const klawisz = (e: KeyboardEvent) => {
    const nowy = { ArrowLeft: (wybrany ?? n) - 1, ArrowRight: (wybrany ?? -1) + 1, Home: 0, End: n - 1 }[e.key];
    if (e.key === 'Escape') setWybrany(null);
    if (nowy === undefined) return;
    e.preventDefault();
    setWybrany(Math.min(n - 1, Math.max(0, nowy)));
  };

  const linia = (nr: number): ReactNode => {
    const kawalki: [number, number][][] = [[]];
    serie[nr].y.forEach((v, i) => (v === null ? kawalki.push([]) : kawalki.at(-1)!.push([x(i), y(v)])));
    const pelne = kawalki.filter((k) => k.length);
    const barwa = kolor(nr, serie.length);
    const sciezka = (k: [number, number][]) => 'M' + k.map(([a, b]) => `${a.toFixed(1)} ${b.toFixed(1)}`).join('L');
    const koniec = pelne.at(-1)?.at(-1);
    return (
      <g key={nr}>
        {nr === 0 && serie.length <= 2 && pelne.map((k, i) => k.length > 1 && <path key={i} d={`${sciezka(k)}L${k.at(-1)![0]} ${y(0)}L${k[0][0]} ${y(0)}Z`} fill={barwa} opacity={0.08} />)}
        {pelne.map((k, i) => (k.length > 1 ? <path key={i} d={sciezka(k)} fill="none" stroke={barwa} strokeWidth={nr === 0 ? 2.5 : 2} strokeLinejoin="round" strokeLinecap="round" /> : <circle key={i} cx={k[0][0]} cy={k[0][1]} r={3} fill={barwa} />))}
        {koniec && <circle cx={koniec[0]} cy={koniec[1]} r={5} fill={barwa} className="kpn-punkt" />}
      </g>
    );
  };
  const m = serie.length;
  const grubosc = Math.min(32, Math.max(1, (krok * 0.72 - 2 * (m - 1)) / m));
  const srodek = wybrany === null ? 0 : x(wybrany);

  return (
    <div
      ref={ref}
      className="kpn-os"
      style={{ height: WYS }}
      tabIndex={0}
      role="group"
      aria-label={t.wykresOpis(nazwa, opisy[0], opisy[n - 1])}
      onPointerMove={zPozycji}
      onPointerDown={zPozycji}
      onPointerLeave={(e) => e.pointerType === 'mouse' && setWybrany(null)}
      onBlur={() => setWybrany(null)}
      onKeyDown={klawisz}
    >
      {szer > 0 && (
        <svg width={szer} height={WYS} aria-hidden="true">
          {os.map((v, i) => (
            <g key={v}>
              <line x1={lewy} x2={szer} y1={y(v)} y2={y(v)} className={v === 0 ? 'is-zero' : undefined} />
              <text x={lewy - 10} y={y(v) + 4} textAnchor="end">
                {napisy[i]}
              </text>
            </g>
          ))}
          {opisy.map((s, i) => {
            if (i % co) return null;
            const napis = s.length > 16 ? `${s.slice(0, 15)}…` : s;
            const pol = (napis.length * ZNAK) / 2;
            return (
              <text key={i} x={Math.min(Math.max(x(i), lewy + pol - 4), szer - pol)} y={WYS - 6} textAnchor="middle">
                {napis}
              </text>
            );
          })}
          {wybrany !== null && !slupki && <line x1={srodek} x2={srodek} y1={GORA} y2={WYS - DOL} className="is-celownik" />}
          {slupki
            ? serie.map((s, nr) =>
                s.y.map((v, i) => (v ? <path key={`${nr}.${i}`} d={slupek(x(i) - (m * grubosc + (m - 1) * 2) / 2 + nr * (grubosc + 2), grubosc, y(0), y(v))} fill={kolor(nr, m)} opacity={wybrany === null || wybrany === i ? 1 : 0.45} /> : null)),
              )
            : serie.map((_, nr) => linia(m - 1 - nr)) /* pierwsza seria na wierzchu */}
          {wybrany !== null && !slupki && serie.map((s, nr) => s.y[wybrany] !== null && <circle key={nr} cx={srodek} cy={y(s.y[wybrany]!)} r={5} fill={kolor(nr, m)} className="kpn-punkt" />)}
        </svg>
      )}
      <div className="kpn-dymek" role="status" hidden={wybrany === null} style={srodek > szer / 2 ? { right: szer - srodek + 12 } : { left: srodek + 12 }}>
        {wybrany !== null && (
          <>
            <span>{opisy[wybrany]}</span>
            {serie.map((s, nr) => (
              <span key={s.nazwa} className="kpn-dymek-w">
                {m > 1 && <i style={{ background: kolor(nr, m) }} aria-hidden="true" />}
                {m > 1 && <span>{s.nazwa}</span>}
                <b>{wartosc(s.y[wybrany])}</b>
              </span>
            ))}
          </>
        )}
      </div>
    </div>
  );
}
