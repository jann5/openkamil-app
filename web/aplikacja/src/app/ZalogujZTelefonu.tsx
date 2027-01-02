/* Logowanie z telefonu: adres prawdziwej strony i zwykłe pola zamiast obrazu dalekiej przeglądarki. Login i hasło idą
   raz, zaszyfrowane (logowanieZdalnie.ts), a Kamil wpisuje je u siebie. Ta sama karta prowadzi przez kod i potwierdzenie.
   W aplikacji na komputerze zaczyna od okienka z prawdziwą stroną (zalogujTutaj.ts); pola zostają drogą zapasową. */
import { useEffect, useId, useRef, useState } from 'react';
import { CircleNotch, Oko, OkoZamkniete, X } from '../ui/ikony';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { oknoLogowania, pilot, zalogujeszStad } from '../onboarding/telefon';
import { trescBledu } from '../onboarding/bledyApi';
import { T } from '../i18n';
import { Przelacznik } from './czesci';
import { zaloguj, type KanalLogowania, type StanLogowania } from './logowanieZdalnie';
import { BladPrzejecia } from './przejecieZdalnie';
import { PrzejmijZdalnie } from './PrzejmijZdalnie';
import { udostepnij, type MostTutaj } from './zalogujTutaj';
import './logowanie-z-telefonu.css';

type Props = { bilet: string; onKoniec: (stan: 'zrobione' | 'anulowane' | null) => void; onClose: () => void };

/** Prośba Kamila otwarta na telefonie: pola, a gdy się nie da (albo Kamil jest na serwerze), jego strona na żywo. */
export function ProsbaNaTelefonie(p: Props) {
  const [umie, setUmie] = useState(pilot.stan.umie);
  const [strona, setStrona] = useState(false);
  useEffect(() => pilot.subskrybuj((s) => s.umie && setUmie(s.umie)), []);
  // Dopóki Kamil nie powiedział, co umie, karta pokazuje łączenie; starszy Kamil dostaje stronę na żywo jak dotąd.
  return strona || (umie && !zalogujeszStad(umie)) ? <PrzejmijZdalnie {...p} /> : <ZalogujZTelefonu {...p} most={oknoLogowania(umie)} onStrona={() => setStrona(true)} />;
}

const CO_MS = { ruch: 1500, pola: 5000 };
/** Kamil stoi na logowaniu i czeka na człowieka. */
const NA_CZLOWIEKA = ['haslo', 'kod', 'potwierdz', 'strona'];

