/*
 * „Pamięć” i „Firma”: wiedza Kamila do przejrzenia i poprawienia przez człowieka (src/openkamil/pamiec_api.py).
 * Pamięć ma dwa widoki (strony sekcji Wiedza, app/Wiedza.tsx): pamięć (fakty, lekcje, pliki .md, zapomniane)
 * i ustalenia. Umiejętności mają własny ekran (app/Umiejetnosci.tsx). Firma: dane firmy (konto i NIP zmienisz tylko tutaj) i cennik z pliku.
 * Każda zmiana zapisuje się od razu i da się cofnąć. Wyjątek: „Usuń na zawsze”, zawsze z potwierdzeniem.
 */
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import {
  apiAi,
  type DanaFirmy,
  type FaktApi,
  type HistoriaFaktu,
  type StanFirmy,
  type StanKopii,
  type StanPamieci,
  type WynikImportuMd,
  type ZmianaFirmy,
} from '../onboarding/apiAi';
import { Biblioteka, Check, CircleNotch, DownloadSimple, FileText, FileXls, Folder, Historia, Iskry, MagnifyingGlass, Osoba, PencilSimple, Plus, Receipt, Trash, UsersThree } from '../ui/ikony';
import { BladWczytania } from './BladWczytania';
import { Przelacznik, Segmenty, UstGrupa, UstWiersz } from './czesci';
import { trescBledu } from '../onboarding/bledyApi';
import { pasujeDo } from '../ui/szukanie';
import { useGdyKomputerWroci } from '../onboarding/powrotKomputera';
import { naZywo } from './Ustawienia';
import { PoleGlosem } from './PoleGlosem';
import { MenuElementu } from './MenuElementu';
import { menuFaktu } from './menuElementow';
import { zIkonami } from './ikonyMenu';
import { LOKALIZACJA, T } from '../i18n';

const t = T.wiedzaKamila;

type Toast = (t: string, cofnij?: () => void) => void;
type Props = { toast: Toast };

export const kiedy = (s: string) => {
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? s : d.toLocaleString(LOKALIZACJA, { dateStyle: 'medium', timeStyle: 'short' });
};
/** 1 pozycja, 2 pozycje, 5 pozycji, 22 pozycje. */
const pozycji = t.pozycji;
/** Plik z dysku jako base64 (bez nagłówka data:). */
export const doBase64 = (plik: File) =>
  new Promise<string>((ok, zle) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result).replace(/^data:[^,]*,/, ''));
    r.onerror = () => zle(new Error(t.nieOdczytanoPliku));
    r.readAsDataURL(plik);
  });
const bladTekst = (e: unknown, domyslny: string) => (trescBledu(e, domyslny));

const ZAKRES: Record<string, string> = t.zakres;
const KANAL: Record<string, string> = t.kanal;

/** Dwa kliknięcia zamiast okna dialogowego: „Usuń na zawsze” → „Na pewno?”. */
export function UsunNaZawsze({ onUsun, co, naZawsze = t.usun.naZawsze, tak = t.usun.pewny(co) }: { onUsun: () => void; co: string; naZawsze?: string; tak?: string }) {
  const [pewny, setPewny] = useState(false);
  return pewny ? (
    <span className="kp-pewny">
      <button type="button" className="ka-pill is-danger is-sm" onClick={onUsun}>
        {tak}
      </button>
      <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setPewny(false)}>
        {t.usun.nie}
      </button>
    </span>
  ) : (
    <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setPewny(true)}>
      {naZawsze}
    </button>
  );
}

export function Wczytuje({ blad, co, onPonow }: { blad: string | null; co: string; onPonow: () => unknown }) {
  return blad ? (
    <BladWczytania blad={blad} onPonow={onPonow} />
  ) : (
    <p role="status" className="kw-wczytuje">
      <CircleNotch size={16} className="ka-spin" /> {t.wczytuje(co)}
    </p>
  );
}

/* ---------------------------------------------------------------- Pamięć */

/** Który kawałek pamięci pokazać: wpisy i lekcje albo ustalenia. */
export type WidokPamieci = 'pamiec' | 'ustalenia';

export function PamiecKamila(props: Props & { widok?: WidokPamieci }) {
  return naZywo() ? <EkranPamieci {...props} /> : <p>{t.pamiec.tylkoWAplikacji}</p>;
}

/** Pobiera całą pamięć jako .zip z notatkami .md (przeglądarka zapisuje plik). Zwraca liczbę plików w archiwum. */
export async function pobierzPamiec(): Promise<number> {
  const e = await apiAi.eksportPamieci();
  const bajty = Uint8Array.from(atob(e.zip), (c) => c.charCodeAt(0));
  const adres = URL.createObjectURL(new Blob([bajty], { type: 'application/zip' }));
  const a = document.createElement('a');
  a.href = adres;
  a.download = e.nazwa;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(adres), 10_000);
  return e.plikow;
}

