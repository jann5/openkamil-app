/*
 * Slack i Teams: główna droga do Kamila. Jedna strona na komunikator.
 * W aplikacji na komputerze strona pokazuje prawdziwy stan z serwera Kamila (GET /ai/slack, /ai/teams, /ai/telegram, /ai/discord;
 * czy wiadomości docierają i co zrobić, gdy nie: stanKomunikatora.ts): jeden przycisk
 * „Dodaj do Slacka” albo „Dodaj do Teams” i Kamil sam się podłącza. Na stronie w internecie (podgląd) zostaje makieta.
 * Makieta: trzy kroki i przycisk „Kontynuuj w Slacku”, potem ekran zgody (zakresy jak w src/openkamil/kanaly/slack_manifest.yml).
 */
import { useEffect, useRef, useState } from 'react';
import { apiAi, wAplikacji, type StanSlacka } from '../onboarding/apiAi';
import { Odpowiedzi } from './Odpowiedzi';
import { OddajKamilowi } from './OddajKamilowi';
import { adresPolaczenia } from '../onboarding/serwery';
import { paraSerwera } from '../onboarding/serweryApi';
import { pilotAktywny } from '../onboarding/telefon';
import { TEAMS_GOTOWY } from '../onboarding/data';
import { BrandColor } from '../ui/Brand';
import { CircleNotch, Hasz, Malpa, Lock, Odlacz, Tarcza, UsersThree, Wiadomosc, Zewnetrzny } from '../ui/ikony';
import { Consent, useLater } from '../onboarding/parts';
import { Przelacznik, UstGrupa, UstStrona, UstWiersz } from './czesci';
import { bladCzlowieka, trescBledu } from '../onboarding/bledyApi';
import { czytajDolaczenie, zapomnijDolaczenie } from '../onboarding/dolaczenie';
import { naglowekJezyka, T } from '../i18n';
import { odpytuj } from './odpytuj';
import { etapDodawania, prosbaWyslana, zapomnijProsbe, type NieDodano } from './dodajSlacka';
import { SlackRecznie } from '../onboarding/SlackRecznie';
import { KodBota, ProblemKom, useStanKom, Wczytywanie } from './KomunikatorCzesci';
import { NOWY_KOD, polaczenie, USTAWIENIE_BOTA, type KomId } from './stanKomunikatora';

export type { KomId };

type FormyKom = (typeof T.komunikatory.kom)[KomId];
const HOST: Record<KomId, string> = { slack: 'slack.com', teams: 'login.microsoftonline.com', telegram: 'telegram.org', discord: 'discord.com' };
/** Nazwa komunikatora w formach do zdań (teksty w src/i18n/<język>/komunikatory.ts) plus adres ekranu zgody. */
export const KOM: Record<KomId, FormyKom & { host: string }> = {
  slack: { ...T.komunikatory.kom.slack, host: HOST.slack },
  teams: { ...T.komunikatory.kom.teams, host: HOST.teams },
  telegram: { ...T.komunikatory.kom.telegram, host: HOST.telegram },
  discord: { ...T.komunikatory.kom.discord, host: HOST.discord },
};
const t = T.komunikatory;
/** Tyle Slack czeka na „Zezwól” (deploy/przekaznik/slack.js, WAZNOSC_STANU_S). */
const NA_ZEZWOL_MS = 30 * 60 * 1000;

export interface StanKom {
  polaczony: boolean;
  /** Podłączony, ale wiadomości tu nie docierają (app/stanKomunikatora.ts). */
  problem?: string | null;
  watek: boolean;
  wzmianka: boolean;
  reakcja: boolean;
}

/** Kanały z Kamilem w przykładzie. */
const KANALY: Record<KomId, string[]> = t.kanalyPrzyklad;

type PropsKom = {
  id: KomId;
  stan: StanKom;
  ustaw: (p: Partial<StanKom>) => void;
  firma: string;
  toast: (t: string, cofnij?: () => void) => void;
};

export function Komunikator(p: PropsKom) {
  // Teams jeszcze nie przyjmuje zleceń. W aplikacji podłączony wcześniej Teams nadal da się podejrzeć i odłączyć.
  if (p.id === 'teams' && !TEAMS_GOTOWY && !wAplikacji()) return <TeamsWkrotce />;
  // Bot Telegrama pracuje tam, gdzie Kamil: na komputerze albo na serwerze. Bez jednego i drugiego nie ma czego pokazać w makiecie.
  if (p.id === 'telegram') return wAplikacji() || paraSerwera() ? <TelegramNaZywo {...p} /> : <NaKomputerze id="telegram" />;
  // Discord tak samo: prywatny bot firmy łączy się stamtąd, gdzie pracuje Kamil.
  if (p.id === 'discord') return wAplikacji() || paraSerwera() ? <DiscordNaZywo {...p} /> : <NaKomputerze id="discord" />;
  if (wAplikacji()) return p.id === 'slack' ? <SlackNaZywo {...p} /> : <TeamsNaZywo {...p} />;
  if (pilotAktywny()) return <NaKomputerze id={p.id} dziala={p.stan.polaczony} />;
  return <KomunikatorMakieta {...p} />;
}

/** Odłączenie Slacka (DELETE /ai/slack). Okno aplikacji rozmawia z serwerem Kamila na tym samym adresie, przeglądarka przez zaszyfrowane łącze. */
export async function odlaczSlacka(): Promise<StanSlacka> {
  if (paraSerwera()) return apiAi.odlaczSlacka();
  const r = await fetch('/ai/slack', { method: 'DELETE', headers: { 'X-OpenKamil': '1', ...naglowekJezyka() } });
  if (!r.ok) throw bladCzlowieka(r.status === 404 || r.status === 405 ? t.slack.nieOdlaczy : t.slack.bladOdlaczenia);
  return (await r.json()) as StanSlacka;
}

