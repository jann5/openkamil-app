/*
 * „Wiedza i dane”: skąd Kamil bierze wiedzę firmy. Notatki Obsidian (folder sejfu na tym komputerze), Notion
 * i Confluence (logowanie w przeglądarce, tokeny trzyma Kamil na tym komputerze) oraz bazy danych
 * (PostgreSQL i Supabase, MySQL i MariaDB, SQLite).
 * Hasło idzie stąd raz do Kamila na tym komputerze (src/openkamil/bazy/api.py), tam leży zaszyfrowane i nigdy nie wraca
 * do okna ani do AI. Kamil czyta bazę sam; każdą zmianę danych człowiek zatwierdza przyciskiem na karcie.
 */
import { Fragment, useCallback, useEffect, useState } from 'react';
import { apiAi, wAplikacji, type BazaDanych, type IdUslugiWiedzy, type StanObsidian, type StanUslugiWiedzy, type NowaBazaDanych, type SprawdzenieBazy, type SslBazy, type TypBazy } from '../onboarding/apiAi';
import { Baza, Biblioteka, Check, CircleNotch, Folder, Ksiazka, Plus, Tarcza, Trash, X } from '../ui/ikony';
import { BladWczytania } from './BladWczytania';
import { Przelacznik, Segmenty, UstGrupa, UstWiersz, Wybor } from './czesci';
import { odpytuj } from './odpytuj';
import { useDoNaprawy } from './Rozlaczone';
import { kartaLogowania } from '../onboarding/powrotLogowania';
import { useTuUstawiasz } from '../onboarding/powrotKomputera';
import { trescBledu } from '../onboarding/bledyApi';
import { mostAplikacji } from '../onboarding/gdzie';
import { T } from '../i18n';

const t = T.wiedzaIDane;
const tf = t.formularz;

const TYPY: { id: TypBazy; nazwa: string }[] = [
  { id: 'postgres', nazwa: 'PostgreSQL / Supabase' },
  { id: 'mysql', nazwa: 'MySQL / MariaDB' },
  { id: 'sqlite', nazwa: 'SQLite' },
];
const NAZWA_TYPU: Record<TypBazy, string> = { postgres: 'PostgreSQL', mysql: 'MySQL', sqlite: 'SQLite' };
const PORT: Record<TypBazy, number | null> = { postgres: 5432, mysql: 3306, sqlite: null };

const SSL: { id: SslBazy; nazwa: string }[] = [
  { id: '', nazwa: tf.ssl.jesliUmie },
  { id: 'require', nazwa: tf.ssl.zawsze },
  { id: 'verify-full', nazwa: tf.ssl.certyfikat },
  { id: 'disable', nazwa: tf.ssl.bez },
];

/** Jak założyć osobnego użytkownika tylko do odczytu (podpowiedź, człowiek wkleja to sam u siebie). */
const UZYTKOWNIK_ODCZYTU: Record<'postgres' | 'mysql', string> = {
  postgres: `CREATE ROLE kamil_odczyt LOGIN PASSWORD '${tf.przykladHaslo}';
GRANT CONNECT ON DATABASE ${tf.przykladBaza} TO kamil_odczyt;
GRANT USAGE ON SCHEMA public TO kamil_odczyt;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO kamil_odczyt;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO kamil_odczyt;`,
  mysql: `CREATE USER 'kamil_odczyt'@'%' IDENTIFIED BY '${tf.przykladHaslo}';
GRANT SELECT, SHOW VIEW ON ${tf.przykladBaza}.* TO 'kamil_odczyt'@'%';`,
};

type Most = { wiedza?: { wybierzPlikBazy?: () => Promise<string | null>; wybierzFolderObsidian?: () => Promise<string | null> } };
const most = () => mostAplikacji<Most>()?.wiedza;

const blad = (e: unknown, inaczej: string) => (trescBledu(e, inaczej));