/** Dymek po pobraniu pamięci, np. „Pobrano pamięć: 12 plików w archiwum ZIP.” */
export const pobranoPamiec = (n: number) => t.md.pobrano(plikow(n));
/** Komunikat, gdy pamięci nie udało się pobrać. */
export const bladPobierania = (e: unknown) => bladTekst(e, t.md.niePrzygotowano);

function EkranPamieci({ toast, widok = 'pamiec' }: Props & { widok?: WidokPamieci }) {
  const [stan, setStan] = useState<StanPamieci | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [szukaj, setSzukaj] = useState('');
  const [zapomniane, setZapomniane] = useState(false);
  const [nowy, setNowy] = useState('');
  const [nowyZakres, setNowyZakres] = useState<'osoba' | 'zespol'>('osoba');

  const odswiez = useCallback(async () => {
    try {
      setStan(await apiAi.pamiec(zapomniane));
      setBlad(null);
    } catch (e) {
      setBlad(bladTekst(e, t.pamiec.nieWczytano));
    }
  }, [zapomniane]);

  useEffect(() => {
    void odswiez();
  }, [odswiez]);
  useGdyKomputerWroci(stan ? null : odswiez);

  /** Zmiana z komunikatem i „Cofnij” w dymku. */
  const zrob = async (akcja: () => Promise<unknown>, komunikat?: string, cofnij?: () => Promise<unknown>) => {
    try {
      await akcja();
      await odswiez();
      if (komunikat)
        toast(
          komunikat,
          cofnij &&
            (() =>
              void cofnij()
                .then(odswiez)
                .catch((e) => setBlad(bladTekst(e, t.nieCofnieto)))),
        );
    } catch (e) {
      setBlad(bladTekst(e, t.nieZapisano));
    }
  };

  if (!stan) return <Wczytuje blad={blad} co={t.pamiec.co} onPonow={odswiez} />;

  const s = szukaj.trim();
  // Każdy widok ma swoje wpisy, także wśród zapomnianych: zapomniane ustalenie przywrócisz na stronie Ustalenia.
  const naStronie = (f: FaktApi) => (widok === 'ustalenia') === (f.rodzaj === 'ustalenie');
  const pasuje = (f: FaktApi) => naStronie(f) && pasujeDo(`${f.tekst} ${f.temat ?? ''} ${f.kto_obiecal ?? ''}`, szukaj);
  const aktualne = stan.fakty.filter((f) => f.stan === 'aktualny' && pasuje(f));
  const zwykle = (f: FaktApi) => f.rodzaj !== 'ustalenie' && f.rodzaj !== 'lekcja';

  const grupa = (tytul: string, opis: string, lista: FaktApi[], pusto: string) => (
    <UstGrupa tytul={`${tytul}${lista.length ? ` (${lista.length})` : ''}`} opis={opis}>
      {lista.length ? lista.map((f) => <WierszFaktu key={f.id} f={f} zrob={zrob} />) : <p className="kw-pusto">{s ? t.pamiec.nicNiePasuje : pusto}</p>}
    </UstGrupa>
  );

  const bladP = blad && (
    <p role="alert" className="kw-blad">
      {blad}
    </p>
  );
  const pole = (podpowiedz: string) => (
    <label className="kw-szukaj">
      <MagnifyingGlass size={16} aria-hidden="true" />
      <input value={szukaj} onChange={(e) => setSzukaj(e.target.value)} placeholder={podpowiedz} aria-label={podpowiedz} />
    </label>
  );
  const zapomnianeGrupa = (
    <UstGrupa tytul={t.pamiec.zapomniane} opis={t.pamiec.zapomnianeOpis}>
      <UstWiersz nazwa={t.pamiec.pokazZapomniane}>
        <Przelacznik wl={zapomniane} onZmien={setZapomniane} etykieta={t.pamiec.pokazZapomniane} />
      </UstWiersz>
      {zapomniane &&
        stan.fakty
          .filter((f) => f.stan !== 'aktualny' && pasuje(f))
          .slice(0, 200)
          .map((f) => <WierszFaktu key={f.id} f={f} zrob={zrob} />)}
    </UstGrupa>
  );

  if (widok === 'ustalenia')
    return (
      <div className="kw">
        {bladP}
        {pole(t.sekcja.szukajUstalen)}
        {grupa(t.pamiec.ustalenia, '', aktualne, t.pamiec.ustaleniaPusto)}
        {zapomnianeGrupa}
      </div>
    );

  return (
    <div className="kw">
      {bladP}
      <UstGrupa tytul={t.pamiec.dodajTytul} opis={t.pamiec.dodajOpis}>
        <form
          className="kw-dodaj kp-nowy"
          onSubmit={(e) => {
            e.preventDefault();
            const tekst = nowy.trim();
            if (!tekst) return;
            void zrob(() => apiAi.dodajFakt(tekst, nowyZakres), t.pamiec.zapamietal).then(() => setNowy(''));
          }}
        >
          <input className="ks-input is-wide" value={nowy} maxLength={500} onChange={(e) => setNowy(e.target.value)} placeholder={t.pamiec.przyklad} aria-label={t.pamiec.coZapamietac} />
          <Segmenty
            etykieta={t.pamiec.ktoWidzi}
            wartosc={nowyZakres}
            onZmien={setNowyZakres}
            opcje={[
              { id: 'osoba', nazwa: t.pamiec.tylkoJa },
              { id: 'zespol', nazwa: t.pamiec.zespol },
            ]}
          />
          <button type="submit" className="ka-pill is-sm" disabled={!nowy.trim()}>
            <Plus size={14} /> {t.pamiec.dodaj}
          </button>
        </form>
      </UstGrupa>

      {pole(t.pamiec.szukaj)}

      {grupa(t.pamiec.twoje, t.pamiec.twojeOpis, aktualne.filter((f) => f.zakres === 'osoba' && zwykle(f)), t.pamiec.twojePusto)}
      {grupa(t.pamiec.zespolu, t.pamiec.zespoluOpis, aktualne.filter((f) => f.zakres === 'zespol' && zwykle(f)), t.pamiec.zespoluPusto)}
      {aktualne.some((f) => f.zakres === 'ograniczony' && zwykle(f)) &&
        grupa(t.pamiec.wybrani, t.pamiec.wybraniOpis, aktualne.filter((f) => f.zakres === 'ograniczony' && zwykle(f)), '')}
      {grupa(t.pamiec.lekcje, t.pamiec.lekcjeOpis, aktualne.filter((f) => f.rodzaj === 'lekcja'), t.pamiec.lekcjePusto)}

      <PlikiMd toast={toast} odswiezPamiec={odswiez} />

      {zapomnianeGrupa}
    </div>
  );
}

