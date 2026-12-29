/*
 * „Umiejętności” (sekcja Wiedza): jak Kamil robi powtarzalną pracę. Umiejętność to kroki i, gdy trzeba, pliki
 * (wzory, skrypty). Własne: nowa, zmiana, wersje, paczka .zip, usunięcie. Gotowe dla biura: włącz, wyłącz, zmień.
 * „Użyj” otwiera nowe zlecenie z wybraną umiejętnością; wysyła je człowiek.
 */
import { useCallback, useEffect, useState } from 'react';
import { apiAi, BladApi, type GotowaUmiejetnosc, type PlikUmiejetnosci, type UmiejetnoscApi, type WersjaProcedury } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { CaretRight, CircleNotch, DownloadSimple, FileText, MagnifyingGlass, Oko, Paperclip, PencilSimple, Plus, Rozdzka, Trash } from '../ui/ikony';
import { pasujeDo } from '../ui/szukanie';
import { T } from '../i18n';
import { BladWczytania } from './BladWczytania';
import { Przelacznik, Segmenty, UstGrupa, UstWiersz } from './czesci';
import { rozmiar } from './Pliki';
import { useTrwaDyktowanie } from './Dyktowanie';
import { GotowiSpecjalisci } from './GotowiSpecjalisci';
import { PoleGlosem } from './PoleGlosem';
import { MenuElementu } from './MenuElementu';
import { menuUmiejetnosci } from './menuElementow';
import { pobierz, zIkonami } from './ikonyMenu';
import { doBase64, kiedy, UsunNaZawsze, Wczytuje } from './WiedzaKamila';
import { naZywo, type UstCtx } from './Ustawienia';
import { useGdyKomputerWroci } from '../onboarding/powrotKomputera';
import { pilotAktywny } from '../onboarding/telefon';

const t = T.umiejetnosci;
const MAX_PACZKI = 10 * 1024 * 1024;

type Props = { toast: UstCtx['toast']; zacznij: UstCtx['zacznij']; pokazKamilowi?: UstCtx['pokazKamilowi'] };
type Zrob = (akcja: () => Promise<unknown>, komunikat?: string) => Promise<boolean>;

/** Umiejętności, z których Kamil teraz korzysta: własne i włączone gotowe (menu „+” w polu wpisu). */
export async function wlaczoneUmiejetnosci(): Promise<{ nazwa: string; opis: string }[]> {
  const [wlasne, gotowe] = await Promise.all([apiAi.umiejetnosci(), apiAi.gotoweUmiejetnosci()]);
  return [
    ...wlasne.filter((u) => u.wlaczona !== false).map(({ nazwa, opis }) => ({ nazwa, opis })),
    ...gotowe.filter((g) => g.wlaczona && !g.zmieniona).map((g) => ({ nazwa: g.etykieta, opis: g.opis })),
  ];
}

export function Umiejetnosci(p: Props) {
  return naZywo() ? <Ekran {...p} /> : <p>{t.tylkoWAplikacji}</p>;
}

