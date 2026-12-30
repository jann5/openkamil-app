/*
 * Kamil na serwerze, od wyboru planu do „Twój serwer działa”: plan i „Kup” (płatność na stronie Stripe), prawdziwy stan
 * przygotowania, wejście linkiem z maila i połączenie tej przeglądarki z serwerem. Dalej (AI, Slack) prowadzi Konfiguracja.
 * Pokazuje się tylko, gdy centrala sprzedaje, albo komuś, kto już kupił.
 */
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { T } from '../i18n';
import { odpytuj } from '../app/odpytuj';
import { wOknie } from './apiAi';
import EtapySerwera from './EtapySerwera';
import { Spinner } from './PolaczKonto';
import Rama from './Rama';
import TwojSerwer, { adresNapisz } from './TwojSerwer';
import WyborPlanu from './WyborPlanu';
import { para, przyjmijParowanie } from './telefon';
import ZakupZAplikacji from './ZakupZAplikacji';
import { poprawnyEmail } from './zgloszenie';
import { czytajWejscie, minalCzasNaZaplate, mozeKupowac, type Oferta, type Serwer as DaneSerwera, type StanSerwera } from './serwery';
import {
  kodBledu,
  moje,
  paraPlatnego,
  poprosOLink,
  przyjmijKlik,
  sparujZSerwerem,
  stanZamowienia,
  tekstBledu,
  wejdzKodem,
  wejdzZZamowienia,
  wezCel,
  zakupZAplikacji,
  zacznijOdNowa,
  zamowienie,
  zapamietajCel,
  zapiszPareSerwera,
  zapomnijZamowienie,
  zmienAdres,
} from './serweryApi';

type Widok =
  | { co: 'plan' }
  /** W aplikacji: zapłata trwa w przeglądarce albo serwer kupiony stąd już jest. */
  | { co: 'zAplikacji' }
  | { co: 'zamowienie'; /** Bank albo centrala mają już płatność: nie prosimy o nią drugi raz. */ potwierdzane?: boolean }
  | { co: 'wchodze'; kod: string }
  | { co: 'wejscie'; powod: 'zwykle' | 'swiezo' | 'dane' | 'czynnosc' | 'wygasl'; linkIdzie?: boolean }
  | { co: 'moj'; rezygnacja?: boolean; /** Serwer, z którego ktoś właśnie pobiera dane. */ dane?: string }
  | { co: 'parowanie'; id: string; /** Link do wejścia jest już w mailu „serwer gotowy”. */ linkIdzie?: boolean };

/** W aplikacji i na localhost nie kupujemy ani nie wchodzimy na konto: ciasteczko i powrót ze Stripe są na stronie. */
const naStronie = () => mozeKupowac(wOknie(), location.origin);

/** Kto już kupił albo przyszedł z linku, trafia na te ekrany także wtedy, gdy sprzedaż jest wyłączona. */
export function klientSerwera(): boolean {
  const w = czytajWejscie(location.search, location.hash);
  return !!(w.kod || w.moj || w.powrot || zamowienie() || paraPlatnego() || zakupZAplikacji());
}

function pierwszyWidok(): Widok {
  if (!naStronie()) return { co: zakupZAplikacji() ? 'zAplikacji' : 'plan' };
  const w = czytajWejscie(location.search, location.hash);
  if (w.kod) return { co: 'wchodze', kod: w.kod };
  if (w.klik && !przyjmijKlik(w.klik, new URLSearchParams(location.search).get('plan') ?? '')) return { co: 'plan' };
  // Bez zapisanego zamówienia to powrót po wznowieniu: „Twój serwer” sam poprosi o link, gdy sesji nie ma.
  if (w.powrot) return zamowienie() ? { co: 'zamowienie' } : { co: 'moj' };
  if (w.moj || paraPlatnego()) return { co: 'moj' };
  return zamowienie() ? { co: 'zamowienie' } : { co: 'plan' };
}

