/*
 * „Listy” (sekcja Wiedza): tabele, które Kamil prowadzi na stałe (reklamacje, zapisy, sprzęt). Spis list, a po
 * kliknięciu tabela: szukanie, kolejność po nagłówku, Excel, dodanie i poprawka wiersza. Każdą zmianę cofa dymek.
 * Zmiany Kamila i innych osób pojawiają się same, gdy okno jest na wierzchu i nikt nic nie wypełnia.
 */
import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from 'react';
import { apiAi, type KolumnaListy, type ListaApi, type SpisList, type WierszeListy, type WierszListy, type ZmianaListy } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { useTuUstawiasz } from '../onboarding/powrotKomputera';
import { pilotAktywny } from '../onboarding/telefon';
import { CaretRight, CaretUp, CircleNotch, DownloadSimple, MagnifyingGlass, NotePencil, Plus, Tabela, Wstecz, X } from '../ui/ikony';
import { LOKALIZACJA, T } from '../i18n';
import { UstGrupa, UstStrona, UstWiersz } from './czesci';
import { MenuElementu } from './MenuElementu';
import { menuListy, menuWiersza } from './menuElementow';
import { pobierz, zIkonami } from './ikonyMenu';
import { doPola, poNaglowku, pokazPole, zmienione, type Kolejnosc } from './listaDane';
import { useSwieze } from './swieze';
import { naZywo, type UstCtx } from './Ustawienia';
import { kiedy, UsunNaZawsze, Wczytuje } from './WiedzaKamila';
import './listy.css';

const t = T.listy;
const NA_STRONIE = 100;

type Wspolne = { toast: UstCtx['toast']; zacznij: UstCtx['zacznij'] };

export function Listy({ tytul, opis, lista, ...c }: Wspolne & { tytul: string; opis: string; lista?: number | null }) {
  const [otwarta, setOtwarta] = useState<number | null>(lista ?? null); // `lista`: otwarta od razu, z odnośnika w innej sekcji
  const [zNowym, setZNowym] = useState(false); // „Dodaj wiersz” w menu na spisie
  const [wersja, setWersja] = useState(0); // po „Cofnij” usunięcia listy spis wczytuje się od nowa
  const tu = useTuUstawiasz();
  if (!naZywo() || (pilotAktywny() && !tu))
    return (
      <UstStrona tytul={tytul} opis={opis}>
        <p className="kl-info">{tu === null ? T.wspolne.wczytuje : pilotAktywny() ? t.naKomputerze : t.tylkoWAplikacji}</p>
      </UstStrona>
    );
  if (otwarta !== null) return <Otwarta key={otwarta} id={otwarta} zNowym={zNowym} onWroc={() => setOtwarta(null)} onPrzywrocona={() => setWersja((n) => n + 1)} {...c} />;
  return (
    <UstStrona key="spis" tytul={tytul} opis={opis}>
      <Spis
        key={wersja}
        onOtworz={(id, nowy = false) => {
          setZNowym(nowy);
          setOtwarta(id);
        }}
        {...c}
      />
    </UstStrona>
  );
}