function gdzie(b: BazaDanych) {
  if (b.typ === 'sqlite') return b.plik.split(/[\\/]/).pop() || b.plik;
  return `${b.host}${b.port && b.port !== PORT[b.typ] ? `:${b.port}` : ''}${b.baza ? ` / ${b.baza}` : ''}`;
}

function WynikSprawdzenia({ w }: { w: SprawdzenieBazy }) {
  if (!w.ok) {
    return (
      <p role="alert" className="kw-blad">
        {w.blad ?? t.wynik.nieLaczy}
      </p>
    );
  }
  return (
    <div className="kd-wynik" role="status">
      <p>
        <Check size={16} /> {t.wynik.dziala(w.wersja ?? null, w.tabel ?? null)}
      </p>
      {w.rada && <p className="kd-rada">{w.rada}</p>}
    </div>
  );
}

type Props = { toast: (t: string) => void };

export function WiedzaIDane(props: Props) {
  const tu = useTuUstawiasz();
  if (!tu) return <p>{t.tylkoWAplikacji}</p>;
  return (
    <>
      {wAplikacji() ? <Obsidian {...props} /> : <p>{t.obsidian.naSerwerze}</p>}
      <Uslugi {...props} />
      <Bazy {...props} />
    </>
  );
}

function Obsidian({ toast }: Props) {
  const [stan, setStan] = useState<StanObsidian | null>(null);
  const [blad_, setBlad] = useState<string | null>(null);
  const [trwa, setTrwa] = useState(false);
  /** Bez mostu aplikacji (np. podgląd w przeglądarce) ścieżkę wpisuje się ręcznie. */
  const [wpisana, setWpisana] = useState('');

  const odswiez = useCallback(async () => {
    try {
      setStan(await apiAi.obsidian());
      setBlad(null);
    } catch (e) {
      setBlad(blad(e, t.obsidian.nieWczytano));
    }
  }, []);
  useEffect(() => {
    void odswiez();
  }, [odswiez]);

  const ustaw = async (folder: string, zespol: boolean, komunikat?: string) => {
    setTrwa(true);
    try {
      setStan(await apiAi.ustawObsidian(folder, zespol));
      setBlad(null);
      if (komunikat) toast(komunikat);
    } catch (e) {
      setBlad(blad(e, t.obsidian.nieZapisanoFolderu));
    } finally {
      setTrwa(false);
    }
  };

  const wybierz = async () => {
    const wybor = most()?.wybierzFolderObsidian;
    const folder = wybor ? await wybor() : wpisana.trim();
    if (folder) await ustaw(folder, stan?.zespol ?? false, t.obsidian.widzi);
  };

  const odlacz = async () => {
    if (!window.confirm(t.obsidian.odlaczPytanie)) return;
    try {
      await apiAi.odlaczObsidian();
      setStan(await apiAi.obsidian());
      toast(t.obsidian.odlaczono);
    } catch (e) {
      setBlad(blad(e, t.nieOdlaczono));
    }
  };

  const folder = stan?.folder ?? null;
  return (
    <UstGrupa tytul="Obsidian" opis={t.obsidian.opis}>
      {blad_ && !stan && <BladWczytania blad={blad_} onPonow={odswiez} />}
      {blad_ && stan && (
        <p role="alert" className="kw-blad">
          {blad_}
        </p>
      )}
      {!stan && !blad_ && (
        <p role="status" className="kw-wczytuje">
          <CircleNotch size={16} className="ka-spin" /> {T.wspolne.wczytuje}
        </p>
      )}
      {stan && folder && (
        <>
          <UstWiersz
            ikona={<Ksiazka size={18} />}
            nazwa={folder.split(/[\\/]/).pop() || folder}
            opis={
              <>
                {folder}
                <br />
                {stan.notatek == null
                  ? t.obsidian.bezZgody
                  : stan.obciete
                    ? t.obsidian.obciete(stan.notatek)
                    : t.obsidian.notatek(stan.notatek)}
                {!stan.sejf_obsidian && t.obsidian.nieSejf}
              </>
            }
          >
            <button type="button" className="ka-pill is-ghost is-sm" disabled={trwa} onClick={wybierz}>
              {t.obsidian.zmienFolder}
            </button>
            <button type="button" className="ka-ib" aria-label={t.obsidian.odlaczSejf} onClick={odlacz}>
              <Trash size={16} />
            </button>
          </UstWiersz>
          <UstWiersz nazwa={t.widziZespol} opis={t.obsidian.zespolOpis}>
            <Przelacznik etykieta={t.widziZespol} wl={stan.zespol} onZmien={(v) => ustaw(folder, v)} />
          </UstWiersz>
        </>
      )}
      {stan && !folder && (
        <UstWiersz
          ikona={<Ksiazka size={18} />}
          nazwa={t.obsidian.wybierz}
          opis={t.obsidian.wybierzOpis}
          onClick={most()?.wybierzFolderObsidian ? wybierz : undefined}
        >
          {!most()?.wybierzFolderObsidian && (
            <span className="kd-rzad">
              <input className="ks-input" aria-label={t.obsidian.sciezka} placeholder={t.obsidian.sciezkaPrzyklad} value={wpisana} onChange={(e) => setWpisana(e.target.value)} />
              <button type="button" className="ka-pill is-sm" disabled={trwa || !wpisana.trim()} onClick={wybierz}>
                {t.obsidian.podlacz}
              </button>
            </span>
          )}
        </UstWiersz>
      )}
    </UstGrupa>
  );
}