export function Serwer({
  oferta,
  odWejscia,
  onWroc,
  onWlasny,
  onAi,
  onOtworz,
}: {
  oferta: Oferta | null;
  /** „Masz już serwer? Wejdź do niego”: od razu link z maila zamiast planu. */
  odWejscia?: boolean;
  onWroc: () => void;
  onWlasny: () => void;
  onAi: () => void;
  onOtworz: () => void;
}) {
  const [widok, setWidok] = useState<Widok>(() => {
    const w = pierwszyWidok();
    return w.co === 'plan' && odWejscia && naStronie() ? { co: 'wejscie', powod: 'zwykle' } : w;
  });
  const S = T.serwer;
  // Jednorazowy kod z maila i klucz zakupu nie zostają w pasku adresu ani w historii.
  useEffect(() => {
    const w = czytajWejscie('', location.hash);
    if (w.kod || w.klik) history.replaceState(w.kod ? null : history.state, '', location.pathname + location.search);
    // Link z maila wklejony w tej samej karcie zmienia tylko końcówkę adresu, a strona nie wczytuje się na nowo.
    const nowyLink = () => {
      const n = czytajWejscie('', location.hash);
      if (n.kod || n.klik) location.reload();
    };
    window.addEventListener('hashchange', nowyLink);
    return () => window.removeEventListener('hashchange', nowyLink);
  }, []);

  const doWejscia = () => setWidok({ co: 'wejscie', powod: 'zwykle' });
  const doKupna = oferta && oferta.sprzedaz !== 'wylaczona' ? () => setWidok({ co: 'plan' }) : null;
  const polacz = (id: string) => setWidok({ co: 'parowanie', id });
  const poWejsciu = (lista: DaneSerwera[]) => {
    const cel = wezCel();
    if (!cel || !lista.some((s) => s.id === cel.id)) return setWidok({ co: 'moj' });
    setWidok(cel.co === 'dane' ? { co: 'moj', dane: cel.id } : { co: 'parowanie', id: cel.id });
  };
  switch (widok.co) {
    case 'plan':
      return (
        <WyborPlanu
          oferta={oferta}
          onWroc={onWroc}
          onMam={doWejscia}
          onWlasny={onWlasny}
          onZamowienie={() => setWidok(naStronie() ? { co: 'zamowienie', potwierdzane: true } : { co: 'zAplikacji' })}
        />
      );
    case 'zAplikacji':
      return <ZakupZAplikacji onPlan={() => setWidok({ co: 'plan' })} onWroc={onWroc} />;
    case 'zamowienie':
      return (
        <StanZamowienia
          potwierdzane={widok.potwierdzane}
          onPlan={() => setWidok({ co: 'plan' })}
          onWejscie={() => setWidok({ co: 'wejscie', powod: 'swiezo' })}
          onGotowy={(lista, naOczach) => {
            const dzialajace = lista.filter((s) => s.stan === 'dziala');
            if (dzialajace.length === 1) setWidok({ co: 'parowanie', id: dzialajace[0].id, linkIdzie: naOczach });
            else setWidok({ co: 'moj' });
          }}
          onMoj={() => setWidok({ co: 'moj' })}
          onRezygnacja={() => setWidok({ co: 'moj', rezygnacja: true })}
        />
      );
    case 'wchodze':
      return <Wchodze kod={widok.kod} onOk={poWejsciu} onZly={() => setWidok({ co: 'wejscie', powod: 'wygasl' })} />;
    case 'wejscie':
      return <Wejscie powod={widok.powod} linkIdzie={widok.linkIdzie} onWroc={widok.powod !== 'zwykle' && widok.powod !== 'wygasl' ? () => setWidok({ co: 'moj' }) : onWroc} onPlan={doKupna} />;
    case 'parowanie':
      return (
        <Parowanie
          id={widok.id}
          onWroc={() => setWidok({ co: 'moj' })}
          onSwiezo={() => {
            zapamietajCel({ id: widok.id });
            setWidok({ co: 'wejscie', powod: 'swiezo', linkIdzie: widok.linkIdzie });
          }}
        />
      );
    case 'moj':
      return (
        <TwojSerwer
          tytul={S.panel.tytul}
          onWejscie={doWejscia}
          onPlan={doKupna}
          onZamowienie={zamowienie() ? () => setWidok({ co: 'zamowienie' }) : null}
          onPolacz={polacz}
          onAi={onAi}
          onOtworz={onOtworz}
          rezygnacja={widok.rezygnacja}
          dane={widok.dane}
          onSwiezo={(id, co) => {
            if (co) zapamietajCel({ id, co });
            setWidok({ co: 'wejscie', powod: co ?? 'czynnosc' });
          }}
        />
      );
  }
}

