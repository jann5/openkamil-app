/*
 * „Panele”: liczby, wykresy i tabele, które Kamil ułożył na prośbę człowieka i które same się odświeżają. Spis w kolumnie
 * obok, a tu wybrany panel: okres, filtry, odświeżenie i raport bez pytania modelu, zmiana panelu zwykłym zdaniem.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { apiAi, type KafelekPanelu, type KlientApi, type ObrazPanelu, type PanelApi, type SpisPaneli, type WyborPanelu } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { useTuUstawiasz } from '../onboarding/powrotKomputera';
import { pilotAktywny } from '../onboarding/telefon';
import { ChartBar, Dalej, FilePdf, Obraz, Odswiez, Ostrzezenie, Plus, Przywroc, Udostepnij, Wyslij } from '../ui/ikony';
import { T } from '../i18n';
import { MenuPoz, useZamykanie, Wybor } from './czesci';
import { KartaKlienta, SpisKlientow } from './KartaKlienta';
import { pobierz, zIkonami } from './ikonyMenu';
import { MenuElementu } from './MenuElementu';
import type { ListaMenu } from './menuLogika';
import { chwila, czemu, liczba, miejsc, naTekst, ocena, okresSlowem, okresy, porownanie } from './paneleDane';
import { RamkaPodgladu } from './RamkaPodgladu';
import { useSwieze } from './swieze';
import { naZywo, type UstCtx } from './Ustawienia';
import { Wczytuje } from './WiedzaKamila';
import { PANEL_Z_LINKU } from './panelZLinku';
import { PoleProsby, TabelaPanelu } from './paneleCzesci';
import { WykresPanelu } from './WykresPanelu';
import './panele.css';

const t = T.panele;
const CO_ILE = 60_000; // odczyt z baz i tak ma swoją porę na serwerze
const WYSOKOSC_WIDOKU = 360; // tyle mówi Kamilowi opis narzędzia (panele_narzedzia.py)

type Czynnosci = { toast: UstCtx['toast']; zacznij: UstCtx['zacznij'] };

// --- spis ---

export type StanPaneli = {
  spis: SpisPaneli | null;
  blad: string | null;
  wybrany: PanelApi | null;
  wybierz: (id: number) => void;
  /** Klienci, o których Kamil coś wie; null, gdy spisu nie ma (np. starszy serwer). */
  klienci: KlientApi[] | null;
  /** Nazwa klienta, którego karta jest otwarta zamiast panelu. */
  klient: string | null;
  wybierzKlienta: (nazwa: string) => void;
  odswiez: () => Promise<void>;
  /** Panele są tylko w prawdziwej aplikacji i na sparowanym telefonie. */
  dostepne: boolean;
  /** Ekran list telefon ma tylko wtedy, gdy Kamil działa na serwerze. */
  listy: boolean;
};

/** Spis i wybrany panel. Żyje w Aplikacja.tsx, bo spis stoi w kolumnie obok, a panel w głównej części. */
export function usePanele(widoczne: boolean): StanPaneli {
  const tu = useTuUstawiasz();
  const dostepne = naZywo();
  const czyta = widoczne && dostepne;
  const wczytaj = useCallback(async () => {
    if (!czyta) return null;
    // Bez spisu klientów panele dalej działają.
    const [panele, klienci] = await Promise.all([apiAi.panele(), apiAi.klienci(naTekst(new Date())).catch(() => null)]);
    return { panele, klienci };
  }, [czyta]);
  const { dane, blad, odswiez } = useSwieze(wczytaj, t.nieWczytanoSpisu, { wstrzymaj: !czyta, coMs: CO_ILE });
  const [spis, setSpis] = useState<SpisPaneli | null>(null);
  const [klienci, setKlienci] = useState<KlientApi[] | null>(null);
  const [id, setId] = useState<number | null>(PANEL_Z_LINKU);
  const [klient, wybierzKlienta] = useState<string | null>(null);
  const wybierz = (nr: number) => {
    wybierzKlienta(null);
    setId(nr);
  };
  useEffect(() => {
    if (!dane) return;
    setSpis(dane.panele);
    if (dane.klienci) setKlienci(dane.klienci);
  }, [dane]);
  const wybrany = klient === null ? (spis?.panele.find((p) => p.id === id) ?? spis?.panele[0] ?? null) : null;
  return { spis, blad, wybrany, wybierz, klienci, klient, wybierzKlienta, odswiez, dostepne, listy: !pilotAktywny() || tu === true };
}

