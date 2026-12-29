/*
 * „Inne aplikacje”: podłączanie jednym kliknięciem, stan przy każdej aplikacji i jeden przycisk, który ją naprawia.
 * Zdania i wybór przycisku są w opisAplikacji.ts. Droga dla kogoś z adresem albo kluczem od informatyka jest niżej,
 * zwinięta; każdy inny brak prowadzi do Kamila, który podłącza aplikację razem z człowiekiem.
 * Klucz i sekret idą stąd raz do Kamila na tym komputerze (src/openkamil/aplikacje/api.py), tam leżą zaszyfrowane
 * i nigdy nie wracają do okna ani do AI. Kamil czyta sam; każdą zmianę w aplikacji człowiek zatwierdza na karcie.
 */
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiAi, krokBledu, type NowaAplikacja, type PodlaczonaAplikacja, type PozycjaKataloguAplikacji, type StanAplikacji } from '../onboarding/apiAi';
import { Check, CircleNotch, Klocki, MagnifyingGlass, Plus, Trash, X } from '../ui/ikony';
import { BladWczytania } from './BladWczytania';
import { Przelacznik, UstGrupa, UstWiersz } from './czesci';
import { MenuElementu } from './MenuElementu';
import { menuPolaczenia } from './menuElementow';
import { zIkonami } from './ikonyMenu';
import { StanPolaczenia } from './StanPolaczenia';
import { odpytuj } from './odpytuj';
import { useDoNaprawy } from './Rozlaczone';
import { coWNiej, doSprawdzenia, grupyKatalogu, jestWylaczona, opisAplikacji, skadDane } from './opisAplikacji';
import { kartaLogowania } from '../onboarding/powrotLogowania';
import { trescBledu } from '../onboarding/bledyApi';
import { T } from '../i18n';

const A = T.aplikacjePodlaczone;

/** Usługa z listy, adres serwera albo API z kluczem (od informatyka). */
type Wybor = PozycjaKataloguAplikacji | 'adres' | 'api';

type Karta = ReturnType<typeof kartaLogowania>;

type Props = { toast: (t: string) => void; poprosKamila: (zdanie: string) => void };

/** Co się nie udało, i zdanie dla Kamila, gdy to on może znaleźć drogę dalej. */
type Usterka = { tekst: string; prosba?: string };

function usterka(e: unknown, inaczej: string, prosba?: string): Usterka {
  const krok = krokBledu(e, A.blad);
  const zKamilem = krok === 'adres' || krok === 'inaczej' || krok === 'dane' || krok === 'konto';
  return { tekst: krok ? A.blad[krok] : trescBledu(e, inaczej), prosba: zKamilem ? prosba : undefined };
}