/* ---------- drobne klocki ---------- */

const Blad = ({ children }: { children: ReactNode }) => (
  <p role="alert" className="ok-err">
    {children}
  </p>
);

/* ---------- „Masz już serwer?” ---------- */

export function MaszSerwer({ onMam }: { onMam: () => void }) {
  return (
    <p className="ok-sr-drobne">
      {T.serwer.wybor.masz}{' '}
      <button type="button" className="ok-link" onClick={onMam}>
        {T.serwer.wybor.wejdz}
      </button>
    </p>
  );
}

/* ---------- zamówienie: płatność i przygotowanie ---------- */

/** Po tylu milisekundach bez potwierdzenia mówimy, że nie trzeba tu czekać. */
const DLUGO_MS = 30_000;

function StanZamowienia({ potwierdzane, onPlan, onWejscie, onGotowy, onMoj, onRezygnacja }: { potwierdzane?: boolean; onPlan: () => void; onMoj: () => void; onWejscie: () => void; onGotowy: (l: DaneSerwera[], naOczach: boolean) => void; onRezygnacja: () => void }) {
  const Z = T.serwer.zamowienie;
  const [z] = useState(zamowienie);
  const [powrot] = useState(() => (potwierdzane ? 'zaplacono' : czytajWejscie(location.search, '').powrot));
  const [stan, setStan] = useState<StanSerwera | 'wygaslo' | null>(null);
  /** Przygotowanie trwa wyraźnie dłużej niż zwykle (mówi to centrala). */
  const [dluzej, setDluzej] = useState(false);
  const [cisza, setCisza] = useState(false);
  const [dlugo, setDlugo] = useState(false);
  const [wchodze, setWchodze] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  /** Serwer ruszył przy otwartej stronie, więc mail z linkiem właśnie wyszedł. */
  const naOczach = useRef(false);
  useEffect(() => {
    if (!z) return;
    let zywy = true;
    const wynik = (s: { stan: StanSerwera; dluzej: boolean }) => {
      if (!zywy) return;
      setStan(s.stan);
      setDluzej(s.dluzej);
      setCisza(false);
    };
    const klopot = (e?: unknown) => {
      if (!zywy) return;
      if (kodBledu(e) === 404) setStan('wygaslo');
      else setCisza(true);
    };
    void stanZamowienia(z).then(wynik, klopot);
    const stop = odpytuj({ coMs: 4000, pobierz: () => stanZamowienia(z).catch((e: unknown) => (klopot(e), null)), wynik: (s) => s && wynik(s) });
    const t = window.setTimeout(() => setDlugo(true), DLUGO_MS);
    return () => {
      zywy = false;
      stop();
      window.clearTimeout(t);
    };
  }, [z]);
  // Po końcu umowy tylko „Twój serwer” wie, czy da się wznowić i co z pieniędzmi. Bez wejścia zostaje plan i „Masz już serwer?”.
  const koniec = stan === 'do_usuniecia' || stan === 'usuniety';
  const naKoniec = useRef({ onMoj, onPlan });
  naKoniec.current = { onMoj, onPlan };
  useEffect(() => {
    if (!z || !koniec) return;
    let zywy = true;
    let t = 0;
    const wejdz = () =>
      moje()
        .catch((e: unknown) => (kodBledu(e) === 401 ? wejdzZZamowienia(z).then(moje) : Promise.reject(e)))
        .then(
          () => true,
          (e: unknown) => ([401, 403, 404].includes(kodBledu(e) ?? 0) ? false : null),
        )
        .then((wszedl) => {
          if (!zywy) return;
          if (wszedl === null) {
            setCisza(true);
            t = window.setTimeout(() => void wejdz(), 4000);
            return;
          }
          zapomnijZamowienie();
          if (wszedl) naKoniec.current.onMoj();
          else naKoniec.current.onPlan();
        });
    void wejdz();
    return () => {
      zywy = false;
      window.clearTimeout(t);
    };
  }, [z, koniec]);
  // Zapłacone: wchodzimy do panelu bez maila, jeśli centrala na to pozwala.
  const dalej = async (gdzie: (l: DaneSerwera[]) => void) => {
    if (!z) return;
    setWchodze(true);
    setBlad(null);
    try {
      await wejdzZZamowienia(z);
      const lista = await moje();
      zapomnijZamowienie();
      gdzie(lista);
    } catch (e) {
      const kod = kodBledu(e);
      if (kod === 401 || kod === 403 || kod === 404) return onWejscie();
      setBlad(tekstBledu(e));
      setWchodze(false);
    }
  };
  // Gotowy serwer otwiera się sam. Przycisk zostaje tylko na wypadek błędu.
  const gotowy = () => dalej((l) => onGotowy(l, naOczach.current));
  const sam = useRef(false);
  useEffect(() => {
    if (stan === 'oplacone' || stan === 'uruchamianie') naOczach.current = true;
    if (stan !== 'dziala' || sam.current) return;
    sam.current = true;
    void gotowy();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stan]);
  if (!z) return null;

  const odNowa = () => {
    zacznijOdNowa();
    onPlan();
  };
  const nieSprawdzono = cisza && (
    <p role="status" className="ok-sr-drobne">
      {Z.nieSprawdzono}
    </p>
  );
  // Stara strona płatności już nie przyjmie pieniędzy, więc nie prowadzimy na nią drugi raz.
  if (stan === 'wygaslo' || (stan === 'czeka_na_platnosc' && powrot !== 'zaplacono' && minalCzasNaZaplate(z.kiedy, Date.now())))
    return (
      <Rama ekran="serwer/wygaslo" tytul={Z.wygaslo.tytul} intro={Z.wygaslo.intro} auto>
        <div className="ok-actions">
          <button type="button" className="ok-save" onClick={odNowa}>
            {Z.wygaslo.przycisk}
          </button>
        </div>
      </Rama>
    );
  // Powrót ze Stripe niczego nie potwierdza: „zapłacono” znaczy tylko, że czekamy na potwierdzenie.
  if (stan === null || (stan === 'czeka_na_platnosc' && powrot === 'zaplacono'))
    return (
      <Rama ekran="serwer/sprawdzam" tytul={Z.sprawdzam.tytul} auto>
        <p role="status" className="ok-sr-czekam">
          <Spinner /> {dlugo && stan !== null ? Z.dlugo : null}
        </p>
        {nieSprawdzono}
        {dlugo && stan !== null && (
          <div className="ok-actions">
            <a className="ok-later" href={adresNapisz()}>
              {T.serwer.napisz}
            </a>
          </div>
        )}
      </Rama>
    );
  if (stan === 'czeka_na_platnosc') {
    const t = powrot === 'anulowano' ? Z.przerwana : Z.czeka;
    return (
      <Rama ekran="serwer/platnosc" tytul={t.tytul} auto>
        {nieSprawdzono}
        <div className="ok-actions">
          <button type="button" className="ok-later" onClick={odNowa}>
            {Z.zmien}
          </button>
          <a className="ok-save ok-pobierz" href={z.adres}>
            {Z.zaplac}
          </a>
        </div>
      </Rama>
    );
  }
  if (stan === 'blad' || (dluzej && (stan === 'oplacone' || stan === 'uruchamianie'))) {
    const t = stan === 'blad' ? Z.blad : Z.dluzej;
    return (
      <Rama ekran={`serwer/${stan === 'blad' ? 'blad' : 'dluzej'}`} tytul={t.tytul} intro={t.intro} auto>
        <ul className="ok-serwer-punkty">
          {(stan === 'blad' ? Z.bezpieczne : Z.bezpieczne.slice(0, 2)).map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
        {nieSprawdzono}
        {blad && <Blad>{blad}</Blad>}
        <div className="ok-actions">
          <button type="button" className="ok-later" disabled={wchodze} onClick={() => void dalej(onRezygnacja)}>
            {T.serwer.panel.zrezygnuj.nazwa}
          </button>
          <a className="ok-save ok-pobierz" href={adresNapisz()}>
            {T.serwer.napisz}
          </a>
        </div>
      </Rama>
    );
  }
  if (stan === 'oplacone' || stan === 'uruchamianie') {
    return (
      <Rama ekran="serwer/szykujemy" tytul={Z.szykujemy.tytul} intro={Z.szykujemy.intro} auto>
        <EtapySerwera stan={stan} />
        {nieSprawdzono}
      </Rama>
    );
  }
  if (stan === 'do_usuniecia' || stan === 'usuniety')
    return (
      <Rama ekran="serwer/moj" tytul={T.serwer.panel.tytul} intro={cisza ? undefined : T.serwer.panel.wczytuje} auto>
        {nieSprawdzono}
      </Rama>
    );
  if (stan === 'dziala' && !blad)
    return (
      <Rama ekran="serwer/gotowy" tytul={Z.gotowy.tytul} auto>
        <p role="status" className="ok-sr-czekam">
          <Spinner />
        </p>
      </Rama>
    );
  // Zapłacone i gotowe (albo serwer zdążył już przejść dalej).
  return (
    <Rama ekran="serwer/gotowy" tytul={stan === 'dziala' ? Z.gotowy.tytul : T.serwer.panel.tytul} intro={stan === 'dziala' ? undefined : T.serwer.panel.stan[stan === 'zalegla_platnosc' ? 'zalega' : stan].opis ?? undefined} auto>
      {blad && <Blad>{blad}</Blad>}
      <div className="ok-actions">
        <button type="button" className="ok-save" disabled={wchodze} onClick={() => void gotowy()}>
          {stan === 'dziala' ? Z.gotowy.przycisk : T.wspolne.dalej}
        </button>
      </div>
    </Rama>
  );
}

/* ---------- wejście linkiem z maila ---------- */

function Wchodze({ kod, onOk, onZly }: { kod: string; onOk: (l: DaneSerwera[]) => void; onZly: () => void }) {
  const W = T.serwer.wejscie.wchodze;
  const [proba, setProba] = useState(0);
  const [blad, setBlad] = useState<string | null>(null);
  useEffect(() => {
    let zywy = true;
    setBlad(null);
    void wejscieRaz(kod, proba)
      .then(moje)
      .then((l) => {
        zacznijOdNowa();
        zapomnijZamowienie(); // odtąd stan pokazuje panel, a następne „Kup” to nowy zakup
        if (zywy) onOk(l);
      })
      .catch((e: unknown) => {
        if (!zywy) return;
        const k = kodBledu(e);
        if (k >= 400 && k < 500 && k !== 429) onZly();
        else setBlad(tekstBledu(e));
      });
    return () => {
      zywy = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kod, proba]);
  return (
    <Rama ekran="serwer/wchodze" tytul={W.tytul} auto>
      {blad ? (
        <>
          <Blad>{blad}</Blad>
          <div className="ok-actions">
            <button type="button" className="ok-save" onClick={() => setProba((n) => n + 1)}>
              {T.wspolne.sprobujPonownie}
            </button>
          </div>
        </>
      ) : (
        <p role="status" className="ok-sr-czekam">
          <Spinner />
        </p>
      )}
    </Rama>
  );
}
/** Kod działa raz, więc jedną próbę wysyłamy raz, także gdy React uruchomi efekt podwójnie. */
let wejscieWToku: { klucz: string; w: Promise<unknown> } | null = null;
function wejscieRaz(kod: string, proba: number) {
  const klucz = `${kod}/${proba}`;
  if (wejscieWToku?.klucz !== klucz) wejscieWToku = { klucz, w: wejdzKodem(kod) };
  return wejscieWToku.w;
}

const PRZERWA_S = 60;

function Wejscie({ powod, linkIdzie, onWroc, onPlan }: { powod: 'zwykle' | 'swiezo' | 'dane' | 'czynnosc' | 'wygasl'; linkIdzie?: boolean; onWroc: () => void; onPlan: (() => void) | null }) {
  const W = T.serwer.wejscie;
  const [email, setEmail] = useState('');
  const [wyslano, setWyslano] = useState(false);
  const [wysylam, setWysylam] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  const [zostalo, setZostalo] = useState(0);
  // Zaraz po zakupie znamy adres z płatności, więc link idzie bez pytania o niego. Literówkę można poprawić pod „Zmień adres”.
  const [zakup, setZakup] = useState<{ id: string; adres: string } | null>(null);
  const [szukam, setSzukam] = useState(powod === 'swiezo');
  const [zGotowym, setZGotowym] = useState(false);
  useEffect(() => {
    if (powod === 'zwykle' || powod === 'wygasl') return;
    let zywy = true;
    moje().then(
      (l) => {
        const s = l.length === 1 ? l[0] : null;
        if (!zywy) return;
        if (!s?.adresDoPoprawy) return setSzukam(false);
        const adres = s.adresDoPoprawy;
        setZakup({ id: s.id, adres });
        setEmail((e) => e || adres);
        if (powod !== 'swiezo') return;
        setZGotowym(!!linkIdzie);
        (linkIdzie ? Promise.resolve() : poprosOLink(adres))
          .then(() => {
            setWyslano(true);
            setZostalo(PRZERWA_S);
          })
          .catch((e: unknown) => setBlad(tekstBledu(e)))
          .finally(() => setSzukam(false));
      },
      () => zywy && setSzukam(false),
    );
    return () => {
      zywy = false;
    };
  }, [powod, linkIdzie]);
  useEffect(() => {
    if (zostalo <= 0) return;
    const t = window.setTimeout(() => setZostalo((n) => n - 1), 1000);
    return () => window.clearTimeout(t);
  }, [zostalo]);
  const wyslij = (e?: FormEvent) => {
    e?.preventDefault();
    if (wysylam) return;
    if (!poprawnyEmail(email)) return setBlad(T.kreator.serwer.zlyEmail);
    setWysylam(true);
    setBlad(null);
    const adres = email.trim();
    (zakup && zakup.adres.toLowerCase() !== adres.toLowerCase() ? zmienAdres(zakup.id, adres) : poprosOLink(adres))
      .then(() => {
        setZakup((z) => z && { ...z, adres });
        setZGotowym(false);
        setWyslano(true);
        setZostalo(PRZERWA_S);
      })
      .catch((err: unknown) => setBlad(tekstBledu(err)))
      .finally(() => setWysylam(false));
  };
  if (szukam)
    return (
      <Rama ekran="serwer/wysylamy" tytul={W.swiezo.tytul} intro={W.wysylamy} auto>
        <p role="status" className="ok-sr-czekam">
          <Spinner />
        </p>
      </Rama>
    );
  if (wyslano)
    return (
      <Rama ekran="serwer/wyslano" tytul={zGotowym ? W.wyslano.gotowy.tytul : W.wyslano.tytul} intro={(zGotowym ? W.wyslano.gotowy.intro : zakup ? W.wyslano.introZnany : W.wyslano.intro)(email.trim())} auto>
        <p className="ok-sr-uwaga">
          {W.wyslano.gdzie} <a href={adresNapisz()}>{T.serwer.napisz}</a>.
        </p>
        {blad && <Blad>{blad}</Blad>}
        <div className="ok-actions">
          <button type="button" className="ok-later" onClick={() => setWyslano(false)}>
            {W.wyslano.innyAdres}
          </button>
          <button type="button" className="ok-later" disabled={zostalo > 0 || wysylam} onClick={() => wyslij()}>
            {zostalo > 0 ? W.wyslano.zaChwile(zostalo) : W.wyslano.jeszczeRaz}
          </button>
        </div>
      </Rama>
    );
  const t = powod === 'zwykle' ? W : W[powod];
  return (
    <Rama ekran={`serwer/wejscie/${powod}`} tytul={t.tytul} intro={t.intro} wstecz={onWroc} auto>
      <form className="ok-sr-kup" onSubmit={wyslij} noValidate>
        <div className="ok-field">
          <label htmlFor="ok-sr-email">{W.email}</label>
          <input id="ok-sr-email" type="email" autoComplete="email" inputMode="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        {blad && <Blad>{blad}</Blad>}
        <div className="ok-actions">
          <button type="submit" className="ok-save" disabled={wysylam}>
            {wysylam ? W.wysylam : powod === 'wygasl' ? W.wyslijNowy : W.wyslij}
          </button>
        </div>
      </form>
      {powod === 'zwykle' && onPlan && (
        <p className="ok-sr-drobne">
          {W.nieMasz}{' '}
          <button type="button" className="ok-link" onClick={onPlan}>
            {W.zobaczPlan}
          </button>
        </p>
      )}
    </Rama>
  );
}

/* ---------- połączenie tej przeglądarki z serwerem ---------- */

function Parowanie({ id, onWroc, onSwiezo }: { id: string; onWroc: () => void; onSwiezo: () => void }) {
  const P = T.serwer.parowanie;
  // Ta przeglądarka może być już telefonem sparowanym z komputerem: nie podmieniamy tamtego Kamila bez pytania.
  const [zgoda, setZgoda] = useState(() => para() === null || paraPlatnego() !== null);
  const [proba, setProba] = useState(0);
  const [blad, setBlad] = useState<string | null>(null);
  useEffect(() => {
    if (!zgoda) return;
    const stop = new AbortController();
    setBlad(null);
    // Chwila przed pierwszym pytaniem: podwójny start efektu nie zamówi dwóch parowań.
    const t = window.setTimeout(() => {
      sparujZSerwerem(id, stop.signal)
        .then((dane) => {
          if (stop.signal.aborted) return;
          history.replaceState(null, '', `${location.pathname}?sciezka=serwer&krok=ai#para=${dane}`);
          if (!przyjmijParowanie()) return setBlad(T.serwer.bledy.inny);
          zapiszPareSerwera({ id, pokoj: para()!.pokoj, gotowe: false });
          // Pełne wczytanie strony: pilot łączy się od nowa, już z Kamilem na serwerze.
          location.reload();
        })
        .catch((e: unknown) => {
          if (stop.signal.aborted) return;
          if (kodBledu(e) === 401 || kodBledu(e) === 403) return onSwiezo();
          setBlad(tekstBledu(e));
        });
    }, 50);
    return () => {
      window.clearTimeout(t);
      stop.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, zgoda, proba]);
  if (!zgoda)
    return (
      <Rama ekran="serwer/zamiana" tytul={P.zamiana.tytul} intro={P.zamiana.intro} auto>
        <div className="ok-actions">
          <button type="button" className="ok-later" onClick={onWroc}>
            {P.zostaw}
          </button>
          <button type="button" className="ok-save" onClick={() => setZgoda(true)}>
            {P.zamiana.przycisk}
          </button>
        </div>
      </Rama>
    );
  return blad ? (
    <Rama ekran="serwer/parowanie-blad" tytul={P.nieWyszlo} intro={blad} wstecz={onWroc} auto>
      <div className="ok-actions">
        <a className="ok-later" href={adresNapisz()}>
          {T.serwer.napisz}
        </a>
        <button type="button" className="ok-save" onClick={() => setProba((n) => n + 1)}>
          {T.wspolne.sprobujPonownie}
        </button>
      </div>
    </Rama>
  ) : (
    <Rama ekran="serwer/parowanie" tytul={P.tytul} auto>
      <p role="status" className="ok-sr-czekam">
        <Spinner />
      </p>
      <div className="ok-actions">
        <button type="button" className="ok-later" onClick={onWroc}>
          {T.wspolne.anuluj}
        </button>
      </div>
    </Rama>
  );
}
