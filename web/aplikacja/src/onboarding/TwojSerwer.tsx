/*
 * „Twój serwer”: stan, jeden główny przycisk zależny od stanu, daty i czynności (płatności, restart, kopia, rezygnacja, usunięcie).
 * Rezygnacja i karta idą przez stronę Stripe. Usunięcie danych jest od razu, więc pyta z datą i osobnym potwierdzeniem.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { ArrowClockwise, ArrowSquareOut, ArrowUUpLeft, CaretRight, CloudArrowUp, Devices, DownloadSimple, EnvelopeSimple, Receipt, SignOut, Trash, type Icon } from '@phosphor-icons/react';
import { T } from '../i18n';
import { odpytuj } from '../app/odpytuj';
import { useOkno, tloZamyka } from './parts';
import { Spinner } from './PolaczKonto';
import Rama from './Rama';
import { apiAi, type KontoAi, type UrzadzenieTelefonu } from './apiAi';
import { para, pilotAktywny, zapomnijParowanie } from './telefon';
import Odstapienie from './Odstapienie';
import PobierzDane from './PobierzDane';
import { adresPolaczenia, coZeZwrotem, czekaNaRezygnacje, czytajWejscie, maDaneNaSerwerze, moze, poUmowie, stoi, wraca, wRezygnacji, zrobiKopie, type Kwota, type OpisSerwera, dataSlownie, dataZGodzina, DNI_NA_POWROT, dodajDni, kwota, mozeZrezygnowac, opisSerwera, opisTutaj, opisSprzetu, pokazywanySerwer, type CoPolecenie, type Serwer } from './serwery';
import Wznowienie from './Wznowienie';
import { poprawnyEmail } from './zgloszenie';
import { adresPlatnosci, adresRezygnacji, adresWznowienia, kodBledu, moje, paraPlatnego, paraWlasnego, powodBledu, teraz, tekstBledu, wyjdz, wyslijPolecenie, zapiszPareSerwera, zapomnijZamowienie, zmienAdres } from './serweryApi';

export const adresNapisz = () => `mailto:contact@openkamil.com?subject=${encodeURIComponent(T.serwer.tematMaila)}`;

/** Po tylu milisekundach bez potwierdzenia rezygnacji mówimy, gdzie ją sprawdzić. */
const DLUGO_REZYGNACJA_MS = 60_000;
/** Tyle Kamil może milczeć w połączonej przeglądarce, zanim powiemy, że nie odpowiada. */
const MILCZY_MS = 20_000;

type Okno = 'uruchom' | 'rezygnacja' | 'usun' | 'urzadzenia' | 'pobierz' | 'odstapienie' | 'adres' | 'wznowienie' | 'swiezo' | null;