const OPIS_USLUGI: Record<IdUslugiWiedzy, string> = {
  notion: t.uslugi.notion,
  confluence: t.uslugi.confluence,
};

function Uslugi({ toast }: Props) {
  const [lista, setLista] = useState<StanUslugiWiedzy[] | null>(null);
  const [blad_, setBlad] = useState<string | null>(null);
  /** Usługa, dla której czekamy na powrót z logowania w przeglądarce. */
  const [czeka, setCzeka] = useState<IdUslugiWiedzy | null>(null);

  const odswiez = useCallback(async () => {
    try {
      const l = await apiAi.uslugiWiedzy();
      setLista(l);
      setBlad(null);
      return l;
    } catch (e) {
      setBlad(blad(e, t.uslugi.nieWczytano));
      return null;
    }
  }, []);

  useEffect(() => {
    void odswiez();
  }, [odswiez]);

  // Po otwarciu logowania sprawdzamy co 2 s (najwyżej 10 minut), czy człowiek już się zgodził.
  useEffect(() => {
    if (!czeka) return;
    return odpytuj({
      coMs: 2000,
      pobierz: odswiez,
      wynik: (l) => {
        const u = l?.find((x) => x.id === czeka);
        if (!u?.polaczona) return;
        toast(t.uslugi.polaczono(u.nazwa));
        setCzeka(null);
      },
      najdluzejMs: 600_000,
      poCzasie: () => setCzeka(null),
    });
  }, [czeka, odswiez, toast]);

  const polacz = async (u: StanUslugiWiedzy) => {
    setBlad(null);
    const karta = kartaLogowania();
    try {
      karta.idz((await apiAi.polaczUsluge(u.id)).adres);
      setCzeka(u.id);
    } catch (e) {
      karta.zamknij();
      setBlad(blad(e, t.uslugi.nieZaczeto(u.nazwa)));
    }
  };

  useDoNaprawy(['notion', 'confluence'], !!lista, (_, id) => {
    const u = lista?.find((x) => x.id === id);
    if (u && !u.polaczona) void polacz(u);
  });

  const zespol = async (u: StanUslugiWiedzy, v: boolean) => {
    try {
      setLista(await apiAi.ustawUsluge(u.id, v));
    } catch (e) {
      setBlad(blad(e, t.nieZapisano));
    }
  };

  const odlacz = async (u: StanUslugiWiedzy) => {
    if (!window.confirm(t.uslugi.odlaczPytanie(u.nazwa))) return;
    try {
      await apiAi.odlaczUsluge(u.id);
      await odswiez();
      toast(t.uslugi.odlaczono(u.nazwa));
    } catch (e) {
      setBlad(blad(e, t.nieOdlaczono));
    }
  };

  return (
    <UstGrupa tytul={t.uslugi.tytul} opis={t.uslugi.opis}>
      {blad_ && !lista && <BladWczytania blad={blad_} onPonow={odswiez} />}
      {blad_ && lista && (
        <p role="alert" className="kw-blad">
          {blad_}
        </p>
      )}
      {!lista && !blad_ && (
        <p role="status" className="kw-wczytuje">
          <CircleNotch size={16} className="ka-spin" /> {T.wspolne.wczytuje}
        </p>
      )}
      {lista?.map((u) => (
        <Fragment key={u.id}>
          <UstWiersz
            ikona={<Biblioteka size={18} />}
            nazwa={u.nazwa}
            opis={
              u.polaczona
                ? t.uslugi.konto(u.konto || '')
                : u.wygaslo
                  ? t.uslugi.wygaslo
                  : czeka === u.id
                    ? t.uslugi.dokoncz
                    : OPIS_USLUGI[u.id]
            }
          >
            {u.polaczona ? (
              <button type="button" className="ka-ib" aria-label={t.uslugi.odlacz(u.nazwa)} onClick={() => odlacz(u)}>
                <Trash size={16} />
              </button>
            ) : czeka === u.id ? (
              <span className="kd-rzad">
                <CircleNotch size={16} className="ka-spin" />
                <button type="button" className="ka-pill is-ghost is-sm" onClick={() => polacz(u)}>
                  {t.uslugi.otworzPonownie}
                </button>
              </span>
            ) : (
              <button type="button" className="ka-pill is-sm" onClick={() => polacz(u)}>
                {T.wspolne.polacz}
              </button>
            )}
          </UstWiersz>
          {u.polaczona && (
            <UstWiersz nazwa={t.widziZespol} opis={t.uslugi.zespolOpis(u.nazwa)}>
              <Przelacznik etykieta={t.uslugi.zespolEtykieta(u.nazwa)} wl={u.zespol} onZmien={(v) => zespol(u, v)} />
            </UstWiersz>
          )}
        </Fragment>
      ))}
    </UstGrupa>
  );
}

