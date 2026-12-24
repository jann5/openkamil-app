/*
 * „Poczta”: skrzynki, które Kamil czyta (IMAP), a po zgodzie także wysyła z nich maile (SMTP).
 * Z przeglądarką Kamila poczta działa na jej stronie: „Zaloguj się do Gmaila / Outlooka” otwiera ją (ZalogujPoczte.tsx),
 * człowiek loguje się jak zwykle i klika „Gotowe”, a innej poczty (WP, Onet, firmowa) nawet nie trzeba tu wybierać.
 * Haseł do aplikacji, serwerów i logowania na stronie Google/Microsoftu nikt wtedy nie widzi. Formularz pokazuje się tylko
 * przy naprawie skrzynki podłączonej wcześniej (`naprawiam`): takie skrzynki działają dalej. Bez przeglądarki (serwer bez
 * okna) zostaje podłączanie: OAuth, gdy wersja je ma, albo hasło. Przy każdej skrzynce jest prawdziwy stan (działa / nie
 * działa) i jeden przycisk, który ją naprawia (StanPolaczenia.tsx).
 * Hasło idzie tylko do serwera OpenKamil na tym komputerze: tam jest sprawdzane logowaniem, szyfrowane i zapisywane
 * (src/openkamil/poczta/konta.py). Nie wraca ani do aplikacji, ani do modelu.
 */
