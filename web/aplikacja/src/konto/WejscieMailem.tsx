/*
 * Nowe urządzenie bez kodu QR: mail, wybór komputera, cztery cyfry i pytanie, czy na komputerze widać, że się udało.
 * Dostęp zapisujemy dopiero po „Tak, widać”; wcześniej Kamil nic z tego urządzenia nie dostaje.
 * Tą samą drogą aplikacja na komputerze staje się oknem Kamila z innego komputera (`okno`).
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { T, jezyk } from '../i18n';
import { trescBledu } from '../onboarding/bledyApi';
import { kluczPodpisu, kontoTutaj, moje, przyjmijDostep, wczytajKontoOkna, zapomnijKonto, zglosProsbe, type MojeKonto } from '../onboarding/kontoUrzadzenia';
import { Prosba, type Dostep, type StanProsby } from '../onboarding/noweUrzadzenie';
import { przelaczNa } from '../onboarding/okno';
import { Spinner } from '../onboarding/PolaczKonto';
import Rama from '../onboarding/Rama';
import { useOferta } from '../onboarding/serweryApi';
import { POBIERZ_OD_RAZU } from '../onboarding/prostyStart';
import { PRZEKAZNIK } from '../onboarding/telefon';
import { czytajAdres } from '../onboarding/urzadzeniaProtokol';
import { bladLogowania, kodBledu, komputeryKonta, koniecDrogi, opisZmiany, polaczListy, toUrzadzenie } from './dane';
import GdziePracuje from './GdziePracuje';
import { Przelaczam } from './KamilWOknie';
import LogowanieKonta, { drogaOkna, drogaPrzegladarki } from './LogowanieKonta';
import { EkranCyfr, EkranSprawdz } from './ProsbaODostep';
import { pilnujKonta } from './odswiezanie';
import TwojeKonto from './TwojeKonto';
import { naStart } from './drogaMaila';

/** Tyle najwyżej czekamy na ofertę serwera. Bez niej zostaje sam komputer. */
const CZEKAJ_NA_OFERTE_MS = 1500;
const PROSBA_S = 600; // tyle samo czeka komputer

export type WOknie = {
  /** Komputer, z którym okno jest już połączone, więc nie ma go do wyboru. */
  bez?: string;
  intro?: string;
  tutaj?: string;
  /** Okno straciło dostęp do Kamila na innym komputerze: to zdanie mówi, co się stało, zamiast błędu logowania. */
  bezDostepu?: string;
  /** Okno pokazywało Kamila z innego komputera: każdy ekran ma drogę do rozmów, które zostały tutaj. */
  zInnego?: boolean;
  /** Pierwszy start: bez innych komputerów na koncie nie ma o co pytać. */
  tylkoGdySa?: boolean;
  onTen: () => void;
  onWstecz?: () => void;
};