export function ZalogujZTelefonu({ bilet, kanal = pilot.logowanie, most, onKoniec, onClose, onStrona }: Props & { kanal?: KanalLogowania; most?: MostTutaj; onStrona: () => void }) {
  const t = T.przejmij.zTelefonu;
  const tu = T.przejmij.zalogujTutaj;
  const okno = useOkno(onClose);
  const tid = useId();
  const bid = useId();
  const [s, setS] = useState<StanLogowania>();
  const [login, setLogin] = useState('');
  const [haslo, setHaslo] = useState('');
  const [kod, setKod] = useState('');
  const [zapisz, setZapisz] = useState(false);
  const [widac, setWidac] = useState(false);
  const [wysyla, setWysyla] = useState<'' | 'klucz' | 'dane' | 'sprawdzam'>('');
  const [blad, setBlad] = useState('');
  const [lacze, setLacze] = useState('');
  const [koniec, setKoniec] = useState('');
  const [zPolami, setZPolami] = useState(false);
  const [okienko, setOkienko] = useState<'' | 'otwieram' | 'jest' | 'zamkniete'>('');
  const [przekazuje, setPrzekazuje] = useState(false);
  const [nieprzyjete, setNieprzyjete] = useState(false);
  const otwarte = useRef<{ id: string; adres: string } | null>(null);
  const przekazano = useRef(false);
  const wyslano = useRef(false);
  const zajete = useRef(false);
  const zywe = useRef(true);
  const adres = useRef('');
  const naStrone = useRef(onStrona);
  naStrone.current = onStrona;
  const odswiez = useRef(() => {});

  const przyjmij = (n: StanLogowania) => {
    // Kamil od początku prosi o coś innego niż logowanie (captcha, płatność): od razu jego strona, bez dodatkowego ekranu.
    if (n.krok === 'strona' && !wyslano.current && !adres.current && !(most && n.tutaj)) return naStrone.current();
    // „Zalogowano” mówi dopiero strona u Kamila. Gdy nadal chce logowania, zostaje zwykła droga.
    if (przekazano.current && NA_CZLOWIEKA.includes(n.krok)) {
      przekazano.current = false;
      setNieprzyjete(true);
      setZPolami(true);
    }
    if (n.krok === 'haslo' || n.krok === 'kod') {
      if (adres.current && n.adres !== adres.current) {
        setHaslo('');
        setKod('');
        setBlad(t.bledy.nowyAdres);
      }
      adres.current = n.adres;
    }
    setS(n);
    setLacze('');
  };
  const przyjmijRef = useRef(przyjmij);
  przyjmijRef.current = przyjmij;

  useEffect(() => {
    zywe.current = true;
    let zegar = 0;
    let trwa = false;
    const pytaj = async () => {
      window.clearTimeout(zegar);
      if (trwa || !zywe.current) return;
      let co = CO_MS.ruch;
      trwa = true;
      try {
        if (!zajete.current) {
          const n = await kanal.stan(bilet);
          if (!zywe.current) return;
          if (!zajete.current) przyjmijRef.current(n); // w trakcie wysyłki ten stan jest już nieaktualny
          if (n.krok === 'zalogowano') return void (zywe.current = false);
          if (n.krok === 'haslo' || n.krok === 'kod') co = CO_MS.pola;
        }
      } catch (e) {
        if (!zywe.current) return;
        if (e instanceof BladPrzejecia && e.koniec) {
          zywe.current = false;
          return setKoniec(e.message);
        }
        setLacze(trescBledu(e));
      } finally {
        trwa = false;
        if (zywe.current) zegar = window.setTimeout(() => void pytaj(), document.hidden ? CO_MS.pola : co);
      }
    };
    odswiez.current = () => void pytaj();
    const wrocil = () => !document.hidden && void pytaj();
    document.addEventListener('visibilitychange', wrocil);
    void pytaj();
    return () => {
      zywe.current = false;
      window.clearTimeout(zegar);
      document.removeEventListener('visibilitychange', wrocil);
    };
  }, [bilet, kanal]);

  const wyslij = async () => {
    if (!s || zajete.current || (s.krok !== 'haslo' && s.krok !== 'kod')) return;
    const zPol = s.krok === 'kod' ? { login: '', kod: kod.trim(), zapisz: false } : { login: s.poleLoginu === false ? '' : login.trim(), haslo, zapisz: zapisz && s.mozeZapisac === true };
    zajete.current = true;
    setBlad('');
    setNieprzyjete(false);
    setWysyla('klucz');
    try {
      const w = await zaloguj(kanal, bilet, s, zPol, {
        wychodzi: () => {
          wyslano.current = true;
          setHaslo('');
          setKod('');
          setWidac(false);
          setWysyla('dane');
        },
        sprawdzam: () => setWysyla('sprawdzam'),
        zyje: () => zywe.current,
      });
      if (!zywe.current) return;
      if (w.ok) setS({ ...s, krok: 'czekam', odrzucone: false });
      else {
        // Stara odmowa strony nie dotyczy tego, co przed chwilą nie doszło.
        setS({ ...s, odrzucone: false, niewpisane: false, komunikat: undefined });
        setBlad(w.powod === 'inny_adres' ? t.bledy.nowyAdres : w.powod === 'inny_krok' || w.powod === 'zle_dane' ? t.bledy[w.powod] : t.bledy.nie_doszlo);
      }
    } catch (e) {
      if (!zywe.current) return;
      if (e instanceof BladPrzejecia && e.koniec) {
        zywe.current = false;
        setKoniec(e.message);
      } else setBlad(trescBledu(e));
    } finally {
      zajete.current = false;
      setWysyla('');
      odswiez.current();
    }
  };

  const zerwij = (e: unknown) => {
    if (!(e instanceof BladPrzejecia && e.koniec)) return false;
    zywe.current = false;
    setKoniec(e.message);
    return true;
  };
  const otworzOkienko = async () => {
    setBlad('');
    setOkienko('otwieram');
    try {
      const { strona, adres: skad } = await kanal.strona(bilet);
      const o = zywe.current && strona && skad ? await most!.otworz(strona) : {};
      if (!o.id) return setZPolami(true);
      if (!zywe.current) return most!.zamknij(o.id);
      otwarte.current = { id: o.id, adres: skad! };
      setOkienko('jest');
    } catch (e) {
      if (!zywe.current || zerwij(e)) return;
      setBlad(trescBledu(e));
      setOkienko('zamkniete');
    }
  };
  const przekaz = async () => {
    const o = otwarte.current;
    if (!o || zajete.current) return;
    zajete.current = true;
    setBlad('');
    setPrzekazuje(true);
    try {
      const w = await udostepnij(kanal, most!, o.id, bilet, o.adres, () => zywe.current);
      if (w.ok) {
        przekazano.current = wyslano.current = true;
        setS((x) => x && { ...x, krok: 'czekam' });
      } else if (w.powod === 'inny_adres') {
        setBlad(tu.innaStrona);
        most!.zamknij(o.id);
      }
      most!.wynik(o.id, { ok: w.ok, tekst: !w.ok && w.powod === 'puste' ? tu.puste : undefined });
    } catch (e) {
      // Okienko zostaje z tym samym zalogowaniem, więc po powrocie połączenia wystarczy kliknąć jeszcze raz.
      most!.wynik(o.id, { ok: false, tekst: trescBledu(e) });
      if (zywe.current) zerwij(e);
    } finally {
      zajete.current = false;
      setPrzekazuje(false);
      odswiez.current();
    }
  };
  const przekazRef = useRef(przekaz);
  przekazRef.current = przekaz;
  useEffect(
    () =>
      most?.na((z) => {
        if (z.id !== otwarte.current?.id) return;
        if (z.co === 'udostepnij') return void przekazRef.current();
        otwarte.current = null;
        setOkienko('zamkniete');
      }),
    [most],
  );

  const odmowa = (co: 'odrzucone' | 'kod') =>
    blad || (s?.niewpisane ? t.bledy.niewpisane : s?.komunikat ? t.bledy.mowi(s.komunikat) : s?.odrzucone ? t.bledy[co] : s?.nowyAdres ? t.bledy.nowyAdres : '');

  const czekaNaMnie = !!s && NA_CZLOWIEKA.includes(s.krok);
  const tutaj = !!most && !zPolami && s?.krok !== 'zalogowano' && (okienko === 'otwieram' || okienko === 'jest' || (czekaNaMnie && s.tutaj === true));
  const krok = koniec ? 'koniec' : przekazuje || wysyla === 'dane' || wysyla === 'sprawdzam' ? 'czekam' : tutaj ? (okienko === 'jest' || okienko === 'zamkniete' ? okienko : 'otwieram') : (s?.krok ?? 'lacze');
  const host = s?.host ?? '';
  const zamknijZ = () => (krok === 'zalogowano' || krok === 'koniec' ? onKoniec(krok === 'koniec' ? null : 'zrobione') : onClose());

  // Jedno kliknięcie w rozmowie otwiera od razu stronę. Gdy karta znika, kończy albo przechodzi na pola, okienko znika z nią.
  const naOkienko = tutaj && !okienko && !koniec;
  useEffect(() => {
    if (naOkienko) void otworzOkienko();
  }, [naOkienko]); // eslint-disable-line react-hooks/exhaustive-deps
  const bezOkienka = !!koniec || zPolami || s?.krok === 'zalogowano';
  useEffect(() => {
    if (bezOkienka && otwarte.current) most?.zamknij(otwarte.current.id);
  }, [bezOkienka, most]);
  useEffect(() => () => void (otwarte.current && most?.zamknij(otwarte.current.id)), [most]);

  // Nowy krok: czytnik ekranu czyta tytuł, a na komputerze kursor od razu jest w polu.
  const tytulRef = useRef<HTMLHeadingElement>(null);
  const poleRef = useRef<HTMLInputElement>(null);
  useEffect(() => (poleRef.current ?? tytulRef.current)?.focus({ preventScroll: true }), [krok]);

  const ekran = (tytul: string, zdanie: string, reszta?: React.ReactNode, kreci = false) => (
    <>
      <h2 id={tid} ref={tytulRef} tabIndex={-1} className={tytul === host ? 'zlog-adres' : undefined}>
        {tytul}
      </h2>
      <p className="zlog-zdanie" role="status">
        {kreci && <CircleNotch size={16} className="ka-spin" />}
        <span>{zdanie}</span>
      </p>
      {reszta}
    </>
  );
  const pole = (b: string) => ({ 'aria-invalid': b ? true : undefined, 'aria-describedby': b ? bid : undefined, autoCapitalize: 'off', autoCorrect: 'off', spellCheck: false });
  const podPolem = (b: string) =>
    b && (
      <p className="zlog-blad" id={bid} role="alert">
        {b}
      </p>
    );
  const formularz = (gotowy: boolean, napis: string, pola: React.ReactNode) => (
    <form
      className="zlog-pola"
      onSubmit={(e) => {
        e.preventDefault();
        if (gotowy) void wyslij();
      }}
    >
      {pola}
      <div className="zlog-przyciski">
        <button type="submit" className="ka-pill" disabled={!gotowy || !!wysyla}>
          {wysyla && <CircleNotch size={16} className="ka-spin" />} {napis}
        </button>
        <button type="button" className="zlog-strona" onClick={onStrona} disabled={!!wysyla}>
          {t.pokazStrone}
        </button>
      </div>
    </form>
  );
  const przycisk = (napis: string, co: () => void, inaczej?: React.ReactNode) => (
    <div className="zlog-przyciski">
      <button type="button" className="ka-pill" onClick={co}>
        {napis}
      </button>
      {inaczej}
    </div>
  );

  const bezStrony = s?.krok === 'haslo' ? tu.wpiszHaslo : s?.krok === 'kod' ? t.kod[''] : '';
  const inaczej = (
    <button type="button" className="zlog-strona" onClick={() => (bezStrony ? setZPolami(true) : onStrona())}>
      {bezStrony || t.pokazStrone}
    </button>
  );

  const tresc = () => {
    switch (krok) {
      case 'otwieram':
        return ekran(t.otwiera, host, undefined, true);
      case 'jest':
        return ekran(host, tu.wOkienku, przycisk(tu.pokazOkienko, () => otwarte.current && most!.pokaz(otwarte.current.id), inaczej));
      case 'zamkniete':
        return ekran(host, blad || tu.czeka, przycisk(tu.tutaj, () => void otworzOkienko(), inaczej));
      case 'koniec':
        return ekran(t.zamknieta, koniec, przycisk(t.zamknij, zamknijZ));
      case 'lacze':
        return ekran(t.lacze, lacze || T.przejmij.zdalnie.lacze, undefined, true);
      case 'haslo': {
        const b = odmowa('odrzucone');
        const zLoginem = s!.poleLoginu !== false;
        return ekran(
          host,
          nieprzyjete ? tu.nieprzyjete : s!.loginNaStronie && !zLoginem ? t.samoHaslo(s!.loginNaStronie) : t.wpisz,
          formularz(
            !!haslo && (!zLoginem || !!login.trim()),
            t.zaloguj,
            <>
              {zLoginem && (
                <label>
                  <span>{t.login}</span>
                  <input ref={poleRef} value={login} onChange={(e) => setLogin(e.target.value)} autoComplete="off" inputMode="email" enterKeyHint="next" disabled={!!wysyla} {...pole('')} />
                </label>
              )}
              <label>
                <span>{t.haslo}</span>
                <span className="zlog-haslo">
                  <input ref={zLoginem ? undefined : poleRef} type={widac ? 'text' : 'password'} value={haslo} onChange={(e) => setHaslo(e.target.value)} autoComplete="off" enterKeyHint="go" disabled={!!wysyla} {...pole(b)} />
                  <button type="button" className="ka-ib" onClick={() => setWidac((v) => !v)} aria-label={widac ? t.ukryjHaslo : t.pokazHaslo}>
                    {widac ? <OkoZamkniete size={18} /> : <Oko size={18} />}
                  </button>
                </span>
              </label>
              {podPolem(b)}
              {s!.mozeZapisac && (
                <div className="zlog-zapis">
                  <span aria-hidden="true" onClick={() => setZapisz((v) => !v)}>
                    {t.zapamietaj}
                  </span>
                  <Przelacznik wl={zapisz} onZmien={setZapisz} etykieta={t.zapamietaj} />
                </div>
              )}
            </>,
          ),
        );
      }
      case 'kod': {
        const b = odmowa('kod');
        return ekran(
          t.kod[s!.kod?.skad ?? ''],
          nieprzyjete ? tu.nieprzyjete : t.ktoProsi(host),
          formularz(
            !!kod.trim(),
            t.dalej,
            <>
              <label>
                <span>{t.poleKodu}</span>
                <input ref={poleRef} className="zlog-kod" value={kod} onChange={(e) => setKod(e.target.value)} autoComplete="one-time-code" inputMode={s!.kod?.cyfry ? 'numeric' : 'text'} enterKeyHint="go" disabled={!!wysyla} {...pole(b)} />
              </label>
              {podPolem(b)}
            </>,
          ),
        );
      }
      case 'potwierdz':
        return ekran(
          t.potwierdz,
          s!.numer ? t.wybierzNumer(host) : t.czekaNaZgode(host),
          <>
            {s!.numer && <p className="zlog-numer">{s!.numer}</p>}
            <div className="zlog-przyciski">
              <button type="button" className="zlog-strona" onClick={onStrona}>
                {t.pokazStrone}
              </button>
            </div>
          </>,
          !s!.numer,
        );
      case 'strona':
        return ekran(t.dokoncz, nieprzyjete ? tu.nieprzyjete : s!.powod === 'zagadka' ? t.zagadka(host) : t.inna(host), przycisk(t.pokazStrone, onStrona));
      case 'zalogowano':
        return s!.koniec
          ? ekran(t.zalogowano, s!.zapisano === undefined ? t.konczy : s!.zapisano ? t.konczyZapisano : t.konczyNieZapisano, przycisk(t.zamknij, zamknijZ))
          : ekran(t.zalogowano, t.jeszczeStrona, przycisk(t.pokazStrone, onStrona));
      default:
        return ekran(wyslano.current ? t.loguje : t.otwiera, wysyla === 'sprawdzam' ? t.sprawdzam : lacze || host, undefined, true);
    }
  };

  return (
    <div className="ka-modal" {...tloZamyka(zamknijZ)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg zlog" role="dialog" aria-modal="true" aria-labelledby={tid}>
        <button type="button" className="ka-ib zlog-x" onClick={zamknijZ} aria-label={t.zamknij}>
          <X size={18} />
        </button>
        {tresc()}
      </div>
    </div>
  );
}