import { Fragment, useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { apiAi, krokBledu, wAplikacji, type LogowaniePoczty, type PocztaWPrzegladarce, type SkrzynkaPoczty, type Szyfrowanie } from '../onboarding/apiAi';
import { BrandColor } from '../ui/Brand';
import { CircleNotch, EnvelopeSimple, Lock } from '../ui/ikony';
import { BladWczytania } from './BladWczytania';
import { UstGrupa, UstWiersz } from './czesci';
import { MenuElementu } from './MenuElementu';
import { menuPolaczenia } from './menuElementow';
import { zIkonami } from './ikonyMenu';
import { PodpisSkrzynki } from './PodpisSkrzynki';
import { ZalogujPoczte } from './ZalogujPoczte';
import { StanPolaczenia, useStanySkrzynek } from './StanPolaczenia';
import { odpytuj } from './odpytuj';
import { useDoNaprawy } from './Rozlaczone';
import { opisSkrzynki, uslugaSkrzynki } from './opisStanu';
import { trescBledu } from '../onboarding/bledyApi';
import { useTuUstawiasz } from '../onboarding/powrotKomputera';
import { T } from '../i18n';
import './poczta.css';

const P = T.poczta;
const L = T.polaczenia;

type Serwer = { imap: string; imapPort: number; imapTls: Szyfrowanie; smtp: string; smtpPort: number; smtpTls: Szyfrowanie };

const SSL = { imapPort: 993, imapTls: 'ssl' as Szyfrowanie, smtpPort: 465, smtpTls: 'ssl' as Szyfrowanie };

const GMAIL: Serwer = { imap: 'imap.gmail.com', smtp: 'smtp.gmail.com', ...SSL };

/** „Inna poczta”: bez serwerów. Kamil znajduje je sam z adresu (src/openkamil/poczta/odkryj.py). */
const SAM: Serwer = { imap: '', smtp: '', ...SSL };

const OUTLOOK = ['outlook.com', 'outlook.pl', 'hotmail.com', 'hotmail.pl', 'live.com', 'live.pl', 'msn.com'];

type Rodzaj = 'gmail' | 'outlook' | 'inna';

const domena = (adres: string) => adres.trim().toLowerCase().split('@')[1] ?? '';

type Props = { toast: (t: string) => void };

export function PocztaKamila(props: Props) {
  const tu = useTuUstawiasz();
  return tu ? <Poczta {...props} /> : <p>{tu === null ? T.wspolne.wczytuje : P.tylkoWAplikacji}</p>;
}

function Poczta({ toast }: Props) {
  const [skrzynki, setSkrzynki] = useState<SkrzynkaPoczty[] | null>(null);
  const [blad, setBlad] = useState('');
  /** Lista skrzynek się nie wczytała: to nie to samo, co brak skrzynek. */
  const [bladListy, setBladListy] = useState('');
  const [rodzaj, setRodzaj] = useState<Rodzaj | null>(null);
  const [adres, setAdres] = useState('');
  const [nazwa, setNazwa] = useState('');
  const [haslo, setHaslo] = useState('');
  const [wiecej, setWiecej] = useState(false);
  const [serwer, setSerwer] = useState<Serwer & { login: string }>({ ...SAM, login: '' });
  // Kamil nie znalazł serwerów sam: dopiero wtedy pokazujemy te pola bez pytania.
  const [podajSerwery, setPodajSerwery] = useState(false);
  const [zapisane, setZapisane] = useState<string | null>(null);
  const [doHasla, setDoHasla] = useState(0);
  const poleHasla = useRef<HTMLInputElement>(null);
  const kafle = useRef<HTMLDivElement>(null);
  const [hasloGmail, setHasloGmail] = useState(false);
  const [hasloInna, setHasloInna] = useState(false);
  // Naprawa skrzynki podłączonej wcześniej hasłem: tylko wtedy przy działającej przeglądarce widać formularz.
  const [naprawiam, setNaprawiam] = useState(false);
  const [trwa, setTrwa] = useState(false);
  const [usuwam, setUsuwam] = useState<string | null>(null);
  const [oauth, setOauth] = useState<Record<LogowaniePoczty, boolean>>({ google: false, microsoft: false });
  const [czekam, setCzekam] = useState<LogowaniePoczty | null>(null);
  const [stany, sprawdzSkrzynke] = useStanySkrzynek(skrzynki);
  const [przegl, setPrzegl] = useState<{ dostepna: boolean; zalogowane: PocztaWPrzegladarce[] }>({ dostepna: false, zalogowane: [] });

  const odswiez = useCallback(async () => {
    try {
      setSkrzynki(await apiAi.poczta());
      setBladListy('');
      setPrzegl(await apiAi.pocztaWPrzegladarce().catch(() => ({ dostepna: false, zalogowane: [] })));
    } catch (e) {
      setBladListy(trescBledu(e, P.bledy.wczytaj));
    }
  }, []);

  useEffect(() => {
    void odswiez();
    // Logowanie Google i Microsoftu wraca na adres tego komputera, więc na serwerze jest strona poczty albo hasło.
    if (wAplikacji()) apiAi.pocztaOauth().then(setOauth, () => undefined);
  }, [odswiez]);

  // Po „Zaloguj się w …” logowanie trwa w przeglądarce; skrzynka pojawia się na liście, gdy człowiek wróci.
  useEffect(() => {
    if (!czekam) return;
    const przed = new Map((skrzynki ?? []).map((s) => [s.id, s.auth]));
    return odpytuj({
      coMs: 3000,
      pobierz: apiAi.poczta,
      wynik: (teraz) => {
        const nowa = teraz.find((s) => s.auth === czekam && przed.get(s.id) !== czekam);
        setSkrzynki(teraz);
        if (!nowa) return;
        void sprawdzSkrzynke(nowa.id);
        toast(P.polaczono(nowa.adres));
        setCzekam(null);
        setRodzaj(null);
      },
      najdluzejMs: 300_000,
      poCzasie: () => setCzekam(null),
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [czekam]);

  const polacz = async (d: LogowaniePoczty) => {
    setBlad('');
    try {
      const { adres: a } = await apiAi.polaczPoczte(d, nazwa.trim());
      setCzekam(d);
      window.open(a, '_blank'); // w aplikacji link otwiera się w zwykłej przeglądarce
    } catch (err) {
      setBlad(trescBledu(err, P.bledy.logowanie));
    }
  };

  const wybierzRodzaj = (r: Rodzaj) => {
    setRodzaj(r);
    setNaprawiam(false);
    setHasloGmail(false);
    setHasloInna(false);
    setBlad('');
    setZapisane(null);
    setPodajSerwery(false);
    setSerwer({ ...(r === 'gmail' ? GMAIL : SAM), login: '' });
  };

  const zmienAdres = (a: string) => {
    setAdres(a);
    // Serwery wczytane z zapisanej skrzynki nie pasują do innej domeny: Kamil znajdzie nowe.
    if (zapisane && domena(a) !== zapisane) {
      setZapisane(null);
      setSerwer({ ...SAM, login: '' });
    }
  };

  /** „Zaloguj ponownie”: ten sam formularz z wpisanym adresem, zostaje tylko hasło. Zapis zastępuje starą skrzynkę. */
  // Pierwsza na liście jest domyślna: na nią przychodzą wyniki stałych zadań wysyłane mailem.
  const ustawDomyslna = async (s: SkrzynkaPoczty) => {
    try {
      await apiAi.zmienSkrzynke(s.id, { domyslna: true });
      await odswiez();
      toast(T.menuElementow.polaczenie.domyslnaOd(s.adres));
    } catch (e) {
      toast(trescBledu(e));
    }
  };

  const zalogujPonownie = (s: SkrzynkaPoczty) => {
    setBlad('');
    if (s.auth !== 'haslo') return void polacz(s.auth);
    const gmail = s.imap_host === GMAIL.imap;
    setRodzaj(gmail ? 'gmail' : 'inna');
    setNaprawiam(true);
    setHasloGmail(gmail);
    setAdres(s.adres);
    setNazwa(s.nazwa);
    setHaslo('');
    setSerwer({ imap: s.imap_host, imapPort: s.imap_port, imapTls: s.tls, smtp: s.smtp_host, smtpPort: s.smtp_port, smtpTls: s.smtp_tls, login: s.login === s.adres ? '' : s.login });
    setZapisane(domena(s.adres));
    setDoHasla((n) => n + 1);
  };

  useDoNaprawy(['poczta'], !!skrzynki, (id) => {
    const s = skrzynki?.find((x) => x.id === id);
    if (s) zalogujPonownie(s);
  });

  /** Wysyłanie z innych programów jest wyłączone, a tę pocztę Kamil może otworzyć w swojej przeglądarce. */
  const drugaDroga = (s: SkrzynkaPoczty) => {
    const stan = stany[s.id];
    const usluga = uslugaSkrzynki(s);
    return !!usluga && przegl.dostepna && !!stan && stan !== 'sprawdzam' && stan.krok === 'wlacz' && !przegl.zalogowane.some((z) => z.usluga === usluga);
  };
  const wPrzegladarce = (s: SkrzynkaPoczty) => {
    wybierzRodzaj(uslugaSkrzynki(s) ?? 'inna');
    requestAnimationFrame(() => kafle.current?.scrollIntoView({ block: 'start', behavior: 'smooth' }));
  };

  useEffect(() => {
    if (!doHasla) return;
    poleHasla.current?.scrollIntoView({ block: 'center' });
    poleHasla.current?.focus({ preventScroll: true });
  }, [doHasla]);

  const dodaj = async (e: FormEvent) => {
    e.preventDefault();
    setTrwa(true);
    setBlad('');
    try {
      const s = await apiAi.dodajSkrzynke({
        adres: adres.trim(),
        nazwa: nazwa.trim(),
        imap_host: serwer.imap.trim(),
        imap_port: serwer.imapPort,
        smtp_host: serwer.smtp.trim(),
        smtp_port: serwer.smtpPort,
        login: serwer.login.trim(),
        tls: serwer.imapTls,
        smtp_tls: serwer.smtpTls,
        haslo: rodzaj === 'gmail' ? haslo.replace(/\s+/g, '') : haslo, // Google pokazuje hasło w grupach po 4 litery
      });
      setHaslo('');
      setAdres('');
      setNazwa('');
      setRodzaj(null);
      toast(P.podlaczono(s.adres, s.foldery.length));
      setPodajSerwery(false);
      await odswiez();
      void sprawdzSkrzynke(s.id); // ta sama skrzynka po ponownym logowaniu ma już nowy stan
    } catch (err) {
      const krok = krokBledu(err, L.formularz);
      if (krok === 'serwery') setPodajSerwery(true);
      setBlad(krok === 'zaloguj' && rodzaj === 'gmail' ? L.formularz.zalogujGmail : krok ? L.formularz[krok] : trescBledu(err, P.bledy.podlacz));
    } finally {
      setTrwa(false);
    }
  };

  const usun = async (s: SkrzynkaPoczty) => {
    try {
      await apiAi.usunSkrzynke(s.id);
      toast(s.auth === 'haslo' ? P.odlaczonoHaslo(s.adres) : P.odlaczonoDostep(s.adres));
      await odswiez();
    } catch (err) {
      setBlad(trescBledu(err, P.bledy.odlacz));
    } finally {
      setUsuwam(null);
    }
  };

  /** Pocztę robi przeglądarka Kamila: bez haseł do aplikacji, serwerów i podłączania. */
  const naStronie = przegl.dostepna && !naprawiam;
  const gotowe = adres.includes('@') && haslo && !trwa;
  const outlookAdres = OUTLOOK.includes(domena(adres));

  const komunikat = blad && (
    <p className="kh-info is-blad" role="alert">
      <Lock size={16} />
      {blad}
    </p>
  );

  const czekamNaLogowanie = czekam && (
    <p className="kw-pusto">
      <CircleNotch size={16} className="ka-spin" /> {P.czekamNaLogowanie}{' '}
      <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setCzekam(null)}>
        {T.wspolne.anuluj}
      </button>
    </p>
  );

  const polaSerwera = (
    <>
      <p className="kp-tekst is-szerokie">{podajSerwery ? L.formularz.serwery : P.serweryOpis}</p>
      <label className="kh-pole">
        <span>{P.serwerOdbioru}</span>
        <input className="ks-input" value={serwer.imap} onChange={(e) => setSerwer({ ...serwer, imap: e.target.value })} required={!!serwer.smtp.trim()} placeholder={P.przykladImap} spellCheck={false} />
      </label>
      <label className="kh-pole">
        <span>{P.portOdbioru}</span>
        <span className="kp-port">
          <input className="ks-input" type="number" value={serwer.imapPort} onChange={(e) => setSerwer({ ...serwer, imapPort: Number(e.target.value) || 993 })} aria-label={P.portImap} />
          <Szyfr wartosc={serwer.imapTls} onZmien={(v) => setSerwer({ ...serwer, imapTls: v })} etykieta={P.szyfrImap} />
        </span>
      </label>
      <label className="kh-pole">
        <span>{P.serwerWysylki}</span>
        <input className="ks-input" value={serwer.smtp} onChange={(e) => setSerwer({ ...serwer, smtp: e.target.value })} required={!!serwer.imap.trim()} placeholder={P.przykladSmtp} spellCheck={false} />
      </label>
      <label className="kh-pole">
        <span>{P.portWysylki}</span>
        <span className="kp-port">
          <input className="ks-input" type="number" value={serwer.smtpPort} onChange={(e) => setSerwer({ ...serwer, smtpPort: Number(e.target.value) || 465 })} aria-label={P.portSmtp} />
          <Szyfr wartosc={serwer.smtpTls} onZmien={(v) => setSerwer({ ...serwer, smtpTls: v })} etykieta={P.szyfrSmtp} />
        </span>
      </label>
      <label className="kh-pole is-szerokie">
        <span>
          {P.login} <em>{P.loginInny}</em>
        </span>
        <input className="ks-input" value={serwer.login} onChange={(e) => setSerwer({ ...serwer, login: e.target.value })} autoComplete="off" spellCheck={false} />
      </label>
    </>
  );

  const formularz = (pola: ReactNode, przycisk: string) => (
    <form className="kh-form" onSubmit={dodaj}>
      {pola}
      {wiecej ? (
        <>
          <label className="kh-pole is-szerokie">
            <span>
              {P.imieOd} <em>{P.opcjonalnie}</em>
            </span>
            <input className="ks-input" value={nazwa} onChange={(e) => setNazwa(e.target.value)} placeholder={P.przykladImie} autoComplete="off" />
          </label>
        </>
      ) : (
        <button type="button" className="ka-pill is-ghost is-sm kp-wiecej" onClick={() => setWiecej(true)}>
          {P.wiecejOpcji}
        </button>
      )}
      {rodzaj === 'inna' && (wiecej || podajSerwery) && polaSerwera}
      {!(podajSerwery && blad === L.formularz.serwery) && komunikat}
      <button type="submit" className="ka-pill kp-glowny" disabled={!gotowe}>
        {trwa ? P.sprawdzamLogowanie : przycisk}
      </button>
    </form>
  );

  const adresHaslo = (etykietaAdresu: string, przyklad: string, etykietaHasla: string) => (
    <>
      <label className="kh-pole">
        <span>{etykietaAdresu}</span>
        <input className="ks-input" type="email" value={adres} onChange={(e) => zmienAdres(e.target.value)} placeholder={przyklad} autoComplete="off" spellCheck={false} />
      </label>
      <label className="kh-pole">
        <span>{etykietaHasla}</span>
        <input ref={poleHasla} className="ks-input" type="password" value={haslo} onChange={(e) => setHaslo(e.target.value)} autoComplete="new-password" spellCheck={false} />
      </label>
    </>
  );

  return (
    <div>
      <UstGrupa tytul={P.podlaczone} opis={P.podlaczoneOpis}>
        {bladListy && <BladWczytania blad={bladListy} onPonow={odswiez} />}
        {skrzynki === null ? !bladListy && (
          <p className="kw-pusto">
            <CircleNotch size={16} className="ka-spin" /> {T.wspolne.wczytuje}
          </p>
        ) : skrzynki.length === 0 && przegl.zalogowane.length === 0 ? (
          <p className="kw-pusto">{przegl.dostepna ? P.brakZPrzegladarka : P.brakSkrzynek}</p>
        ) : (
          skrzynki.map((s) => {
            const stan = opisSkrzynki(stany[s.id] === undefined ? 'sprawdzam' : stany[s.id]);
            return (
              <Fragment key={s.id}>
              <UstWiersz ikona={<EnvelopeSimple size={18} />} nazwa={<>{s.nazwa ? `${s.nazwa} <${s.adres}>` : s.adres} <StanPolaczenia znak={stan.znak} /></>} opis={s.firma ? `${s.firma} · ${stan.zdanie}` : stan.zdanie}>
                {usuwam === s.id ? (
                  <>
                    <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setUsuwam(null)}>
                      {T.wspolne.anuluj}
                    </button>
                    {/* key: bez niego React przerabia „Odłącz…” na ten przycisk i autoFocus nie działa po wyborze z menu. */}
                    <button key="tak" type="button" className="ka-pill is-sm is-danger" onClick={() => void usun(s)} autoFocus>
                      {T.wspolne.odlacz}
                    </button>
                  </>
                ) : (
                  <>
                    {drugaDroga(s) ? (
                      <button type="button" className="ka-pill is-sm" onClick={() => wPrzegladarce(s)}>
                        {L.poczta.wysylajZPrzegladarki}
                      </button>
                    ) : stan.naprawa && (
                      <button type="button" className="ka-pill is-sm" onClick={() => (stan.naprawa === 'zaloguj' ? zalogujPonownie(s) : void sprawdzSkrzynke(s.id))}>
                        {stan.naprawa === 'zaloguj' ? L.zalogujPonownie : L.sprawdzPonownie}
                      </button>
                    )}
                    <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setUsuwam(s.id)}>
                      {P.odlaczPytanie}
                    </button>
                    <MenuElementu
                      etykieta={T.aplikacja.menuZlecenia.wiecej(s.adres)}
                      obszar=".ks-row"
                      klasa="ka-wiecej"
                      pozycje={() =>
                        zIkonami(
                          menuPolaczenia({
                            sprawdz: () => void sprawdzSkrzynke(s.id),
                            ponownie: () => zalogujPonownie(s),
                            domyslne: s.id !== skrzynki[0].id && (() => void ustawDomyslna(s)),
                            domyslneOpis: T.menuElementow.polaczenie.domyslnaOpis,
                            odlacz: () => setUsuwam(s.id),
                          }),
                        )
                      }
                    />
                  </>
                )}
              </UstWiersz>
              <PodpisSkrzynki skrzynka={s} toast={toast} onZapisane={(n) => setSkrzynki((l) => l?.map((x) => (x.id === n.id ? { ...x, nazwa: n.nazwa, podpis: n.podpis } : x)) ?? null)} />
              </Fragment>
            );
          })
        )}
        {przegl.zalogowane.map((z) => (
          <UstWiersz key={z.usluga} ikona={<BrandColor id={z.usluga} size={18} />} nazwa={<>{z.adres ? `${z.nazwa} <${z.adres}>` : z.nazwa} <StanPolaczenia znak="podlaczone" /></>} opis={P.wPrzegladarce}>
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => void apiAi.zapomnijPoczteWPrzegladarce(z.usluga).then(odswiez, () => undefined)}>
              {T.wspolne.odlacz}
            </button>
          </UstWiersz>
        ))}
        {!rodzaj && czekamNaLogowanie}
        {!rodzaj && komunikat}
      </UstGrupa>

      <UstGrupa tytul={naStronie ? P.zalogujSkrzynke : skrzynki?.length ? P.polaczKolejna : P.polaczSkrzynke} opis={P.gdzie}>
        <div ref={kafle} className="kp-kafle" role="radiogroup" aria-label={P.gdzie}>
          <Kafel on={rodzaj === 'gmail'} onClick={() => wybierzRodzaj('gmail')} ikona={<BrandColor id="gmail" size={26} />} nazwa="Gmail" opis={P.gmailOpis} />
          <Kafel on={rodzaj === 'outlook'} onClick={() => wybierzRodzaj('outlook')} ikona={<BrandColor id="outlook" size={26} />} nazwa="Outlook" opis={P.outlookOpis} />
          <Kafel on={rodzaj === 'inna'} onClick={() => wybierzRodzaj('inna')} ikona={<EnvelopeSimple size={24} />} nazwa={P.inna} opis={P.innaOpis} />
        </div>

        {rodzaj === 'gmail' && (
          <div className="kp-panel">
            {naStronie ? (
              <>
                <p className="kp-tekst">{P.oknoGmail}</p>
                <ZalogujPoczte usluga="gmail" klasa="ka-pill kp-glowny" onKoniec={() => void odswiez()} />
              </>
            ) : oauth.google && !hasloGmail ? (
              <>
                <p className="kp-tekst">{P.stronaGoogle}</p>
                <button type="button" className="ka-pill kp-glowny" disabled={czekam !== null} onClick={() => void polacz('google')}>
                  {P.zalogujGoogle}
                </button>
                {czekamNaLogowanie}
                {komunikat}
                <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setHasloGmail(true)}>
                  {P.wolHaslo}
                </button>
              </>
            ) : (
              <>
                <ol className="kp-kroki">
                  <li>
                    {P.krok1Przed}{' '}
                    <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noreferrer">
                      {P.hasla}
                    </a>
                    {P.krok1Srodek}{' '}
                    <a href="https://myaccount.google.com/signinoptions/twosv" target="_blank" rel="noreferrer">
                      {P.weryfikacja}
                    </a>
                    .
                  </li>
                  <li>{P.krok2}</li>
                  <li>{P.krok3}</li>
                </ol>
                {formularz(adresHaslo(P.adresGmail, P.przykladGmail, P.hasloAplikacji), P.polaczGmail)}
              </>
            )}
          </div>
        )}

        {rodzaj === 'outlook' && (
          <div className="kp-panel">
            {naStronie ? (
              <>
                <p className="kp-tekst">{P.oknoOutlook}</p>
                <ZalogujPoczte usluga="outlook" klasa="ka-pill kp-glowny" onKoniec={() => void odswiez()} />
              </>
            ) : oauth.microsoft ? (
              <>
                <p className="kp-tekst">{P.stronaMicrosoft}</p>
                <button type="button" className="ka-pill kp-glowny" disabled={czekam !== null} onClick={() => void polacz('microsoft')}>
                  {P.zalogujMicrosoft}
                </button>
                {czekamNaLogowanie}
                {komunikat}
              </>
            ) : (
              <p className="kh-info" role="status">
                <Lock size={16} />
                <span>
                  {P.outlookBez}
                </span>
              </p>
            )}
          </div>
        )}

        {rodzaj === 'inna' && (
          <div className="kp-panel">
            {naStronie && !hasloInna ? (
              <>
                <p className="kp-tekst">{P.innaNaStronie}</p>
                {!wAplikacji() && (
                  <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setHasloInna(true)}>
                    {P.innaHaslem}
                  </button>
                )}
              </>
            ) : formularz(
              <>
                {adresHaslo(P.adresEmail, P.przykladFirma, P.hasloPoczty)}
                <p className="kp-tekst is-szerokie">{outlookAdres ? P.toOutlook : P.innaJak}</p>
              </>,
              P.polaczSkrzynke,
            )}
          </div>
        )}
      </UstGrupa>
    </div>
  );
}

function Kafel({ on, onClick, ikona, nazwa, opis }: { on: boolean; onClick: () => void; ikona: ReactNode; nazwa: string; opis: string }) {
  return (
    <button type="button" role="radio" aria-checked={on} className={`kp-kafel${on ? ' is-on' : ''}`} onClick={onClick}>
      <span className="kp-kafel-logo">{ikona}</span>
      <b>{nazwa}</b>
      <small>{opis}</small>
    </button>
  );
}

function Szyfr({ wartosc, onZmien, etykieta }: { wartosc: Szyfrowanie; onZmien: (v: Szyfrowanie) => void; etykieta: string }) {
  return (
    <select className="ks-input" value={wartosc} onChange={(e) => onZmien(e.target.value as Szyfrowanie)} aria-label={etykieta}>
      <option value="ssl">SSL</option>
      <option value="starttls">STARTTLS</option>
      <option value="brak">{P.bezSzyfrowania}</option>
    </select>
  );
}