const adresHosta = (adres: string) => adres.replace(/^https?:\/\//, '').split('/')[0];

function Blad({ b, poprosKamila }: { b: Usterka | null; poprosKamila: (zdanie: string) => void }) {
  if (!b) return null;
  return (
    <div className="kd-przyciski is-blad">
      <p role="alert" className="kw-blad">
        {b.tekst}
      </p>
      {b.prosba && (
        <button type="button" className="ka-pill is-ghost is-sm" onClick={() => poprosKamila(b.prosba ?? '')}>
          {A.poprosKamila}
        </button>
      )}
    </div>
  );
}

export function PodlaczoneAplikacje({ toast, poprosKamila }: Props) {
  const [stan, setStan] = useState<StanAplikacji | null>(null);
  const [blad, setBlad] = useState<Usterka | null>(null);
  const [forma, setForma] = useState<Wybor | null>(null);
  const [katalog, setKatalog] = useState(false);
  /** Aplikacja, dla której czekamy na powrót z logowania w przeglądarce. */
  const [czeka, setCzeka] = useState<string | null>(null);
  /** Aplikacja, do której człowiek właśnie wpisuje klucz. */
  const [kluczDo, setKluczDo] = useState<string | null>(null);
  const [sprawdzane, setSprawdzane] = useState<string | null>(null);
  /** Usługa z listy, którą właśnie podłączamy. */
  const [podlaczana, setPodlaczana] = useState<string | null>(null);

  const odswiez = useCallback(async () => {
    try {
      const s = await apiAi.aplikacje();
      setStan(s);
      return s;
    } catch (e) {
      setBlad(usterka(e, A.nieWczytano));
      return null;
    }
  }, []);

  const ponow = async () => {
    if (await odswiez()) setBlad(null);
  };

  const sprawdz = useCallback(
    async (id: string) => {
      setSprawdzane(id);
      try {
        await apiAi.testujAplikacje(id);
        await odswiez();
      } finally {
        setSprawdzane(null);
      }
    },
    [odswiez],
  );

  // Po otwarciu ekranu: lista, a potem po kolei prawdziwy stan tych, których dawno nie sprawdzano.
  const otwarty = useRef(false);
  useEffect(() => {
    if (otwarty.current) return;
    otwarty.current = true;
    void (async () => {
      const s = await odswiez();
      for (const a of s?.aplikacje.filter((x) => doSprawdzenia(x)) ?? []) await sprawdz(a.id).catch(() => undefined);
    })();
  }, [odswiez, sprawdz]);

  // Po otwarciu logowania sprawdzamy co 2 s (najwyżej 10 minut), czy człowiek już się zalogował.
  useEffect(() => {
    if (!czeka) return;
    const start = Date.now();
    return odpytuj({
      coMs: 2000,
      pobierz: odswiez,
      wynik: (s) => {
        const a = s?.aplikacje.find((x) => x.id === czeka);
        if (a?.polaczona && !a.wygaslo && a.polaczono && Date.parse(a.polaczono) > start - 60_000) {
          toast(A.polaczono(a.nazwa));
          setCzeka(null);
        } else if (s && !a) setCzeka(null);
      },
      najdluzejMs: 600_000,
      poCzasie: () => setCzeka(null),
    });
  }, [czeka, odswiez, toast]);

  const zaloguj = async (a: PodlaczonaAplikacja, otwarta?: Karta) => {
    if (a.cudza && !window.confirm(A.cudzeLogowanie(a.nazwa, a.kto ?? A.innaOsoba))) return otwarta?.zamknij();
    setBlad(null);
    const karta = otwarta ?? kartaLogowania();
    try {
      karta.idz((await apiAi.zalogujAplikacje(a.id, !!a.cudza)).adres);
      setCzeka(a.id);
    } catch (e) {
      karta.zamknij();
      setBlad(usterka(e, A.nieZaczetoLogowania(a.nazwa), A.prosbaNaprawa(a.nazwa)));
    }
  };

  useDoNaprawy(['aplikacja'], !!stan, (id) => {
    const a = stan?.aplikacje.find((x) => x.id === id);
    const naprawa = a && opisAplikacji(a).naprawa;
    if (naprawa === 'zaloguj') void zaloguj(a!);
    else if (naprawa === 'klucz') setKluczDo(id);
  });

  const ustaw = async (a: PodlaczonaAplikacja, u: { zespol?: boolean; wlaczona?: boolean }) => {
    setBlad(null);
    try {
      await apiAi.ustawAplikacje(a.id, u);
      await odswiez();
    } catch (e) {
      setBlad(usterka(e, A.nieZapisano));
    }
  };

  const odlacz = async (a: PodlaczonaAplikacja) => {
    if (!window.confirm(A.odlaczPytanie(a.nazwa))) return;
    setBlad(null);
    try {
      await apiAi.odlaczAplikacje(a.id);
      await odswiez();
      toast(A.odlaczono(a.nazwa));
    } catch (e) {
      setBlad(usterka(e, A.nieOdlaczono));
    }
  };

  const dodana = async (a: PodlaczonaAplikacja, zalogujTeraz: boolean, otwarta?: Karta) => {
    setForma(null);
    setKatalog(false);
    setBlad(null);
    await odswiez();
    if (zalogujTeraz) return zaloguj(a, otwarta);
    otwarta?.zamknij();
    toast(a.polaczona ? A.polaczono(a.nazwa) : A.dodano(a.nazwa));
  };

  /** Klik na liście: usługa z logowaniem podłącza się od razu, formularz jest tylko, gdy trzeba coś wpisać. */
  const wybierz = async (k: Wybor) => {
    setBlad(null);
    if (typeof k === 'string' || k.logowanie === 'klucz' || k.logowanie === 'oauth_klient') return setForma(k);
    setPodlaczana(k.id);
    const karta = k.logowanie === 'oauth' ? kartaLogowania() : undefined;
    try {
      const w = await apiAi.dodajAplikacje({ katalog: k.id, zespol: false });
      await dodana(w.aplikacja, w.zaloguj, karta);
    } catch (e) {
      karta?.zamknij();
      setBlad(usterka(e, A.niePodlaczono, A.prosbaPodlacz(k.nazwa)));
    } finally {
      setPodlaczana(null);
    }
  };

  const przyciskNaprawy = (a: PodlaczonaAplikacja, naprawa: ReturnType<typeof opisAplikacji>['naprawa']) => {
    if (!naprawa || (naprawa === 'klucz' && kluczDo === a.id)) return null;
    const [napis, zrob] = {
      zaloguj: [czeka === a.id ? A.otworzPonownie : a.polaczona || a.wygaslo ? T.polaczenia.zalogujPonownie : A.zaloguj, () => void zaloguj(a)],
      klucz: [a.polaczona ? A.nowyKlucz : A.wpiszKlucz, () => setKluczDo(a.id)],
      sprawdz: [T.polaczenia.sprawdzPonownie, () => void sprawdz(a.id).catch((e) => setBlad(usterka(e, A.nieSprawdzono)))],
      kamil: [A.poprosKamila, () => poprosKamila(A.prosbaNaprawa(a.nazwa))],
    }[naprawa] as [string, () => void];
    return (
      <button type="button" className={`ka-pill is-sm${czeka === a.id || naprawa === 'sprawdz' ? ' is-ghost' : ''}`} onClick={zrob}>
        {napis}
      </button>
    );
  };

  return (
    <UstGrupa
      tytul={A.tytul}
      opis={A.opis}
      akcja={
        !forma && !katalog ? (
          <button type="button" className="ka-pill is-sm" onClick={() => setKatalog(true)}>
            <Plus size={14} /> {A.podlaczAplikacje}
          </button>
        ) : undefined
      }
    >
      {blad && !stan ? <BladWczytania blad={blad.tekst} onPonow={ponow} /> : <Blad b={blad} poprosKamila={poprosKamila} />}
      {!stan && !blad && (
        <p role="status" className="kw-wczytuje">
          <CircleNotch size={16} className="ka-spin" /> {T.wspolne.wczytuje}
        </p>
      )}
      {stan?.aplikacje.map((a) => {
        const o = opisAplikacji(a, czeka === a.id ? 'loguje' : sprawdzane === a.id ? 'sprawdzam' : undefined);
        return (
          <Fragment key={a.id}>
            <UstWiersz
              ikona={<Klocki size={18} />}
              nazwa={
                <>
                  {a.nazwa} <StanPolaczenia znak={o.znak} />
                </>
              }
              opis={a.cudza ? `${A.podlaczonaPrzez(a.kto ?? A.innaOsoba)} ${o.zdanie}` : o.zdanie}
            >
              {przyciskNaprawy(a, o.naprawa)}
              {a.polaczona && !a.wygaslo ? (
                <Przelacznik etykieta={A.korzystaZ(a.nazwa)} wl={!a.wylaczona} onZmien={(v) => ustaw(a, { wlaczona: v })} />
              ) : (
                <button type="button" className="ka-ib" aria-label={A.odlacz(a.nazwa)} title={A.odlacz(a.nazwa)} onClick={() => odlacz(a)}>
                  <Trash size={16} />
                </button>
              )}
              <MenuElementu
                etykieta={T.aplikacja.menuZlecenia.wiecej(a.nazwa)}
                obszar=".ks-row"
                klasa="ka-wiecej"
                pozycje={() =>
                  zIkonami(
                    menuPolaczenia({
                      sprawdz: a.polaczona && !a.wygaslo && !a.wylaczona && (() => void sprawdz(a.id).catch((e) => setBlad(usterka(e, A.nieSprawdzono)))),
                      // Publiczna usługa bez logowania nie ma czym łączyć się ponownie.
                      ponownie: a.logowanie !== 'brak' && (a.logowanie === 'klucz' ? () => setKluczDo(a.id) : () => void zaloguj(a)),
                      odlacz: () => void odlacz(a),
                    }),
                  )
                }
              />
            </UstWiersz>
            {kluczDo === a.id && (
              <FormaKlucza
                a={a}
                skad={skadDane({ id: a.katalog ?? '', wskazowka: '' })}
                poprosKamila={poprosKamila}
                onKoniec={() => setKluczDo(null)}
                onZapisany={async () => {
                  setKluczDo(null);
                  await odswiez();
                  toast(A.polaczono(a.nazwa));
                }}
              />
            )}
            {/* Zepsuta aplikacja: najpierw naprawa. Włączone udostępnienie zostaje widoczne, żeby dało się je wyłączyć. */}
            {a.polaczona && !jestWylaczona(a) && (o.znak !== 'nie' || a.zespol) && (
              <UstWiersz wciecie nazwa={A.calyZespol} opis={A.calyZespolOpis}>
                <Przelacznik etykieta={A.calyZespolDla(a.nazwa)} wl={a.zespol} onZmien={(v) => ustaw(a, { zespol: v })} />
              </UstWiersz>
            )}
          </Fragment>
        );
      })}
      {stan && stan.aplikacje.length === 0 && !katalog && !forma && <p className="kw-pusto">{A.pusto}</p>}
      {katalog && !forma && stan && <Katalog stan={stan} podlaczana={podlaczana} onWybierz={wybierz} poprosKamila={poprosKamila} onZamknij={() => setKatalog(false)} />}
      {forma && stan && (
        <Forma pozycja={typeof forma === 'string' ? null : forma} api={forma === 'api'} powrot={stan.powrot} poprosKamila={poprosKamila} onKoniec={() => setForma(null)} onDodana={dodana} />
      )}
    </UstGrupa>
  );
}

function FormaKlucza({
  a,
  skad,
  poprosKamila,
  onKoniec,
  onZapisany,
}: {
  a: PodlaczonaAplikacja;
  skad: string;
  poprosKamila: (zdanie: string) => void;
  onKoniec: () => void;
  onZapisany: () => Promise<void>;
}) {
  const [klucz, setKlucz] = useState('');
  const [dlaInnej, setDlaInnej] = useState(false);
  const gotowe = !!klucz.trim() && (!a.cudza || dlaInnej);
  const [praca, setPraca] = useState(false);
  const [blad, setBlad] = useState<Usterka | null>(null);
  const zapisz = async () => {
    setPraca(true);
    setBlad(null);
    try {
      await apiAi.kluczAplikacji(a.id, klucz.trim(), dlaInnej);
      await onZapisany();
    } catch (e) {
      setBlad(usterka(e, A.nieZapisano, A.prosbaNaprawa(a.nazwa)));
      setPraca(false);
    }
  };
  return (
    <form
      className="kd-form"
      aria-label={A.kluczDo(a.nazwa)}
      onSubmit={(e) => {
        e.preventDefault();
        if (gotowe && !praca) void zapisz();
      }}
    >
      <div className="kd-form-head">
        <b>{A.kluczDo(a.nazwa)}</b>
        <button type="button" className="ka-ib" aria-label={T.wspolne.zamknij} onClick={onKoniec}>
          <X size={16} />
        </button>
      </div>
      {skad && <p className="kw-opis">{skad}</p>}
      <label className="kd-pole is-szeroki">
        <span>{A.klucz}</span>
        <input className="ks-input is-wide" type="password" autoComplete="off" autoFocus value={klucz} onChange={(e) => setKlucz(e.target.value)} placeholder={A.kluczPrzyklad} />
        <small>{A.kluczDokad(adresHosta(a.adres))}</small>
      </label>
      {a.cudza && (
        <UstWiersz nazwa={A.cudzyKlucz(a.kto ?? A.innaOsoba)} opis={A.cudzyKluczOpis}>
          <Przelacznik etykieta={A.cudzyKlucz(a.kto ?? A.innaOsoba)} wl={dlaInnej} onZmien={setDlaInnej} />
        </UstWiersz>
      )}
      <Blad b={blad} poprosKamila={poprosKamila} />
      <div className="kd-przyciski">
        {!blad?.prosba && (
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => poprosKamila(A.prosbaDane(a.nazwa))}>
            {A.pomozZDanymi}
          </button>
        )}
        <button type="submit" className="ka-pill is-sm" disabled={!gotowe || praca}>
          {praca && <CircleNotch size={14} className="ka-spin" />} {A.zapiszKlucz}
        </button>
      </div>
    </form>
  );
}