/** Excel z listy: w aplikacji zwykły adres, w panelu serwera plik przychodzi zaszyfrowanym połączeniem. */
async function pobierzExcel(id: number, w: Parameters<typeof apiAi.excelListy>[1]) {
  if (!pilotAktywny()) return pobierz(apiAi.adresExcelaListy(id, w));
  const p = await apiAi.excelListy(id, w);
  const bajty = Uint8Array.from(atob(p.base64), (z) => z.charCodeAt(0));
  const adres = URL.createObjectURL(new Blob([bajty], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' }));
  pobierz(adres, p.nazwa);
  setTimeout(() => URL.revokeObjectURL(adres), 60_000);
}

const Blad = ({ children }: { children: ReactNode }) => (
  <p role="alert" className="kw-blad">
    {children}
  </p>
);

const pobierzSpis = (): Promise<SpisList> => apiAi.listy();
const opisListy = (l: ListaApi) => [t.wierszy(l.wierszy), l.zakres === 'osoba' ? t.tylkoTy : t.zespol, t.zmieniono(kiedy(l.zmieniono))].join(' · ');

function Spis({ onOtworz, toast, zacznij }: Wspolne & { onOtworz: (id: number, nowy?: boolean) => void }) {
  const { dane, blad, odswiez } = useSwieze(pobierzSpis, t.nieWczytano);
  const [bladPrzywracania, setBladPrzywracania] = useState<string | null>(null);
  const wToku = useRef(false);
  const przywroc = async (l: ListaApi) => {
    if (wToku.current) return;
    wToku.current = true;
    try {
      await apiAi.przywrocListe(l.id);
      setBladPrzywracania(null);
      toast(t.przywrocona(l.nazwa));
      await odswiez();
    } catch (e) {
      setBladPrzywracania(trescBledu(e, t.nieZapisano));
    } finally {
      wToku.current = false;
    }
  };
  const usun = async (l: ListaApi) => {
    try {
      await usunZCofnij(l.id, l.nazwa, toast, () => void odswiez());
      setBladPrzywracania(null);
      await odswiez();
    } catch (e) {
      toast(trescBledu(e, t.nieZapisano));
    }
  };
  if (!dane) return <Wczytuje blad={blad} co={t.co} onPonow={odswiez} />;
  const zaloz = (
    <button type="button" className={`ka-pill is-sm${dane.listy.length ? ' is-ghost' : ''}`} onClick={() => zacznij({ tekst: t.zalozTekst })}>
      <Plus size={14} /> {t.zaloz}
    </button>
  );
  return (
    <div className="kw">
      {blad && <Blad>{blad}</Blad>}
      {dane.listy.length ? (
        <UstGrupa akcja={zaloz}>
          {dane.listy.map((l) => (
            <UstWiersz
              key={l.id}
              ikona={<Tabela size={18} />}
              nazwa={l.nazwa}
              opis={
                <>
                  {l.dopisek}
                  <span className="ku-meta">{opisListy(l)}</span>
                </>
              }
              onClick={() => onOtworz(l.id)}
              menu={
                <MenuElementu
                  etykieta={T.aplikacja.menuZlecenia.wiecej(l.nazwa)}
                  pozycje={() =>
                    zIkonami(
                      menuListy({
                        otworz: () => onOtworz(l.id),
                        dodaj: () => onOtworz(l.id, true),
                        przypomnij: () => zacznij({ tekst: T.menuElementow.lista.przypomnijListe(l.nazwa) }),
                        excel: l.wierszy > 0 && (() => void pobierzExcel(l.id, { szukaj: '' }).catch((e) => toast(trescBledu(e, t.nieWczytano)))),
                        usun: () => void usun(l),
                      }),
                    )
                  }
                />
              }
            >
              <CaretRight size={16} />
            </UstWiersz>
          ))}
        </UstGrupa>
      ) : (
        <div className="ku-pusto">
          <b>{t.pusto}</b>
          <p>{t.pustoOpis}</p>
          {zaloz}
        </div>
      )}
      <p className="kl-info">{t.zRozmow}</p>
      {dane.usuniete.length > 0 && (
        <UstGrupa tytul={t.usuniete} opis={t.usunieteOpis(dane.dni_cofania)}>
          {bladPrzywracania && <Blad>{bladPrzywracania}</Blad>}
          {dane.usuniete.map((l) => (
            <UstWiersz key={l.id} ikona={<Tabela size={18} />} nazwa={l.nazwa} opis={t.wierszy(l.wierszy)}>
              <button type="button" className="ka-pill is-ghost is-sm" aria-label={t.przywrocCo(l.nazwa)} onClick={() => void przywroc(l)}>
                {t.przywroc}
              </button>
            </UstWiersz>
          ))}
        </UstGrupa>
      )}
    </div>
  );
}

const dzien = (s: string) => new Date(s).toLocaleDateString(LOKALIZACJA, { day: 'numeric', month: 'short', year: 'numeric' });

/** Lista idzie do usuniętych, a „Cofnij” oddaje ją od razu. */
async function usunZCofnij(id: number, nazwa: string, toast: UstCtx['toast'], poPowrocie: () => void) {
  await apiAi.usunListe(id);
  toast(t.usunieta(nazwa), () =>
    void apiAi.przywrocListe(id).then(
      () => {
        toast(t.przywrocona(nazwa));
        poPowrocie();
      },
      (e) => toast(trescBledu(e, t.nieZapisano)),
    ),
  );
}

function Otwarta({ id, zNowym, onWroc, onPrzywrocona, toast, zacznij }: Wspolne & { id: number; zNowym?: boolean; onWroc: () => void; onPrzywrocona: () => void }) {
  const [wpisane, setWpisane] = useState('');
  const [szukaj, setSzukaj] = useState('');
  const [kolejnosc, setKolejnosc] = useState<Kolejnosc>(null);
  const [ile, setIle] = useState(NA_STRONIE);
  const [okno, setOkno] = useState<WierszListy | 'nowy' | null>(zNowym ? 'nowy' : null);
  const [bladZmiany, setBladZmiany] = useState<string | null>(null);
  useEffect(() => {
    const z = setTimeout(() => {
      setSzukaj(wpisane.trim());
      setIle(NA_STRONIE);
    }, 250);
    return () => clearTimeout(z);
  }, [wpisane]);
  const pobierz = useCallback((): Promise<WierszeListy> => apiAi.wierszeListy(id, { szukaj, sortuj: kolejnosc?.kolumna, malejaco: kolejnosc?.malejaco }, ile), [id, szukaj, kolejnosc, ile]);
  const { dane, blad, odswiez } = useSwieze(pobierz, t.nieWczytano, { wstrzymaj: okno !== null });

  const poZmianie = (tekst: string, w: ZmianaListy) => {
    // Nowy wiersz ma być widać: wraca zwykła kolejność (najnowsze na górze) bez szukania.
    if (okno === 'nowy') {
      setWpisane('');
      setSzukaj('');
      setKolejnosc(null);
    }
    setOkno(null);
    setBladZmiany(null);
    void odswiez();
    const { zmiana } = w;
    if (zmiana === null) return;
    toast(tekst, () =>
      void apiAi.cofnijZmianeListy(id, zmiana).then(
        () => {
          toast(t.cofniete);
          void odswiez();
        },
        (e) => toast(trescBledu(e, t.nieZapisano)),
      ),
    );
  };
  const usunListe = async (nazwa: string) => {
    try {
      await usunZCofnij(id, nazwa, toast, onPrzywrocona);
      onWroc();
    } catch (e) {
      setBladZmiany(trescBledu(e, t.nieZapisano));
    }
  };

  const usunWiersz = async (w: WierszListy) => {
    try {
      poZmianie(t.usuniety, await apiAi.usunWiersz(id, w.nr));
    } catch (e) {
      setBladZmiany(trescBledu(e, t.nieZapisano));
    }
  };
  /** Pierwsze niepuste pole: tak człowiek nazwie ten wiersz. */
  const nazwaWiersza = (l: ListaApi, w: WierszListy) => l.kolumny.map((k) => pokazPole(k, w.pola[k.nazwa]).trim()).find(Boolean)?.slice(0, 120) ?? t.otworzWiersz(w.nr);

  const sciezka = (
    <button type="button" onClick={onWroc}>
      <Wstecz size={14} /> {t.spis}
    </button>
  );
  if (!dane)
    return (
      <UstStrona sciezka={sciezka} tytul={t.spis}>
        <Wczytuje blad={blad} co={t.coLista} onPonow={odswiez} />
      </UstStrona>
    );
  const { lista, wiersze, razem } = dane;
  return (
    <UstStrona sciezka={sciezka} tytul={lista.nazwa} opis={lista.dopisek || undefined}>
      <div className="kl">
        <p className="kl-info">{opisListy(lista)}</p>
        {(blad || bladZmiany) && <Blad>{bladZmiany ?? blad}</Blad>}
        <div className="kl-gora">
          <label className="ka-find is-page">
            <MagnifyingGlass size={16} />
            <input value={wpisane} onChange={(e) => setWpisane(e.target.value)} placeholder={t.szukaj} aria-label={t.szukaj} />
          </label>
          <span className="ku-akcje">
            <button type="button" className="ka-pill is-sm" onClick={() => setOkno('nowy')}>
              <Plus size={14} /> {t.dodaj}
            </button>
            {lista.wierszy > 0 && (
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => void pobierzExcel(id, { szukaj, sortuj: kolejnosc?.kolumna, malejaco: kolejnosc?.malejaco }).catch((e) => setBladZmiany(trescBledu(e, t.nieWczytano)))}>
                <DownloadSimple size={14} /> {t.excel}
              </button>
            )}
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => zacznij({ tekst: t.napiszTekst(lista.nazwa) })}>
              <NotePencil size={14} /> {t.napisz}
            </button>
          </span>
        </div>
        {wiersze.length ? (
          <Tabelka lista={lista} wiersze={wiersze} kolejnosc={kolejnosc} onKolejnosc={(k) => setKolejnosc((x) => poNaglowku(x, k))} onWiersz={setOkno} menu={(w) => (
            <MenuElementu
              etykieta={T.aplikacja.menuZlecenia.wiecej(nazwaWiersza(lista, w))}
              obszar="tr"
              klasa="ka-wiecej"
              pozycje={() =>
                zIkonami(
                  menuWiersza({
                    popraw: () => setOkno(w),
                    przypomnij: () => zacznij({ tekst: T.menuElementow.lista.przypomnijWiersz(nazwaWiersza(lista, w), lista.nazwa) }),
                    dodaj: () => setOkno('nowy'),
                    usun: () => void usunWiersz(w),
                  }),
                )
              }
            />
          )} />
        ) : (
          <p className="kw-pusto">{szukaj ? t.nicNiePasuje(szukaj) : t.bezWierszy}</p>
        )}
        <footer className="kl-dol">
          {razem > wiersze.length && (
            <>
              <span>{t.pokazano(wiersze.length, razem)}</span>
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setIle(ile + NA_STRONIE)}>
                {T.wspolne.pokazWiecej}
              </button>
            </>
          )}
          <span className="kl-usun">
            <UsunNaZawsze co={t.coLista} naZawsze={t.usunListe} tak={t.usunListeTak} onUsun={() => void usunListe(lista.nazwa)} />
          </span>
        </footer>
      </div>
      {okno && <OknoWiersza lista={lista} wiersz={okno === 'nowy' ? null : okno} onZapisane={poZmianie} onClose={() => setOkno(null)} />}
    </UstStrona>
  );
}