/** Usuwa panel i daje „Cofnij” w dymku. */
async function usunZCofnij(p: PanelApi, stan: StanPaneli, toast: Czynnosci['toast']) {
  try {
    await apiAi.usunPanel(p.id);
    toast(t.usuniety(p.nazwa), () => void przywroc(p, stan, toast));
  } catch (e) {
    toast(trescBledu(e, t.nieZapisano));
  }
  await stan.odswiez();
}

async function przywroc(p: PanelApi, stan: StanPaneli, toast: Czynnosci['toast']) {
  try {
    await apiAi.przywrocPanel(p.id);
    toast(t.przywrocony(p.nazwa));
    stan.wybierz(p.id);
  } catch (e) {
    toast(trescBledu(e, t.nieZapisano));
  }
  await stan.odswiez();
}

const nowyPanel = (zacznij: Czynnosci['zacznij'], tekst = t.nowyTekst) => zacznij({ tekst });

export function KolumnaPaneli({ stan, onWybrany, toast, zacznij }: Czynnosci & { stan: StanPaneli; onWybrany: () => void }) {
  const { spis, wybrany } = stan;
  if (!stan.dostepne) return null;
  return (
    <div className="ka-side-scroll">
      <button type="button" className="ka-chat is-action" onClick={() => nowyPanel(zacznij)}>
        <span className="ka-chat-st">
          <Plus size={18} />
        </span>
        <span>{t.nowy}</span>
      </button>
      {!!spis?.panele.length && (
        <ul className="ka-sec">
          {spis.panele.map((p) => (
            <li key={p.id} className="ka-item">
              <button
                type="button"
                className={`ka-chat${wybrany?.id === p.id ? ' is-on' : ''}`}
                aria-current={wybrany?.id === p.id || undefined}
                onClick={() => {
                  stan.wybierz(p.id);
                  onWybrany();
                }}
              >
                <span className="ka-chat-st">{p.klopot ? <i className="ka-dot" aria-hidden="true" /> : <ChartBar size={17} />}</span>
                <span>{p.nazwa}</span>
                {p.klopot && <span className="ka-sr">, {t.klopot}</span>}
              </button>
              <MenuElementu etykieta={T.aplikacja.menuZlecenia.wiecej(p.nazwa)} pozycje={() => zIkonami([{ id: 'usun', nazwa: t.usun, niebezpieczne: true, onClick: () => void usunZCofnij(p, stan, toast) }])} />
            </li>
          ))}
        </ul>
      )}
      {!!stan.klienci?.length && (
        <SpisKlientow
          klienci={stan.klienci}
          wybrany={stan.klient}
          onWybierz={(nazwa) => {
            stan.wybierzKlienta(nazwa);
            onWybrany();
          }}
        />
      )}
      {!!spis?.usuniete.length && (
        <section className="ka-sec">
          <h2 title={t.usunieteOpis(spis.dni_cofania)}>{t.usuniete}</h2>
          <ul>
            {spis.usuniete.map((p) => (
              <li key={p.id} className="ka-item">
                <button type="button" className="ka-chat" aria-label={t.przywrocCo(p.nazwa)} title={t.przywrocCo(p.nazwa)} onClick={() => void przywroc(p, stan, toast)}>
                  <span className="ka-chat-st">
                    <Przywroc size={17} />
                  </span>
                  <span className="kpn-usuniety">{p.nazwa}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

// --- ekran ---

export function Panele({
  stan,
  onPopros,
  onLista,
  ...c
}: Czynnosci & { stan: StanPaneli; /** Prośba idzie do Kamila od razu, jako nowe zlecenie. `wpisane`: co w niej napisała osoba. */ onPopros: (tekst: string, wpisane: string) => void; onLista: (id: number) => void }) {
  const { spis, blad, wybrany, dostepne } = stan;
  if (!dostepne)
    return (
      <div className="kpn-start">
        <p>{t.tylkoWAplikacji}</p>
      </div>
    );
  if (!spis)
    return (
      <div className="kpn-start">
        <Wczytuje blad={blad} co={t.co} onPonow={stan.odswiez} />
      </div>
    );
  if (stan.klient !== null) return <KartaKlienta key={stan.klient} nazwa={stan.klient} toast={c.toast} onPopros={onPopros} onLista={stan.listy ? onLista : undefined} onZmiana={() => void stan.odswiez()} />;
  if (!wybrany)
    return (
      <div className="ka-scroll">
        <div className="kpn-start">
          <h1>{t.pusto}</h1>
          <p>{t.pustoOpis}</p>
          <ul>
            {t.przyklady.map((p) => (
              <li key={p}>
                <button type="button" onClick={() => nowyPanel(c.zacznij, p)}>
                  <span>{p}</span>
                  <Dalej size={16} />
                </button>
              </li>
            ))}
          </ul>
        </div>
      </div>
    );
  return <Panel key={wybrany.id} panel={wybrany} stan={stan} onPopros={onPopros} {...c} />;
}

const kluczWyboru = (w: WyborPanelu) => JSON.stringify(w);

function Panel({ panel, stan, onPopros, toast, zacznij }: Czynnosci & { panel: PanelApi; stan: StanPaneli; onPopros: (tekst: string, wpisane: string) => void }) {
  const [wybor, setWybor] = useState<WyborPanelu>({ filtry: {} });
  // Zmiana panelu przez Kamila albo „Cofnij” (nowe `zmieniono` w spisie) wczytuje go od razu.
  const zmieniono = panel.zmieniono;
  const wczytaj = useCallback(async () => ({ klucz: kluczWyboru(wybor), zmieniono, obraz: await apiAi.panel(panel.id, wybor) }), [panel.id, wybor, zmieniono]);
  const { dane, blad, odswiez, wstaw } = useSwieze(wczytaj, t.nieWczytano, { coMs: CO_ILE });
  const [czyta, setCzyta] = useState(false);
  const wToku = useRef(false);
  const spisRef = useRef(stan.odswiez);
  spisRef.current = stan.odswiez;

  // Kropka w spisie ma mówić to samo co otwarty panel, a zmiana zrobiona w tym czasie ma nową nazwę też w spisie.
  const obraz = dane?.obraz ?? null;
  const inaczej = !!obraz && kluczWyboru(wybor) === kluczWyboru({ filtry: {} }) && (obraz.panel.klopot !== panel.klopot || obraz.panel.zmieniono !== panel.zmieniono);
  useEffect(() => {
    if (inaczej) void spisRef.current();
  }, [inaczej]);

  const odNowa = async () => {
    if (wToku.current) return;
    wToku.current = true;
    setCzyta(true);
    try {
      const o = await apiAi.odswiezPanel(panel.id, wybor);
      wstaw({ klucz: kluczWyboru(wybor), zmieniono: o.panel.zmieniono, obraz: o });
      toast(o.panel.klopot ? t.odswiezonyCzesc : t.odswiezony);
    } catch (e) {
      toast(trescBledu(e, t.nieWczytano));
    } finally {
      wToku.current = false;
      setCzyta(false);
    }
  };

  const raport = async (rodzaj: 'pdf' | 'obraz') => {
    toast(t.robieRaport);
    try {
      const p = await apiAi.raportPanelu(panel.id, rodzaj, wybor);
      const bajty = Uint8Array.from(atob(p.base64), (z) => z.charCodeAt(0));
      const adres = URL.createObjectURL(new Blob([bajty], { type: rodzaj === 'pdf' ? 'application/pdf' : 'image/png' }));
      pobierz(adres, p.nazwa);
      setTimeout(() => URL.revokeObjectURL(adres), 60_000);
      toast(t.raportGotowy(p.nazwa));
    } catch (e) {
      toast(trescBledu(e, t.raportNieWyszedl));
    }
  };

  const cofnij = async (o: ObrazPanelu) => {
    try {
      await apiAi.cofnijPanel(panel.id, o.panel.zmieniono);
      toast(t.cofnieta);
    } catch (e) {
      toast(trescBledu(e, t.nieZapisano));
    }
    await Promise.all([stan.odswiez(), odswiez()]);
  };

  if (!dane)
    return (
      <div className="kpn-start">
        <Wczytuje blad={blad} co={t.coPanel} onPonow={odswiez} />
      </div>
    );
  const o = dane.obraz;
  const nieaktualne = dane.klucz !== kluczWyboru(wybor); // wybrany inny okres albo filtr, a widać jeszcze poprzedni
  const okres = o.okres && okresSlowem(o.okres.rodzaj, nieaktualne && wybor.dzien ? wybor.dzien : o.okres.od);
  const kiedy = o.nastepna ? t.odczytanoNastepna(chwila(o.odczytano), chwila(o.nastepna)) : t.odczytano(chwila(o.odczytano));
  const menu = (): ListaMenu =>
    zIkonami([
      { id: 'przywroc', nazwa: t.cofnijZmiane, onClick: () => void cofnij(o) },
      '-',
      { id: 'usun', nazwa: t.usun, niebezpieczne: true, onClick: () => void usunZCofnij(panel, stan, toast) },
    ]);

  return (
    <div className="kpn">
      <div className="ka-scroll">
        <div className="kpn-tresc">
          <header className="kpn-glowa">
            <div>
              <h1>{o.panel.nazwa}</h1>
              {o.panel.dopisek && <p className="kpn-dopisek">{o.panel.dopisek}</p>}
              <p className="kpn-stan" role="status">
                {czyta ? t.odswiezam : kiedy}
              </p>
            </div>
            <div className="kpn-narzedzia">
              <div className="kpn-wybory">
                {o.okres && (
                  <span className="kpn-wybor">
                    <Wybor
                      etykieta={t.okres}
                      wartosc={wybor.dzien ?? ''}
                      opcje={okresy(o.okres).map((x) => ({ id: x.dzien, nazwa: x.nazwa }))}
                      onZmien={(dzien) => setWybor({ ...wybor, dzien: dzien || undefined })}
                    />
                  </span>
                )}
                {o.filtry
                  .filter((f) => f.opcje.length > 0)
                  .map((f) => (
                    <span key={f.jako} className="kpn-wybor">
                      <Wybor
                        etykieta={f.nazwa}
                        wartosc={wybor.filtry[f.jako] ?? ''}
                        opcje={[{ id: '', nazwa: t.filtr(f.nazwa, t.wszystko) }, ...f.opcje.map((v) => ({ id: v, nazwa: v }))]}
                        onZmien={(v) => {
                          const { [f.jako]: _, ...reszta } = wybor.filtry;
                          setWybor({ ...wybor, filtry: v ? { ...reszta, [f.jako]: v } : reszta });
                        }}
                      />
                    </span>
                  ))}
              </div>
              <span className="kpn-ikony">
                <button type="button" className="ka-ib" onClick={() => void odNowa()} disabled={czyta} aria-label={t.odswiez} title={t.odswiez}>
                  <Odswiez size={18} className={czyta ? 'ka-spin' : undefined} />
                </button>
                <PokazInnym
                  onPdf={() => void raport('pdf')}
                  onObraz={() => void raport('obraz')}
                  onSlack={() => zacznij({ tekst: t.slackTekst(o.panel.nazwa, okres ?? '') })}
                />
                <MenuElementu etykieta={T.aplikacja.menuZlecenia.wiecej(o.panel.nazwa)} pozycje={menu} klasa="ka-ib" />
              </span>
            </div>
          </header>
          {blad && (
            <p role="alert" className="kpn-uwaga kpn-calosc">
              <Ostrzezenie size={16} />
              <span>
                {blad}{' '}
                <button type="button" className="kpn-link" onClick={() => void odswiez()}>
                  {t.ponow}
                </button>
              </span>
            </p>
          )}
          {!(blad && nieaktualne) && (
            <div className={`kpn-siatka${nieaktualne ? ' is-czeka' : ''}`} aria-busy={nieaktualne || undefined}>
              {o.uklad.map((rzad, r) => (
                <div key={r} className="kpn-rzad" style={{ gridTemplateColumns: rzad.map((k) => `minmax(0, ${k.szerokosc}fr)`).join(' ') }}>
                  {rzad.map((kol, i) => (
                    <div key={i} className="kpn-kolumna">
                      {kol.kafelki.map((nr) => (
                        <Kafelek key={o.kafelki[nr].nazwa} k={o.kafelki[nr]} czyta={czyta} onPonow={() => void odNowa()} onPopros={onPopros} />
                      ))}
                    </div>
                  ))}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
      <PoleProsby podpowiedz={t.zmienPrzyklad} etykieta={t.zmien} onWyslij={(tekst) => onPopros(t.zmienTekst(o.panel.nazwa, tekst), tekst)} />
    </div>
  );
}

function PokazInnym({ onPdf, onObraz, onSlack }: { onPdf: () => void; onObraz: () => void; onSlack: () => void }) {
  const [otwarte, setOtwarte] = useState(false);
  const zamknij = useCallback(() => setOtwarte(false), []);
  const ref = useZamykanie<HTMLSpanElement>(otwarte, zamknij);
  const po = (f: () => void) => () => {
    zamknij();
    f();
  };
  return (
    <span className="kpn-innym" ref={ref}>
      <button type="button" className="ka-ib" aria-haspopup="menu" aria-expanded={otwarte} aria-label={t.udostepnij} title={t.udostepnij} onClick={() => setOtwarte(!otwarte)}>
        <Udostepnij size={18} />
      </button>
      {otwarte && (
        <div className="km is-down is-right" role="menu" aria-label={t.udostepnij}>
          <MenuPoz ikona={<FilePdf size={16} />} nazwa={t.pdf} onClick={po(onPdf)} />
          <MenuPoz ikona={<Obraz size={16} />} nazwa={t.obraz} onClick={po(onObraz)} />
          <MenuPoz ikona={<Wyslij size={16} />} nazwa={t.slack} onClick={po(onSlack)} />
        </div>
      )}
    </span>
  );
}

// --- kafelki ---

type PropsKafelka = { k: KafelekPanelu; czyta: boolean; onPonow: () => void; onPopros: (tekst: string, wpisane: string) => void };

function Kafelek({ k, czyta, onPonow, onPopros }: PropsKafelka) {
  const liczbowy = k.rodzaj === 'liczba' || k.rodzaj === 'postep';
  return (
    <section className={`kpn-kafelek is-${k.rodzaj}${k.blad ? ' is-stary' : ''}`}>
      {/* „a: b” w nazwie bierze człowiek, a rozmiar zależy od rodzaju: nad dużą liczbą nazwa jest tylko podpisem. */}
      <h2 className={liczbowy ? 'is-podpis' : undefined}>{k.nazwa}</h2>
      <Tresc k={k} />
      {k.dane?.bez_kwoty && <p className="kpn-porownanie">{t.bezKwoty}</p>}
      {k.blad ? (
        <p className="kpn-uwaga">
          <Ostrzezenie size={16} />
          <span>
            {czemu(k)}{' '}
            <button type="button" className="kpn-link" onClick={onPonow} disabled={czyta}>
              {t.ponow}
            </button>
          </span>
        </p>
      ) : (
        k.dane === null && k.rodzaj !== 'tekst' && <p className="kpn-pusto">{t.jeszczeBezDanych}</p>
      )}
      {k.przycisk && (
        <button type="button" className="kpn-link is-dalej" onClick={() => onPopros(k.przycisk!.prosba, '')}>
          {k.przycisk.napis} <Dalej size={16} />
        </button>
      )}
    </section>
  );
}

function Tresc({ k }: { k: KafelekPanelu }) {
  if (k.rodzaj === 'tekst') return <p className="kpn-tekst">{k.tekst}</p>;
  if (!k.dane) return null;
  if (k.rodzaj === 'wykres') return <WykresPanelu nazwa={k.nazwa} dane={k.dane} rodzaj={k.wykres ?? 'linia'} jednostka={k.jednostka} />;
  if (k.rodzaj === 'tabela') return <TabelaPanelu nazwa={k.nazwa} dane={k.dane} jednostka={k.jednostka} />;
  if (k.rodzaj === 'widok') return <WlasnyWidok nazwa={k.nazwa} html={k.html} dane={k.dane} jednostka={k.jednostka} />;
  const v = k.dane.wartosc;
  const przedtem = k.rodzaj === 'liczba' ? k.dane.porownanie : undefined;
  const [mocne, dalej] = przedtem === undefined ? ['', ''] : porownanie(k, v, przedtem);
  return (
    <>
      <p className="kpn-liczba">
        {liczba(v, miejsc([v], k.jednostka))}
        {v !== null && k.jednostka && <span>{k.jednostka === '%' ? '%' : `\u00a0${k.jednostka}`}</span>}
      </p>
      {k.rodzaj === 'postep' && <Postep v={v} cel={k.dane.cel} jednostka={k.jednostka} />}
      {dalej && (
        <p className="kpn-porownanie">
          {mocne && <b className={`is-${ocena(k.dobrze, v, przedtem) ?? 'zwykle'}`}>{mocne}</b>} {dalej}
        </p>
      )}
    </>
  );
}

function Postep({ v, cel, jednostka }: { v: number | null; cel: number | null; jednostka: string }) {
  const czesc = cel && v !== null ? v / cel : null;
  const procent = czesc === null ? '' : liczba(Math.floor(czesc * 100), 0, '%');
  return (
    <>
      <div className="kpn-postep" aria-hidden="true">
        <i style={{ width: `${Math.min(1, Math.max(0, czesc ?? 0)) * 100}%` }} />
      </div>
      <p className="kpn-porownanie">{t.zCelu(liczba(cel, miejsc([v, cel], jednostka), jednostka), procent)}</p>
    </>
  );
}

/** Strona zrobiona przez Kamila, w ramce bez sieci. Gdy się wywróci, te same dane pokazuje zwykła tabela. */
function WlasnyWidok({ nazwa, html, dane, jednostka }: { nazwa: string; html: string; dane: Extract<KafelekPanelu, { rodzaj: 'widok' }>['dane'] & object; jednostka: string }) {
  const [zepsuty, setZepsuty] = useState<string | null>(null);
  if (html && zepsuty !== html)
    return (
      <div className="kpn-widok">
        <RamkaPodgladu zrodlo={{ html }} tytul={t.wlasnyWidok(nazwa)} wysokosc={WYSOKOSC_WIDOKU} dane={dane} naBlad={() => setZepsuty(html)} />
      </div>
    );
  const typ = (nr: number) => (dane.wiersze.some((w) => typeof w[nr] === 'number') ? 'liczba' : 'tekst');
  return <TabelaPanelu nazwa={nazwa} dane={{ kolumny: dane.kolumny.map((n, nr) => ({ nazwa: n, typ: typ(nr) })), wiersze: dane.wiersze, razem: dane.wiersze.length }} jednostka={jednostka} />;
}
