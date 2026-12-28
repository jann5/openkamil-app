/* „…” przy komunikatorze w panelu i w Ustawieniach oraz prawy przycisk na pasku ikon: te same czynności co na jego stronie. */
import { apiAi, wAplikacji } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { paraSerwera } from '../onboarding/serweryApi';
import { pilotAktywny } from '../onboarding/telefon';
import { T } from '../i18n';
import { skoczDo, zIkonami } from './ikonyMenu';
import { KOM, odlaczSlacka, type KomId, type StanKom } from './Komunikatory';
import { MenuElementu } from './MenuElementu';
import { menuPolaczenia } from './menuElementow';
import type { ListaMenu } from './menuLogika';
import { opisProblemu, polaczenie, type Polaczenie } from './stanKomunikatora';

const SPRAWDZ: Record<KomId, () => Promise<Polaczenie>> = {
  slack: () => apiAi.slack().then(polaczenie.slack),
  teams: () => apiAi.teams().then(polaczenie.teams),
  telegram: () => apiAi.telegram().then(polaczenie.telegram),
  discord: () => apiAi.discord().then(polaczenie.discord),
};
/** Slack z plików instalacji (zEnv) zostaje połączony także po odłączeniu. */
const ODLACZ: Record<KomId, () => Promise<[Polaczenie, string]>> = {
  slack: () => odlaczSlacka().then((s) => [polaczenie.slack(s), s.polaczony ? T.komunikatory.slack.zEnv : T.komunikatory.slack.odlaczono]),
  teams: () => apiAi.odlaczTeams().then((s) => [polaczenie.teams(s), T.komunikatory.teams.odlaczono]),
  telegram: () => apiAi.odlaczTelegram().then((s) => [polaczenie.telegram(s), T.komunikatory.telegram.odlaczono]),
  discord: () => apiAi.odlaczDiscord().then((s) => [polaczenie.discord(s), T.komunikatory.discord.odlaczono]),
};

type Dane = {
  id: KomId;
  stan: StanKom;
  ustaw: (p: Polaczenie) => void;
  toast: (t: string) => void;
  /** Otwiera stronę komunikatora. */
  onOtworz: () => void;
};

/** Czynności komunikatora: ten sam spis w panelu, w Ustawieniach i na pasku ikon. */
export function czynnosciKomunikatora({ id, stan, ustaw, toast, onOtworz }: Dane): ListaMenu {
  const { nazwa } = KOM[id];
  const t = T.menuElementow.polaczenie;
  const sprawdz = async () => {
    try {
      const p = await SPRAWDZ[id]();
      ustaw(p);
      if (p.problem) {
        const o = opisProblemu(id, p.problem);
        toast(`${o.tytul} ${o.opis}`);
      } else toast(p.polaczony ? t.dziala(nazwa) : t.niePolaczone(nazwa));
    } catch (e) {
      toast(trescBledu(e));
    }
  };
  const odlacz = async () => {
    if (!window.confirm(t.odlaczyc(nazwa))) return;
    try {
      const [p, zdanie] = await ODLACZ[id]();
      ustaw(p);
      toast(zdanie);
    } catch (e) {
      toast(trescBledu(e));
    }
  };
  // Kamila na serwerze właściciel sprawdza i odłącza stąd, bo okna na komputerze tam nie ma.
  const tutaj = (wAplikacji() && !pilotAktywny()) || !!paraSerwera();
  const moje = tutaj && stan.polaczony;
  // W podglądzie na stronie da się połączyć tylko Slacka i Teams; telefon bez serwera odsyła do komputera.
  const polacze = !stan.polaczony && (tutaj || (!wAplikacji() && !pilotAktywny() && (id === 'slack' || id === 'teams')));
  return menuPolaczenia({
    otworz: onOtworz,
    polacz:
      polacze &&
      (() => {
        onOtworz();
        skoczDo('polacz', 120); // strona najpierw pyta o stan połączenia
      }),
    sprawdz: moje && (() => void sprawdz()),
    ponownie: moje && !!stan.problem && onOtworz, // strona komunikatora ma na górze naprawę tego problemu
    odlacz: moje && (() => void odlacz()),
  });
}

export function MenuKomunikatora({ klasa, ...dane }: Dane & { klasa?: string }) {
  return <MenuElementu etykieta={T.aplikacja.menuZlecenia.wiecej(KOM[dane.id].nazwa)} klasa={klasa} pozycje={() => zIkonami(czynnosciKomunikatora(dane))} />;
}