export default function TwojSerwer({
  tytul,
  onWejscie,
  onPlan,
  onZamowienie,
  onPolacz,
  onAi,
  onOtworz,
  rezygnacja,
  dane,
  onSwiezo,
}: {
  tytul: string;
  /** Sesja się skończyła albo zły adres: prosimy o link z maila. */
  onWejscie: () => void;
  /** null = sprzedaż wyłączona albo jeszcze nie wiadomo: nie zapraszamy do kupna. */
  onPlan: (() => void) | null;
  /** Zapisane w tej przeglądarce zamówienie, które jeszcze czeka na płatność. */
  onZamowienie: (() => void) | null;
  onPolacz: (id: string) => void;
  onAi: () => void;
  onOtworz: () => void;
  /** Człowiek kliknął „Zrezygnuj” na ekranie przygotowania: pytanie otwiera się od razu. */
  rezygnacja?: boolean;
  /** Powrót linkiem z maila do pobierania danych z tego serwera. */
  dane?: string;
  /** Ta czynność wymaga świeżego linku z maila. `dane`: po powrocie otwiera się pobieranie. */
  onSwiezo: (id: string, co?: 'dane') => void;
}) {
  const P = T.serwer.panel;
  const [lista, setLista] = useState<Serwer[] | null>(null);
  /** Powrót ze Stripe po rezygnacji: webhook idzie kilka sekund, a do tego czasu serwer ma jeszcze datę następnej płatności. */
  const [zrezygnowano, setZrezygnowano] = useState(() => new URLSearchParams(location.search).get('zrezygnowano'));
  const [dlugoCzeka, setDlugoCzeka] = useState(false);
  const [domyslny] = useState(() => paraPlatnego()?.id ?? null);
  const [wybrany, setWybrany] = useState<string | null>(dane ?? zrezygnowano);
  /** Powrót ze strony płatności za wznowienie: zanim centrala potwierdzi, nie pokazujemy drugi raz „Opłać i wznów”. */
  const [zaplacono, setZaplacono] = useState(() => czytajWejscie(location.search, '').powrot === 'zaplacono');
  const [blad, setBlad] = useState<string | null>(null);
  const [cisza, setCisza] = useState<string | null>(null);
  const [zajete, setZajete] = useState(false);
  /** Serwer, którego centrala nie wznowi (zwrot, spór, wstrzymana sprzedaż): zamiast tego samego przycisku droga do człowieka. */
  const [bezWznowienia, setBezWznowienia] = useState<string | null>(null);
  const [okno, setOkno] = useState<Okno>(rezygnacja ? 'rezygnacja' : dane ? 'pobierz' : null);
  // „Zrobione” mówimy tylko o tym, co człowiek kliknął przed chwilą, a nie o restarcie sprzed miesiąca.
  const [klikniete, setKlikniete] = useState<CoPolecenie | null>(null);
  const [nowyAdres, setNowyAdres] = useState<string | null>(null);

  const przyjmij = useCallback((l: Serwer[]) => {
    setLista(l);
    setCisza(null);
  }, []);
  const nieprzyjete = useCallback(
    (e: unknown) => {
      if (kodBledu(e) === 401 || kodBledu(e) === 403) onWejscie();
      else setCisza(tekstBledu(e));
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  const odswiez = useCallback(() => moje().then(przyjmij, nieprzyjete), [przyjmij, nieprzyjete]);

  const s = pokazywanySerwer(lista ?? [], wybrany, domyslny);
  const czekamy = !!s && (s.polecenie?.stan === 'czeka' || s.stan === 'oplacone' || s.stan === 'uruchamianie');
  // Pytamy samego Kamila, bo zgłoszenia do centrali nie mówią, czy odpowiada tej przeglądarce i czy ma konto AI.
  const sparowana = paraPlatnego();
  const tutaj = sparowana?.id === s?.id ? sparowana : null;
  const pytamKamila = !!tutaj && pilotAktywny() && !!s && opisSerwera(s, teraz()).glowny === 'otworz';
  const [kamil, setKamil] = useState<{ odpowiada: boolean | null; ai: boolean | null }>(() => ({
    odpowiada: new URLSearchParams(location.search).has('milczy') ? false : null,
    ai: null,
  }));
  useEffect(() => {
    if (!pytamKamila) return;
    let odKiedy: number | null = null;
    let zywy = true;
    const jest = (k: KontoAi[]) => {
      odKiedy = null;
      if (zywy) setKamil({ odpowiada: true, ai: k.some((x) => x.zalogowany) });
    };
    const cisza = () => {
      odKiedy ??= Date.now();
      if (zywy && Date.now() - odKiedy >= MILCZY_MS) setKamil((x) => ({ ...x, odpowiada: false }));
    };
    void apiAi.lista().then(jest, cisza);
    const stop = odpytuj({ coMs: 10_000, pobierz: () => apiAi.lista(), wynik: jest, blad: cisza });
    return () => {
      zywy = false;
      stop();
    };
  }, [pytamKamila]);
  const poZaplacie = zaplacono && !!s && s.wznowienie;
  useEffect(() => {
    if (!zaplacono) return;
    const u = new URL(location.href);
    u.searchParams.delete('powrot');
    u.searchParams.set('widok', 'moj');
    history.replaceState(null, '', u);
    const t = setTimeout(() => setZaplacono(false), DLUGO_REZYGNACJA_MS);
    return () => clearTimeout(t);
  }, [zaplacono]);
  const potwierdzana = !!s && s.id === zrezygnowano && czekaNaRezygnacje(s);
  useEffect(() => void odswiez(), [odswiez]);
  // Potwierdzona: znacznik znika z adresu, żeby stary link nie czekał na nic.
  useEffect(() => {
    if (!s || s.id !== zrezygnowano || potwierdzana) return;
    setZrezygnowano(null);
    const u = new URL(location.href);
    u.searchParams.delete('zrezygnowano');
    history.replaceState(null, '', u);
  }, [s, zrezygnowano, potwierdzana]);
  useEffect(() => {
    if (!potwierdzana) return;
    const t = setTimeout(() => setDlugoCzeka(true), DLUGO_REZYGNACJA_MS);
    return () => clearTimeout(t);
  }, [potwierdzana]);
  useEffect(
    () => odpytuj({ coMs: poZaplacie || (potwierdzana && !dlugoCzeka) ? 2000 : czekamy ? 5000 : 30_000, pobierz: () => moje().catch((e: unknown) => (nieprzyjete(e), null)), wynik: (l) => l && przyjmij(l) }),
    [czekamy, poZaplacie, potwierdzana, dlugoCzeka, nieprzyjete, przyjmij],
  );
  // Powrót ze strony Stripe (nowe dane karty, rezygnacja): stan od razu, a przycisk znów działa.
  useEffect(() => {
    const wrocil = () => {
      if (document.visibilityState !== 'visible') return;
      setZajete(false);
      void odswiez();
    };
    document.addEventListener('visibilitychange', wrocil);
    window.addEventListener('pageshow', wrocil);
    return () => {
      document.removeEventListener('visibilitychange', wrocil);
      window.removeEventListener('pageshow', wrocil);
    };
  }, [odswiez]);

  const wyloguj = async () => {
    setZajete(true);
    setBlad(null);
    try {
      await wyjdz();
    } catch (e) {
      if (kodBledu(e) !== 401) {
        setBlad(tekstBledu(e));
        return setZajete(false);
      }
    }
    if (paraPlatnego()) zapomnijParowanie();
    if (!paraWlasnego()) zapiszPareSerwera(null);
    zapomnijZamowienie();
    // Świeże wczytanie: nic z tamtej sesji nie zostaje w pamięci strony.
    location.assign(`${location.pathname}?sciezka=serwer`);
  };

  if (!s)
    return (
      <Rama ekran="serwer/moj" tytul={tytul} intro={lista ? P.pusto : cisza ?? P.wczytuje} auto>
        {lista ? (
          <div className="ok-actions">
            {onPlan && (
              <button type="button" className="ok-later" onClick={onPlan}>
                {P.glowny.kup}
              </button>
            )}
            <button type="button" className="ok-save" onClick={() => void wyjdz().catch(() => {}).then(onWejscie)}>
              {P.innyAdres}
            </button>
          </div>
        ) : cisza ? (
          <div className="ok-actions">
            <button type="button" className="ok-save" onClick={() => void odswiez()}>
              {T.wspolne.sprobujPonownie}
            </button>
          </div>
        ) : (
          <p role="status" className="ok-sr-czekam">
            <Spinner />
          </p>
        )}
      </Rama>
    );

  const zCentrali: OpisSerwera = poZaplacie ? { opis: 'potwierdzamy', ton: 'czeka', glowny: null } : opisSerwera(s, teraz());
  const o = tutaj
    ? opisTutaj(zCentrali, {
        odpowiada: kamil.odpowiada,
        ai: kamil.ai ?? (tutaj.gotowe ? null : false),
        poRestarcie: s.polecenie?.co === 'uruchom_ponownie' && (s.polecenie.stan !== 'zrobione' || klikniete === 'uruchom_ponownie'),
      })
    : zCentrali;
  const zPieniedzmi = s.stan !== 'czeka_na_platnosc';
  const zyje = !s.odstapiono && (s.stan === 'dziala' || s.stan === 'zalegla_platnosc');
  /** Umowa trwa, więc liczą się jej daty, także gdy serwer akurat milczy. */
  const wUmowie = !s.odstapiono && (s.stan === 'dziala' || stoi(s));
  const usuwa = o.opis === 'usuwanie';
  const trwa = s.polecenie?.stan === 'czeka' ? s.polecenie.co : null;
  const maDane = maDaneNaSerwerze(s);
  const pobierze = moze(s, 'pobierz_dane');
  // Zatrzymany za zaległość, którego centrala nie wznowi: to samo zdanie co po odmowie na „Opłać i wznów”.
  const nieWznowi = (o.glowny === 'wznow' && bezWznowienia === s.id) || (o.opis === 'wstrzymany' && !s.wznowienie);
  const oZwrocie = zdanieOZwrocie(s);
  const doOdstapienia = s.odstapienieDo && Date.parse(s.odstapienieDo) > teraz() ? s.odstapienieDo : null;
  const zamknijOkno = () => setOkno(null);
  /** Nowa czynność zdejmuje zdanie po poprzedniej: na ekranie zostaje jedno, o tym, co teraz. */
  const bezStarychZdan = () => {
    setBlad(null);
    setKlikniete(null);
    setNowyAdres(null);
  };
  const otworz = (ktore: Okno) => {
    bezStarychZdan();
    setOkno(ktore);
  };
  const cichy = o.opis === 'cisza' || o.opis === 'cisza_tutaj' || o.opis === 'cisza_po_restarcie';

  const kopiaTeraz = zrobiKopie(s, teraz()) && !cichy;

  const doStripe = (skad: () => Promise<string>, odmowa?: (powod: string | null) => boolean) => {
    setZajete(true);
    bezStarychZdan();
    setOkno(null);
    skad().then(
      (adres) => location.assign(adres),
      (e: unknown) => {
        setZajete(false);
        if (kodBledu(e) === 401) return onWejscie();
        if (odmowa?.(powodBledu(e))) return;
        // Strona Stripe się nie otworzyła, więc na pewno nic nie pobrano.
        setBlad(`${tekstBledu(e)} ${T.serwer.plan.nicNiePobrano}`);
      },
    );
  };
  const wyslij = (co: CoPolecenie) => {
    setZajete(true);
    bezStarychZdan();
    setOkno(null);
    setKlikniete(co);
    if (co === 'uruchom_ponownie') setKamil({ odpowiada: null, ai: null }); // po restarcie pytamy od nowa
    setWybrany(s.id); // po usunięciu człowiek dalej widzi ten sam serwer
    wyslijPolecenie(s.id, co)
      .then(odswiez)
      .catch((e: unknown) => {
        setKlikniete(null);
        if (powodBledu(e) === 'zaloguj_mailem') return setOkno('swiezo');
        if (kodBledu(e) === 401 || kodBledu(e) === 403) return onWejscie();
        setBlad(tekstBledu(e));
      })
      .finally(() => setZajete(false));
  };

  const guzik = (tekst: string, onClick: () => void) => (
    <button type="button" className="ok-save" disabled={zajete} onClick={onClick}>
      {tekst}
    </button>
  );
  const napisz = (
    <a className="ok-save ok-pobierz" href={adresNapisz()}>
      {T.serwer.napisz}
    </a>
  );
  const glowny = (): ReactNode => {
    switch (o.glowny) {
      case 'otworz':
        return tutaj ? guzik(P.glowny.otworz, onOtworz) : guzik(P.glowny.polacz, () => onPolacz(s.id));
      case 'ai':
        // Konto odłączone już po konfiguracji: tylko ten jeden krok, a potem z powrotem do Kamila.
        return guzik(P.glowny.ai, tutaj?.gotowe ? () => location.assign(adresPolaczenia('ai')) : onAi);
      case 'platnosci':
        return guzik(P.glowny.platnosci, () => doStripe(() => adresPlatnosci(s.id)));
      case 'wznow':
        if (bezWznowienia === s.id) return napisz;
        // Po końcu abonamentu wznowienie to nowa umowa: najpierw cena i zgody. Zatrzymany za zaległość tylko dopłaca.
        if (s.stan === 'do_usuniecia') return guzik(P.glowny.wznow, () => otworz('wznowienie'));
        return guzik(P.glowny.wznow, () =>
          doStripe(
            () => adresWznowienia(s.id),
            (powod) => {
              if (powod !== 'nie_teraz' && powod !== 'wylaczona' && powod !== 'brak_maszyn') return false;
              setBezWznowienia(s.id);
              return true;
            },
          ),
        );
      case 'uruchom':
        return guzik(P.glowny.uruchom, () => otworz('uruchom'));
      case 'napisz':
        return napisz;
      case 'kup':
        if (s.stan === 'czeka_na_platnosc' && onZamowienie) return guzik(T.serwer.zamowienie.zaplac, onZamowienie);
        return onPlan && guzik(poUmowie(s) ? P.glowny.kupNowy : P.glowny.kup, onPlan);
      default:
        return null;
    }
  };

  const F = P.fakty;
  const fakty: [string, string][] = [];
  if (s.doZaplaty && s.stan === 'zalegla_platnosc') fakty.push([F.doZaplaty, kwota(s.doZaplaty.kwota, s.doZaplaty.waluta)]);
  if (s.konczySie && wUmowie) fakty.push([F.koniec, dataSlownie(s.konczySie)], [F.usuniemy, dataSlownie(dodajDni(s.konczySie, DNI_NA_POWROT))]);
  else if (s.konczySie && zyje) fakty.push([F.wstrzymamy, dataSlownie(s.konczySie)]);
  else if (s.dane?.do && !zyje && !wUmowie) fakty.push([F.usuniemy, dataSlownie(s.dane.do)]);
  else if (s.nastepna && wUmowie && !potwierdzana) fakty.push([F.nastepna, `${dataSlownie(s.nastepna.data)}, ${kwota(s.nastepna.kwota, s.nastepna.waluta)}`]);
  else if (s.oplaconyDo && wUmowie) fakty.push([F.oplacony, dataSlownie(s.oplaconyDo)]);
  if (maDane) fakty.push([F.kopia, s.ostatniaKopia ? dataZGodzina(s.ostatniaKopia) : F.bezKopii]);
  if (o.ton === 'zle' && (zyje || stoi(s)) && s.ostatniPuls) fakty.push([F.odezwal, dataZGodzina(s.ostatniPuls)]);
  if (s.sprzet && maDane) fakty.push([F.sprzet, opisSprzetu(s.sprzet)]);
  if (s.wersja && zyje) fakty.push([F.wersja, s.wersja]);

  const czynnosci: { nazwa: string; opis: string; ikona: Icon; onClick: () => void; grozne?: boolean; wyl?: boolean }[] = [];
  // Rachunki i odstąpienie zostają także wtedy, gdy danych już nie ma.
  const rachunki = { ...P.platnosci, ikona: Receipt, onClick: () => doStripe(() => adresPlatnosci(s.id)) };
  const odstapienie = doOdstapienia ? [{ nazwa: P.odstap.nazwa, opis: P.odstap.opis(dataSlownie(doOdstapienia)), ikona: ArrowUUpLeft, onClick: () => otworz('odstapienie') }] : [];
  if (usuwa) czynnosci.push(rachunki, ...odstapienie);
  else {
    // Rachunki i rezygnacja są pod tą samą nazwą zawsze, także gdy główny przycisk prowadzi na tę samą stronę Stripe.
    if (zPieniedzmi) czynnosci.push(rachunki);
    if (moze(s, 'uruchom_ponownie') && o.glowny !== 'uruchom') czynnosci.push({ ...P.uruchom, ikona: ArrowClockwise, onClick: () => otworz('uruchom'), wyl: trwa === 'uruchom_ponownie' });
    if (kopiaTeraz) czynnosci.push({ ...P.kopia, ikona: CloudArrowUp, onClick: () => wyslij('zrob_kopie'), wyl: !!trwa });
    // Listę zna sam serwer, więc widać ją tylko z przeglądarki, która jest z nim połączona.
    if (zyje && tutaj && !cichy) czynnosci.push({ nazwa: P.urzadzenia.nazwa, opis: P.urzadzenia.opis, ikona: Devices, onClick: () => otworz('urzadzenia') });
    if (s.adresDoPoprawy) czynnosci.push({ nazwa: P.adres.nazwa, opis: s.adresDoPoprawy, ikona: EnvelopeSimple, onClick: () => otworz('adres') });
    if (mozeZrezygnowac(s)) czynnosci.push({ nazwa: P.zrezygnuj.nazwa, opis: s.rezygnacjaZwrot ? P.zrezygnuj.zwrot(napisKwoty(s.rezygnacjaZwrot)) : P.zrezygnuj.opis[wRezygnacji(s) === 'doKonca' ? 'doKonca' : 'bezOplat'], ikona: SignOut, onClick: () => otworz('rezygnacja'), wyl: potwierdzana && !dlugoCzeka });
    czynnosci.push(...odstapienie);
    if (pobierze) czynnosci.push({ ...P.pobierz, ikona: DownloadSimple, onClick: () => otworz('pobierz') });
    if (moze(s, 'usun_dane')) czynnosci.push({ ...P.usun, ikona: Trash, onClick: () => otworz('usun'), grozne: true });
  }

  const p = s.polecenie;
  // Udany restart i kopię potwierdzamy raz, po kliknięciu. Nieudane mówimy, dopóki podaje je centrala: nieaktualne sama pomija.
  // Gdy mówi o tym już sam stan serwera albo tej czynności nie da się teraz powtórzyć, drugiego zdania nie ma.
  const juzWStanie = usuwa || o.opis === 'restart' || o.opis === 'cisza_po_restarcie' || (!!p && (p.co === 'zrob_kopie' ? !kopiaTeraz : p.co !== 'usun' && !moze(s, p.co)));
  const oPoleceniu = p && !juzWStanie && (p.stan !== 'zrobione' || p.co === klikniete) ? P.polecenia[p.co][p.stan] : null;

  return (
    <Rama
      ekran="serwer/moj"
      tytul={tytul}
      auto
      okno={
        okno === 'uruchom' ? (
          <Pytanie tytul={P.pytanieUruchom.tytul} przycisk={P.glowny.uruchom} onTak={() => wyslij('uruchom_ponownie')} onClose={() => setOkno(null)}>
            <p>{P.pytanieUruchom.opis}</p>
          </Pytanie>
        ) : okno === 'swiezo' ? (
          <Pytanie tytul={P.swiezo.tytul} przycisk={T.serwer.wejscie.wyslij} onTak={() => onSwiezo(s.id)} onClose={zamknijOkno}>
            <p>{P.swiezo.opis}</p>
          </Pytanie>
        ) : okno === 'rezygnacja' ? (
          <Rezygnacja s={s} onTak={() => doStripe(() => adresRezygnacji(s.id))} onClose={() => setOkno(null)} />
        ) : okno === 'usun' ? (
          <Usuniecie s={s} odstapienieDo={doOdstapienia} onTak={() => wyslij('usun')} onPobierz={pobierze ? () => setOkno('pobierz') : null} onClose={zamknijOkno} />
        ) : /* Otwarte okno nie zależy od przycisku: serwer może zamilknąć w trakcie pobierania. */ okno === 'pobierz' && maDane ? (
          <PobierzDane s={s} onWejscie={onWejscie} onSwiezo={() => onSwiezo(s.id, 'dane')} onClose={zamknijOkno} />
        ) : okno === 'odstapienie' ? (
          <Odstapienie s={s} bezDanych={usuwa || s.stan === 'usuniety'} onWejscie={onWejscie} onZmiana={() => void odswiez()} onClose={zamknijOkno} />
        ) : okno === 'adres' && s.adresDoPoprawy ? (
          <Adres
            id={s.id}
            teraz={s.adresDoPoprawy}
            onZmieniony={(adres) => {
              setNowyAdres(adres);
              setOkno(null);
              void odswiez();
            }}
            onClose={zamknijOkno}
          />
        ) : okno === 'wznowienie' ? (
          <Wznowienie
            s={s}
            onWejscie={onWejscie}
            onNieDaSie={() => {
              setBezWznowienia(s.id);
              setOkno(null);
            }}
            onClose={zamknijOkno}
          />
        ) : okno === 'urzadzenia' ? (
          <Urzadzenia onClose={() => setOkno(null)} />
        ) : null
      }
    >
      {lista && lista.length > 1 && (
        <label className="ok-field ok-sr-wybor">
          {P.wybor}
          <select value={s.id} onChange={(e) => setWybrany(e.target.value)}>
            {lista.map((x, i) => (
              <option key={x.id} value={x.id}>
                {P.numer(i + 1)}: {P.stan[opisSerwera(x, teraz()).opis].nazwa}
              </option>
            ))}
          </select>
        </label>
      )}
      <div className={`ok-sr-stan is-${o.ton}`} role="status">
        <b>
          <i aria-hidden="true" /> {P.stan[o.opis].nazwa}
        </b>
        {/* Bez połączenia nie wiemy, czy Kamil ma konto AI, więc nie mówimy, że pracuje. */}
        {(tutaj || o.opis !== 'dziala') && <p>{nieWznowi ? P.bezWznowienia : P.stan[o.opis].opis}</p>}
        {maDane && !pobierze && (cichy || stoi(s) || s.stan === 'wstrzymany' || s.stan === 'do_usuniecia') && !usuwa && <p>{P.daneNaSerwerze}</p>}
        {/* Serwer, który nie ruszył: te same zdania o pieniądzach co na ekranie po zakupie. */}
        {s.stan === 'blad' && s.rezygnacjaZwrot && <p>{T.serwer.zamowienie.bezpieczne.map((x, i) => (i === 1 && s.zwrotSamOd ? P.oddamySami(dataSlownie(s.zwrotSamOd)) : x)).slice(o.opis === 'blad_wznowienie' ? 1 : 0).join(' ')}</p>}
        {oZwrocie && <p>{oZwrocie}</p>}
        {o.glowny === 'otworz' && !tutaj && <p>{P.niepolaczona}</p>}
      </div>
      {oPoleceniu && (
        <p role="status" className={p?.stan === 'blad' ? 'ok-err' : 'ok-sr-czekam'}>
          {p?.stan === 'czeka' && <Spinner />} {oPoleceniu}
        </p>
      )}
      {potwierdzana && (
        <p role="status" className="ok-sr-czekam">
          {!dlugoCzeka && <Spinner />} {dlugoCzeka ? P.rezygnacja.dlugo : P.rezygnacja.czeka}
        </p>
      )}
      {nowyAdres && (
        <p role="status" className="ok-sr-czekam">
          {T.serwer.wejscie.wyslano.introZnany(nowyAdres)}
        </p>
      )}
      {blad && (
        <p role="alert" className="ok-err">
          {blad}
        </p>
      )}
      {cisza && (
        <p role="status" className="ok-sr-drobne">
          {T.serwer.zamowienie.nieSprawdzono}
        </p>
      )}
      {o.glowny && <div className="ok-actions ok-sr-glowny">{glowny()}</div>}
      {fakty.length > 0 && !usuwa && (
        <dl className="ok-sr-fakty">
          {fakty.map(([nazwa, wartosc]) => (
            <div key={nazwa}>
              <dt>{nazwa}</dt>
              <dd>{wartosc}</dd>
            </div>
          ))}
        </dl>
      )}
      {czynnosci.length > 0 && (
        <ul className="ok-sr-czynnosci" aria-label={P.czynnosci}>
          {czynnosci.map(({ nazwa, opis, ikona: Ikona, onClick, grozne, wyl }) => (
            <li key={nazwa}>
              <button type="button" className={grozne ? 'is-grozne' : undefined} disabled={zajete || wyl} onClick={onClick}>
                <Ikona size={19} aria-hidden="true" />
                <span>
                  <b>{nazwa}</b>
                  <small>{opis}</small>
                </span>
                {nazwa === P.platnosci.nazwa ? <ArrowSquareOut size={15} aria-hidden="true" /> : <CaretRight size={15} aria-hidden="true" />}
              </button>
            </li>
          ))}
        </ul>
      )}
      <p className="ok-sr-drobne">
        <button type="button" className="ok-link" disabled={zajete} onClick={() => void wyloguj()}>
          {P.wyloguj}
        </button>
      </p>
    </Rama>
  );
}

/* ---------- okna z pytaniem ---------- */

/** Okno z jednym pytaniem i „Anuluj”. Bez `przycisk` zostaje samo zamknięcie. Używają go też okna z osobnych plików. */
export function Pytanie({
  tytul,
  children,
  przycisk,
  anuluj: nazwaAnuluj = T.wspolne.anuluj,
  grozne,
  wyl,
  onTak,
  onClose,
}: {
  tytul: string;
  children: ReactNode;
  przycisk?: string;
  anuluj?: string;
  grozne?: boolean;
  wyl?: boolean;
  onTak?: () => void;
  onClose: () => void;
}) {
  // Fokus na „Anuluj”: Enter wciśnięty z rozpędu niczego nie uruchamia.
  const anuluj = useRef<HTMLButtonElement>(null);
  const ref = useOkno(onClose, anuluj);
  return (
    <div className="ob-modal" {...tloZamyka(onClose)}>
      <div className="ob-popup" role="dialog" aria-modal="true" aria-labelledby="ok-pytanie-tytul" ref={ref} tabIndex={-1}>
        <div className="ob-popup-body ok-sr-pytanie">
          <h2 id="ok-pytanie-tytul">{tytul}</h2>
          {children}
          <div className="ob-popup-actions">
            <button type="button" className="ok-ghost is-line" ref={anuluj} onClick={onClose}>
              {nazwaAnuluj}
            </button>
            {przycisk && (
              <button type="button" className={`ok-save is-small${grozne ? ' is-grozne' : ''}`} disabled={wyl} onClick={onTak}>
                {przycisk}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

const napisKwoty = (k: Kwota) => kwota(k.kwota, k.waluta);

function Rezygnacja({ s, onTak, onClose }: { s: Serwer; onTak: () => void; onClose: () => void }) {
  const R = T.serwer.panel.pytanieRezygnacja;
  const d = s.oplaconyDo;
  const co = wRezygnacji(s);
  const punkty =
    co === 'doKonca'
      ? [d ? R.pracuje(dataSlownie(d)) : R.pracujeBezDaty, d ? R.czekaja(dataSlownie(dodajDni(d, DNI_NA_POWROT))) : R.czekajaBezDaty(DNI_NA_POWROT), R.potem]
      : s.rezygnacjaZwrot
        ? [R.zwrot(napisKwoty(s.rezygnacjaZwrot)), R.bezOplat, ...(s.dane ? [R.bezpieczne(DNI_NA_POWROT), R.potem] : [])]
        : [...(s.stan === 'blad' && wraca(s) && !s.spor ? [R.bezZwrotu] : []), R.bezOplat, ...(s.dane ? [R.poKoncu(DNI_NA_POWROT), R.potem] : [])];
  return (
    <Pytanie tytul={R.tytul} anuluj={R.zostaw} przycisk={R.przycisk} onTak={onTak} onClose={onClose}>
      <ul className="ok-serwer-punkty">
        {punkty.map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ul>
      <p>{R.stripe}</p>
    </Pytanie>
  );
}

/** Co z pieniędzmi po końcu umowy. null = nic nie oddajemy, więc o tym milczymy. */
function zdanieOZwrocie(s: Serwer): string | null {
  const Z = T.serwer.panel.zwrot;
  const co = coZeZwrotem(s);
  if (co === null || co === 'spor' || co === 'bank') return co && Z[co];
  const ile = napisKwoty(s.zwrot!);
  if (co !== 'czeka') return Z[co](ile);
  const dzien = s.zwrotDo ?? (s.odstapiono && dodajDni(s.odstapiono, 14));
  return Z.czeka(ile, dzien && dataSlownie(dzien));
}

function Usuniecie({ s, odstapienieDo, onTak, onPobierz, onClose }: { s: Serwer; odstapienieDo: string | null; onTak: () => void; onPobierz: (() => void) | null; onClose: () => void }) {
  const U = T.serwer.panel.pytanieUsun;
  const [zgoda, setZgoda] = useState(false);
  const dzis = new Date(teraz()).toISOString();
  const oplacone = s.stan === 'dziala' && !s.konczySie && s.oplaconyDo && Date.parse(s.oplaconyDo) > teraz() ? s.oplaconyDo : null;
  return (
    <Pytanie tytul={U.tytul(dataSlownie(dzis))} przycisk={U.przycisk} grozne wyl={!zgoda} onTak={onTak} onClose={onClose}>
      <ul className="ok-serwer-punkty">
        {U.punkty.map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ul>
      {oplacone && <p>{U.oplacone(dataSlownie(oplacone))}</p>}
      {odstapienieDo && <p>{U.odstapienie(dataSlownie(odstapienieDo))}</p>}
      {s.odstapiono && <p>{U.poOdstapieniu}</p>}
      {onPobierz && (
        <button type="button" className="ok-small" onClick={onPobierz}>
          {U.najpierwPobierz}
        </button>
      )}
      <label className="ok-zgoda">
        <input type="checkbox" checked={zgoda} onChange={(e) => setZgoda(e.target.checked)} />
        <span>{U.rozumiem}</span>
      </label>
    </Pytanie>
  );
}

/** Literówka w adresie z płatności: bez tej poprawki nikt nie dostanie linku do serwera. */
function Adres({ id, teraz: obecny, onZmieniony, onClose }: { id: string; teraz: string; onZmieniony: (adres: string) => void; onClose: () => void }) {
  const A = T.serwer.panel.adres;
  const [email, setEmail] = useState(obecny);
  const [trwa, setTrwa] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  const zapisz = () => {
    const adres = email.trim();
    if (trwa) return;
    if (!poprawnyEmail(adres)) return setBlad(T.kreator.serwer.zlyEmail);
    setTrwa(true);
    setBlad(null);
    zmienAdres(id, adres).then(
      () => onZmieniony(adres),
      (e: unknown) => {
        setBlad(tekstBledu(e));
        setTrwa(false);
      },
    );
  };
  return (
    <Pytanie tytul={A.tytul} przycisk={A.przycisk} wyl={trwa || email.trim().toLowerCase() === obecny.toLowerCase()} onTak={zapisz} onClose={onClose}>
      <p>{A.opis}</p>
      <form
        className="ok-field"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          zapisz();
        }}
      >
        <label htmlFor="ok-sr-adres">{T.serwer.wejscie.email}</label>
        <input id="ok-sr-adres" type="email" autoComplete="email" inputMode="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} />
      </form>
      {blad && (
        <p role="alert" className="ok-err">
          {blad}
        </p>
      )}
    </Pytanie>
  );
}

function Urzadzenia({ onClose }: { onClose: () => void }) {
  const U = T.serwer.panel.urzadzenia;
  const zamknij = useRef<HTMLButtonElement>(null);
  const ref = useOkno(onClose, zamknij);
  const [lista, setLista] = useState<UrzadzenieTelefonu[] | null>(null);
  const [pytam, setPytam] = useState<string | null>(null);
  const [trwa, setTrwa] = useState(false);
  const [blad, setBlad] = useState(false);
  const wczytaj = useCallback(() => {
    setBlad(false);
    return apiAi.telefon().then(
      (t) => setLista(t.urzadzenia),
      () => setBlad(true),
    );
  }, []);
  useEffect(() => void wczytaj(), [wczytaj]);
  const odlacz = (id: string) => {
    if (pytam !== id) return setPytam(id);
    setTrwa(true);
    apiAi
      .odlaczTelefon(id)
      .then(wczytaj, () => setBlad(true))
      .finally(() => {
        setTrwa(false);
        setPytam(null);
      });
  };
  return (
    <div className="ob-modal" {...tloZamyka(onClose)}>
      <div className="ob-popup" role="dialog" aria-modal="true" aria-labelledby="ok-urzadzenia-tytul" ref={ref} tabIndex={-1}>
        <div className="ob-popup-body ok-sr-pytanie">
          <h2 id="ok-urzadzenia-tytul">{U.nazwa}</h2>
          <p>{U.odlaczanie}</p>
          {!lista && !blad && (
            <p role="status" className="ok-sr-czekam">
              <Spinner />
            </p>
          )}
          {lista && (
            <ul className="ok-sr-urzadzenia">
              {lista.map((u) => (
                <li key={u.id}>
                  <span>
                    {u.nazwa}
                    {u.ostatnio && <small>{dataZGodzina(u.ostatnio)}</small>}
                  </span>
                  {u.id === para()?.urz ? (
                    <small>{U.to}</small>
                  ) : (
                    <button type="button" className="ok-small" disabled={trwa} aria-label={`${pytam === u.id ? U.potwierdz : T.wspolne.odlacz}: ${u.nazwa}`} onClick={() => odlacz(u.id)}>
                      {pytam === u.id ? U.potwierdz : T.wspolne.odlacz}
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
          {blad && (
            <p role="alert" className="ok-err">
              {U.nieWczytano}
            </p>
          )}
          <div className="ob-popup-actions">
            {blad && (
              <button type="button" className="ok-ghost is-line" onClick={() => void wczytaj()}>
                {T.wspolne.sprobujPonownie}
              </button>
            )}
            <button type="button" className="ok-save is-small" ref={zamknij} onClick={onClose}>
              {T.wspolne.zamknij}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