function Ekran({ toast, zacznij, pokazKamilowi }: Props) {
  const [wlasne, setWlasne] = useState<UmiejetnoscApi[] | null>(null);
  const [gotowe, setGotowe] = useState<GotowaUmiejetnosc[]>([]);
  const [blad, setBlad] = useState<string | null>(null);
  const [szukaj, setSzukaj] = useState('');
  const [nowa, setNowa] = useState(false);
  const [zajeta, setZajeta] = useState<{ nazwa: string; dane: string } | null>(null);

  const odswiez = useCallback(async () => {
    try {
      const [w, g] = await Promise.all([apiAi.umiejetnosci(), apiAi.gotoweUmiejetnosci()]);
      setWlasne(w);
      setGotowe(g);
      setBlad(null);
    } catch (e) {
      setBlad(trescBledu(e, t.nieWczytano));
    }
  }, []);
  useEffect(() => {
    void odswiez();
  }, [odswiez]);
  const usun = async (u: UmiejetnoscApi) => {
    try {
      const { cofnij } = await apiAi.usunUmiejetnosc(u.id);
      const wroc = (znak: string) =>
        void apiAi.przywrocUmiejetnosc(znak).then(
          () => {
            toast(T.menuElementow.umiejetnosc.przywrocono);
            void odswiez();
          },
          (e) => toast(trescBledu(e)),
        );
      toast(t.usunieta, cofnij ? () => wroc(cofnij) : undefined);
      await odswiez();
    } catch (e) {
      setBlad(trescBledu(e, T.menuElementow.nieOtwarto));
    }
  };
  useGdyKomputerWroci(wlasne ? null : odswiez);

  const zrob: Zrob = async (akcja, komunikat) => {
    try {
      await akcja();
      await odswiez();
      if (komunikat) toast(komunikat);
      return true;
    } catch (e) {
      setBlad(trescBledu(e, t.nieZapisano));
      return false;
    }
  };

  const importuj = async (nazwa: string, dane: string, zastap = false) => {
    setBlad(null);
    setZajeta(null);
    try {
      await apiAi.importUmiejetnosci(nazwa, dane, 'zespol', zastap);
      await odswiez();
      toast(t.import.wczytana(nazwa));
    } catch (e) {
      if (!zastap && e instanceof BladApi && e.kod === 409) setZajeta({ nazwa, dane });
      else setBlad(trescBledu(e, t.import.nieWczytano));
    }
  };
  const wczytaj = async (plik?: File) => {
    if (!plik) return;
    if (plik.size > MAX_PACZKI) return setBlad(t.form.zaDuze);
    try {
      await importuj(plik.name, await doBase64(plik));
    } catch (e) {
      setBlad(trescBledu(e, t.import.nieWczytano));
    }
  };

  if (!wlasne) return <Wczytuje blad={blad} co={t.co} onPonow={odswiez} />;

  const s = szukaj.trim();
  const pasuje = (u: { nazwa: string; etykieta?: string; opis: string; tresc: string }) => pasujeDo(`${u.nazwa} ${u.etykieta ?? ''} ${u.opis} ${u.tresc}`, szukaj);
  const moje = wlasne.filter(pasuje);
  const biurowe = gotowe.filter(pasuje);
  const uzyj = (umiejetnosc: string) => zacznij({ umiejetnosc });

  return (
    <div className="kw">
      {blad && (
        <p role="alert" className="kw-blad">
          {blad}
        </p>
      )}
      <label className="kw-szukaj">
        <MagnifyingGlass size={16} aria-hidden="true" />
        <input value={szukaj} onChange={(e) => setSzukaj(e.target.value)} placeholder={t.szukaj} aria-label={t.szukaj} />
      </label>

      {s && !moje.length && !biurowe.length && <p className="kw-pusto">{t.nicNiePasuje}</p>}

      {(!s || moje.length > 0) && (
        <UstGrupa
          tytul={t.twoje(moje.length)}
          akcja={
            <span className="ku-akcje">
              <label className="ka-pill is-ghost is-sm kp-plik" title={t.wczytajOpis}>
                <FileText size={14} /> {t.wczytaj}
                <input type="file" accept=".zip,.md" onChange={(e) => void wczytaj(e.target.files?.[0]).finally(() => (e.target.value = ''))} />
              </label>
              {pokazKamilowi && (
                <button type="button" className="ka-pill is-ghost is-sm" onClick={pokazKamilowi}>
                  <Oko size={14} /> {T.pokaz.nazwa}
                </button>
              )}
              {!nowa && (
                <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setNowa(true)}>
                  <Plus size={14} /> {t.nowa}
                </button>
              )}
            </span>
          }
        >
          {zajeta && (
            <div className="ku-pytanie" role="alert">
              <p>{t.import.zajeta}</p>
              <span className="ku-akcje">
                <button type="button" className="ka-pill is-sm" onClick={() => void importuj(zajeta.nazwa, zajeta.dane, true)}>
                  {t.import.zastap}
                </button>
                <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setZajeta(null)}>
                  {t.import.nie}
                </button>
              </span>
            </div>
          )}
          {nowa && <Edycja zrob={zrob} onKoniec={() => setNowa(false)} />}
          {moje.map((u) => (
            <Wlasna key={u.id} u={u} zrob={zrob} onUzyj={() => uzyj(u.nazwa)} onUsun={() => void usun(u)} />
          ))}
          {!moje.length && !nowa && (
            <div className="ku-pusto">
              <b>{t.puste}</b>
              <p>{t.pusteOpis}</p>
              <button type="button" className="ka-pill is-sm" onClick={() => zacznij({ tekst: t.pokazTekst })}>
                {t.pokaz}
              </button>
              {pokazKamilowi && (
                <button type="button" className="ka-pill is-ghost is-sm" onClick={pokazKamilowi}>
                  <Oko size={14} /> {T.pokaz.nazwa}
                </button>
              )}
            </div>
          )}
        </UstGrupa>
      )}

      <GotowiSpecjalisci szukaj={szukaj} toast={toast} zacznij={zacznij} />

      {biurowe.length > 0 && (
        <UstGrupa tytul={t.gotowe} opis={t.gotoweOpis}>
          {biurowe.map((g) => (
            <Gotowa key={g.klucz} g={g} zrob={zrob} onUzyj={() => uzyj(g.etykieta)} />
          ))}
        </UstGrupa>
      )}
    </div>
  );
}

