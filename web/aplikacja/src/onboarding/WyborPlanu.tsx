/*
 * Ekran zakupu serwera. Lewa strona: co to za serwer i co jest w cenie. Prawa: ile i kiedy się płaci, zgody i jeden przycisk.
 * O adres e-mail nie pytamy, zbiera go strona Stripe. Ceny i dane maszyny są tylko z oferty, daty liczymy z dzisiejszej.
 */
import { useContext, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { CaretLeft, Check, Cpu, HardDrives, MapPin, Memory, type Icon } from '@phosphor-icons/react';
import { odpytuj } from '../app/odpytuj';
import { T } from '../i18n';
import Logo from '../ui/Logo';
import { wOknie } from './apiAi';
import { BladCzlowieka, useCzlowiek } from './Czlowiek';
import { LinkWlasny } from './LinkWlasny';
import { NadAplikacja, useCiemny } from './ramaKontekst';
import Rama, { Tlo, useTytul } from './Rama';
import { SerwerWkrotce } from './SerwerWkrotce';
import Zgody from './Zgody';
import { BEZ_ZGOD, brakujaceZgody, dzienPlatnosci, kwota, minalCzasNaZaplate, mozeKupowac, nastepnaPoZakupie, opisSprzetu, type Oferta, type Sprzet } from './serwery';
import { linkDoSerwera, linkDoZaplaty, odswiezOferte, planZAplikacji, powodBledu, tekstBledu, wrocDoZamowienia, zakupZAplikacji, zamow, zamowienieZBledu, zapiszZakupZAplikacji } from './serweryApi';

/** Gdy maszyn zabrakło, co tyle sprawdzamy, czy jakaś się zwolniła. */
const CO_MS = 60_000;
/** Zdania centrali, które same mówią, że nic nie pobrano. */
const MOWIA_O_PIENIADZACH = ['nowe_dokumenty', 'proba', 'sprawdzenie', 'sprawdzenie_milczy'];

/** Strona: cały zakup tutaj. Aplikacja: te same dane i układ, a zgody i zapłata w przeglądarce. Potwierdzenie: ta druga część zakupu z aplikacji. */
type Droga = 'strona' | 'aplikacja' | 'potwierdzenie';

export default function WyborPlanu({ oferta: zGory, onWroc, onMam, onWlasny, onZamowienie }: { oferta: Oferta | null; onWroc: () => void; onMam: () => void; onWlasny: () => void; onZamowienie: () => void }) {
  const [nowsza, setNowsza] = useState<Oferta | null>(null);
  const oferta = nowsza ?? zGory;
  if (!oferta || oferta.sprzedaz === 'wylaczona')
    return (
      <Rama ekran="serwer/wkrotce" tytul={T.kreator.serwerKrok.tytul} intro={T.kreator.serwerKrok.intro} auto>
        <SerwerWkrotce onBack={onWroc} onWlasny={onWlasny} />
      </Rama>
    );
  const droga: Droga = !mozeKupowac(wOknie(), location.origin) ? 'aplikacja' : planZAplikacji() ? 'potwierdzenie' : 'strona';
  return <Zakup droga={droga} oferta={oferta} onOferta={setNowsza} onWroc={onWroc} onMam={onMam} onWlasny={onWlasny} onZamowienie={onZamowienie} />;
}

function Zakup({ droga, oferta, onOferta, onWroc, onMam, onWlasny, onZamowienie }: { droga: Droga; oferta: Oferta; onOferta: (o: Oferta) => void; onWroc: () => void; onMam: () => void; onWlasny: () => void; onZamowienie: () => void }) {
  const P = T.serwer.plan;
  const nad = useContext(NadAplikacja);
  const ciemny = useCiemny();
  const czlowiek = useCzlowiek(droga === 'aplikacja' ? null : oferta.sprawdzenie, ciemny);
  const h = useTytul('serwer/plan');
  const komunikat = useId();
  const form = useRef<HTMLFormElement>(null);
  const [wybrany, setWybrany] = useState(() => (droga === 'potwierdzenie' && planZAplikacji()) || oferta.plany[0].id);
  const [zgody, setZgody] = useState(BEZ_ZGOD);
  const [wskaz, setWskaz] = useState(false);
  const [kupuje, setKupuje] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  // Powrót ze strony Stripe przyciskiem „Wstecz” przywraca stronę z pamięci przeglądarki: przycisk ma znów działać.
  useEffect(() => {
    const wrocil = (e: PageTransitionEvent) => e.persisted && setKupuje(false);
    window.addEventListener('pageshow', wrocil);
    return () => window.removeEventListener('pageshow', wrocil);
  }, []);
  const wolne = oferta.wolne;
  useEffect(() => {
    if (wolne) return;
    return odpytuj({ coMs: CO_MS, pobierz: odswiezOferte, wynik: (o) => o.sprzedaz !== 'wylaczona' && o.wolne && onOferta(o) });
  }, [wolne, onOferta]);

  const plan = oferta.plany.find((p) => p.id === wybrany) ?? oferta.plany[0];
  const cena = kwota(plan.cenaNetto, plan.waluta);
  const braki = brakujaceZgody(zgody);
  const kup = (e: FormEvent) => {
    e.preventDefault();
    if (kupuje || !wolne) return;
    setBlad(null);
    if (braki.length) {
      setWskaz(true);
      form.current?.querySelector<HTMLInputElement>(`[data-pole="${braki[0]}"]`)?.focus();
      return;
    }
    setKupuje(true);
    czlowiek
      .zeton()
      .then((zeton) => zamow(plan.id, oferta.zgody?.wersja ?? null, zeton))
      .then((z) => location.assign(z.adres))
      .catch(async (err: unknown) => {
        if (err instanceof BladCzlowieka) {
          setKupuje(false);
          return setBlad(`${err.message} ${P.nicNiePobrano}`);
        }
        const powod = powodBledu(err);
        // Zgoda dotyczy dokumentów, które człowiek widział: przy nowych pytamy jeszcze raz.
        if (powod === 'nowe_dokumenty') {
          onOferta(await odswiezOferte());
          setZgody(BEZ_ZGOD);
          setWskaz(false);
        }
        setKupuje(false);
        if (powod === 'brak_maszyn') onOferta({ ...oferta, wolne: false, powod: tekstBledu(err) }); // centrala mówi, kiedy wrócić i że nic nie pobrano
        // Poprzedni zakup jest opłacony albo czeka na bank: zamiast drugiej płatności wracamy do tamtego.
        else if (powod === 'zaplacone' || powod === 'w_toku') (wrocDoZamowienia(zamowienieZBledu(err)) ? onZamowienie : onMam)();
        // Do strony płatności jeszcze nie doszło, więc na pewno nic nie pobrano.
        else setBlad(powod && MOWIA_O_PIENIADZACH.includes(powod) ? tekstBledu(err) : `${tekstBledu(err)} ${P.nicNiePobrano}`);
      });
  };
  // Powrót z „Zapłać w przeglądarce” i drugi klik to nadal ten sam zakup, dopóki strona płatności żyje.
  const [klik] = useState(() => {
    const z = droga === 'aplikacja' ? zakupZAplikacji() : null;
    return z && !z.oplacone && !minalCzasNaZaplate(z.kiedy, Date.now()) ? { plan: z.plan, klucz: z.klik } : null;
  });
  const [nowy] = useState(() => crypto.randomUUID());
  const klucz = klik?.plan === plan.id ? klik.klucz : nowy;
  const wPrzegladarce = () => {
    zapiszZakupZAplikacji({ klik: klucz, plan: plan.id, kiedy: Date.now(), sprzet: oferta.serwer });
    window.setTimeout(onZamowienie, 0); // najpierw przeglądarka otwiera link, potem znika przycisk
  };
  const brakZgody = wskaz && braki.length ? P.brakZgody[braki.length > 1 ? 'obie' : braki[0]] : null;

  return (
    <main className={`ok-screen ok-auto ok-zakup${droga === 'potwierdzenie' ? ' is-krotki' : ''}${ciemny ? ' ok-ciemny' : ''}`}>
      <Tlo />
      <div className="ok-zakup-srodek">
        <nav className="ok-zakup-pasek" aria-label={T.pasekStrony.aria}>
          {droga !== 'potwierdzenie' && (
            <button type="button" className="ok-back" onClick={onWroc} aria-label={T.kreator.wrocKrok}>
              <CaretLeft size={20} />
            </button>
          )}
          {nad || wOknie() ? (
            <Logo size={26} />
          ) : (
            <a className="ok-site-logo" href="../" aria-label={T.pasekStrony.logo}>
              <Logo size={26} />
            </a>
          )}
          {droga === 'aplikacja' ? (
            <a className="ok-zakup-mam" href={linkDoSerwera()} target="_blank" rel="noopener noreferrer">
              {P.mamSerwer}
            </a>
          ) : (
            <button type="button" className="ok-zakup-mam" onClick={onMam}>
              {P.mamSerwer}
            </button>
          )}
        </nav>
        <form className="ok-zakup-karta" ref={form} onSubmit={kup} noValidate>
          {droga !== 'potwierdzenie' && (
            <section className="ok-zakup-co" aria-labelledby="ok-title">
              <h1 id="ok-title" ref={h} tabIndex={-1}>
                {P.tytul}
              </h1>
              <p className="ok-zakup-intro">{P.intro}</p>
              <p className="ok-zakup-cena-telefon">
                {cena} {P.naOkres[oferta.vat][plan.okres]}
              </p>
              {oferta.serwer && <DaneSerwera s={oferta.serwer} />}
              <ul className="ok-zakup-wcenie" aria-label={P.wCenieNazwa}>
                {P.wCenie.map((p) => (
                  <li key={p}>
                    <Check size={18} weight="bold" aria-hidden="true" />
                    {p}
                  </li>
                ))}
              </ul>
              <p className="ok-zakup-konto">
                <b>{P.konto.tytul}</b> {P.konto.opis}
              </p>
              <LinkWlasny onWlasny={onWlasny} />
            </section>
          )}

          <section className="ok-zakup-ile" aria-labelledby={droga === 'potwierdzenie' ? 'ok-title' : 'ok-zakup-h2'}>
            {droga === 'potwierdzenie' ? (
              <>
                <h1 id="ok-title" ref={h} tabIndex={-1}>
                  {P.zAplikacji.tytul}
                </h1>
                <p className="ok-zakup-intro">{P.zAplikacji.intro}</p>
              </>
            ) : (
              <h2 id="ok-zakup-h2">{P.zamowienie}</h2>
            )}
            {oferta.sprzedaz === 'test' && <p className="ok-zakup-drobne">{P.tryb}</p>}
            {oferta.plany.length > 1 ? (
              <div className="ok-zakup-plany" role="radiogroup" aria-label={P.wybierz}>
                {oferta.plany.map((p) => (
                  <label key={p.id} className="ok-zakup-wiersz">
                    <span>
                      <input type="radio" name="plan" checked={p.id === plan.id} onChange={() => setWybrany(p.id)} /> {p.nazwa}
                    </span>
                    <span>{kwota(p.cenaNetto, p.waluta)}</span>
                  </label>
                ))}
              </div>
            ) : (
              <p className="ok-zakup-wiersz">
                <span>{P.pozycja[plan.okres]}</span>
                <span>{cena}</span>
              </p>
            )}
            {droga === 'potwierdzenie' && oferta.serwer && <p className="ok-zakup-drobne">{opisSprzetu(oferta.serwer)}</p>}
            <p className="ok-zakup-razem">
              <span>{wolne ? P.dzis[oferta.vat] : P.cena[oferta.vat][plan.okres]}</span> <b>{cena}</b>
            </p>
            <p className="ok-zakup-drobne">
              {oferta.vat === 'doliczany' && `${P.doliczamyVat} `}
              {wolne && `${P.potem[plan.okres](cena, dzienPlatnosci(plan.nastepna ? new Date(plan.nastepna) : nastepnaPoZakupie(plan.okres, new Date()), plan.okres))} `}
              {P.rezygnacja}
              {wolne && oferta.zwrot && ` ${oferta.zwrot}`}
              {oferta.tylkoPolska && ` ${P.tylkoPolska}`}
            </p>
            {droga !== 'potwierdzenie' && (
              <ol className="ok-zakup-kroki" aria-label={P.krokiNazwa}>
                {P.kroki.map((k, i) => (
                  <li key={k}>
                    <span aria-hidden="true">{i + 1}</span>
                    {k}
                  </li>
                ))}
              </ol>
            )}
            <div className="ok-zakup-dol">
              {wolne && droga !== 'aplikacja' && <Zgody oferta={oferta} zaznaczone={zgody} wskaz={wskaz} opis={komunikat} onZmiana={(z, jest) => setZgody((x) => ({ ...x, [z]: jest }))} />}
              <Komunikat id={komunikat} rodzaj={!wolne || kupuje ? 'status' : 'alert'}>
                {!wolne ? `${oferta.powod ?? P.brakMaszyn} ${P.samRuszy}` : czlowiek.czekaNaCzlowieka ? P.czlowiek.zaznacz : kupuje ? P.otwieram : (brakZgody ?? blad)}
              </Komunikat>
              {czlowiek.pole}
              {droga === 'aplikacja' && wolne ? (
                <a className="ok-save ok-sr-zamow ok-pobierz" href={linkDoZaplaty(klucz, plan.id)} target="_blank" rel="noopener noreferrer" onClick={wPrzegladarce} aria-describedby={komunikat}>
                  {T.serwer.wPrzegladarce.przycisk}
                </a>
              ) : (
                <button type="submit" className={`ok-save ok-sr-zamow${wolne ? '' : ' is-nieczynny'}`} aria-disabled={kupuje || !wolne || undefined} aria-describedby={wolne ? undefined : komunikat}>
                  {droga === 'aplikacja' ? T.serwer.wPrzegladarce.przycisk : P.przycisk}
                </button>
              )}
              {droga === 'aplikacja' && wolne && (
                <p id={komunikat} className="ok-zakup-drobne ok-zakup-pod">
                  {T.serwer.wPrzegladarce.pod}
                </p>
              )}
            </div>
          </section>
        </form>
      </div>
    </main>
  );
}

/** Jedno miejsce nad przyciskiem na powód: brak zgody, błąd, brak maszyn albo otwieranie płatności. */
const Komunikat = ({ id, rodzaj, children }: { id: string; rodzaj: 'alert' | 'status'; children: ReactNode }) =>
  children ? (
    <p id={id} role={rodzaj} className={`ok-zakup-powod${rodzaj === 'alert' ? ' ok-err' : ''}`}>
      {children}
    </p>
  ) : null;

export function DaneSerwera({ s }: { s: Sprzet }) {
  const N = T.serwer.plan.sprzet;
  const pola: [Icon, string, string][] = [
    [Memory, N.gb(s.ramGb), N.ram],
    [Cpu, N.vcpu(s.vcpu), s.rdzenie === 'wspoldzielone' ? N.wspoldzielone : N.procesor],
    [HardDrives, N.gb(s.dyskGb), N.dysk(s.dyskRodzaj)],
    [MapPin, s.miasto, N.miejsce],
  ];
  return (
    <dl className="ok-zakup-dane" aria-label={N.nazwa}>
      {pola.map(([Ikona, ile, co]) => (
        <div key={co}>
          <Ikona size={24} weight="bold" aria-hidden="true" />
          <dt>{co}</dt>
          <dd>{ile}</dd>
        </div>
      ))}
    </dl>
  );
}