function Katalog({
  stan,
  podlaczana,
  onWybierz,
  poprosKamila,
  onZamknij,
}: {
  stan: StanAplikacji;
  podlaczana: string | null;
  onWybierz: (p: Wybor) => void;
  poprosKamila: (zdanie: string) => void;
  onZamknij: () => void;
}) {
  const [q, setQ] = useState('');
  const grupy = useMemo(() => grupyKatalogu(stan.katalog, q), [q, stan.katalog]);
  const szukane = q.trim();
  const grupa = (tytul: string, lista: PozycjaKataloguAplikacji[]) =>
    lista.length > 0 && (
      <section aria-label={tytul}>
        <h3 className="kd-grupa">{tytul}</h3>
        <div className="ks-rows">
          {lista.map((k) => (
            <UstWiersz key={k.id} ikona={<Klocki size={18} />} nazwa={k.nazwa} opis={coWNiej(k)}>
              {k.podlaczona ? (
                <span className="ka-ok">
                  <Check size={14} weight="bold" /> {A.podlaczona}
                </span>
              ) : (
                <button type="button" className="ka-pill is-ghost is-sm" aria-label={A.podlaczNazwa(k.nazwa)} disabled={podlaczana !== null} onClick={() => onWybierz(k)}>
                  {podlaczana === k.id && <CircleNotch size={14} className="ka-spin" />} {A.podlacz}
                </button>
              )}
            </UstWiersz>
          ))}
        </div>
      </section>
    );
  return (
    <div className="kd-form" role="group" aria-label={A.podlaczAplikacje}>
      <div className="kd-form-head">
        <b>{A.podlaczAplikacje}</b>
        <button type="button" className="ka-ib" aria-label={T.wspolne.zamknij} onClick={onZamknij}>
          <X size={16} />
        </button>
      </div>
      <label className="ka-find is-page">
        <MagnifyingGlass size={16} />
        <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder={A.szukajUslugi} aria-label={A.szukajUslugi} />
      </label>
      {grupa(A.jednymKliknieciem, grupy.klik)}
      {grupa(A.potrzebneDane, grupy.dane)}
      {grupa(A.otwartaWiedza, grupy.wiedza)}
      <div className="ks-rows">
        <UstWiersz nazwa={szukane ? A.nieMaNaLiscie(szukane) : A.innaAplikacja} opis={A.innaAplikacjaOpis}>
          <button type="button" className="ka-pill is-sm" onClick={() => poprosKamila(A.prosbaPodlacz(szukane || A.mojaAplikacja))}>
            {A.poprosKamila}
          </button>
        </UstWiersz>
      </div>
      <details className="kd-podpowiedz">
        <summary>{A.mamAdres}</summary>
        <div className="ks-rows">
          <UstWiersz nazwa={A.poAdresie} opis={A.poAdresieOpis} onClick={() => onWybierz('adres')} />
          <UstWiersz nazwa={A.zwykleApi} opis={A.zwykleApiOpis} onClick={() => onWybierz('api')} />
        </div>
      </details>
    </div>
  );
}