function Bazy({ toast }: Props) {
  const [lista, setLista] = useState<BazaDanych[] | null>(null);
  const [bladListy, setBladListy] = useState<string | null>(null);
  /** Otwarty formularz: nowa baza albo zmiana zapisanej. */
  const [formularz, setFormularz] = useState<BazaDanych | 'nowa' | null>(null);
  const [sprawdzenia, setSprawdzenia] = useState<Record<string, SprawdzenieBazy | 'trwa'>>({});

  const odswiez = useCallback(async () => {
    try {
      setLista(await apiAi.bazy());
      setBladListy(null);
    } catch (e) {
      setBladListy(blad(e, t.bazy.nieWczytano));
    }
  }, []);

  useEffect(() => {
    void odswiez();
  }, [odswiez]);

  const sprawdz = async (b: BazaDanych) => {
    setSprawdzenia((s) => ({ ...s, [b.id]: 'trwa' }));
    try {
      const w = await apiAi.sprawdzBaze(b.id);
      setSprawdzenia((s) => ({ ...s, [b.id]: w }));
    } catch (e) {
      setSprawdzenia((s) => ({ ...s, [b.id]: { ok: false, blad: blad(e, t.nieSprawdzono), wersja: null, tabel: null, administrator: false, moze_zmieniac: false, rada: null } }));
    }
  };

  const usun = async (b: BazaDanych) => {
    if (!window.confirm(t.bazy.usunPytanie(b.nazwa))) return;
    try {
      await apiAi.usunBaze(b.id);
      toast(t.bazy.usunieto(b.nazwa));
      await odswiez();
    } catch (e) {
      setBladListy(blad(e, t.bazy.nieUsunieto));
    }
  };

  if (!lista) {
    return bladListy ? (
      <BladWczytania blad={bladListy} onPonow={odswiez} />
    ) : (
      <p role="status" className="kw-wczytuje">
        <CircleNotch size={16} className="ka-spin" /> {t.bazy.wczytuje}
      </p>
    );
  }

  return (
    <div className="kw">
      <div className="kw-jak">
        <p>
          <b>{t.bazy.jakCzyta}</b>
          {t.bazy.jakCzytaOpis}
        </p>
        <p>
          <b>{t.bazy.zmiany}</b>
          {t.bazy.zmianyOpis}
        </p>
        <p>
          <b>{t.bazy.haslo}</b>
          {t.bazy.hasloOpis}
        </p>
      </div>
      {bladListy && (
        <p role="alert" className="kw-blad">
          {bladListy}
        </p>
      )}

      <UstGrupa tytul={t.bazy.tytul} opis={t.bazy.opis}>
        {lista.length === 0 && formularz !== 'nowa' && <p className="kw-pusto">{t.bazy.pusto}</p>}
        {lista.map((b) =>
          formularz !== 'nowa' && formularz?.id === b.id ? (
            <FormularzBazy
              key={b.id}
              stara={b}
              onKoniec={async (zapisana) => {
                setFormularz(null);
                if (zapisana) {
                  toast(t.bazy.zapisano(zapisana.nazwa));
                  await odswiez();
                }
              }}
            />
          ) : (
            <div key={b.id} className="kd-baza">
              <UstWiersz
                ikona={<Baza size={18} />}
                nazwa={b.nazwa}
                opis={
                  <>
                    {NAZWA_TYPU[b.typ]} · {gdzie(b)}
                    {b.tylko_odczyt ? t.bazy.tylkoOdczyt : ''}
                    {b.zespol ? t.bazy.widziZespol : ''}
                    {b.usuwanie_tabel ? t.bazy.usuwaTabele : ''}
                    {b.typ !== 'sqlite' && !b.haslo_zapisane ? t.bazy.bezHasla : ''}
                    {b.opis && (
                      <>
                        <br />
                        {b.opis}
                      </>
                    )}
                  </>
                }
              >
                <button type="button" className="ka-pill is-ghost is-sm" disabled={sprawdzenia[b.id] === 'trwa'} onClick={() => sprawdz(b)}>
                  {sprawdzenia[b.id] === 'trwa' ? <CircleNotch size={14} className="ka-spin" aria-label={t.bazy.sprawdzam} /> : t.bazy.sprawdz}
                </button>
                <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setFormularz(b)}>
                  {t.bazy.zmien}
                </button>
                <button type="button" className="ka-ib" aria-label={t.bazy.usun(b.nazwa)} onClick={() => usun(b)}>
                  <Trash size={16} />
                </button>
              </UstWiersz>
              {sprawdzenia[b.id] && sprawdzenia[b.id] !== 'trwa' && <WynikSprawdzenia w={sprawdzenia[b.id] as SprawdzenieBazy} />}
            </div>
          ),
        )}
        {formularz === 'nowa' ? (
          <FormularzBazy
            onKoniec={async (zapisana) => {
              setFormularz(null);
              if (zapisana) {
                toast(t.bazy.dodano(zapisana.nazwa));
                await odswiez();
              }
            }}
          />
        ) : (
          <UstWiersz ikona={<Plus size={18} />} nazwa={t.bazy.dodaj} opis={t.bazy.dodajOpis} onClick={() => setFormularz('nowa')} />
        )}
      </UstGrupa>
    </div>
  );
}

