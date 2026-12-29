/*
 * Konto w Ustawieniach na prawdziwych danych. Bez nowego łączenia urządzeń nic tu nie ma i strona wygląda jak dawny „Profil”.
 * Telefon pokazuje konto także wtedy, gdy komputer nie odpowiada: prośba o usunięcie i „Odwołaj” nie mogą na niego czekać.
 */
import { useCallback, useEffect, useState } from 'react';
import { T } from '../i18n';
import { wOknie, type KontoKomputera } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { kontoTutaj } from '../onboarding/kontoUrzadzenia';
import { komputeryKonta, polaczListy } from './dane';
import DodajTelefon from './DodajTelefon';
import { WEJSCIE_MAILEM } from './drogaMaila';
import { GdziePracujeWiersz } from './KamilWOknie';
import KontoUstawienia from './KontoUstawienia';
import { odswiez, odswiezZmiane, pokazLogowanie, pokazProsbe, useLaczenie, usePatrzy, wczytajKonto } from './laczenie';
import { poDecyzji } from './odswiezanie';
import { zrodlo } from './zrodlo';

export default function StronaKonta({ toast }: { toast: (t: string) => void }) {
  const { dane, mail: mailTutaj, zalozone } = useLaczenie();
  usePatrzy();
  const [konto, setKonto] = useState<KontoKomputera | null>(null);
  const [cisza, setCisza] = useState(false);
  const [pracuje, setPracuje] = useState(false);
  const [dodaje, setDodaje] = useState(false);
  /** Mail zmieniono przed chwilą, a urządzenia zalogowane starym dalej są na koncie. */
  const [poMailu, setPoMailu] = useState(false);
  const [pytano, setPytano] = useState(zrodlo.okno);
  const mail = dane ? dane.konto : mailTutaj;
  // Nowe urządzenie na komputerze zwykle znaczy też nowy wpis na koncie.
  const ile = dane?.urzadzenia.length ?? 0;
  const wczytaj = useCallback(async () => {
    try {
      setKonto(await wczytajKonto());
      setCisza(false);
    } catch {
      await odswiez(); // konto mogło powiedzieć „wylogowano”, a wtedy nie ma już czyjej listy pokazywać
      setCisza(true);
    }
  }, []);
  useEffect(() => {
    if (mail) void wczytaj();
    else (setKonto(null), setCisza(false));
  }, [mail, ile, wczytaj]);
  useEffect(() => {
    if (!zrodlo.okno) void Promise.all([odswiez(), odswiezZmiane()]).then(() => setPytano(true));
  }, []);
  // Zanim komputer odpowie, nie wiadomo, czy ma konto, więc nie proponujemy logowania na zapas.
  const samoKonto = !dane && !zrodlo.okno && (mail !== null || zalozone !== null || (WEJSCIE_MAILEM && !wOknie() && pytano));
  if (!dane && !samoKonto) return <GdziePracujeWiersz zmiana={false} />;

  const U = T.kontoKamila.ustawienia;
  const zrob = async (f: () => Promise<unknown>, gotowe?: string) => {
    if (pracuje) return;
    setPracuje(true);
    try {
      await f();
      if (gotowe) toast(gotowe);
    } catch (e) {
      toast(trescBledu(e, U.nieUdalo));
    }
    await poDecyzji({ komputer: odswiez, konto: [...(mail ? [wczytaj] : []), ...(zrodlo.okno ? [] : [odswiezZmiane])], czekajNaKomputer: !samoKonto });
    setPracuje(false);
  };
  // Zmiana maila sama pokazuje błędy przy polu, więc nie idzie przez `zrob`.
  const kodMaila = async (kod: string) => {
    const w = await zrodlo.potwierdzMail(kod);
    if (w.mail) {
      toast(U.mailZmieniony(w.mail));
      setPoMailu(true);
    }
    void odswiez().then(mail ? wczytaj : odswiezZmiane);
  };
  const usun = async () => {
    const w = await zrodlo.usunKonto(mail ?? zalozone?.mail);
    if (w.usuniete) toast(U.usunieto);
  };
  const tuKonto = zrodlo.okno ? undefined : kontoTutaj()?.urzadzenie;
  return (
    <>
      <GdziePracujeWiersz zmiana={mail !== null} />
      <KontoUstawienia
        mail={mail}
        zalozone={mail ? null : zalozone}
        poZmianieMaila={poMailu}
        konto={konto}
        komputery={mail && konto ? komputeryKonta(konto.komputery) : null}
        urzadzenia={polaczListy(dane?.urzadzenia ?? [], konto?.urzadzenia ?? [], { id: dane?.ten ?? undefined, konto: tuKonto }, undefined, konto?.komputery)}
        okno={zrodlo.okno}
        samoKonto={samoKonto}
        zaufane={dane?.zaufane ?? false}
        bezPolaczenia={!!mail && cisza /* po wylogowaniu konto też nie odpowiada, a to nie awaria */}
        prosby={dane?.prosby.filter((p) => p.stan === 'czeka' || p.stan === 'przerwana') ?? []}
        pracuje={pracuje}
        onProsba={pokazProsbe}
        onZaloguj={wOknie() || WEJSCIE_MAILEM ? () => pokazLogowanie(true) : undefined}
        onWyloguj={() => void zrob(zrodlo.wyloguj)}
        onWszedzie={() => {
          setPoMailu(false);
          void zrob(zrodlo.wylogujWszedzie, U.wszedzieGotowe);
        }}
        onOdlaczKomputer={(id, nazwa) => void zrob(() => zrodlo.odlaczNaKoncie(id), U.odlaczono(nazwa))}
        onOdlacz={(u) => void zrob(() => (u.id ? zrodlo.odlacz(u.id) : zrodlo.odlaczNaKoncie(u.konto!)), u.id ? U.odlaczono(u.nazwa) : U.odlaczyPozniej(u.nazwa))}
        onWstrzymaj={(u) => void zrob(() => zrodlo.wstrzymaj(u.id!))}
        onWznow={(u) => void zrob(() => zrodlo.wznow(u.id!))}
        onZaufaj={(u) => void zrob(() => zrodlo.zaufaj(u.id!, u.klucz!))}
        onNowyMail={zrodlo.zmienMail}
        onKodMaila={kodMaila}
        onUsun={() => void zrob(usun)}
        onOdwolaj={() => void zrob(zrodlo.odwolajZmiane, U.odwolano)}
        onDodajTelefon={zrodlo.okno ? () => setDodaje(true) : undefined}
      />
      {dodaje && <DodajTelefon onClose={() => setDodaje(false)} />}
    </>
  );
}