function PrzyciskRozwin({ nazwa, otwarta, onClick }: { nazwa: string; otwarta: boolean; onClick: () => void }) {
  return (
    <button type="button" className={`ka-ib ku-strzalka${otwarta ? ' is-on' : ''}`} aria-expanded={otwarta} aria-label={t.pokazCo(nazwa)} onClick={onClick}>
      <CaretRight size={16} />
    </button>
  );
}

function Pliki({ pliki, adres }: { pliki: PlikUmiejetnosci[]; adres?: (sciezka: string) => string }) {
  if (!pliki.length) return null;
  return (
    <ul className="ku-pliki" aria-label={t.pliki}>
      {pliki.map((p) => (
        <li key={p.sciezka}>
          <FileText size={14} />
          {adres ? (
            <a href={adres(p.sciezka)} download>
              {p.sciezka}
            </a>
          ) : (
            <span>{p.sciezka}</span>
          )}
          <small>{p.skrypt ? `${rozmiar(p.rozmiar)} · ${t.skrypt}` : rozmiar(p.rozmiar)}</small>
        </li>
      ))}
    </ul>
  );
}

function Wlasna({ u, zrob, onUzyj, onUsun }: { u: UmiejetnoscApi; zrob: Zrob; onUzyj: () => void; onUsun: () => void }) {
  const [tryb, setTryb] = useState<'zwinieta' | 'szczegoly' | 'edycja' | 'wersje'>('zwinieta');
  const przelacz = (n: typeof tryb) => setTryb((x) => (x === n ? 'zwinieta' : n));
  const wlaczona = u.wlaczona !== false;
  const ustaw = (v: boolean) => void zrob(() => apiAi.przelaczUmiejetnosc(u.id, v));
  const meta = [wlaczona ? null : t.wylaczona, t.wersja(u.wersja), u.zakres === 'osoba' ? t.tylkoTy : t.zespol, u.pliki.length ? t.plikow(u.pliki.length) : null].filter(Boolean).join(' · ');
  return (
    <div className="kp-fakt">
      <UstWiersz
        ikona={<Rozdzka size={18} />}
        nazwa={u.nazwa}
        opis={
          <>
            {u.opis}
            <span className="ku-meta">{meta}</span>
          </>
        }
      >
        {wlaczona && (
          <button type="button" className="ka-pill is-sm" aria-label={t.uzyjCo(u.nazwa)} onClick={onUzyj}>
            {t.uzyj}
          </button>
        )}
        <Przelacznik wl={wlaczona} onZmien={ustaw} etykieta={t.wlacz(u.nazwa)} />
        <button type="button" className="ka-ib" aria-label={t.zmienCo(u.nazwa)} title={t.zmien} onClick={() => przelacz('edycja')}>
          <PencilSimple size={16} />
        </button>
        <PrzyciskRozwin nazwa={u.nazwa} otwarta={tryb === 'szczegoly' || tryb === 'wersje'} onClick={() => setTryb((x) => (x === 'szczegoly' || x === 'wersje' ? 'zwinieta' : 'szczegoly'))} />
        <MenuElementu
          etykieta={T.aplikacja.menuZlecenia.wiecej(u.nazwa)}
          obszar=".kp-fakt"
          klasa="ka-wiecej"
          pozycje={() =>
            zIkonami(
              menuUmiejetnosci({
                uzyj: wlaczona && onUzyj,
                [wlaczona ? 'wylacz' : 'wlacz']: () => ustaw(!wlaczona),
                popraw: () => setTryb('edycja'),
                podglad: () => setTryb('szczegoly'),
                wersje: () => setTryb('wersje'),
                pobierz: !pilotAktywny() && (() => pobierz(apiAi.adresPaczki(u.id))),
                usun: onUsun,
              }),
            )
          }
        />
      </UstWiersz>
      {tryb === 'edycja' && <Edycja u={u} zrob={zrob} onKoniec={() => setTryb('zwinieta')} />}
      {(tryb === 'szczegoly' || tryb === 'wersje') && (
        <div className="ku-szczegoly">
          <pre>{u.tresc}</pre>
          <Pliki pliki={u.pliki} adres={pilotAktywny() ? undefined : (sciezka) => apiAi.adresPlikuUmiejetnosci(u.id, sciezka)} />
          <span className="ku-akcje">
            {/* Link działa tylko tam, gdzie jest serwer Kamila, czyli na komputerze. */}
            {!pilotAktywny() && (
              <a className="ka-pill is-ghost is-sm" href={apiAi.adresPaczki(u.id)} download>
                <DownloadSimple size={14} /> {t.pobierz}
              </a>
            )}
            <button type="button" className="ka-pill is-ghost is-sm" aria-expanded={tryb === 'wersje'} onClick={() => setTryb((x) => (x === 'wersje' ? 'szczegoly' : 'wersje'))}>
              {t.wersje}
            </button>
            <UsunNaZawsze co={t.ta} onUsun={onUsun} />
          </span>
          {tryb === 'wersje' && <Wersje key={u.wersja} id={u.id} nazwa={u.nazwa} zrob={zrob} />}
        </div>
      )}
    </div>
  );
}