type Zrob = (akcja: () => Promise<unknown>, komunikat?: string, cofnij?: () => Promise<unknown>) => Promise<void>;

/** 1 plik, 2 pliki, 5 plików. */
const plikow = t.plikow;
const MAX_MD = 25 * 1024 * 1024;

/** Pamięć jako folder notatek .md (otworzysz go w Obsidianie): pobranie, wczytanie poprawek i stała kopia w folderze danych. */
function PlikiMd({ toast, odswiezPamiec }: { toast: Toast; odswiezPamiec: () => Promise<void> }) {
  const [kopia, setKopia] = useState<StanKopii | null>(null);
  const [wynik, setWynik] = useState<WynikImportuMd | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [praca, setPraca] = useState(false);

  const odswiezKopie = useCallback(async () => {
    try {
      setKopia(await apiAi.kopiaPamieci());
    } catch {
      setKopia(null);
    }
  }, []);

  useEffect(() => {
    void odswiezKopie();
  }, [odswiezKopie]);

  const robie = async (akcja: () => Promise<void>, domyslny: string) => {
    setPraca(true);
    setBlad(null);
    try {
      await akcja();
    } catch (e) {
      setBlad(bladTekst(e, domyslny));
    } finally {
      setPraca(false);
    }
  };

  const pobierz = () =>
    robie(async () => {
      toast(pobranoPamiec(await pobierzPamiec()));
    }, t.md.niePrzygotowano);

  /** Wynik wczytania: opis, „Cofnij” w dymku, świeża pamięć i stan kopii. */
  const przyjmij = async (w: WynikImportuMd) => {
    setWynik(w);
    await Promise.all([odswiezPamiec(), odswiezKopie()]);
    const kroki = w.cofnij;
    toast(
      w.opis,
      kroki.length
        ? () =>
            void apiAi
              .cofnijPlikiMd(kroki)
              .then((r) => {
                setWynik(null);
                toast(r.opis);
                return Promise.all([odswiezPamiec(), odswiezKopie()]);
              })
              .catch((e) => setBlad(bladTekst(e, t.nieCofnieto)))
        : undefined,
    );
  };

  const wczytaj = (lista: FileList | null) =>
    robie(async () => {
      const pliki = Array.from(lista ?? []);
      if (!pliki.length) return;
      if (pliki.reduce((n, p) => n + p.size, 0) > MAX_MD) throw new Error(t.md.zaDuze);
      const dane = await Promise.all(pliki.map(async (p) => ({ nazwa: p.name, dane: await doBase64(p) })));
      await przyjmij(await apiAi.wczytajPlikiMd(dane));
    }, t.md.nieWczytano);

  const zmiany = kopia?.zmienione ?? [];
  return (
    <UstGrupa
      tytul={t.md.tytul}
      opis={t.md.opis}
      akcja={
        <span className="kp-pewny">
          <button type="button" className="ka-pill is-ghost is-sm" disabled={praca} onClick={() => void pobierz()}>
            <DownloadSimple size={14} /> {t.md.pobierz}
          </button>
          <label className={`ka-pill is-ghost is-sm kp-plik${praca ? ' is-disabled' : ''}`}>
            <FileText size={14} /> {t.md.wczytaj}
            <input type="file" multiple accept=".md,.zip" disabled={praca} onChange={(e) => void wczytaj(e.target.files).finally(() => (e.target.value = ''))} />
          </label>
        </span>
      }
    >
      {praca && (
        <p role="status" className="kp-meta">
          <CircleNotch size={14} className="ka-spin" /> {t.md.pracuje}
        </p>
      )}
      {blad && (
        <p role="alert" className="kw-blad">
          {blad}
        </p>
      )}
      {wynik && (
        <div className="kp-wynik-md" role="status">
          <p className="kp-meta">{wynik.opis}</p>
          {wynik.uwagi.length > 0 && (
            <ul className="kp-wersje">
              {wynik.uwagi.slice(0, 10).map((u, i) => (
                <li key={i}>{u}</li>
              ))}
            </ul>
          )}
          {wynik.pominiete.length > 0 && (
            <details>
              <summary className="kp-meta">{t.md.pominiete(wynik.pominiete.length)}</summary>
              <ul className="kp-wersje">
                {wynik.pominiete.slice(0, 30).map((u, i) => (
                  <li key={i}>{u}</li>
                ))}
              </ul>
            </details>
          )}
        </div>
      )}
      {kopia && (
        <UstWiersz
          ikona={<Folder size={18} />}
          nazwa={t.md.kopia}
          opis={
            <>
              {t.md.kopiaOpis}
              <code className="kp-folder">{kopia.folder}</code>
              {kopia.zapisano ? t.md.ostatnio(kiedy(kopia.zapisano)) : t.md.nicNieZapisal}
              {t.md.sejf}
            </>
          }
        />
      )}
      {zmiany.length > 0 && (
        <div className="kp-zmiany-md" role="status">
          <p className="kp-meta">
            {t.md.zmiany(plikow(zmiany.length), `${zmiany.slice(0, 5).join(', ')}${zmiany.length > 5 ? '…' : ''}`)}
          </p>
          <span className="kp-pewny">
            <button type="button" className="ka-pill is-sm" disabled={praca} onClick={() => void robie(async () => przyjmij(await apiAi.wczytajKopie()), t.md.nieWczytanoZmian)}>
              <Check size={14} /> {t.md.wczytajZmiany}
            </button>
            <button
              type="button"
              className="ka-pill is-ghost is-sm"
              disabled={praca}
              onClick={() =>
                void robie(async () => {
                  setKopia(await apiAi.zostawKopieKamila());
                  toast(t.md.wersjaKamila);
                }, t.md.nieZapisanoKopii)
              }
            >
              {t.md.zostaw}
            </button>
          </span>
        </div>
      )}
    </UstGrupa>
  );
}