export default function WejscieMailem({ okno }: { okno?: WOknie }) {
  const [droga] = useState(okno ? drogaOkna : drogaPrzegladarki);
  const [zalogowany, setZalogowany] = useState(() => !!okno || kontoTutaj() !== null); // okno zapyta program, czyje to konto
  const [konto, setKonto] = useState<MojeKonto | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [wybrany, setWybrany] = useState<string | null>(null);
  const [stan, setStan] = useState<StanProsby>({ etap: 'laczy' });
  const [zostalo, setZostalo] = useState(PROSBA_S);
  const [bezUrzadzen, setBezUrzadzen] = useState(false);
  const [przerwane, setPrzerwane] = useState(false);
  const prosba = useRef<Prosba | null>(null);
  const oferta = useOferta();
  const { nazwa: nazwaPrzegladarki, rodzaj } = toUrzadzenie();
  const nazwa = (okno && konto?.komputery.find((k) => k.ten)?.nazwa) || nazwaPrzegladarki;
  const telefon = !okno && rodzaj === 'telefon';
  /** Ostatni krok w oknie: program przełącza się na tamten komputer. Dostęp czeka w pamięci, żeby dało się ponowić. */
  const [przelacza, setPrzelacza] = useState<string | null>(null);

  const [mojeKonto, setMojeKonto] = useState(false);

  const wOkienku = !!okno;
  const wczytaj = useCallback(async () => {
    setBlad(null);
    try {
      if (wOkienku) {
        await wczytajKontoOkna();
        if (!kontoTutaj()) return setZalogowany(false);
      }
      setKonto(await moje());
    } catch (e) {
      if (!kontoTutaj()) return setZalogowany(false); // konto zakończyło tę sesję: jeszcze raz mail
      setBlad(bladLogowania(e, 'mail').tekst);
    }
  }, [wOkienku]);
  useEffect(() => {
    if (zalogowany) void wczytaj();
  }, [zalogowany, wczytaj]);
  useEffect(() => {
    if (!zalogowany || wOkienku) return;
    return pilnujKonta({ odRazu: mojeKonto, wczytaj: moje, ustaw: setKonto, zalogowany: () => kontoTutaj() !== null, wylogowano: () => setZalogowany(false), strona: document });
  }, [zalogowany, wOkienku, mojeKonto]);
  // Kto zamyka ekran, zabiera prośbę ze sobą.
  useEffect(() => () => prosba.current?.anuluj(), []);
  const cyfry = stan.etap === 'cyfry' ? stan.cyfry : null;
  useEffect(() => {
    if (!cyfry) return;
    const koniec = Date.now() + PROSBA_S * 1000;
    const t = window.setInterval(() => setZostalo(Math.max(0, Math.round((koniec - Date.now()) / 1000))), 1000);
    return () => clearInterval(t);
  }, [cyfry]);

  const wroc = () => {
    prosba.current?.anuluj();
    prosba.current = null;
    setWybrany(null);
    setBezUrzadzen(false);
    setPrzerwane(false);
  };
  const popros = async (id: string) => {
    prosba.current?.anuluj();
    setBlad(null);
    setPrzerwane(false);
    setStan({ etap: 'laczy' });
    setZostalo(PROSBA_S);
    setWybrany(id);
    const adres = czytajAdres(konto?.komputery.find((k) => k.id === id)?.adres ?? '');
    const P = T.kontoKamila.potwierdz;
    if (!adres) {
      setWybrany(null);
      return setBlad(P.brakKomputera);
    }
    const p: Prosba = new Prosba(adres, { podpis: (await kluczPodpisu()).publicKey, nazwa, jezyk }, { przekaznik: PRZEKAZNIK }, (s) => prosba.current === p && setStan(s));
    prosba.current = p;
    try {
      await p.zacznij(zglosProsbe(id));
    } catch (e) {
      if (prosba.current !== p) return;
      wroc();
      if (!kontoTutaj()) return setZalogowany(false);
      setBlad(kodBledu(e) === 'nie_ma' ? P.brakKomputera : bladLogowania(e, 'mail').tekst);
    }
  };
  const odNowa = () => {
    wroc();
    zapomnijKonto();
    setKonto(null);
    setMojeKonto(false);
    setZalogowany(false);
  };

  const zmienKamila = async (k: { id: string; nazwa: string }, d: Dostep) => {
    setBlad(null);
    setPrzelacza(k.nazwa);
    try {
      await przelaczNa({ id: k.id, nazwa: k.nazwa }, d);
    } catch (e) {
      setBlad(trescBledu(e, T.kontoKamila.ustawienia.nieUdalo));
    }
  };

  const wyjscie = okno ? okno.onWstecz : naStart;
  // Serwer nie ma okna ani nazwy komputera, więc na razie otwiera go tylko przeglądarka.
  const komputery = komputeryKonta(konto?.komputery.filter((k) => k.adres && !(okno && (k.ten || k.serwer || k.id === okno.bez))) ?? []);
  const nieMaOCoPytac = !!okno?.tylkoGdySa && konto !== null && komputery.length === 0;
  const onTen = okno?.onTen;
  // Serwer jest na liście pierwszy, więc nie może wskoczyć pod palec komuś, kto już sięga po komputer.
  const [bezOferty, setBezOferty] = useState(false);
  const czekaNaOferte = !okno && konto !== null && oferta === null && !bezOferty;
  useEffect(() => {
    if (!czekaNaOferte) return;
    const t = window.setTimeout(() => setBezOferty(true), CZEKAJ_NA_OFERTE_MS);
    return () => clearTimeout(t);
  }, [czekaNaOferte]);
  useEffect(() => {
    if (nieMaOCoPytac) onTen?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nieMaOCoPytac]);
  if (!zalogowany) return <LogowanieKonta droga={droga} telefon={telefon} onGotowe={() => setZalogowany(true)} intro={okno?.bezDostepu} onWstecz={wyjscie} onTutaj={okno?.zInnego ? okno.onTen : undefined} onPozniej={okno && !okno.onWstecz ? okno.onTen : undefined} />;
  if (!konto || nieMaOCoPytac || czekaNaOferte)
    return (
      <Rama ekran="konto/wczytuje" tytul={T.kontoKamila.gdzie.tytul} intro={okno?.bezDostepu} wstecz={wyjscie} komputer auto>
        {blad ? (
          <>
            <p role="alert" className="ok-err">
              {blad}
            </p>
            <div className="ok-actions">
              <button type="button" className="ok-save" onClick={() => void wczytaj()}>
                {T.kontoKamila.telefon.jeszczeRaz}
              </button>
              {okno && (
                <button type="button" className="ok-link" onClick={okno.onTen}>
                  {T.kontoKamila.gdzie.tenKomputer}
                </button>
              )}
            </div>
          </>
        ) : (
          <>
            <p role="status" className="ok-sr-czekam">
              <Spinner /> {T.wspolne.laczy}
            </p>
            {okno?.zInnego && (
              <button type="button" className="ok-link" onClick={okno.onTen}>
                {T.kontoKamila.gdzie.tenKomputer}
              </button>
            )}
          </>
        )}
      </Rama>
    );
  const komputer = komputery.find((k) => k.id === wybrany);
  if (mojeKonto && !okno) return <TwojeKonto konto={konto} onZmiana={wczytaj} onWylogowano={odNowa} onWstecz={() => setMojeKonto(false)} />;
  if (!komputer)
    return (
      <GdziePracuje
        komputery={komputery}
        telefon={telefon}
        okno={okno && { intro: komputery.length ? (okno.bezDostepu ?? okno.intro) : T.kontoKamila.okno.introBrak, tutaj: okno.tutaj }}
        oferta={!okno && !bezOferty && oferta && oferta.sprzedaz !== 'wylaczona' ? oferta : null}
        blad={blad}
        konto={okno ? undefined : { mail: konto.mail, czeka: konto.zmiana ? opisZmiany(konto.zmiana).tytul : null, onOtworz: () => setMojeKonto(true) }}
        onKomputer={(id) => void popros(id)}
        onTen={onTen ?? (() => location.assign(komputery.length ? '?sciezka=komputer' : POBIERZ_OD_RAZU))}
        onZainstaluj={() => location.assign('?sciezka=komputer')}
        onSerwer={() => location.assign('?sciezka=serwer')}
        onWstecz={wyjscie}
      />
    );
  if (stan.etap === 'sprawdz') {
    const dostep = stan.dostep;
    if (przelacza) return <Przelaczam napis={T.kontoKamila.okno.przelaczam(przelacza)} blad={blad} onJeszczeRaz={() => void zmienKamila(komputer, dostep)} />;
    return (
      <EkranSprawdz
        nazwa={nazwa}
        przerwane={przerwane}
        komputer={okno && komputer.nazwa}
        onTak={() => void (okno ? zmienKamila(komputer, dostep) : przyjmijDostep(dostep, nazwa, rodzaj).then(naStart, (e: unknown) => (wroc(), setBlad(trescBledu(e, T.kontoKamila.ustawienia.nieUdalo)))))}
        onNie={() => setPrzerwane(true)}
        onJeszczeRaz={wroc}
      />
    );
  }
  const koniec = stan.etap === 'koniec' ? { ...koniecDrogi(stan.powod, 'cyfry'), dalej: stan.powod === 'odrzucona' ? ('odNowa' as const) : stan.powod === 'limit' ? null : ('jeszczeRaz' as const) } : null;
  return (
    <EkranCyfr
      komputer={komputer}
      urzadzenia={polaczListy([], konto.urzadzenia.filter((u) => !u.ten)).map((u) => ({ id: u.konto!, nazwa: u.nazwa, rodzaj: u.rodzaj, ostatnio: u.ostatnio }))}
      cyfry={cyfry}
      zostalo={zostalo}
      koniec={koniec}
      bezUrzadzen={bezUrzadzen}
      onNieMam={() => setBezUrzadzen(true)}
      onJeszczeRaz={() => void popros(komputer.id)}
      onOdNowa={odNowa}
      onNowyKamil={onTen ?? (() => location.assign('?sciezka=komputer'))}
      onWstecz={bezUrzadzen && !koniec ? () => setBezUrzadzen(false) : wroc}
    />
  );
}