function Wersje({ id, nazwa, zrob }: { id: number; nazwa: string; zrob: Zrob }) {
  const [wersje, setWersje] = useState<WersjaProcedury[] | 'blad' | null>(null);
  const wczytaj = useCallback(() => apiAi.historiaProcedury(nazwa, id).then(setWersje, () => setWersje('blad')), [id, nazwa]);
  useEffect(() => {
    void wczytaj();
  }, [wczytaj]);
  if (wersje === null)
    return (
      <p className="kw-pusto">
        <CircleNotch size={14} className="ka-spin" /> {t.wczytujeWersje}
      </p>
    );
  if (wersje === 'blad') return <BladWczytania blad={t.bezWersji} onPonow={wczytaj} />;
  return (
    <ol className="kp-wersje">
      {wersje.map((w) => (
        <li key={w.wersja}>
          <span>
            {t.wersjaNr(w.wersja)}
            {w.obecna ? t.obecna : ''}
          </span>
          <small>
            {kiedy(w.zapisano)}
            {w.powod ? t.potem(w.powod) : ''}
          </small>
          {w.tresc && !w.obecna && <pre>{w.tresc}</pre>}
          {!w.obecna && (
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => void zrob(() => apiAi.przywrocProcedure(nazwa, w.wersja, id), t.przywrocona(w.wersja))}>
              {t.przywroc}
            </button>
          )}
        </li>
      ))}
    </ol>
  );
}

function Gotowa({ g, zrob, onUzyj }: { g: GotowaUmiejetnosc; zrob: Zrob; onUzyj: () => void }) {
  const [tryb, setTryb] = useState<'zwinieta' | 'szczegoly' | 'edycja'>('zwinieta');
  if (g.zmieniona) return <UstWiersz ikona={<Rozdzka size={18} />} nazwa={g.etykieta} opis={t.wlasnaWersja} />;
  return (
    <div className="kp-fakt">
      <UstWiersz ikona={<Rozdzka size={18} />} nazwa={g.etykieta} opis={g.opis}>
        {g.wlaczona && (
          <button type="button" className="ka-pill is-ghost is-sm" aria-label={t.uzyjCo(g.etykieta)} onClick={onUzyj}>
            {t.uzyj}
          </button>
        )}
        <Przelacznik wl={g.wlaczona} onZmien={(v) => void zrob(() => apiAi.przelaczGotowa(g.klucz, v))} etykieta={t.wlacz(g.etykieta)} />
        <PrzyciskRozwin nazwa={g.etykieta} otwarta={tryb !== 'zwinieta'} onClick={() => setTryb((x) => (x === 'zwinieta' ? 'szczegoly' : 'zwinieta'))} />
      </UstWiersz>
      {tryb === 'edycja' && <Edycja g={g} zrob={zrob} onKoniec={() => setTryb('zwinieta')} />}
      {tryb === 'szczegoly' && (
        <div className="ku-szczegoly">
          <pre>{g.tresc}</pre>
          <Pliki pliki={g.pliki} />
          <button type="button" className="ka-pill is-ghost is-sm" aria-label={t.zmienCo(g.etykieta)} onClick={() => setTryb('edycja')}>
            <PencilSimple size={14} /> {t.zmien}
          </button>
        </div>
      )}
    </div>
  );
}