function WierszFaktu({ f, zrob }: { f: FaktApi; zrob: Zrob }) {
  const [edycja, setEdycja] = useState<string | null>(null);
  const [historia, setHistoria] = useState<HistoriaFaktu | null>(null);
  const [otwarta, setOtwarta] = useState(false);
  const aktualny = f.stan === 'aktualny';

  const pokazHistorie = async () => {
    if (otwarta) return setOtwarta(false);
    setOtwarta(true);
    try {
      setHistoria(await apiAi.historiaFaktu(f.id));
    } catch {
      setHistoria(null);
    }
  };

  const przypnij = (tak: boolean) => void zrob(() => apiAi.przypnijFakt(f.id, tak), tak ? t.fakt.przypieto : t.fakt.odpieto, () => apiAi.przypnijFakt(f.id, !tak));

  const opis = [
    f.przypiety ? t.fakt.przypiety : null,
    f.rodzaj === 'ustalenie' && f.kto_obiecal ? t.fakt.obiecal(f.kto_obiecal) : null,
    f.rodzaj === 'ustalenie' && f.termin ? t.fakt.termin(new Date(f.termin).toLocaleDateString(LOKALIZACJA)) : null,
    ZAKRES[f.zakres],
    aktualny ? kiedy(f.zmieniono) : t.stanFaktu(f.stan),
    aktualny && f.o_pytaniu ? t.fakt.oPytaniu(f.o_pytaniu) : null,
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <div className="kp-fakt">
      <UstWiersz
        ikona={f.rodzaj === 'lekcja' ? <Iskry size={18} /> : f.rodzaj === 'ustalenie' ? <Check size={18} /> : f.zakres === 'osoba' ? <Osoba size={18} /> : <UsersThree size={18} />}
        nazwa={
          edycja !== null ? (
            <form
              className="kw-dodaj"
              onSubmit={(e) => {
                e.preventDefault();
                const tekst = edycja.trim();
                if (tekst && tekst !== f.tekst) void zrob(() => apiAi.poprawFakt(f.id, tekst), t.fakt.poprawione, () => apiAi.cofnijFakt(f.id));
                setEdycja(null);
              }}
            >
              <input className="ks-input is-wide" autoFocus value={edycja} maxLength={500} onChange={(e) => setEdycja(e.target.value)} aria-label={t.fakt.nowaTresc} />
              <button type="submit" className="ka-pill is-sm">
                {T.wspolne.zapisz}
              </button>
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setEdycja(null)}>
                {T.wspolne.anuluj}
              </button>
            </form>
          ) : (
            <span className={`is-plain${f.zrobione ? ' kw-wykluczona' : ''}`}>{f.tekst}</span>
          )
        }
        opis={opis}
      >
        {aktualny && f.rodzaj === 'ustalenie' && (
          <label className="kp-zrobione">
            <input type="checkbox" checked={f.zrobione} onChange={(e) => zrob(() => apiAi.zrobione(f.id, e.target.checked))} /> {t.fakt.zrobione}
          </label>
        )}
        {aktualny && edycja === null && (
          <button type="button" className="ka-ib" aria-label={t.fakt.poprawCo(f.tekst)} title={t.fakt.popraw} onClick={() => setEdycja(f.tekst)}>
            <PencilSimple size={16} />
          </button>
        )}
        <button type="button" className="ka-ib" aria-label={t.fakt.historiaCo(f.tekst)} title={t.fakt.historiaTytul} aria-expanded={otwarta} onClick={pokazHistorie}>
          <Historia size={16} />
        </button>
        {aktualny ? (
          <button
            type="button"
            className="ka-ib"
            aria-label={t.fakt.zapomnijCo(f.tekst)}
            title={t.fakt.zapomnij}
            onClick={() => zrob(() => apiAi.zapomnijFakt(f.id), t.fakt.zapomnial, () => apiAi.cofnijFakt(f.id))}
          >
            <Trash size={16} />
          </button>
        ) : (
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => zrob(() => apiAi.cofnijFakt(f.id), t.fakt.przywrocone)}>
            {t.fakt.przywroc}
          </button>
        )}
        {edycja === null && (
          <MenuElementu
            etykieta={T.aplikacja.menuZlecenia.wiecej(f.tekst)}
            obszar=".kp-fakt"
            klasa="ka-wiecej"
            pozycje={() =>
              zIkonami(
                menuFaktu(
                  { aktualny, zakres: f.zakres, lekcja: f.rodzaj === 'lekcja', przypiety: f.przypiety },
                  {
                    przypnij: () => przypnij(!f.przypiety),
                    popraw: () => setEdycja(f.tekst),
                    przenies: (gdzie) => void zrob(() => apiAi.przeniesFakt(f.id, gdzie), gdzie === 'zespol' ? t.fakt.widziZespol : t.fakt.widzisz, () => apiAi.cofnijFakt(f.id)),
                    historia: () => void (otwarta || pokazHistorie()),
                    zapomnij: () => void zrob(() => apiAi.zapomnijFakt(f.id), t.fakt.zapomnial, () => apiAi.cofnijFakt(f.id)),
                    przywroc: () => void zrob(() => apiAi.cofnijFakt(f.id), t.fakt.przywrocone),
                  },
                ),
              )
            }
          />
        )}
      </UstWiersz>
      {otwarta && (
        <div className="kp-historia">
          {aktualny && f.rodzaj !== 'lekcja' && f.zakres !== 'zespol' && (
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => zrob(() => apiAi.przeniesFakt(f.id, 'zespol'), t.fakt.widziZespol, () => apiAi.cofnijFakt(f.id))}>
              <UsersThree size={14} /> {t.fakt.pokazZespolowi}
            </button>
          )}
          {aktualny && f.rodzaj !== 'lekcja' && f.zakres === 'zespol' && (
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => zrob(() => apiAi.przeniesFakt(f.id, 'osoba'), t.fakt.widzisz, () => apiAi.cofnijFakt(f.id))}>
              <Osoba size={14} /> {t.fakt.tylkoDlaMnie}
            </button>
          )}
          {historia === null ? (
            <p className="kw-pusto">
              <CircleNotch size={14} className="ka-spin" /> {t.fakt.wczytujeHistorie}
            </p>
          ) : (
            <>
              {historia.zrodla.length > 0 && (
                <p className="kp-meta">
                  {t.fakt.skad}{' '}
                  {historia.zrodla
                    .map((z) => [z.opis, z.kanal ? KANAL[z.kanal] ?? z.kanal : null, z.kto, kiedy(z.kiedy)].filter(Boolean).join(', '))
                    .join(' · ')}
                </p>
              )}
              {historia.wersje.length > 0 ? (
                <ol className="kp-wersje">
                  {historia.wersje.map((w, i) => (
                    <li key={i}>
                      <span>{w.tekst || <i>{t.fakt.pusto}</i>}</span>
                      <small>
                        {kiedy(w.zapisano)}
                        {w.kto ? ` · ${w.kto}` : ''}
                        {w.powod_zmiany ? ` · ${w.powod_zmiany}` : ''}
                      </small>
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="kp-meta">{t.fakt.bezWersji}</p>
              )}
              {historia.wersje.length > 0 && aktualny && (
                <button type="button" className="ka-pill is-ghost is-sm" onClick={() => zrob(() => apiAi.cofnijFakt(f.id), t.fakt.cofnieto)}>
                  {t.fakt.cofnijOstatnia}
                </button>
              )}
              <UsunNaZawsze co={t.usun.wpis} onUsun={() => void zrob(() => apiAi.usunFakt(f.id), t.fakt.usunieto)} />
            </>
          )}
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------- Firma */

export function FirmaKamila(props: Props) {
  return naZywo() ? <EkranFirmy {...props} /> : <p>{t.firma.tylkoWAplikacji}</p>;
}

const DLUGIE = new Set(['adres', 'podpis', 'styl', 'warunki', 'rabaty']);
const PODPOWIEDZ: Record<string, string> = t.firma.podpowiedz;

function EkranFirmy({ toast }: Props) {
  const [stan, setStan] = useState<StanFirmy | null>(null);
  const [szkic, setSzkic] = useState<Record<string, string>>({});
  const [blad, setBlad] = useState<string | null>(null);
  const [zapis, setZapis] = useState(false);
  const [szukaj, setSzukaj] = useState('');
  const [wynikImportu, setWynikImportu] = useState<string | null>(null);

  const przyjmij = (s: StanFirmy) => {
    setStan(s);
    setSzkic(Object.fromEntries(s.dane.map((d) => [d.klucz, d.wartosc ?? ''])));
    setBlad(null);
  };

  const odswiez = useCallback(async () => {
    try {
      przyjmij(await apiAi.firma());
    } catch (e) {
      setBlad(bladTekst(e, t.firma.nieWczytano));
    }
  }, []);

  useEffect(() => {
    void odswiez();
  }, [odswiez]);
  useGdyKomputerWroci(stan ? null : odswiez);

  // Szukanie w cenniku: odświeża tylko listę pozycji, nie rusza niezapisanych danych firmy.
  useEffect(() => {
    if (!stan) return;
    let aktualne = true; // odpowiedź na poprzednie słowo nie nadpisuje nowszej
    const zegar = setTimeout(() => {
      apiAi
        .firma(szukaj.trim() || undefined)
        .then((s) => {
          if (!aktualne) return;
          setStan((p) => (p ? { ...p, cennik: s.cennik, wersje_cennika: s.wersje_cennika } : s));
          setBlad(null);
        })
        .catch((e) => aktualne && setBlad(bladTekst(e, t.firma.nieWczytanoCennika)));
    }, 250);
    return () => {
      aktualne = false;
      clearTimeout(zegar);
    };
  }, [szukaj]);

  if (!stan) return <Wczytuje blad={blad} co={t.firma.co} onPonow={odswiez} />;

  const zmienione = stan.dane.filter((d) => (szkic[d.klucz] ?? '').trim() !== (d.wartosc ?? ''));

  const zapisz = async () => {
    if (!zmienione.length) return;
    setZapis(true);
    const klucze = zmienione.map((d) => d.klucz);
    try {
      przyjmij(await apiAi.zmienFirme(Object.fromEntries(zmienione.map((d) => [d.klucz, szkic[d.klucz].trim() || null]))));
      toast(t.firma.zapisane(zmienione.map((d) => d.etykieta).join(', ')), () => {
        void (async () => {
          try {
            let s: StanFirmy | null = null;
            for (const k of klucze) s = await apiAi.cofnijFirme(k);
            if (s) przyjmij(s);
          } catch (e) {
            setBlad(bladTekst(e, t.nieCofnieto));
          }
        })();
      });
    } catch (e) {
      setBlad(bladTekst(e, t.nieZapisano));
    } finally {
      setZapis(false);
    }
  };

  const cennik = async (akcja: () => Promise<unknown>, komunikat: string) => {
    try {
      await akcja();
      przyjmij(await apiAi.firma(szukaj.trim() || undefined));
      toast(komunikat);
    } catch (e) {
      setBlad(bladTekst(e, t.firma.nieZmienionoCennika));
    }
  };

  const wgraj = async (plik: File | undefined) => {
    if (!plik) return;
    setWynikImportu(null);
    if (plik.size > 5 * 1024 * 1024) return setBlad(t.firma.plikZaDuzy);
    try {
      const w = await apiAi.wgrajCennik(plik.name, await doBase64(plik));
      setWynikImportu(w.pominiete.length ? `${w.opis}${t.firma.pominieteWiersze(`${w.pominiete.slice(0, 5).join('; ')}${w.pominiete.length > 5 ? '…' : ''}`)}` : w.opis);
      przyjmij(await apiAi.firma(szukaj.trim() || undefined));
      toast(t.firma.cennikWczytany(plik.name, pozycji(w.cennik.ile)), () => void cennik(() => apiAi.cofnijCennik(), t.firma.wrocilCennik));
    } catch (e) {
      setBlad(bladTekst(e, t.firma.nieWczytanoCennika));
    }
  };

  return (
    <div className="kw">
      {blad && (
        <p role="alert" className="kw-blad">
          {blad}
        </p>
      )}
      <UstGrupa
        tytul={t.firma.dane}
        opis={t.firma.daneOpis}
        akcja={
          <button type="button" className="ka-pill is-sm" disabled={!zmienione.length || zapis} onClick={zapisz}>
            {zapis ? <CircleNotch size={14} className="ka-spin" /> : <Check size={14} />} {t.firma.zapisz(zmienione.length)}
          </button>
        }
      >
        {stan.dane.map((d) => (
          <PoleFirmy key={d.klucz} d={d} wartosc={szkic[d.klucz] ?? ''} onZmien={(v) => setSzkic((s) => ({ ...s, [d.klucz]: v }))} onCofnij={async () => {
            try {
              przyjmij(await apiAi.cofnijFirme(d.klucz));
              toast(t.firma.wrocila(d.etykieta));
            } catch (e) {
              setBlad(bladTekst(e, t.nieCofnieto));
            }
          }} />
        ))}
      </UstGrupa>

      <UstGrupa
        tytul={t.firma.cennik}
        opis={t.firma.cennikOpis}
        akcja={
          <label className="ka-pill is-ghost is-sm kp-plik">
            <FileXls size={14} /> {t.firma.wczytajPlik}
            <input type="file" accept=".csv,.xlsx,.txt" onChange={(e) => void wgraj(e.target.files?.[0]).finally(() => (e.target.value = ''))} />
          </label>
        }
      >
        {wynikImportu && <p className="kp-meta">{wynikImportu}</p>}
        {stan.cennik ? (
          <>
            <p className="kp-meta">
              {stan.cennik.plik} · {pozycji(stan.cennik.ile)} · {kiedy(stan.cennik.zapisano)}
            </p>
            <label className="kw-szukaj">
              <MagnifyingGlass size={16} aria-hidden="true" />
              <input value={szukaj} onChange={(e) => setSzukaj(e.target.value)} placeholder={t.firma.szukaj} aria-label={t.firma.szukaj} />
            </label>
            {stan.cennik.pozycje.length ? (
              <div className="kp-tabela">
                <table>
                  <thead>
                    <tr>
                      <th>{t.firma.usluga}</th>
                      <th>{t.firma.cenaNetto}</th>
                      <th>{t.firma.jednostka}</th>
                      <th>{t.firma.vat}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {stan.cennik.pozycje.map((p, i) => (
                      <tr key={`${p.kod ?? ''}${p.nazwa}${i}`}>
                        <td>{p.nazwa}</td>
                        <td className="kp-cena">{p.cena}</td>
                        <td>{p.jednostka ?? ''}</td>
                        <td>{p.vat ?? ''}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="kw-pusto">{t.pamiec.nicNiePasuje}</p>
            )}
          </>
        ) : (
          <p className="kw-pusto">{t.firma.brakCennika}</p>
        )}
      </UstGrupa>

      {stan.wersje_cennika.length > 0 && (
        <UstGrupa tytul={t.firma.wczytane} opis={t.firma.wczytaneOpis}>
          {stan.wersje_cennika.map((w) => (
            <UstWiersz
              key={w.id}
              ikona={<Receipt size={18} />}
              nazwa={<span className={w.cofniety ? 'kw-wykluczona' : undefined}>{w.plik}</span>}
              opis={[kiedy(w.zapisano), w.autor, w.aktualny ? t.firma.obowiazuje : w.cofniety ? t.firma.cofniety : t.firma.starszy].filter(Boolean).join(' · ')}
            >
              {w.aktualny && (
                <button type="button" className="ka-pill is-ghost is-sm" onClick={() => cennik(() => apiAi.cofnijCennik(), t.firma.wrocilCennik)}>
                  {t.firma.cofnij}
                </button>
              )}
              {w.cofniety && (
                <button type="button" className="ka-pill is-ghost is-sm" onClick={() => cennik(() => apiAi.przywrocCennik(w.id), t.firma.przywrocony)}>
                  {t.fakt.przywroc}
                </button>
              )}
              <UsunNaZawsze co={t.usun.plik} onUsun={() => void cennik(() => apiAi.usunCennik(w.id), t.firma.usuniety)} />
            </UstWiersz>
          ))}
        </UstGrupa>
      )}
    </div>
  );
}

function PoleFirmy({ d, wartosc, onZmien, onCofnij }: { d: DanaFirmy; wartosc: string; onZmien: (v: string) => void; onCofnij: () => void }) {
  const [historia, setHistoria] = useState<ZmianaFirmy[] | null>(null);
  const [otwarta, setOtwarta] = useState(false);
  const pokaz = async () => {
    if (otwarta) return setOtwarta(false);
    setOtwarta(true);
    setHistoria(null);
    try {
      setHistoria(await apiAi.historiaFirmy(d.klucz));
    } catch {
      setHistoria([]);
    }
  };
  const uwagi: ReactNode[] = [
    ...(d.chroniona ? [t.firma.chronionaUwaga] : []),
    ...d.w_zespolach.map((z) => t.firma.wZespole(z.zespol, z.wartosc ?? null)),
  ];
  const pole =
    DLUGIE.has(d.klucz) ? (
      <PoleGlosem className="ks-textarea" rows={d.klucz === 'adres' ? 2 : 3} value={wartosc} placeholder={PODPOWIEDZ[d.klucz]} aria-label={d.etykieta} onTekst={onZmien} />
    ) : (
      <input className="ks-input is-wide" value={wartosc} placeholder={PODPOWIEDZ[d.klucz] ?? ''} aria-label={d.etykieta} onChange={(e) => onZmien(e.target.value)} />
    );
  return (
    <div className="kp-pole">
      <div className="kp-pole-gora">
        <label>
          <b>{d.etykieta}</b>
          {d.chroniona && <small className="kp-chronione">{t.firma.chronione}</small>}
        </label>
        <button type="button" className="ka-ib" aria-label={t.fakt.historiaCo(d.etykieta)} title={t.firma.historiaZmian} aria-expanded={otwarta} onClick={pokaz}>
          <Historia size={16} />
        </button>
      </div>
      {pole}
      {uwagi.map((u, i) => (
        <small key={i} className="kp-meta">
          {u}
        </small>
      ))}
      {d.uwagi.map((u) => (
        <small key={u} role="alert" className="kw-blad">
          {u}
        </small>
      ))}
      {otwarta && (
        <div className="kp-historia">
          {historia === null ? (
            <p className="kw-pusto">
              <CircleNotch size={14} className="ka-spin" /> {T.wspolne.wczytuje}
            </p>
          ) : historia.length === 0 ? (
            <p className="kp-meta">{t.firma.bezZmian}</p>
          ) : (
            <>
              <ol className="kp-wersje">
                {historia.slice(0, 20).map((h) => (
                  <li key={h.id}>
                    <span>
                      {h.stara ?? t.fakt.pusto} → {h.nowa ?? t.fakt.pusto}
                    </span>
                    <small>{[kiedy(h.zapisano), h.autor, h.zrodlo].filter(Boolean).join(' · ')}</small>
                  </li>
                ))}
              </ol>
              <button
                type="button"
                className="ka-pill is-ghost is-sm"
                onClick={() => {
                  onCofnij();
                  setOtwarta(false);
                }}
              >
                {t.fakt.cofnijOstatnia}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