/** „Dodaj do Slacka” się nie udało: co się stało i co dalej. Przycisk do ponowienia jest obok. */
function SlackNieDodany({ powod }: { powod: NieDodano }) {
  const N = T.kreator.slack.nieDodano[powod];
  return (
    <p role="status" className="kk-blad">
      {N.tytul}. {N.opis}
    </p>
  );
}

/** Slack w aplikacji na komputerze: prawdziwy stan, jeden przycisk, czekanie na „Zezwól” w Slacku. */
function SlackNaZywo({ ustaw, toast }: PropsKom) {
  const k = KOM.slack;
  const { st, blad: bladWczytania, pokaz, wczytaj, problem, zyje } = useStanKom(apiAi.slack, polaczenie.slack, ustaw);
  const [blad, setBlad] = useState<string | null>(null);
  const [czekam, setCzekam] = useState(false);
  const [adres, setAdres] = useState<string | null>(null);
  const [odlaczam, setOdlaczam] = useState(false);
  const [nieDodano, setNieDodano] = useState<NieDodano | null>(null);
  const [recznie, setRecznie] = useState(false);
  const ponownie = useRef(false); // Kamil już działa, a człowiek tylko odświeża uprawnienia

  // Po kliknięciu „Dodaj do Slacka” co 2 s pytamy, czy Slack już oddał token (człowiek kliknął „Zezwól”).
  useEffect(() => {
    if (!czekam || !adres) return; // dopóki serwer nie zaczął czekać, „połączony” nic nie znaczy
    return odpytuj({
      coMs: 2000,
      pobierz: apiAi.slack,
      wynik: (s) => {
        const etap = etapDodawania(s);
        if (etap !== 'podlaczony') return setNieDodano(etap === 'czeka' ? null : etap);
        setCzekam(false);
        zapomnijDolaczenie();
        setNieDodano(null);
        zapomnijProsbe();
        pokaz(s);
        toast(ponownie.current ? t.oddaj.odswiezono : t.slack.polaczono(s.nazwa_zespolu || ''));
      },
      // Bez „Zezwól” Kamil działa dalej na starych uprawnieniach: kończymy czekanie, zanim wygasły kod wyglądałby na sukces.
      ...(ponownie.current && { najdluzejMs: NA_ZEZWOL_MS, poCzasie: () => setCzekam(false) }),
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [czekam, adres]);

  const dodaj = () => {
    setBlad(null);
    setAdres(null);
    setNieDodano(null);
    setCzekam(true);
    ponownie.current = !!st?.polaczony && !problem;
    apiAi
      .dodajSlack(st?.polaczony ? undefined : (czytajDolaczenie() ?? undefined))
      .then(({ adres: a }) => {
        if (!zyje.current) return;
        setAdres(a);
        window.open(a, '_blank'); // w aplikacji link otwiera się w zwykłej przeglądarce
      })
      .catch((e: Error) => {
        if (!zyje.current) return;
        setCzekam(false);
        setBlad(trescBledu(e));
      });
  };

  const odlacz = () => {
    setOdlaczam(true);
    odlaczSlacka()
      .then((s) => {
        pokaz(s);
        toast(s.polaczony ? t.slack.zEnv : t.slack.odlaczono);
      })
      .catch((e: unknown) => toast(trescBledu(e)))
      .finally(() => zyje.current && setOdlaczam(false));
  };

  if (!st) return <Wczytywanie id="slack" opis={t.slack.sprawdzam} blad={bladWczytania} onPonow={wczytaj} />;

  if (!st.polaczony) {
    return (
      <UstStrona tytul={t.slack.tytulDodaj} opis={t.zespolPisze(k.w)}>
        <div className="kk-hero">
          <span className="kk-logo">
            <BrandColor id="slack" size={40} />
          </span>
          <ol className="kk-steps">
            <li>
              <b>{t.slack.krok1}</b>
              <span>{t.slack.krok1Opis}</span>
            </li>
            <li>
              <b>{t.slack.krok2}</b>
              <span>{t.slack.krok2Opis}</span>
            </li>
            <li>
              <b>{t.slack.krok3}</b>
              <span>{t.slack.krok3Opis}</span>
            </li>
          </ol>
          {!czekam && prosbaWyslana() && <p>{T.kreator.slack.poZgodzie}</p>}
          <button type="button" className="ka-pill kk-go" data-cel="polacz" disabled={czekam && !nieDodano} onClick={dodaj}>
            {czekam && !nieDodano ? <CircleNotch size={16} className="ka-spin" /> : <BrandColor id="slack" size={16} />}
            {czekam && !nieDodano ? t.slack.czekam : t.slack.dodaj}
          </button>
          {czekam && nieDodano && <SlackNieDodany powod={nieDodano} />}
          {czekam && adres && !nieDodano && (
            <p>
              <a className="ka-link" href={adres} target="_blank" rel="noopener noreferrer">
                {t.slack.nieWidzisz}
              </a>{' '}
              ·{' '}
              <button type="button" className="ka-link" onClick={() => setCzekam(false)}>
                {t.anuluj}
              </button>
            </p>
          )}
          {blad && (
            <p role="alert" className="kk-blad">
              {blad}
            </p>
          )}
        </div>
        <Odpowiedzi id="slack" />
        <UstGrupa tytul={t.coWidzi}>
          <UstWiersz ikona={<Wiadomosc size={18} />} nazwa={t.tylkoRozmowy} opis={t.tylkoRozmowyOpis} />
          <UstWiersz ikona={<Lock size={18} />} nazwa={t.kazdyNaSwoim} opis={t.kazdyNaSwoimOpis} />
        </UstGrupa>
        {recznie ? (
          <SlackRecznie
            onBack={() => setRecznie(false)}
            onOk={(s) => {
              setCzekam(false);
              setRecznie(false);
              pokaz(s);
              toast(t.slack.polaczono(s.nazwa_zespolu || ''));
            }}
          />
        ) : (
          <UstGrupa>
            <UstWiersz ikona={<Tarcza size={18} />} nazwa={t.slack.recznie} opis={t.slack.recznieOpis}>
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setRecznie(true)}>
                {t.slack.reczniePrzycisk}
              </button>
            </UstWiersz>
          </UstGrupa>
        )}
      </UstStrona>
    );
  }

  const zespol = st.nazwa_zespolu;
  return (
    <UstStrona tytul={k.nazwa} opis={problem ? t.problem.nieOdbiera(k.w) : t.slack.dzialaW(zespol || '')}>
      {problem ? (
        <ProblemKom id="slack" problem={problem}>
          {problem === 'inny_komputer' && (
            <button type="button" className="ka-pill is-sm" disabled={czekam && !nieDodano} onClick={dodaj}>
              {czekam && !nieDodano && <CircleNotch size={14} className="ka-spin" />}
              {czekam && !nieDodano ? t.slack.czekam : t.slack.tutaj}
            </button>
          )}
        </ProblemKom>
      ) : (
        <div className="kk-status">
          <span className="kk-logo is-sm">
            <BrandColor id="slack" size={28} />
          </span>
          <span className="kk-status-txt">
            <b>{t.slack.polaczonoZ(zespol || '')}</b>
            <small>{st.sposob === 'tokeny' ? t.slack.tokeny : t.idaNaKonta}</small>
          </span>
          <a className="ka-pill is-ghost is-sm" href={st.link_rozmowy || 'https://slack.com/app'} target="_blank" rel="noreferrer">
            {t.slack.otworz}
            <Zewnetrzny size={14} />
          </a>
        </div>
      )}
      {blad && (
        <p role="alert" className="kk-blad">
          {blad}
        </p>
      )}
      {czekam && nieDodano && <SlackNieDodany powod={nieDodano} />}
      {czekam && adres && !nieDodano && (
        <p>
          <a className="ka-link" href={adres} target="_blank" rel="noopener noreferrer">
            {t.slack.nieWidzisz}
          </a>{' '}
          ·{' '}
          <button type="button" className="ka-link" onClick={() => setCzekam(false)}>
            {t.anuluj}
          </button>
        </p>
      )}

      <Odpowiedzi id="slack" />
      <UstGrupa tytul={t.jakRozmawiac}>
        <UstWiersz ikona={<Wiadomosc size={18} />} nazwa={t.wiadomoscPrywatna} opis={t.prywatnaOpis} />
        <UstWiersz ikona={<Malpa size={18} />} nazwa={t.wKanale} opis={t.wKanaleOpis} />
        <UstWiersz ikona={<Hasz size={18} />} nazwa={t.dodajDoKanalu} opis={t.slack.invite} />
      </UstGrupa>
      <OddajKamilowi reczny={st.sposob === 'tokeny'} czekam={czekam && !nieDodano} onOdswiez={dodaj} />

      <UstGrupa>
        <UstWiersz ikona={<Odlacz size={18} />} nazwa={t.slack.odlaczTytul} opis={t.slack.odlaczOpis}>
          <button type="button" className="ka-pill is-danger is-sm" disabled={odlaczam} onClick={odlacz}>
            {odlaczam ? t.odlaczam : t.odlacz}
          </button>
        </UstWiersz>
      </UstGrupa>
    </UstStrona>
  );
}

/** Teams w aplikacji na komputerze: strona w centrali instaluje aplikację w Teams, a wiadomość „Połącz KOD” łączy ją z tym komputerem. */
function TeamsNaZywo({ ustaw, toast }: PropsKom) {
  const k = KOM.teams;
  const { st, blad: bladWczytania, pokaz, wczytaj, problem, zyje } = useStanKom(apiAi.teams, polaczenie.teams, ustaw);
  const [blad, setBlad] = useState<string | null>(null);
  const [czekam, setCzekam] = useState(false);
  const [adres, setAdres] = useState<string | null>(null);
  const [odlaczam, setOdlaczam] = useState(false);

  // Kod z poprzedniego kliknięcia może być jeszcze ważny: strona po powrocie dalej na niego czeka.
  const kodWazny = !!st && st.czeka && !st.polaczony;
  useEffect(() => {
    if (kodWazny) setCzekam(true);
  }, [kodWazny]);

  // Po „Dodaj do Teams” co 2 s pytamy, czy w Teams przyszła wiadomość z kodem.
  useEffect(() => {
    if (!czekam) return;
    return odpytuj({
      coMs: 2000,
      pobierz: apiAi.teams,
      wynik: (s) => {
        if (s.polaczony) {
          setCzekam(false);
          pokaz(s);
          toast(t.teams.polaczono);
        } else if (!s.czeka) {
          setCzekam(false); // kod wygasł (ok. pół godziny)
          setBlad(t.teams.kodWygasl);
        }
      },
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [czekam]);

  const dodaj = () => {
    setBlad(null);
    setCzekam(true);
    apiAi
      .dodajTeams()
      .then(({ adres: a }) => {
        if (!zyje.current) return;
        setAdres(a);
        window.open(a, '_blank'); // w aplikacji link otwiera się w zwykłej przeglądarce
      })
      .catch((e: Error) => {
        if (!zyje.current) return;
        setCzekam(false);
        setBlad(trescBledu(e));
      });
  };

  const odlacz = () => {
    setOdlaczam(true);
    apiAi
      .odlaczTeams()
      .then((s) => {
        pokaz(s);
        toast(t.teams.odlaczono);
      })
      .catch((e: unknown) => toast(trescBledu(e)))
      .finally(() => zyje.current && setOdlaczam(false));
  };

  if (!st) return <Wczytywanie id="teams" opis={t.teams.sprawdzam} blad={bladWczytania} onPonow={wczytaj} />;

  if (!st.polaczony && !TEAMS_GOTOWY) return <TeamsWkrotce />;

  if (!st.polaczony) {
    return (
      <UstStrona tytul={t.teams.tytulDodaj} opis={t.zespolPisze(k.w)}>
        <div className="kk-hero">
          <span className="kk-logo">
            <BrandColor id="teams" size={40} />
          </span>
          <ol className="kk-steps">
            <li>
              <b>{t.teams.krok1}</b>
              <span>{t.teams.krok1Opis}</span>
            </li>
            <li>
              <b>{t.teams.krok2}</b>
              <span>{t.teams.krok2Opis}</span>
            </li>
            <li>
              <b>{t.teams.krok3}</b>
              <span>{t.teams.krok3Opis}</span>
            </li>
          </ol>
          <button type="button" className="ka-pill kk-go" data-cel="polacz" disabled={czekam} onClick={dodaj}>
            {czekam ? <CircleNotch size={16} className="ka-spin" /> : <BrandColor id="teams" size={16} />}
            {czekam ? t.teams.czekam : t.teams.dodaj}
          </button>
          {czekam && (
            <p>
              {adres && (
                <>
                  <a className="ka-link" href={adres} target="_blank" rel="noopener noreferrer">
                    {t.teams.nieWidzisz}
                  </a>{' '}
                  ·{' '}
                </>
              )}
              <button type="button" className="ka-link" onClick={() => setCzekam(false)}>
                {t.anuluj}
              </button>
            </p>
          )}
          {blad && (
            <p role="alert" className="kk-blad">
              {blad}
            </p>
          )}
        </div>
        <Odpowiedzi id="teams" />
        <UstGrupa tytul={t.coWidzi}>
          <UstWiersz ikona={<Wiadomosc size={18} />} nazwa={t.teams.rozmowy} opis={t.teams.rozmowyOpis} />
          <UstWiersz ikona={<Lock size={18} />} nazwa={t.kazdyNaSwoim} opis={t.kazdyNaSwoimOpis} />
        </UstGrupa>
      </UstStrona>
    );
  }

  const kto = st.nazwa;
  return (
    <UstStrona tytul={k.nazwa} opis={problem ? t.problem.nieOdbiera(k.w) : st.tryb === 'osoba' ? t.teams.osoba : t.teams.organizacja}>
      {problem ? (
        <ProblemKom id="teams" problem={problem} />
      ) : (
        <div className="kk-status">
          <span className="kk-logo is-sm">
            <BrandColor id="teams" size={28} />
          </span>
          <span className="kk-status-txt">
            <b>{t.teams.polaczonoPrzez(kto || '')}</b>
            <small>{st.przekaznik ? t.idaNaKonta : t.teams.centrala}</small>
          </span>
          <a className="ka-pill is-ghost is-sm" href={st.link_rozmowy || 'https://teams.microsoft.com'} target="_blank" rel="noreferrer">
            {t.teams.otworz}
            <Zewnetrzny size={14} />
          </a>
        </div>
      )}

      <Odpowiedzi id="teams" />
      <UstGrupa tytul={t.jakRozmawiac}>
        <UstWiersz ikona={<Wiadomosc size={18} />} nazwa={t.czatPrywatny} opis={t.prywatnaOpis} />
        <UstWiersz ikona={<Malpa size={18} />} nazwa={t.wKanale} opis={t.wKanaleOpis} />
        <UstWiersz ikona={<Hasz size={18} />} nazwa={t.dodajDoKanalu} opis={t.teams.dodajDoKanaluOpis} />
      </UstGrupa>

      <UstGrupa>
        <UstWiersz ikona={<Odlacz size={18} />} nazwa={t.teams.odlaczTytul} opis={t.teams.odlaczOpis}>
          <button type="button" className="ka-pill is-danger is-sm" disabled={odlaczam} onClick={odlacz}>
            {odlaczam ? t.odlaczam : t.odlacz}
          </button>
        </UstWiersz>
      </UstGrupa>
    </UstStrona>
  );
}

/**
 * Telegram w aplikacji na komputerze: firma zakłada własnego bota w @BotFather i wkleja token.
 * Potem jedno „Start” w Telegramie wskazuje właściciela; dopiero wtedy Kamil słucha (właściciel i ludzie z jego grup).
 */
function TelegramNaZywo({ ustaw, toast }: PropsKom) {
  const k = KOM.telegram;
  const tg = t.telegram;
  const { st, blad, pokaz, wczytaj, problem, zyje } = useStanKom(apiAi.telegram, polaczenie.telegram, ustaw);
  const [odlaczam, setOdlaczam] = useState(false);

  // Bot połączony, ale nikt jeszcze nie kliknął „Start”: co 2 s pytamy, czy już.
  const czekaNaStart = !!st?.polaczony && !st.wlasciciel;
  useEffect(() => {
    if (!czekaNaStart) return;
    return odpytuj({
      coMs: 2000,
      pobierz: apiAi.telegram,
      wynik: (s) => {
        pokaz(s);
        if (s.wlasciciel) toast(tg.polaczono);
      },
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [czekaNaStart]);

  const polacz = async (kod: string) => {
    const s = await apiAi.polaczTelegram(kod);
    pokaz(s);
    if (s.link_rozmowy && !s.wlasciciel) window.open(s.link_rozmowy, '_blank'); // od razu rozmowa z botem, tam jest „Start”
  };
  const formularz = <KodBota id="telegram" przyklad="123456789:AA…" polacz={polacz} />;

  const odlacz = () => {
    setOdlaczam(true);
    apiAi
      .odlaczTelegram()
      .then((s) => {
        pokaz(s);
        toast(tg.odlaczono);
      })
      .catch((e: unknown) => toast(trescBledu(e)))
      .finally(() => zyje.current && setOdlaczam(false));
  };

  const odlaczWiersz = (
    <UstGrupa>
      <UstWiersz ikona={<Odlacz size={18} />} nazwa={tg.odlaczTytul} opis={tg.odlaczOpis}>
        <button type="button" className="ka-pill is-danger is-sm" disabled={odlaczam} onClick={odlacz}>
          {odlaczam ? t.odlaczam : t.odlacz}
        </button>
      </UstWiersz>
    </UstGrupa>
  );

  if (!st) return <Wczytywanie id="telegram" opis={tg.sprawdzam} blad={blad} onPonow={wczytaj} />;

  const botFather = (
    <a className="ka-pill is-ghost is-sm" href={st.link_botfather || 'https://t.me/BotFather'} target="_blank" rel="noopener noreferrer">
      {tg.otworzBotFather}
      <Zewnetrzny size={14} />
    </a>
  );
  const nowyKod = !!problem && NOWY_KOD.includes(problem);
  const pierwszyRaz = !st.polaczony && !st.wlasciciel; // kroki i pole na kod są już na stronie
  const opisStanu = problem && (
    <>
      <ProblemKom id="telegram" problem={problem}>
        {nowyKod && botFather}
      </ProblemKom>
      {nowyKod && !pierwszyRaz && formularz}
    </>
  );

  if (pierwszyRaz) {
    return (
      <UstStrona tytul={tg.tytulDodaj} opis={tg.opis}>
        {opisStanu}
        <div className="kk-hero">
          <span className="kk-logo">
            <BrandColor id="telegram" size={40} />
          </span>
          <ol className="kk-steps">
            <li>
              <b>{tg.krok1}</b>
              <span>{tg.krok1Opis}</span>
            </li>
            <li>
              <b>{tg.krok2}</b>
              <span>{tg.krok2Opis}</span>
            </li>
            <li>
              <b>{tg.krok3}</b>
              <span>{tg.krok3Opis}</span>
            </li>
          </ol>
          <a className="ka-pill is-ghost" href={st.link_botfather || 'https://t.me/BotFather'} target="_blank" rel="noopener noreferrer">
            {tg.otworzBotFather}
            <Zewnetrzny size={14} />
          </a>
          {formularz}
        </div>
        <Odpowiedzi id="telegram" />
        <UstGrupa tytul={t.coWidzi}>
          <UstWiersz ikona={<Wiadomosc size={18} />} nazwa={t.tylkoRozmowy} opis={t.tylkoRozmowyOpis} />
          <UstWiersz ikona={<Lock size={18} />} nazwa={tg.obcy} opis={tg.obcyOpis} />
        </UstGrupa>
      </UstStrona>
    );
  }

  const bot = st.bot || '';
  if (!st.wlasciciel) {
    return (
      <UstStrona tytul={tg.startTytul} opis={tg.startOpis(bot)}>
        {opisStanu}
        <div className="kk-hero">
          <span className="kk-logo">
            <BrandColor id="telegram" size={40} />
          </span>
          <a className="ka-pill kk-go" href={st.link_rozmowy || `https://t.me/${bot}`} target="_blank" rel="noopener noreferrer">
            <BrandColor id="telegram" size={16} />
            {tg.otworzRozmowe}
          </a>
          {!problem && (
            <p role="status">
              <CircleNotch size={16} className="ka-spin" /> {tg.czekamNaStart}
            </p>
          )}
        </div>
        {odlaczWiersz}
      </UstStrona>
    );
  }

  return (
    <UstStrona tytul={k.nazwa} opis={problem ? t.problem.nieOdbiera(k.w) : tg.dziala(bot)}>
      {problem ? (
        opisStanu
      ) : (
        <div className="kk-status">
          <span className="kk-logo is-sm">
            <BrandColor id="telegram" size={28} />
          </span>
          <span className="kk-status-txt">
            <b>{tg.polaczonoPrzez(st.wlasciciel)}</b>
            <small>{t.idaNaKonta}</small>
          </span>
          <a className="ka-pill is-ghost is-sm" href={st.link_rozmowy || `https://t.me/${bot}`} target="_blank" rel="noreferrer">
            {tg.otworz}
            <Zewnetrzny size={14} />
          </a>
        </div>
      )}
      {!problem && st.krok === 'zapis' && <ProblemKom id="telegram" problem="zapis" />}

      <Odpowiedzi id="telegram" />
      <UstGrupa tytul={tg.grupy}>
        {st.grupy.length ? (
          st.grupy.map((g) => <UstWiersz key={g} ikona={<UsersThree size={18} />} nazwa={g} />)
        ) : (
          <UstWiersz ikona={<UsersThree size={18} />} nazwa={tg.grupyBrak} />
        )}
        <UstWiersz ikona={<Hasz size={18} />} nazwa={tg.dodajDoGrupy} opis={st.dolaczanie_do_grup ? tg.dodajDoGrupyOpis : tg.grupyWylaczone}>
          {st.dolaczanie_do_grup && st.link_grupy && (
            <a className="ka-pill is-ghost is-sm" href={st.link_grupy} target="_blank" rel="noreferrer">
              {tg.dodajDoGrupy}
              <Zewnetrzny size={14} />
            </a>
          )}
        </UstWiersz>
      </UstGrupa>

      <UstGrupa tytul={t.jakRozmawiac}>
        <UstWiersz ikona={<Wiadomosc size={18} />} nazwa={tg.prywatna} opis={tg.prywatnaOpis} />
        <UstWiersz ikona={<Malpa size={18} />} nazwa={tg.wGrupie} opis={tg.wGrupieOpis(bot)} />
        <UstWiersz ikona={<Tarcza size={18} />} nazwa={tg.obcy} opis={tg.obcyOpis} />
      </UstGrupa>

      {odlaczWiersz}
    </UstStrona>
  );
}

/**
 * Discord w aplikacji na komputerze: firma zakłada prywatną aplikację w Developer Portal i wkleja token bota.
 * Właściciel aplikacji w Discordzie to osoba, dla której Kamil pracuje; potem jedno „Dodaj na serwer” i Kamil się wita.
 */
function DiscordNaZywo({ ustaw, toast }: PropsKom) {
  const k = KOM.discord;
  const dc = t.discord;
  const { st, blad, pokaz, wczytaj, problem, zyje } = useStanKom(apiAi.discord, polaczenie.discord, ustaw);
  const [odlaczam, setOdlaczam] = useState(false);
  const [sprawdzam, setSprawdzam] = useState(false);

  // Bot połączony, ale jeszcze nie ma go na żadnym serwerze: co 2 s pytamy, czy już.
  const czekaNaSerwer = !!st?.polaczony && !st.serwery.length;
  useEffect(() => {
    if (!czekaNaSerwer) return;
    return odpytuj({
      coMs: 2000,
      pobierz: apiAi.discord,
      wynik: (s) => {
        pokaz(s);
        if (s.serwery.length) toast(dc.polaczono);
      },
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [czekaNaSerwer]);

  const polacz = async (kod: string) => {
    const s = await apiAi.polaczDiscord(kod);
    pokaz(s);
    // Od razu wybór serwera w Discordzie: to ostatni krok.
    if (s.polaczony && !s.serwery.length && s.link_dodania) window.open(s.link_dodania, '_blank');
  };
  const formularz = <KodBota id="discord" przyklad="MTI…" polacz={polacz} />;

  // Człowiek zmienił ustawienie na stronie bota: ten sam bot łączy się od nowa, bez wklejania kodu.
  const ponow = (krok: string) => {
    setSprawdzam(true);
    apiAi
      .ponowDiscord()
      .then((s) => {
        pokaz(s);
        if (s.krok === krok || (krok === 'tresc' && !s.tresc_wiadomosci)) toast(t.problem.bezZmian);
      })
      .catch((e: unknown) => toast(trescBledu(e)))
      .finally(() => zyje.current && setSprawdzam(false));
  };

  const odlacz = () => {
    setOdlaczam(true);
    apiAi
      .odlaczDiscord()
      .then((s) => {
        pokaz(s);
        toast(dc.odlaczono);
      })
      .catch((e: unknown) => toast(trescBledu(e)))
      .finally(() => zyje.current && setOdlaczam(false));
  };

  const odlaczWiersz = (
    <UstGrupa>
      <UstWiersz ikona={<Odlacz size={18} />} nazwa={dc.odlaczTytul} opis={dc.odlaczOpis}>
        <button type="button" className="ka-pill is-danger is-sm" disabled={odlaczam} onClick={odlacz}>
          {odlaczam ? t.odlaczam : t.odlacz}
        </button>
      </UstWiersz>
    </UstGrupa>
  );

  if (!st) return <Wczytywanie id="discord" opis={dc.sprawdzam} blad={blad} onPonow={wczytaj} />;

  const stronaBota = (
    <a className="ka-pill is-ghost is-sm" href={st.link_portalu || 'https://discord.com/developers/applications'} target="_blank" rel="noopener noreferrer">
      {dc.otworzPortal}
      <Zewnetrzny size={14} />
    </a>
  );
  const nowyKod = !!problem && NOWY_KOD.includes(problem);
  // Brak treści wiadomości to nie przerwa, ale ma ten sam kafelek: co jest, co przestawić i „Sprawdź ponownie”.
  const kafelek = (krok: string) => (
    <ProblemKom id="discord" problem={krok}>
      {(NOWY_KOD.includes(krok) || USTAWIENIE_BOTA.includes(krok)) && stronaBota}
      {USTAWIENIE_BOTA.includes(krok) && (
        <button type="button" className="ka-pill is-sm" disabled={sprawdzam} onClick={() => ponow(krok)}>
          {sprawdzam && <CircleNotch size={14} className="ka-spin" />}
          {sprawdzam ? t.problem.sprawdzam : t.problem.sprawdz}
        </button>
      )}
    </ProblemKom>
  );
  const pierwszyRaz = !st.polaczony && !st.serwery.length; // kroki i pole na kod są już na stronie
  const opisStanu = problem && (
    <>
      {kafelek(problem)}
      {nowyKod && !pierwszyRaz && formularz}
    </>
  );

  if (pierwszyRaz) {
    return (
      <UstStrona tytul={dc.tytulDodaj} opis={dc.opis}>
        {opisStanu}
        <div className="kk-hero">
          <span className="kk-logo">
            <BrandColor id="discord" size={40} />
          </span>
          <ol className="kk-steps">
            <li>
              <b>{dc.krok1}</b>
              <span>{dc.krok1Opis}</span>
            </li>
            <li>
              <b>{dc.krok2}</b>
              <span>{dc.krok2Opis}</span>
            </li>
            <li>
              <b>{dc.krok3}</b>
              <span>{dc.krok3Opis}</span>
            </li>
          </ol>
          <a className="ka-pill is-ghost" href={st.link_portalu || 'https://discord.com/developers/applications'} target="_blank" rel="noopener noreferrer">
            {dc.otworzPortal}
            <Zewnetrzny size={14} />
          </a>
          {formularz}
        </div>
        <Odpowiedzi id="discord" />
        <UstGrupa tytul={t.coWidzi}>
          <UstWiersz ikona={<Wiadomosc size={18} />} nazwa={t.tylkoRozmowy} opis={t.tylkoRozmowyOpis} />
          <UstWiersz ikona={<Lock size={18} />} nazwa={dc.obcy} opis={dc.obcyOpis} />
        </UstGrupa>
      </UstStrona>
    );
  }

  const bot = st.bot || '';
  const dodaj = st.link_dodania && (
    <a className="ka-pill kk-go" href={st.link_dodania} target="_blank" rel="noopener noreferrer">
      <BrandColor id="discord" size={16} />
      {dc.dodajNaSerwer}
    </a>
  );
  const bezTresci = !problem && !st.tresc_wiadomosci && kafelek('tresc');

  if (!st.serwery.length) {
    return (
      <UstStrona tytul={dc.serwerTytul} opis={dc.serwerOpis(bot)}>
        {opisStanu}
        {bezTresci}
        <div className="kk-hero">
          <span className="kk-logo">
            <BrandColor id="discord" size={40} />
          </span>
          {dodaj}
          {!problem && (
            <p role="status">
              <CircleNotch size={16} className="ka-spin" /> {dc.czekamNaSerwer}
            </p>
          )}
        </div>
        {odlaczWiersz}
      </UstStrona>
    );
  }

  return (
    <UstStrona tytul={k.nazwa} opis={problem ? t.problem.nieOdbiera(k.w) : dc.dziala(bot)}>
      {problem ? (
        opisStanu
      ) : (
        <div className="kk-status">
          <span className="kk-logo is-sm">
            <BrandColor id="discord" size={28} />
          </span>
          <span className="kk-status-txt">
            <b>{dc.polaczonoPrzez(st.wlasciciel || '')}</b>
            <small>{t.idaNaKonta}</small>
          </span>
          <a className="ka-pill is-ghost is-sm" href={st.link_rozmowy || 'https://discord.com/channels/@me'} target="_blank" rel="noreferrer">
            {dc.otworz}
            <Zewnetrzny size={14} />
          </a>
        </div>
      )}
      {bezTresci}
      {!problem && st.krok === 'zapis' && kafelek('zapis')}

      <Odpowiedzi id="discord" />
      <UstGrupa tytul={dc.serwery}>
        {st.serwery.map((g) => (
          <UstWiersz key={g} ikona={<UsersThree size={18} />} nazwa={g} />
        ))}
        <UstWiersz ikona={<Hasz size={18} />} nazwa={dc.dodajNaSerwer} opis={dc.dodajOpis}>
          {st.link_dodania && (
            <a className="ka-pill is-ghost is-sm" href={st.link_dodania} target="_blank" rel="noreferrer">
              {dc.dodajNaSerwer}
              <Zewnetrzny size={14} />
            </a>
          )}
        </UstWiersz>
      </UstGrupa>

      <UstGrupa tytul={t.jakRozmawiac}>
        <UstWiersz ikona={<Wiadomosc size={18} />} nazwa={dc.prywatna} opis={dc.prywatnaOpis} />
        <UstWiersz ikona={<Malpa size={18} />} nazwa={dc.naKanale} opis={dc.naKanaleOpis(bot)} />
        <UstWiersz ikona={<Tarcza size={18} />} nazwa={dc.obcy} opis={dc.obcyOpis} />
      </UstGrupa>

      {odlaczWiersz}
    </UstStrona>
  );
}

/** Teams jeszcze nie przyjmuje zleceń: jasna informacja zamiast przycisku i czekania na kod. */
function TeamsWkrotce() {
  return (
    <UstStrona tytul={KOM.teams.nazwa} opis={t.teams.wkrotce}>
      <div className="kk-hero">
        <span className="kk-logo">
          <BrandColor id="teams" size={40} />
        </span>
        <p>
          <b>{t.teams.wkrotceTytul}</b> {t.teams.wkrotceOpis}
        </p>
      </div>
    </UstStrona>
  );
}

/** Telefon jako pilot: Slacka i Teams podłącza się w aplikacji na komputerze, gdzie pracuje Kamil. */
function NaKomputerze({ id, dziala = false }: { id: KomId; dziala?: boolean }) {
  const k = KOM[id];
  // Kamil na serwerze nie ma okna na komputerze: Slacka i Teams łączy się stąd, tym samym krokiem co przy pierwszym uruchomieniu.
  if (paraSerwera() && (id === 'slack' || id === 'teams')) {
    const N = T.serwer.polacz;
    return (
      <UstStrona tytul={k.nazwa} opis={t.zespolPisze(k.w)}>
        <div className="kk-hero">
          <span className="kk-logo">
            <BrandColor id={id} size={40} />
          </span>
          <p>{dziala ? N.czatDziala(k.w) : N.czatOpis(k.w)}</p>
          {!dziala && (
            <a className="ka-pill kk-go" data-cel="polacz" href={adresPolaczenia('czat')}>
              {N.czat}
            </a>
          )}
        </div>
        {dziala && <Odpowiedzi id={id} />}
        {dziala && id === 'slack' && <OddajKamilowi reczny={false} czekam={false} onOdswiez={() => location.assign(adresPolaczenia('czat'))} />}
      </UstStrona>
    );
  }
  return (
    <UstStrona tytul={k.nazwa} opis={t.naKomputerze(k.nazwa)}>
      <div className="kk-hero">
        <span className="kk-logo">
          <BrandColor id={id} size={40} />
        </span>
        <p>{t.naKomputerzeOpis(k.nazwa, k.dopelniacz)}</p>
      </div>
    </UstStrona>
  );
}

/** Makieta na stronie w internecie: pokazuje, jak wygląda podłączenie, bez prawdziwego serwera Kamila. */
function KomunikatorMakieta({ id, stan, ustaw, firma, toast }: PropsKom) {
  const k = KOM[id];
  const [zgoda, setZgoda] = useState(false);
  const [laczy, setLaczy] = useState(false);
  const later = useLater();
  const m = t.makieta;
  const wPrzestrzeni = m.wPrzestrzeni(firma);
  const zPrzestrzenia = m.zPrzestrzenia(firma);

  if (!stan.polaczony) {
    return (
      <UstStrona tytul={m.tytulDodaj(k.krotko)} opis={t.zespolPisze(k.w)}>
        <div className="kk-hero">
          <span className="kk-logo">
            <BrandColor id={id} size={40} />
          </span>
          <ol className="kk-steps">
            <li>
              <b>{m.krok1(k.przycisk)}</b>
              <span>{m.krok1Opis(k.dopelniacz)}</span>
            </li>
            <li>
              <b>{m.krok2(wPrzestrzeni)}</b>
              <span>{id === 'slack' ? m.krok2Slack : m.krok2Teams}</span>
            </li>
            <li>
              <b>{m.krok3}</b>
              <span>{m.krok3Opis}</span>
            </li>
          </ol>
          <button type="button" className="ka-pill kk-go" data-cel="polacz" disabled={laczy} onClick={() => setZgoda(true)}>
            {laczy ? <CircleNotch size={16} className="ka-spin" /> : <BrandColor id={id} size={16} />}
            {laczy ? m.laczy : k.przycisk}
          </button>
        </div>
        <UstGrupa tytul={t.coWidzi}>
          <UstWiersz ikona={<Wiadomosc size={18} />} nazwa={t.tylkoRozmowy} opis={t.tylkoRozmowyOpis} />
          <UstWiersz ikona={<Lock size={18} />} nazwa={t.kazdyNaSwoim} opis={t.kazdyNaSwoimPrzyklad} />
        </UstGrupa>
        {zgoda && (
          <Consent
            host={k.host}
            title={m.prosba(wPrzestrzeni)}
            items={k.zakresy}
            onClose={() => setZgoda(false)}
            onAllow={() => {
              setZgoda(false);
              setLaczy(true);
              // Połączenie kończy się także wtedy, gdy w tym czasie przejdziesz na inną stronę.
              later(() => setLaczy(false), 1100);
              window.setTimeout(() => {
                ustaw({ polaczony: true });
                toast(m.polaczono(k.z, k.w));
              }, 1100);
            }}
          />
        )}
      </UstStrona>
    );
  }

  return (
    <UstStrona tytul={k.nazwa} opis={m.dziala(k.w, wPrzestrzeni)}>
      <div className="kk-status">
        <span className="kk-logo is-sm">
          <BrandColor id={id} size={28} />
        </span>
        <span className="kk-status-txt">
          <b>{m.polaczonoZ(zPrzestrzenia)}</b>
          <small>{m.dzis}</small>
        </span>
        <a className="ka-pill is-ghost is-sm" href={id === 'slack' ? 'https://slack.com/app' : 'https://teams.microsoft.com'} target="_blank" rel="noreferrer">
          {m.otworz(k.krotko)}
          <Zewnetrzny size={14} />
        </a>
      </div>

      <UstGrupa tytul={t.jakRozmawiac}>
        <UstWiersz ikona={<Wiadomosc size={18} />} nazwa={t.wiadomoscPrywatna} opis={t.prywatnaOpis} />
        <UstWiersz ikona={<Malpa size={18} />} nazwa={t.wKanale} opis={t.wKanaleOpis} />
        <UstWiersz ikona={<Hasz size={18} />} nazwa={t.dodajDoKanalu} opis={id === 'slack' ? t.slack.invite : m.dodajAplikacjeTeams} />
      </UstGrupa>

      <UstGrupa tytul={m.kanaly} opis={m.kanalyOpis}>
        {KANALY[id].map((c) => (
          <UstWiersz key={c} ikona={<Hasz size={18} />} nazwa={c} />
        ))}
      </UstGrupa>

      <UstGrupa tytul={m.zachowanie(k.w)}>
        <UstWiersz nazwa={m.watek} opis={m.watekOpis}>
          <Przelacznik wl={stan.watek} onZmien={(v) => ustaw({ watek: v })} etykieta={m.watek} />
        </UstWiersz>
        <UstWiersz nazwa={m.wzmianka} opis={m.wzmiankaOpis}>
          <Przelacznik wl={stan.wzmianka} onZmien={(v) => ustaw({ wzmianka: v })} etykieta={m.wzmiankaEtykieta} />
        </UstWiersz>
        {id === 'slack' && (
          <UstWiersz nazwa={m.reakcja} opis={m.reakcjaOpis}>
            <Przelacznik wl={stan.reakcja} onZmien={(v) => ustaw({ reakcja: v })} etykieta={m.reakcjaEtykieta} />
          </UstWiersz>
        )}
      </UstGrupa>

      <UstGrupa>
        <UstWiersz ikona={<Odlacz size={18} />} nazwa={m.odlacz(k.dopelniacz)} opis={m.odlaczOpis}>
          <button
            type="button"
            className="ka-pill is-danger is-sm"
            onClick={() => {
              ustaw({ polaczony: false });
              toast(m.odlaczono(k.dopelniacz), () => ustaw({ polaczony: true }));
            }}
          >
            {t.odlacz}
          </button>
        </UstWiersz>
      </UstGrupa>
    </UstStrona>
  );
}