/** Liczby do prawej, daty i krótkie wybory w jednej linii. */
const klasa = (k: KolumnaListy) => (k.typ === 'liczba' || k.typ === 'kwota' ? 'is-liczba' : k.typ === 'tekst' ? undefined : 'is-krotkie');

function Tabelka({ lista, wiersze, kolejnosc, onKolejnosc, onWiersz, menu }: { menu: (w: WierszListy) => ReactNode; lista: ListaApi; wiersze: WierszListy[]; kolejnosc: Kolejnosc; onKolejnosc: (kolumna: string) => void; onWiersz: (w: WierszListy) => void }) {
  return (
    <div className="kl-tabela" tabIndex={0} role="region" aria-label={lista.nazwa}>
      <table>
        <thead>
          <tr>
            {lista.kolumny.map((k) => {
              const ta = kolejnosc?.kolumna === k.nazwa;
              return (
                <th key={k.nazwa} className={klasa(k)} aria-sort={ta ? (kolejnosc.malejaco ? 'descending' : 'ascending') : undefined}>
                  <button type="button" onClick={() => onKolejnosc(k.nazwa)}>
                    {k.nazwa}
                    <CaretUp size={12} className={`kl-strzalka${ta ? ' is-on' : ''}${ta && kolejnosc.malejaco ? ' is-dol' : ''}`} />
                  </button>
                </th>
              );
            })}
            <th className="kl-dodano">
              <span>{t.dodano}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {wiersze.map((w) => (
            // Klik w dowolne miejsce wiersza otwiera go do poprawki; klawiatura ma przycisk w pierwszej kolumnie.
            <tr key={w.nr} onClick={() => !window.getSelection()?.toString() && onWiersz(w)}>
              {lista.kolumny.map((k, i) => {
                const tekst = pokazPole(k, w.pola[k.nazwa]);
                const tresc = <span className="kl-tresc">{tekst}</span>;
                return (
                  <td key={k.nazwa} className={klasa(k)} title={tekst.length > 60 ? tekst.slice(0, 1000) : undefined}>
                    {i === 0 ? (
                      <button type="button" className="kl-otworz" aria-label={tekst ? undefined : t.otworzWiersz(w.nr)}>
                        {tresc}
                      </button>
                    ) : (
                      tresc
                    )}
                  </td>
                );
              })}
              <td className="kl-dodano">
                {dzien(w.dodano)}
                {w.kto && ` · ${w.kto}`}
                {/* Klik w menu nie jest kliknięciem w wiersz. */}
                <span className="kl-menu" onClick={(e) => e.stopPropagation()}>
                  {menu(w)}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function OknoWiersza({ lista, wiersz, onZapisane, onClose }: { lista: ListaApi; wiersz: WierszListy | null; onZapisane: (tekst: string, w: ZmianaListy) => void; onClose: () => void }) {
  const id = useId();
  // Kolumny i wartości z chwili otwarcia: to z nimi serwer porówna, czy nikt nie zmienił wiersza w tym czasie.
  const [pola, setPola] = useState<Record<string, string>>(() => Object.fromEntries(lista.kolumny.map((k) => [k.nazwa, doPola(k, wiersz?.pola[k.nazwa])])));
  const [blad, setBlad] = useState<string | null>(null);
  const [robi, setRobi] = useState(false);
  const wToku = useRef(false);
  const pierwsze = useRef<HTMLElement | null>(null);
  const zmiany = zmienione(lista.kolumny, wiersz?.pola ?? {}, pola);
  const ruszone = Object.keys(zmiany.pola).length > 0;
  // Klik obok ani Escape nie wyrzuca tego, co już wpisano; od tego są „Anuluj” i krzyżyk.
  const przypadkiem = () => !ruszone && !robi && onClose();
  const okno = useOkno(przypadkiem, wiersz ? undefined : pierwsze);

  const zrob = async (akcja: () => Promise<ZmianaListy>, tekst: string) => {
    if (wToku.current) return;
    wToku.current = true;
    setRobi(true);
    setBlad(null);
    try {
      onZapisane(tekst, await akcja());
    } catch (e) {
      setBlad(trescBledu(e, t.nieZapisano));
      wToku.current = false;
      setRobi(false);
    }
  };
  const zapisz = (e?: FormEvent) => {
    e?.preventDefault();
    if (wiersz && !ruszone) return onClose();
    void zrob(() => apiAi.zapiszWiersz(lista.id, wiersz ? { nr: wiersz.nr, ...zmiany } : { pola: zmiany.pola }), wiersz ? t.zapisany : t.dodany);
  };
  return (
    <div className="ka-modal" {...tloZamyka(przypadkiem)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg kl-dlg" role="dialog" aria-modal="true" aria-labelledby={`${id}-t`}>
        <header className="ka-dlg-head">
          <div>
            <h2 id={`${id}-t`}>{wiersz ? t.wiersz : t.nowyWiersz}</h2>
            <p>{wiersz ? t.dodal(kiedy(wiersz.dodano), wiersz.kto) : lista.nazwa}</p>
          </div>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={T.wspolne.zamknij}>
            <X size={18} />
          </button>
        </header>
        <form onSubmit={zapisz}>
          <div className="kl-pola">
            {lista.kolumny.map((k, i) => (
              <label key={k.nazwa}>
                <span>{k.nazwa}</span>
                <PoleWiersza k={k} wartosc={pola[k.nazwa]} onZmien={(v) => setPola((p) => ({ ...p, [k.nazwa]: v }))} onEnter={() => zapisz()} pierwsze={i === 0 ? pierwsze : undefined} />
              </label>
            ))}
          </div>
          <footer className="ka-dlg-foot kl-stopka">
            {blad && <Blad>{blad}</Blad>}
            {wiersz && (
              <button type="button" className="ka-pill is-danger kl-lewo" disabled={robi} onClick={() => void zrob(() => apiAi.usunWiersz(lista.id, wiersz.nr), t.usuniety)}>
                {t.usunWiersz}
              </button>
            )}
            <button type="button" className="ka-pill is-ghost" onClick={onClose}>
              {T.wspolne.anuluj}
            </button>
            <button type="submit" className="ka-pill" disabled={robi || !ruszone}>
              {robi && <CircleNotch size={14} className="ka-spin" />} {T.wspolne.zapisz}
            </button>
          </footer>
        </form>
      </div>
    </div>
  );
}

function PoleWiersza({ k, wartosc, onZmien, onEnter, pierwsze }: { k: KolumnaListy; wartosc: string; onZmien: (v: string) => void; onEnter: () => void; pierwsze?: { current: HTMLElement | null } }) {
  const ref = (el: HTMLElement | null) => {
    if (pierwsze) pierwsze.current = el;
  };
  if (k.typ === 'wybor' || k.typ === 'tak_nie') {
    const opcje = k.typ === 'wybor' ? k.opcje.map((o) => [o, o]) : [
      ['tak', t.tak],
      ['nie', t.nie],
    ];
    return (
      <select ref={ref} className="ks-input" value={wartosc} onChange={(e) => onZmien(e.target.value)}>
        <option value="">{t.puste}</option>
        {opcje.map(([v, nazwa]) => (
          <option key={v} value={v}>
            {nazwa}
          </option>
        ))}
      </select>
    );
  }
  if (k.typ === 'tekst') {
    // Enter zapisuje, Shift+Enter robi nowy wiersz tekstu, jak w polu wpisu.
    const klawisz = (e: KeyboardEvent) => {
      if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return;
      e.preventDefault();
      if (wartosc.trim()) onEnter();
    };
    return <textarea ref={ref} className="ks-textarea" rows={1} value={wartosc} onChange={(e) => onZmien(e.target.value)} onKeyDown={klawisz} />;
  }
  return <input ref={ref} className="ks-input" type={k.typ === 'data' ? 'date' : 'text'} max={k.typ === 'data' ? '9999-12-31' : undefined} inputMode={k.typ === 'data' ? undefined : 'decimal'} value={wartosc} onChange={(e) => onZmien(e.target.value)} />;
}
