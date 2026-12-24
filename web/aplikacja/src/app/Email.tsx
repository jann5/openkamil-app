/*
 * „E-mail Kamila”: Kamil dostaje własną skrzynkę, piszesz do niego jak w Slacku, a on odpisuje w tym samym wątku.
 * Cztery bloki dla osoby nietechnicznej: jak to działa, skrzynka Kamila (adres, hasło), kto może pisać (Twój adres,
 * lista, obcy) i stan (działa, błąd, ile maili pominął). Hasło idzie tylko do serwera OpenKamil na tym komputerze
 * (poczta/konta.py) i nie wraca. Serwery poczty Kamil znajduje sam z adresu; pyta o nie dopiero, gdy ich nie widzi.
 */
import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { apiAi, krokBledu, type StanEmail } from '../onboarding/apiAi';
import { CircleNotch, EnvelopeSimple } from '../ui/ikony';
import { BladWczytania } from './BladWczytania';
import { Przelacznik, Segmenty, UstGrupa, UstWiersz } from './czesci';
import { StanPolaczenia } from './StanPolaczenia';
import { odpytuj } from './odpytuj';
import { opisSkrzynki, type Znak } from './opisStanu';
import { trescBledu } from '../onboarding/bledyApi';
import { useTuUstawiasz } from '../onboarding/powrotKomputera';
import { T } from '../i18n';

const E = T.email;

type Props = { toast: (t: string) => void };

const linie = (tekst: string) =>
  tekst
    .split(/[\n,;]+/)
    .map((x) => x.trim())
    .filter(Boolean);

export function EmailKamila(props: Props) {
  const tu = useTuUstawiasz();
  return tu ? <Email {...props} /> : <p>{tu === null ? T.wspolne.wczytuje : E.tylkoWAplikacji}</p>;
}