type Pola = {
  typ: TypBazy;
  sposob: 'pola' | 'adres';
  adres: string;
  host: string;
  port: string;
  baza: string;
  uzytkownik: string;
  haslo: string;
  ssl: SslBazy;
  plik: string;
  nazwa: string;
  opis: string;
  tylko_odczyt: boolean;
  zespol: boolean;
  usuwanie_tabel: boolean;
};

const zBazy = (b?: BazaDanych): Pola => ({
  typ: b?.typ ?? 'postgres',
  sposob: 'pola',
  adres: '',
  host: b?.host ?? '',
  port: b?.port ? String(b.port) : '',
  baza: b?.baza ?? '',
  uzytkownik: b?.uzytkownik ?? '',
  haslo: '',
  ssl: b?.ssl ?? '',
  plik: b?.plik ?? '',
  nazwa: b?.nazwa ?? '',
  opis: b?.opis ?? '',
  tylko_odczyt: b?.tylko_odczyt ?? false,
  zespol: b?.zespol ?? false,
  usuwanie_tabel: b?.usuwanie_tabel ?? false,
});

function doWyslania(p: Pola): NowaBazaDanych {
  const wspolne = { nazwa: p.nazwa.trim(), opis: p.opis.trim(), tylko_odczyt: p.tylko_odczyt, zespol: p.zespol, usuwanie_tabel: p.usuwanie_tabel };
  if (p.typ === 'sqlite') return { ...wspolne, typ: 'sqlite', plik: p.plik.trim() };
  if (p.sposob === 'adres') return { ...wspolne, typ: p.typ, adres: p.adres.trim(), ssl: p.ssl };
  const port = Number.parseInt(p.port, 10);
  return {
    ...wspolne,
    typ: p.typ,
    host: p.host.trim(),
    port: Number.isFinite(port) ? port : null,
    baza: p.baza.trim(),
    uzytkownik: p.uzytkownik.trim(),
    ...(p.haslo ? { haslo: p.haslo } : {}),
    ssl: p.ssl,
  };
}