/** Nowa umiejętność, nowa wersja własnej (`u`) albo własna wersja gotowej (`g`, ta sama nazwa). */
function Edycja({ u, g, zrob, onKoniec }: { u?: UmiejetnoscApi; g?: GotowaUmiejetnosc; zrob: Zrob; onKoniec: () => void }) {
  const wzor = u ?? g;
  const [nazwa, setNazwa] = useState(wzor?.nazwa ?? '');
  const [opis, setOpis] = useState(wzor?.opis ?? '');
  const [tresc, setTresc] = useState(wzor?.tresc ?? '');
  const [zakres, setZakres] = useState<'osoba' | 'zespol'>(u?.zakres === 'osoba' ? 'osoba' : 'zespol');
  const [nowe, setNowe] = useState<File[]>([]);
  const [usuniete, setUsuniete] = useState<string[]>([]);
  const [zapis, setZapis] = useState(false);
  const dyktuje = useTrwaDyktowanie();
  const stare = (wzor?.pliki ?? []).filter((p) => !usuniete.includes(p.sciezka) && !nowe.some((n) => n.name === p.sciezka));
  const zaDuze = [...stare.map((p) => p.rozmiar), ...nowe.map((n) => n.size)].reduce((a, b) => a + b, 0) > MAX_PACZKI;

  const zapisz = async () => {
    setZapis(true);
    const ok = await zrob(
      async () =>
        apiAi.zapiszUmiejetnosc({
          nazwa: nazwa.trim(),
          opis: opis.trim(),
          tresc: tresc.trim(),
          zakres,
          pliki: nowe.length ? await Promise.all(nowe.map(async (n) => ({ sciezka: n.name, dane: await doBase64(n) }))) : undefined,
          usun_pliki: usuniete.length ? usuniete : undefined,
        }),
      wzor ? t.form.nowaWersja : t.form.zapisana,
    );
    // Po błędzie formularz zostaje z tym, co wpisał człowiek.
    if (ok) onKoniec();
    else setZapis(false);
  };

  return (
    <form
      className="kp-procedura ku-form"
      onSubmit={(e) => {
        e.preventDefault();
        void zapisz();
      }}
    >
      {!wzor && <input className="ks-input is-wide" autoFocus value={nazwa} maxLength={80} onChange={(e) => setNazwa(e.target.value)} placeholder={t.form.nazwa} aria-label={t.form.nazwaEtykieta} />}
      <input className="ks-input is-wide" value={opis} maxLength={300} onChange={(e) => setOpis(e.target.value)} placeholder={t.form.kiedy} aria-label={t.form.kiedyEtykieta} />
      <PoleGlosem className="ks-textarea" rows={8} maxLength={8000} value={tresc} onTekst={setTresc} placeholder={'1. …\n2. …'} aria-label={t.form.kroki} />
      {(stare.length > 0 || nowe.length > 0) && (
        <ul className="ku-pliki" aria-label={t.pliki}>
          {[...stare.map((p) => ({ n: p.sciezka, r: p.rozmiar, usun: () => setUsuniete((x) => [...x, p.sciezka]) })), ...nowe.map((f) => ({ n: f.name, r: f.size, usun: () => setNowe((x) => x.filter((y) => y !== f)) }))].map((p) => (
            <li key={p.n}>
              <FileText size={14} />
              <span>{p.n}</span>
              <small>{rozmiar(p.r)}</small>
              <button type="button" className="ka-ib is-sm" aria-label={t.form.usunPlik(p.n)} onClick={p.usun}>
                <Trash size={14} />
              </button>
            </li>
          ))}
        </ul>
      )}
      {zaDuze && (
        <p role="alert" className="kw-blad">
          {t.form.zaDuze}
        </p>
      )}
      <div className="ku-akcje">
        <button type="submit" className="ka-pill is-sm" disabled={zapis || dyktuje || zaDuze || nazwa.trim().length < 2 || !opis.trim() || !tresc.trim()}>
          {zapis && <CircleNotch size={14} className="ka-spin" />} {T.wspolne.zapisz}
        </button>
        <button type="button" className="ka-pill is-ghost is-sm" onClick={onKoniec}>
          {T.wspolne.anuluj}
        </button>
        <label className="ka-pill is-ghost is-sm kp-plik" title={t.form.plikiOpis}>
          <Paperclip size={14} /> {t.form.dodajPliki}
          <input
            type="file"
            multiple
            onChange={(e) => {
              const lista = Array.from(e.target.files ?? []);
              setNowe((x) => [...x.filter((y) => !lista.some((n) => n.name === y.name)), ...lista]);
              e.target.value = '';
            }}
          />
        </label>
        {!u && (
          <Segmenty
            etykieta={t.form.kto}
            wartosc={zakres}
            onZmien={setZakres}
            opcje={[
              { id: 'zespol', nazwa: t.form.zespol },
              { id: 'osoba', nazwa: t.form.tylkoJa },
            ]}
          />
        )}
      </div>
    </form>
  );
}