function Forma({
  pozycja,
  api,
  powrot,
  poprosKamila,
  onKoniec,
  onDodana,
}: {
  pozycja: PozycjaKataloguAplikacji | null;
  api: boolean;
  powrot: string;
  poprosKamila: (zdanie: string) => void;
  onKoniec: () => void;
  onDodana: (a: PodlaczonaAplikacja, zaloguj: boolean) => Promise<void>;
}) {
  const [p, setP] = useState({ adres: '', nazwa: '', klucz: '', naglowek: '', klient_id: '', klient_sekret: '', opis: '', sprawdz: '' });
  const tytul = pozycja ? A.podlaczNazwa(pozycja.nazwa) : api ? A.zwykleApi : A.poAdresie;
  const [praca, setPraca] = useState(false);
  const [blad, setBlad] = useState<Usterka | null>(null);
  const ustaw = (z: Partial<typeof p>) => setP((o) => ({ ...o, ...z }));
  const logowanie = pozycja?.logowanie;
  const jak = pozycja?.nazwa || p.nazwa.trim() || p.adres.trim() || A.mojaAplikacja;
  const gotowe = (!!pozycja || p.adres.trim().length > 3) && (logowanie !== 'klucz' || !!p.klucz.trim()) && (logowanie !== 'oauth_klient' || !!p.klient_id.trim() || !!p.klucz.trim());

  const zapisz = async () => {
    setPraca(true);
    setBlad(null);
    const n: NowaAplikacja = { zespol: false };
    if (pozycja) n.katalog = pozycja.id;
    else n.adres = p.adres.trim();
    if (api) {
      n.rodzaj = 'api';
      if (p.opis.trim()) n.opis = p.opis.trim();
      if (p.sprawdz.trim()) n.sprawdz = p.sprawdz.trim();
    }
    if (p.nazwa.trim()) n.nazwa = p.nazwa.trim();
    if (p.klucz.trim()) {
      n.klucz = p.klucz.trim();
      if (p.naglowek.trim()) n.naglowek = p.naglowek.trim();
    } else if (p.klient_id.trim()) {
      n.klient_id = p.klient_id.trim();
      if (p.klient_sekret.trim()) n.klient_sekret = p.klient_sekret.trim();
    }
    try {
      const w = await apiAi.dodajAplikacje(n);
      await onDodana(w.aplikacja, w.zaloguj);
    } catch (e) {
      setBlad(usterka(e, A.niePodlaczono, A.prosbaPodlacz(jak)));
    } finally {
      setPraca(false);
    }
  };

  const host = pozycja ? adresHosta(pozycja.adres) : p.adres.trim() ? adresHosta(p.adres.trim()) : '';
  const poleKlucza = (
    <label className="kd-pole is-szeroki">
      <span>{A.klucz}</span>
      <input className="ks-input is-wide" type="password" autoComplete="off" value={p.klucz} onChange={(e) => ustaw({ klucz: e.target.value })} placeholder={A.kluczPrzyklad} />
      {host && <small>{A.kluczDokad(host)}</small>}
    </label>
  );
  const poleNaglowka = (
    <label className="kd-pole is-szeroki">
      <span>{A.naglowek}</span>
      <input className="ks-input is-wide" value={p.naglowek} onChange={(e) => ustaw({ naglowek: e.target.value })} placeholder="Authorization" autoComplete="off" spellCheck={false} />
      <small>{A.naglowekOpis}</small>
    </label>
  );
  const polaKlienta = (
    <div className="kd-siatka">
      <label className="kd-pole">
        <span>{A.identyfikator}</span>
        <input className="ks-input is-wide" value={p.klient_id} onChange={(e) => ustaw({ klient_id: e.target.value })} autoComplete="off" spellCheck={false} />
      </label>
      <label className="kd-pole">
        <span>{A.sekret}</span>
        <input className="ks-input is-wide" type="password" autoComplete="off" value={p.klient_sekret} onChange={(e) => ustaw({ klient_sekret: e.target.value })} />
      </label>
      <label className="kd-pole is-szeroki">
        <span>{A.adresPowrotu}</span>
        <input className="ks-input is-wide" readOnly value={powrot} onFocus={(e) => e.target.select()} />
      </label>
    </div>
  );

  return (
    <form
      className="kd-form"
      aria-label={tytul}
      onSubmit={(e) => {
        e.preventDefault();
        if (gotowe && !praca) void zapisz();
      }}
    >
      <div className="kd-form-head">
        <b>{tytul}</b>
        <button type="button" className="ka-ib" aria-label={T.wspolne.zamknij} onClick={onKoniec}>
          <X size={16} />
        </button>
      </div>
      {pozycja ? (
        <>
          <p className="kw-opis">{skadDane(pozycja)}</p>
          {logowanie === 'klucz' ? <div className="kd-siatka">{poleKlucza}</div> : polaKlienta}
        </>
      ) : (
        <>
          <div className="kd-siatka">
            <label className="kd-pole is-szeroki">
              <span>{A.adres}</span>
              <input className="ks-input is-wide" value={p.adres} onChange={(e) => ustaw({ adres: e.target.value })} placeholder={api ? A.adresApiPrzyklad : A.adresPrzyklad} autoComplete="off" spellCheck={false} />
              <small>{api ? A.adresApiOpis : A.poAdresieOpis}</small>
            </label>
            <label className="kd-pole is-szeroki">
              <span>{A.nazwa}</span>
              <input className="ks-input is-wide" maxLength={60} value={p.nazwa} onChange={(e) => ustaw({ nazwa: e.target.value })} placeholder={A.nazwaPrzyklad} />
            </label>
            {api && (
              <label className="kd-pole is-szeroki">
                <span>{A.opisApi}</span>
                <input className="ks-input is-wide" maxLength={400} value={p.opis} onChange={(e) => ustaw({ opis: e.target.value })} placeholder={A.opisApiPrzyklad} />
              </label>
            )}
            {api && poleKlucza}
          </div>
          <details className="kd-podpowiedz">
            <summary>{api ? A.wiecej : A.wymagaKlucza}</summary>
            <div className="kd-siatka">
              {!api && poleKlucza}
              {poleNaglowka}
              {api && (
                <label className="kd-pole is-szeroki">
                  <span>{A.sprawdz}</span>
                  <input className="ks-input is-wide" maxLength={300} value={p.sprawdz} onChange={(e) => ustaw({ sprawdz: e.target.value })} placeholder={A.sprawdzPrzyklad} autoComplete="off" spellCheck={false} />
                  <small>{A.sprawdzOpis}</small>
                </label>
              )}
            </div>
            {!api && polaKlienta}
          </details>
        </>
      )}
      <Blad b={blad} poprosKamila={poprosKamila} />
      <div className="kd-przyciski">
        {!blad?.prosba && (
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => poprosKamila(A.prosbaDane(jak))}>
            {A.pomozZDanymi}
          </button>
        )}
        <button type="submit" className="ka-pill is-sm" disabled={!gotowe || praca}>
          {praca && <CircleNotch size={14} className="ka-spin" />} {A.podlacz}
        </button>
      </div>
    </form>
  );
}
