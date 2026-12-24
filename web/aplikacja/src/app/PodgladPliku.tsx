/*
 * Podgląd pliku w oknie: kliknięty plik od razu widać, bez pobierania i szukania programu. Serwer (podglad_okna.py) mówi,
 * co pokazać: strony PDF-a i zdjęcia jako obrazy, Word, Excel i prezentację jako gotową stronę, zwykły tekst jako tekst.
 * Gdy pliku nie da się pokazać, okno mówi dlaczego i co dalej, a „Otwórz”, „Pobierz” i „Pokaż w folderze” są zawsze pod ręką.
 * Na stronach PDF-a da się zaznaczać i kopiować, bo na obrazie leży ich niewidoczny tekst (TekstNaStronie.tsx).
 * „Znajdź” (lupa albo ⌘F) działa w każdym rodzaju: w PDF-ie szuka serwer, w dokumencie i w tekście samo okno.
 */
import { useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ClipboardEvent, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { ArrowUp, ChatsCircle, CircleNotch, DownloadSimple, FolderOpen, MagnifyingGlass, X, Zewnetrzny } from '../ui/ikony';
import { TekstKamila } from '../ui/TekstKamila';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { apiAi, type PodgladPlikuApi } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { Kontekst } from './kontekst';
import { IkonaRodzaju, rozmiar } from './Pliki';
import { ZapytajOFragment } from './ZapytajOFragment';
import { naTekst, zZakresu } from './doSchowka';
import { useCzystaKopia } from './KopiujOdpowiedz';
import { otworzZnajdz, useZnajdzPoza, Znajdz } from './Znajdz';
import { kotwica, szukaczDokumentu, type MiejsceWDokumencie } from './szukanieWDokumencie';
import { TekstNaStronie, useZaznaczanieStron } from './TekstNaStronie';
import { skrot } from '../ui/klawiatura';
import { T } from '../i18n';
import './podglad-pliku.css';

const P = T.pliki.podglad;
const Z = T.znajdz;
/** Dłuższy tekst z formatowaniem pokazujemy surowo, żeby okno się nie zacięło. */
const MAX_FORMATOWANY = 60_000;

/** Zdanie pod paskiem „Znajdź” z drogą dalej: Kamil dostaje plik i to, czego szukano. */
type Dopisek = (zdanie: string, co: string) => ReactNode;

export type PlikDoPodgladu = { klucz: string; nazwa: string; rozmiar: number };

export function PodgladPliku({ p, onZlecenie, onClose }: { p: PlikDoPodgladu; onZlecenie?: () => void; onClose: () => void }) {
  const okno = useOkno(onClose);
  const dajPlik = useContext(Kontekst)?.dajPlik;
  const tekst = useRef<HTMLDivElement>(null);
  useCzystaKopia(tekst);
  const tytul = useId();
  const [dane, setDane] = useState<PodgladPlikuApi | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [uwaga, setUwaga] = useState<string | null>(null);
  const [proba, setProba] = useState(0);
  useEffect(() => {
    let aktualne = true;
    setDane(null);
    setBlad(null);
    apiAi.podgladPliku(p.klucz).then(
      (d) => aktualne && setDane(d),
      (e: unknown) => aktualne && setBlad(trescBledu(e)),
    );
    return () => {
      aktualne = false;
    };
  }, [p.klucz, proba]);
  const otworz = () => {
    setUwaga(null);
    apiAi.otworzPlik(p.klucz).then(
      (w) => !w.ok && setUwaga(P.brakProgramu),
      (e: unknown) => setUwaga(trescBledu(e)),
    );
  };
  const wFolderze = () => {
    setUwaga(null);
    apiAi.pokazPlik(p.klucz).catch((e: unknown) => setUwaga(trescBledu(e)));
  };
  const przepisz = (nr: number) => {
    dajPlik?.(p, P.zdaniePrzepisz(nr, p.nazwa));
    onClose();
  };
  const dopisek: Dopisek = (zdanie, co) => (
    <div className="ka-znajdz-dalej">
      <p>{zdanie}</p>
      {dajPlik && (
        <button
          type="button"
          className="ka-pill is-ghost is-sm"
          onClick={() => {
            dajPlik(p, Z.zdanie(co, p.nazwa));
            onClose();
          }}
        >
          {Z.zapytaj}
        </button>
      )}
    </div>
  );
  // Okno otwiera się też z wiadomości i z odpowiedzi, więc rysujemy je poza nimi: inaczej bierze ich czcionkę i tło.
  return createPortal(
    <div className="ka-modal" {...tloZamyka(onClose)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg pp" role="dialog" aria-modal="true" aria-labelledby={tytul}>
        <header className="pp-glowa">
          <IkonaRodzaju nazwa={p.nazwa} size={24} />
          <div className="pp-nazwa">
            <h2 id={tytul} title={p.nazwa}>
              {p.nazwa}
            </h2>
            <p>{dane?.rodzaj === 'strony' && dane.stron > 1 ? P.stronIRozmiar(dane.stron, rozmiar(p.rozmiar)) : rozmiar(p.rozmiar)}</p>
          </div>
          <div className="pp-akcje">
            {dajPlik && (
              <button
                type="button"
                className="ka-pill is-ghost is-sm"
                onClick={() => {
                  dajPlik(p);
                  onClose();
                }}
              >
                <ArrowUp size={16} /> {T.pliki.dajKamilowi}
              </button>
            )}
            {onZlecenie && (
              <button type="button" className="ka-pill is-ghost is-sm" onClick={onZlecenie}>
                <ChatsCircle size={16} /> {P.doZlecenia}
              </button>
            )}
            <button type="button" className="ka-pill is-ghost is-sm" onClick={wFolderze}>
              <FolderOpen size={16} /> {T.pliki.pokazWFolderze}
            </button>
            <a className="ka-pill is-ghost is-sm" href={apiAi.adresPobrania(p.klucz)} download={p.nazwa}>
              <DownloadSimple size={16} /> {T.pliki.pobierz}
            </a>
            {dane?.otwiera && (
              <button type="button" className="ka-pill is-sm" onClick={otworz} title={P.otworzOpis}>
                <Zewnetrzny size={16} /> {T.wspolne.otworz}
              </button>
            )}
          </div>
          {dane && dane.rodzaj !== 'brak' && (
            <button type="button" className="ka-ib" onClick={otworzZnajdz} aria-label={Z.lupaPliku(skrot('F'))} title={Z.lupaPliku(skrot('F'))}>
              <MagnifyingGlass size={18} />
            </button>
          )}
          <button type="button" className="ka-ib" onClick={onClose} aria-label={P.zamknij}>
            <X size={18} />
          </button>
        </header>
        {uwaga && (
          <p className="pp-uwaga" role="alert">
            {uwaga}
          </p>
        )}
        <Tresc p={p} dane={dane} blad={blad} onPonow={() => setProba((n) => n + 1)} tekst={tekst} dopisek={dopisek} onPrzepisz={dajPlik && przepisz} />
        {dajPlik && (
          <ZapytajOFragment
            obszar={tekst}
            onZapytaj={(cytat) => {
              dajPlik(p, T.fragment.zdaniePliku(cytat, p.nazwa));
              onClose();
            }}
          />
        )}
      </div>
    </div>,
    document.querySelector('.ka') ?? document.body,
  );
}

type TrescProps = {
  p: PlikDoPodgladu;
  dane: PodgladPlikuApi | null;
  blad: string | null;
  onPonow: () => void;
  tekst: RefObject<HTMLDivElement | null>;
  dopisek: Dopisek;
  /** Kamil dostaje prośbę o tekst ze strony, która jest obrazem. */
  onPrzepisz?: (nr: number) => void;
};

function Tresc({ p, dane, blad, onPonow, tekst, dopisek, onPrzepisz }: TrescProps) {
  if (blad)
    return (
      <div className="pp-srodek" role="alert">
        <p>{blad}</p>
        <button type="button" className="ka-pill is-ghost" onClick={onPonow}>
          {T.wspolne.sprobujPonownie}
        </button>
      </div>
    );
  if (!dane)
    return (
      <div className="pp-srodek" role="status">
        <CircleNotch size={20} className="ka-spin" />
        <p>{P.wczytuje}</p>
      </div>
    );
  if (dane.rodzaj === 'strony') return <Strony p={p} dane={dane} okno={tekst} dopisek={dopisek} onPrzepisz={onPrzepisz} />;
  if (dane.rodzaj === 'dokument') return <Dokument p={p} karty={dane.karty} dopisek={dopisek} />;
  if (dane.rodzaj === 'tekst')
    return (
      <>
        <Znajdz okno={tekst} obszar={tekst} etykieta={Z.wPliku} znak="pp-znalezione" dopisek={(co) => dane.uciety && dopisek(Z.poczatek, co)} />
        <div ref={tekst} className="pp-tekst" tabIndex={0} role="region" aria-label={p.nazwa}>
          {/\.md$/i.test(p.nazwa) && dane.tekst.length <= MAX_FORMATOWANY ? (
            <div className="ka-md">
              <TekstKamila tekst={dane.tekst} />
            </div>
          ) : (
            <pre>{dane.tekst || P.pusty}</pre>
          )}
          {dane.uciety && <p className="pp-dalej">{P.uciety}</p>}
        </div>
      </>
    );
  return <Brak powod={dane.powod ?? 'nieznany'} otwiera={dane.otwiera} />;
}

function Brak({ powod, otwiera }: { powod: NonNullable<PodgladPlikuApi['powod']>; otwiera: boolean }) {
  return (
    <div className="pp-srodek">
      <b>{P.powody[powod]}</b>
      <p>{!otwiera ? P.dalejFolder : powod === 'nie_da_sie' ? P.dalejZepsuty : P.dalejOtworz}</p>
    </div>
  );
}

/** Ze strony PDF-a sam tekst z wierszami i kolumnami: wklejony do Excela trafia do osobnych komórek. */
function kopiujZeStrony(e: ClipboardEvent) {
  const s = document.getSelection();
  if (!s?.rangeCount || s.isCollapsed) return;
  const tekst = naTekst(zZakresu(s.getRangeAt(0)));
  if (!tekst) return;
  e.preventDefault();
  e.clipboardData.setData('text/plain', tekst);
}

/** Strony PDF-a pod sobą, wczytywane dopiero przy przewijaniu. Miejsce na stronę jest od razu, więc pasek przewijania nie skacze. */
function Strony({ p, dane, okno, dopisek, onPrzepisz }: Pick<TrescProps, 'p' | 'dopisek' | 'onPrzepisz'> & { dane: PodgladPlikuApi; okno: TrescProps['tekst'] }) {
  const [zepsute, setZepsute] = useState<ReadonlySet<number>>(new Set());
  /** Strony z wczytanym obrazem i ich kształt: dopiero na nich kładziemy tekst. */
  const [ksztalty, setKsztalty] = useState<Readonly<Record<number, number>>>({});
  const [skan, setSkan] = useState<number | null>(null);
  useZaznaczanieStron(okno, setSkan);
  const szukaj = async (co: string) => {
    if (!dane.proporcje) return { miejsca: [], dopisek: dopisek(Z.skan, co) }; // zdjęcie
    try {
      const w = await apiAi.szukajWPliku(p.klucz, co);
      const uwaga = !w.bez_tekstu ? undefined : w.bez_tekstu >= dane.stron ? Z.skan : Z.czescSkan(w.bez_tekstu);
      return { miejsca: w.trafienia, wiecej: w.wiecej, dopisek: uwaga && dopisek(uwaga, co) };
    } catch {
      return { miejsca: [], dopisek: dopisek(Z.nieUdalo, co) };
    }
  };
  /** Szukanie zaczyna się od strony, którą widać. */
  const widoczna = () => {
    const gora = okno.current?.getBoundingClientRect().top ?? 0;
    const strony = [...(okno.current?.querySelectorAll<HTMLElement>('[data-strona]') ?? [])];
    return Number(strony.find((s) => s.getBoundingClientRect().bottom > gora + 40)?.dataset.strona ?? 1);
  };
  const z = useZnajdzPoza(okno, szukaj, (miejsca) => miejsca.findIndex((m) => m.strona >= widoczna()));
  const pokaz = useCallback(() => {
    const o = okno.current;
    const r = o?.querySelector('.pp-traf.is-to')?.getBoundingClientRect();
    const w = o?.getBoundingClientRect();
    if (!o || !r || !w) return;
    // Pasek z dopiskiem bywa wysoki: znalezione miejsce staje pod nim.
    const pasek = (o.parentElement?.querySelector('.ka-znajdz')?.getBoundingClientRect().bottom ?? w.top) - w.top;
    const nad = Math.max(w.height * 0.25, pasek + 16);
    if (r.top < w.top + pasek + 8 || r.bottom > w.bottom - 48) o.scrollTop += r.top - w.top - nad;
  }, [okno]);
  const teraz = z.otwarte ? z.miejsca[z.nr] : undefined;
  useEffect(pokaz, [pokaz, teraz]);
  const ramki = useMemo(() => {
    const m = new Map<number, { nr: number; ramka: [number, number, number, number] }[]>();
    if (z.otwarte) z.miejsca.forEach((t, nr) => m.set(t.strona, [...(m.get(t.strona) ?? []), ...t.ramki.map((ramka) => ({ nr, ramka }))]));
    return m;
  }, [z.otwarte, z.miejsca]);
  if (dane.stron === zepsute.size) return <Brak powod="nie_da_sie" otwiera={dane.otwiera} />;
  return (
    <>
      {z.pasek}
      {skan !== null && (
        <div className="pp-uwaga pp-skan" role="status">
          <p>{P.skanStrony}</p>
          {onPrzepisz && (
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => onPrzepisz(skan)}>
              {P.przepisz}
            </button>
          )}
        </div>
      )}
      <div ref={okno} className="pp-strony" tabIndex={0} role="region" aria-label={p.nazwa} onCopy={kopiujZeStrony}>
        {Array.from({ length: dane.stron }, (_, i) => i + 1).map((nr) => {
          if (zepsute.has(nr))
            return (
              <p key={nr} className="pp-dalej">
                {P.stronaZepsuta(nr)}
              </p>
            );
          const obraz = (
            <img
              key={nr}
              loading="lazy"
              className={dane.proporcje ? undefined : 'pp-zdjecie'}
              // Pierwsza strona wyznacza miejsce, a po wczytaniu liczy się prawdziwy kształt: w jednym pliku bywają strony pionowe i poziome.
              style={dane.proporcje ? { aspectRatio: `auto ${dane.proporcje}` } : undefined}
              src={apiAi.adresStrony(p.klucz, nr)}
              alt={dane.stron > 1 ? P.strona(nr, dane.stron) : p.nazwa}
              onLoad={(e) => {
                const { naturalWidth: s, naturalHeight: w } = e.currentTarget;
                if (dane.proporcje && w) setKsztalty((k) => ({ ...k, [nr]: s / w }));
                if (teraz?.strona === nr) pokaz();
              }}
              onError={() => setZepsute((zz) => new Set(zz).add(nr))}
            />
          );
          if (!dane.proporcje) return obraz;
          return (
            <div key={nr} className="pp-strona" data-strona={nr}>
              {obraz}
              {ksztalty[nr] && <TekstNaStronie klucz={p.klucz} nr={nr} ksztalt={ksztalty[nr]} />}
              {ramki.get(nr)?.map(({ nr: ktore, ramka: [x, y, s, w] }, i) => (
                <span
                  key={i}
                  className={`pp-traf${ktore === z.nr ? ' is-to' : ''}`}
                  style={{ left: `${x * 100}%`, top: `${y * 100}%`, width: `${s * 100}%`, height: `${w * 100}%` }}
                />
              ))}
            </div>
          );
        })}
      </div>
    </>
  );
}

function Dokument({ p, karty, dopisek }: { p: PlikDoPodgladu; karty: PodgladPlikuApi['karty']; dopisek: Dopisek }) {
  const [ktora, setKtora] = useState(0);
  const miejsce = useRef<HTMLDivElement>(null);
  const szukacz = useMemo(() => szukaczDokumentu(karty), [karty]);
  const z = useZnajdzPoza<MiejsceWDokumencie>(
    miejsce,
    async (co) => {
      const miejsca = szukacz.znajdz(co);
      // Urwany arkusz przeszukujemy tylko do miejsca, które widać, więc „nie ma” nie znaczy „nie ma w pliku”.
      const uwaga = karty.some((k) => k.urwana) ? Z.poczatek : miejsca.length || szukacz.maTekst() ? undefined : Z.skan;
      return { miejsca, dopisek: uwaga && dopisek(uwaga, co) };
    },
    (miejsca) => miejsca.findIndex((m) => m.karta >= ktora),
  );
  const tu = z.miejsca[z.nr];
  // Następne miejsce bywa w innym arkuszu: karta przełącza się sama.
  useEffect(() => {
    if (tu) setKtora(tu.karta);
  }, [tu]);
  const naTejKarcie = tu?.karta === ktora ? tu.ktore : undefined;
  const zaznaczone = z.miejsca.some((m) => m.karta === ktora);
  const kotwicaPoZamknieciu = z.otwarte ? undefined : naTejKarcie;
  const html = useMemo(() => {
    if (!zaznaczone || (!z.otwarte && kotwicaPoZamknieciu === undefined)) return karty[ktora]?.html ?? '';
    return szukacz.html(ktora, z.q, kotwicaPoZamknieciu);
  }, [karty, ktora, szukacz, zaznaczone, z.otwarte, z.q, kotwicaPoZamknieciu]);
  return (
    <>
      {karty.length > 1 && (
        <div className="pp-karty" role="group" aria-label={P.karty}>
          {karty.map((k, i) => (
            <button
              key={i}
              type="button"
              aria-pressed={i === ktora}
              onClick={() => {
                setKtora(i);
                const n = z.miejsca.findIndex((m) => m.karta === i);
                if (n >= 0) z.setNr(n);
              }}
            >
              {k.nazwa}
            </button>
          ))}
        </div>
      )}
      {z.pasek}
      <div ref={miejsce} className="pp-ramki">
        <Ramka html={html} miejsce={naTejKarcie === undefined ? '' : kotwica(naTejKarcie)} tytul={karty[ktora]?.nazwa || p.nazwa} />
      </div>
      {karty[ktora]?.urwana && <p className="pp-dalej">{P.uciety}</p>}
    </>
  );
}

/**
 * Dokument w zamkniętej ramce: bez skryptów i bez sieci (CSP z serwera). Adres blob, bo srcdoc zmienia układ takich stron.
 * Nowa treść wczytuje się pod spodem i dopiero gotowa zastępuje poprzednią, więc przy szukaniu okno nie miga.
 */
function Ramka({ html, miejsce, tytul }: { html: string; miejsce: string; tytul: string }) {
  const [ramki, setRamki] = useState<{ url: string; start: string }[]>([]);
  const ostatnia = useRef<HTMLIFrameElement>(null);
  const pokazane = useRef(miejsce);
  const teraz = useRef(miejsce);
  teraz.current = miejsce;
  useEffect(() => {
    const url = URL.createObjectURL(new Blob([html], { type: 'text/html;charset=utf-8' }));
    pokazane.current = teraz.current;
    setRamki((r) => [...r.slice(0, 1), { url, start: teraz.current }]);
    return () => URL.revokeObjectURL(url);
  }, [html]);
  useEffect(() => {
    if (pokazane.current === miejsce) return;
    pokazane.current = miejsce;
    const r = ramki.at(-1);
    // Sama zmiana kotwicy: dokument nie wczytuje się od nowa, a „Wstecz” w przeglądarce nie zbiera każdego kroku.
    if (r) ostatnia.current?.contentWindow?.location.replace(r.url + miejsce);
  }, [miejsce, ramki]);
  return ramki.map((r, i) => (
    <iframe
      key={r.url}
      ref={i === ramki.length - 1 ? ostatnia : undefined}
      className={`pp-ramka${i ? ' is-czeka' : ''}`}
      sandbox="allow-popups allow-popups-to-escape-sandbox"
      src={r.url + r.start}
      title={tytul}
      onLoad={() => setRamki((rr) => rr.slice(Math.max(0, rr.findIndex((x) => x.url === r.url))))}
    />
  ));
}