function FormularzBazy({ stara, onKoniec }: { stara?: BazaDanych; onKoniec: (zapisana: BazaDanych | null) => void }) {
  const [p, setP] = useState<Pola>(() => zBazy(stara));
  const [praca, setPraca] = useState<'sprawdzam' | 'zapisuje' | null>(null);
  const [wynik, setWynik] = useState<SprawdzenieBazy | null>(null);
  const [bladZapisu, setBladZapisu] = useState<string | null>(null);
  const ustaw = (z: Partial<Pola>) => {
    setP((x) => ({ ...x, ...z }));
    setWynik(null);
    setBladZapisu(null);
  };
  const serwer = p.typ !== 'sqlite';
  const gotowe =
    p.nazwa.trim() !== '' && (p.typ === 'sqlite' ? p.plik.trim() !== '' : p.sposob === 'adres' ? p.adres.trim() !== '' : p.host.trim() !== '' && p.uzytkownik.trim() !== '');

  const sprawdz = async () => {
    setPraca('sprawdzam');
    setBladZapisu(null);
    try {
      // Zapisana baza bez nowego hasła: sprawdzamy to, co już leży u Kamila (hasło nie wraca do okna).
      const zZapisanym = stara && !p.haslo && p.sposob === 'pola' && serwer;
      setWynik(zZapisanym ? await apiAi.sprawdzBaze(stara.id) : await apiAi.sprawdzNowaBaze(doWyslania(p)));
    } catch (e) {
      setWynik({ ok: false, blad: blad(e, t.nieSprawdzono), wersja: null, tabel: null, administrator: false, moze_zmieniac: false, rada: null });
    } finally {
      setPraca(null);
    }
  };

  const zapisz = async () => {
    setPraca('zapisuje');
    try {
      const dane = doWyslania(p);
      const zapisana = stara ? await apiAi.zmienBaze(stara.id, { ...dane, typ: undefined, zmien_dane: true }) : await apiAi.dodajBaze(dane);
      onKoniec(zapisana);
    } catch (e) {
      setBladZapisu(blad(e, t.nieZapisano));
      setPraca(null);
    }
  };

  const wybierzPlik = async () => {
    const s = await most()?.wybierzPlikBazy?.();
    if (s) ustaw({ plik: s, nazwa: p.nazwa || (s.split(/[\\/]/).pop() ?? '').replace(/\.(db3?|sqlite3?)$/i, '') });
  };

  return (
    <form
      className="kd-form"
      aria-label={stara ? tf.zmienBaze(stara.nazwa) : tf.nowa}
      onSubmit={(e) => {
        e.preventDefault();
        if (gotowe && !praca) void zapisz();
      }}
    >
      <div className="kd-form-head">
        <b>{stara ? tf.zmienTytul(stara.nazwa) : tf.nowa}</b>
        <button type="button" className="ka-ib" aria-label={T.wspolne.zamknij} onClick={() => onKoniec(null)}>
          <X size={16} />
        </button>
      </div>

      {!stara && (
        <div className="kd-pole">
          <span>{tf.rodzaj}</span>
          <Segmenty etykieta={tf.rodzajBazy} wartosc={p.typ} opcje={TYPY.filter((x) => x.id !== 'sqlite' || wAplikacji())} onZmien={(typ) => ustaw({ typ })} />
        </div>
      )}

      {serwer && !stara && (
        <div className="kd-pole">
          <span>{tf.jakPodac}</span>
          <Segmenty
            etykieta={tf.jakPodac}
            wartosc={p.sposob}
            opcje={[
              { id: 'pola', nazwa: tf.osobno },
              { id: 'adres', nazwa: tf.adres },
            ]}
            onZmien={(sposob) => ustaw({ sposob })}
          />
        </div>
      )}

      {p.typ === 'sqlite' ? (
        <label className="kd-pole">
          <span>{tf.plik}</span>
          <span className="kd-rzad">
            <input className="ks-input is-wide" value={p.plik} onChange={(e) => ustaw({ plik: e.target.value })} placeholder={tf.plikPrzyklad} aria-label={tf.plik} />
            {most()?.wybierzPlikBazy && (
              <button type="button" className="ka-pill is-ghost is-sm" onClick={wybierzPlik}>
                <Folder size={14} /> {tf.wybierzPlik}
              </button>
            )}
          </span>
        </label>
      ) : p.sposob === 'adres' ? (
        <label className="kd-pole">
          <span>{tf.adres}</span>
          <input
            className="ks-input is-wide"
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={p.adres}
            onChange={(e) => ustaw({ adres: e.target.value })}
            placeholder={p.typ === 'postgres' ? tf.adresPostgres : tf.adresMysql}
            aria-label={tf.adres}
          />
          <small>{tf.adresOpis}</small>
        </label>
      ) : (
        <div className="kd-siatka">
          <label className="kd-pole is-szeroki">
            <span>{tf.serwer}</span>
            <input className="ks-input is-wide" value={p.host} onChange={(e) => ustaw({ host: e.target.value })} placeholder={tf.serwerPrzyklad} autoComplete="off" spellCheck={false} />
          </label>
          <label className="kd-pole">
            <span>{tf.port}</span>
            <input className="ks-input is-wide" inputMode="numeric" value={p.port} onChange={(e) => ustaw({ port: e.target.value.replace(/\D/g, '').slice(0, 5) })} placeholder={String(PORT[p.typ])} />
          </label>
          <label className="kd-pole">
            <span>{tf.nazwaBazy}</span>
            <input className="ks-input is-wide" value={p.baza} onChange={(e) => ustaw({ baza: e.target.value })} placeholder={p.typ === 'postgres' ? 'postgres' : tf.nazwaBazyPrzyklad} autoComplete="off" spellCheck={false} />
          </label>
          <label className="kd-pole">
            <span>{tf.uzytkownik}</span>
            <input className="ks-input is-wide" value={p.uzytkownik} onChange={(e) => ustaw({ uzytkownik: e.target.value })} placeholder="kamil_odczyt" autoComplete="off" spellCheck={false} />
          </label>
          <label className="kd-pole">
            <span>{tf.haslo}</span>
            <input
              className="ks-input is-wide"
              type="password"
              autoComplete="new-password"
              value={p.haslo}
              onChange={(e) => ustaw({ haslo: e.target.value })}
              placeholder={stara?.haslo_zapisane ? tf.hasloZapisane : ''}
            />
          </label>
        </div>
      )}

      {serwer && (
        <div className="kd-pole">
          <span>{tf.szyfrowanie}</span>
          <Wybor etykieta={tf.szyfrowanie} wartosc={p.ssl} opcje={SSL} onZmien={(ssl) => ustaw({ ssl })} />
        </div>
      )}

      <div className="kd-siatka">
        <label className="kd-pole">
          <span>{tf.nazwa}</span>
          <input className="ks-input is-wide" maxLength={60} value={p.nazwa} onChange={(e) => ustaw({ nazwa: e.target.value })} placeholder={tf.nazwaPrzyklad} />
        </label>
        <label className="kd-pole is-szeroki">
          <span>{tf.coJest}</span>
          <input className="ks-input is-wide" maxLength={500} value={p.opis} onChange={(e) => ustaw({ opis: e.target.value })} placeholder={tf.coJestPrzyklad} />
        </label>
      </div>

      <div className="ks-rows">
        <UstWiersz nazwa={tf.tylkoOdczyt} opis={tf.tylkoOdczytOpis}>
          <Przelacznik etykieta={tf.tylkoOdczyt} wl={p.tylko_odczyt} onZmien={(v) => ustaw({ tylko_odczyt: v, ...(v ? { usuwanie_tabel: false } : {}) })} />
        </UstWiersz>
        <UstWiersz nazwa={t.widziZespol} opis={tf.zespolOpis}>
          <Przelacznik etykieta={t.widziZespol} wl={p.zespol} onZmien={(v) => ustaw({ zespol: v })} />
        </UstWiersz>
        {!p.tylko_odczyt && (
          <UstWiersz nazwa={tf.usuwanie} opis={tf.usuwanieOpis}>
            <Przelacznik etykieta={tf.usuwanie} wl={p.usuwanie_tabel} onZmien={(v) => ustaw({ usuwanie_tabel: v })} />
          </UstWiersz>
        )}
      </div>

      {serwer && (
        <details className="kd-podpowiedz">
          <summary>
            <Tarcza size={14} /> {tf.bezpieczniej}
          </summary>
          <p>{tf.bezpieczniejOpis}</p>
          <pre>{UZYTKOWNIK_ODCZYTU[p.typ as 'postgres' | 'mysql']}</pre>
        </details>
      )}

      {wynik && <WynikSprawdzenia w={wynik} />}
      {bladZapisu && (
        <p role="alert" className="kw-blad">
          {bladZapisu}
        </p>
      )}

      <div className="kd-przyciski">
        <button type="button" className="ka-pill is-ghost is-sm" disabled={!gotowe || praca !== null} onClick={sprawdz}>
          {praca === 'sprawdzam' ? <CircleNotch size={14} className="ka-spin" /> : null} {tf.sprawdzPolaczenie}
        </button>
        <button type="submit" className="ka-pill is-sm" disabled={!gotowe || praca !== null}>
          {praca === 'zapisuje' ? <CircleNotch size={14} className="ka-spin" /> : null} {stara ? tf.zapiszZmiany : t.bazy.dodaj}
        </button>
      </div>
    </form>
  );
}