function Email({ toast }: Props) {
  const [stan, setStan] = useState<StanEmail | null>(null);
  const [blad, setBlad] = useState('');
  const [bladFormularza, setBladFormularza] = useState('');
  const [trwa, setTrwa] = useState(false);
  const [zmieniam, setZmieniam] = useState(false);
  const [usuwam, setUsuwam] = useState(false);
  // Skrzynka Kamila.
  const [adres, setAdres] = useState('');
  const [haslo, setHaslo] = useState('');
  const [imap, setImap] = useState('');
  const [smtp, setSmtp] = useState('');
  // Kamil nie znalazł serwerów sam: dopiero wtedy pytamy o nie człowieka.
  const [podajSerwery, setPodajSerwery] = useState(false);
  // Kto może pisać.
  const [wlasciciel, setWlasciciel] = useState('');
  const [inni, setInni] = useState('');
  const [obcy, setObcy] = useState<'cisza' | 'info'>('cisza');
  const [ufam, setUfam] = useState(false);

  const wczytaj = useCallback(async () => {
    try {
      const s = await apiAi.email();
      setStan(s);
      setWlasciciel((x) => x || s.wlasciciel || '');
      setInni((x) => x || s.dozwoleni.join('\n'));
      setObcy(s.obcy);
      setUfam(s.ufam_serwerowi);
      setBlad('');
    } catch (e) {
      setBlad(trescBledu(e, E.bledy.wczytaj));
    }
  }, []);

  useEffect(() => {
    void wczytaj();
  }, [wczytaj]);

  // Dopóki ekran jest otwarty, stan (działa / błąd / liczniki) odświeża się sam.
  useEffect(() => odpytuj({ coMs: 15_000, pobierz: apiAi.email, wynik: setStan }), []);

  /** Zmiana skrzynki albo „Zaloguj ponownie” (wtedy z wpisanym adresem, zostaje hasło). */
  const otworzFormularz = (a = '') => {
    setAdres(a);
    setHaslo('');
    setImap('');
    setSmtp('');
    setPodajSerwery(false);
    setBladFormularza('');
    setZmieniam(true);
  };

  const podlacz = async (e: FormEvent) => {
    e.preventDefault();
    setBladFormularza('');
    setTrwa(true);
    try {
      setStan(
        await apiAi.emailSkrzynka({
          adres: adres.trim(),
          nazwa: '',
          imap_host: imap.trim(),
          imap_port: 993,
          smtp_host: smtp.trim(),
          smtp_port: 465,
          login: '',
          tls: 'ssl',
          smtp_tls: 'ssl',
          haslo,
        }),
      );
      setHaslo('');
      setZmieniam(false);
      toast(E.podlaczono(adres.trim()));
    } catch (err) {
      const krok = krokBledu(err, T.polaczenia.formularz);
      setPodajSerwery((x) => x || krok === 'serwery');
      setBladFormularza(krok ? T.polaczenia.formularz[krok] : trescBledu(err, E.bledy.podlacz));
    } finally {
      setTrwa(false);
    }
  };

  const zapisz = async () => {
    setBlad('');
    setTrwa(true);
    try {
      setStan(await apiAi.emailZapisz({ wlasciciel: wlasciciel.trim(), dozwoleni: linie(inni), obcy, ufam_serwerowi: ufam }));
      toast(E.kto.zapisano);
    } catch (err) {
      setBlad(trescBledu(err, E.bledy.zapisz));
    } finally {
      setTrwa(false);
    }
  };

  const wylacz = async () => {
    setBlad('');
    try {
      setStan(await apiAi.emailWylacz());
      toast(E.stan.wylaczono);
    } catch (err) {
      setBlad(trescBledu(err, E.bledy.wylacz));
    }
  };

  const usun = async () => {
    setBlad('');
    try {
      setStan(await apiAi.emailUsunSkrzynke());
      setUsuwam(false);
      toast(E.usunieto);
    } catch (err) {
      setBlad(trescBledu(err, E.bledy.usun));
    }
  };

  if (!stan) {
    return blad ? (
      <BladWczytania blad={blad} onPonow={wczytaj} />
    ) : (
      <p>{E.wczytuje}</p>
    );
  }

  const pokazFormularz = !stan.adres_kamila || zmieniam;
  // Ten sam znak co przy innych połączeniach; „działa” dopiero po pierwszym udanym sprawdzeniu skrzynki.
  const usterka = stan.blad ? opisSkrzynki({ czyta: stan.czyta ?? false, wysyla: false, krok: stan.krok ?? null, blad: stan.blad }) : null;
  const znak: Znak | null = !stan.wlaczony ? null : usterka ? usterka.znak : stan.dziala && stan.sprawdzono ? 'dziala' : 'sprawdzam';
  const zdanie = znak && usterka ? usterka.zdanie : znak === 'dziala' ? E.stan.dziala : '';
  const p = stan.pominiete;
  const pominieteLinie = [
    p.obcy ? E.stan.obcy(p.obcy) : '',
    p.niepotwierdzony ? E.stan.niepotwierdzony(p.niepotwierdzony) : '',
    p.automat ? E.stan.automat(p.automat) : '',
    p.za_duzo ? E.stan.zaDuzo(p.za_duzo) : '',
    p.za_duzy ? E.stan.zaDuzy(p.za_duzy) : '',
  ].filter(Boolean);

  return (
    <>
      {blad && (
        <p className="kh-info is-blad" role="alert">
          {blad}
        </p>
      )}

      <UstGrupa tytul={E.jakToDziala.tytul} opis={E.jakToDziala.opis}>
        {E.jakToDziala.kroki.map((krok, i) => (
          <UstWiersz key={krok} nazwa={`${i + 1}. ${krok}`} />
        ))}
        <UstWiersz nazwa={E.jakToDziala.bezpiecznie} />
      </UstGrupa>

      <UstGrupa tytul={E.skrzynka.tytul} opis={E.skrzynka.opis}>
        {stan.adres_kamila && !zmieniam && (
          <UstWiersz ikona={<EnvelopeSimple size={20} />} nazwa={E.skrzynka.polaczona(stan.adres_kamila)}>
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => otworzFormularz()}>
              {E.skrzynka.zamien}
            </button>
            {usuwam ? (
              <>
                <span>{E.skrzynka.usunPytanie}</span>
                <button type="button" className="ka-pill is-sm" onClick={usun}>
                  {E.skrzynka.usunTak}
                </button>
              </>
            ) : (
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setUsuwam(true)}>
                {E.skrzynka.usun}
              </button>
            )}
          </UstWiersz>
        )}
        {!stan.adres_kamila && <UstWiersz nazwa={E.skrzynka.nieMa} />}
        {pokazFormularz && (
          <form className="kh-form" onSubmit={podlacz}>
            <p className="kh-info">{E.skrzynka.wlasna}</p>
            <label className="kh-pole is-szerokie">
              <span>{E.skrzynka.adres}</span>
              <input className="ks-input" type="email" value={adres} onChange={(e) => setAdres(e.target.value)} placeholder={E.skrzynka.adresPrzyklad} autoComplete="off" spellCheck={false} required />
            </label>
            <label className="kh-pole is-szerokie">
              <span>{E.skrzynka.haslo}</span>
              <input className="ks-input" type="password" value={haslo} onChange={(e) => setHaslo(e.target.value)} autoComplete="new-password" spellCheck={false} required />
              <small>{E.skrzynka.hasloOpis}</small>
            </label>
            {bladFormularza && (
              <p className="kh-info is-blad" role="alert">
                {bladFormularza}
              </p>
            )}
            {podajSerwery && (
              <>
                <label className="kh-pole">
                  <span>{T.poczta.serwerOdbioru}</span>
                  <input className="ks-input" value={imap} onChange={(e) => setImap(e.target.value)} placeholder={T.poczta.przykladImap} spellCheck={false} required={!!smtp.trim()} />
                </label>
                <label className="kh-pole">
                  <span>{T.poczta.serwerWysylki}</span>
                  <input className="ks-input" value={smtp} onChange={(e) => setSmtp(e.target.value)} placeholder={T.poczta.przykladSmtp} spellCheck={false} required={!!imap.trim()} />
                </label>
              </>
            )}
            <button type="submit" className="ka-pill" disabled={trwa}>
              {trwa ? (
                <>
                  <CircleNotch size={14} className="kp-spin" /> {E.skrzynka.sprawdzam}
                </>
              ) : (
                E.skrzynka.polacz
              )}
            </button>
            {zmieniam && (
              <button type="button" className="ka-pill is-ghost" onClick={() => setZmieniam(false)}>
                {T.wspolne.anuluj}
              </button>
            )}
          </form>
        )}
      </UstGrupa>

      <UstGrupa tytul={E.kto.tytul} opis={E.kto.opis}>
        <form
          className="kh-form"
          onSubmit={(e) => {
            e.preventDefault();
            void zapisz();
          }}
        >
          <label className="kh-pole is-szerokie">
            <span>{E.kto.wlasciciel}</span>
            <input className="ks-input" type="email" value={wlasciciel} onChange={(e) => setWlasciciel(e.target.value)} placeholder={E.kto.wlascicielPrzyklad} autoComplete="off" spellCheck={false} required />
            <small>{E.kto.wlascicielOpis}</small>
          </label>
          <label className="kh-pole is-szerokie">
            <span>{E.kto.inni}</span>
            <textarea className="ks-input" rows={3} value={inni} onChange={(e) => setInni(e.target.value)} placeholder={E.kto.inniPrzyklad} spellCheck={false} />
            <small>{E.kto.inniOpis}</small>
          </label>
          <UstWiersz nazwa={E.kto.obcy} opis={obcy === 'info' ? E.kto.obcyInfoOpis : E.kto.obcyOpis}>
            <Segmenty
              wartosc={obcy}
              etykieta={E.kto.obcy}
              onZmien={setObcy}
              opcje={[
                { id: 'cisza', nazwa: E.kto.obcyCisza },
                { id: 'info', nazwa: E.kto.obcyInfo },
              ]}
            />
          </UstWiersz>
          <UstWiersz nazwa={E.kto.ufam} opis={E.kto.ufamOpis}>
            <Przelacznik wl={ufam} onZmien={setUfam} etykieta={E.kto.ufam} />
          </UstWiersz>
          <button type="submit" className="ka-pill" disabled={trwa || !stan.adres_kamila}>
            {E.kto.zapisz}
          </button>
        </form>
      </UstGrupa>

      <UstGrupa tytul={E.stan.tytul}>
        <UstWiersz
          nazwa={znak ? <StanPolaczenia znak={znak} /> : E.stan.wylaczony}
          opis={[zdanie, stan.wlaczony && !stan.blad ? E.stan.rozmowy(stan.rozmowy) : ''].filter(Boolean).join(' ') || undefined}
        >
          {znak && usterka?.naprawa === 'zaloguj' && !zmieniam && (
            <button type="button" className="ka-pill is-sm" onClick={() => otworzFormularz(stan.adres_kamila ?? '')}>
              {T.polaczenia.zalogujPonownie}
            </button>
          )}
          {stan.wlaczony && (
            <button type="button" className="ka-pill is-ghost is-sm" onClick={wylacz}>
              {E.stan.wylacz}
            </button>
          )}
        </UstWiersz>
        {stan.wlaczony && <UstWiersz nazwa={E.stan.pominiete} opis={pominieteLinie.length ? pominieteLinie.join(' · ') : E.stan.niczego} />}
      </UstGrupa>
    </>
  );
}
