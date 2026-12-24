/*
 * „Pytanie do osób” w Zaplanowanych: Kamil pyta kilka osób, tu widać odpowiedzi, na kogo czekamy i „Zakończ teraz”.
 * Zgoda dotyczyła dokładnie tych osób, tej treści i tej pory, więc zmienia się je nowym pytaniem, a nie na tym ekranie.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { apiAi, type OdpowiedziOsob, type OsobaPytania } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { useTuUstawiasz } from '../onboarding/powrotKomputera';
import { pilotAktywny } from '../onboarding/telefon';
import { Check, CircleNotch, Clock, Kalendarz, UsersThree, X } from '../ui/ikony';
import { T } from '../i18n';
import { UstGrupa, UstStrona, UstWiersz, Wybor } from './czesci';
import { glosy, poKolei, stanPytania } from './pytanieDane';
import { useSwieze } from './swieze';
import { kiedy, Wczytuje } from './WiedzaKamila';
import { AkcjeZadania, WierszOsoby } from './zadanieProgramu';
import type { NaZywo, Rutyna } from './Zaplanowane';

const t = T.pytanieDoOsob;

export function PytanieDoOsob({
  r,
  z,
  onZmien,
  onUsun,
  onOdswiez,
}: {
  r: Rutyna;
  z: NaZywo;
  onZmien: (id: string, p: Partial<Rutyna>) => void;
  onUsun: (id: string) => void;
  onOdswiez?: () => void;
}) {
  const tu = useTuUstawiasz();
  const naTelefonie = pilotAktywny() && !tu; // telefon nie pyta komputera o cudze odpowiedzi; na serwerze właściciel widzi je w panelu
  return (
    <UstStrona tytul={t.tytul} opis={z.jednorazowe ? t.raz : t.stale(r.kiedy)}>
      <AkcjeZadania r={r} zrobione={z.zrobione} onZmien={onZmien} onUsun={onUsun} />
      {naTelefonie ? (
        <UstGrupa tytul={t.pytanie} opis={t.naKomputerze}>
          <p className="kpo-tekst">{r.opis}</p>
        </UstGrupa>
      ) : (
        <Odpowiedzi r={r} z={z} onOdswiez={onOdswiez} />
      )}
    </UstStrona>
  );
}

function Odpowiedzi({ r, z, onOdswiez }: { r: Rutyna; z: NaZywo; onOdswiez?: () => void }) {
  const id = Number(r.id);
  const [runda, setRunda] = useState<number | undefined>(undefined); // bez wyboru: zawsze ostatnie pytanie
  const pobierz = useCallback(() => apiAi.odpowiedziOsob(id, runda), [id, runda]);
  const { dane, blad, odswiez, wstaw } = useSwieze(pobierz, t.nieWczytano, { coMs: 8_000 });
  const [bladKonca, setBladKonca] = useState<string | null>(null);
  const [konczy, setKonczy] = useState(false);
  const wToku = useRef(false);

  // Wznowienie, koniec pytania i nowe pytanie zmieniają też zadanie na liście po lewej.
  const najnowsza = dane?.rundy[0];
  const slad = najnowsza && `${najnowsza.id}:${najnowsza.stan}`;
  const poprzedni = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (poprzedni.current && slad !== poprzedni.current) onOdswiez?.();
    poprzedni.current = slad;
  }, [slad, onOdswiez]);
  const bylo = useRef(r.on);
  useEffect(() => {
    if (bylo.current === r.on) return;
    bylo.current = r.on;
    setBladKonca(null);
    void odswiez();
  }, [r.on, odswiez]);

  const zakoncz = async () => {
    if (wToku.current) return; // drugie kliknięcie nic już nie robi
    wToku.current = true;
    setKonczy(true);
    try {
      wstaw(await apiAi.zakonczPytanie(id));
      setBladKonca(null);
    } catch (e) {
      setBladKonca(trescBledu(e, t.nieZakonczono));
      await odswiez();
    } finally {
      wToku.current = false;
      setKonczy(false);
    }
  };

  if (!dane) return <Wczytuje blad={blad} co={t.co} onPonow={odswiez} />;
  const pokazana = dane.runda;
  const stan = stanPytania(pokazana, r.on);
  const ile = t.ile(dane.odpowiedzialo, dane.osob);
  const termin = pokazana ? kiedy(pokazana.termin) : '';
  const opis = {
    zaplanowane: () => t.stan.zaplanowane(z.nastepna && kiedy(z.nastepna)),
    wstrzymane: () => t.stan.wstrzymane,
    zbiera: () => (dane.moje ? t.stan.zbiera : t.stan.zbieraCudze)(ile, termin),
    stoi: () => t.stan.stoi(ile),
    wysyla: () => t.stan.wysyla(ile),
    wyslane: () => t.stan.wyslane(ile),
    nieudane: () => t.stan.nieudane(ile),
  }[stan]();
  const zebrane = glosy(dane);
  const otwarte = !pokazana || pokazana.stan === 'zbiera';
  return (
    <>
      {(bladKonca ?? blad) && (
        <p role="alert" className="kw-blad">
          {bladKonca ?? blad}
        </p>
      )}
      <UstGrupa tytul={t.pytanie}>
        <p className="kpo-tekst">{dane.pytanie}</p>
      </UstGrupa>

      <UstGrupa
        tytul={t.odpowiedzi}
        opis={<span role="status">{opis}</span>}
        akcja={
          <span className="kpo-akcje">
            {pokazana && dane.rundy.length > 1 && (
              <Wybor
                etykieta={t.ktorePytanie}
                wartosc={String(pokazana.id)}
                opcje={dane.rundy.map((x) => ({ id: String(x.id), nazwa: kiedy(x.poczatek) }))}
                onZmien={(v) => setRunda(Number(v) === najnowsza?.id ? undefined : Number(v))}
              />
            )}
            {dane.moje && stan === 'zbiera' && (
              <button type="button" className="ka-pill is-sm" disabled={konczy} onClick={() => void zakoncz()}>
                {konczy ? <CircleNotch size={14} className="ka-spin" /> : <Check size={14} />} {konczy ? t.zakoncze : t.zakoncz}
              </button>
            )}
          </span>
        }
      >
        {!dane.moje && <p className="kpo-info">{t.cudze}</p>}
        {dane.moje && pokazana && zebrane.length > 0 && (
          <ul className="kpo-glosy">
            {zebrane.map(({ opcja, kto }) => (
              <li key={opcja}>
                <b>{opcja}</b>
                <span className="kpo-ile">{kto.length}</span>
                <small>{kto.join(', ') || t.nikt}</small>
              </li>
            ))}
          </ul>
        )}
        {poKolei(dane.osoby).map((o, i) => (
          <Osoba key={`${o.imie}:${i}`} o={o} otwarte={otwarte} />
        ))}
      </UstGrupa>

      <UstGrupa>
        {pokazana && r.on && !z.jednorazowe && z.nastepna && <UstWiersz ikona={<Kalendarz size={18} />} nazwa={t.nastepne} opis={kiedy(z.nastepna)} />}
        <UstWiersz ikona={<UsersThree size={18} />} nazwa={t.podsumowanie} opis={dane.dokad ? t.naKanal(dane.dokad) : dane.pytam_ja ? t.doCiebie : t.doPytajacej} />
        {dane.moje && !z.zrobione && <UstWiersz nazwa={t.zmianaTytul} opis={t.zmiana} />}
      </UstGrupa>
    </>
  );
}

function Osoba({ o, otwarte }: { o: OsobaPytania; otwarte: boolean }) {
  const odpowiedz = o.stan === 'odpowiedz';
  const podpis = odpowiedz ? (o.kiedy ? kiedy(o.kiedy) : '') : o.stan === 'czeka' && !otwarte ? t.osoba.brak : t.osoba[o.stan as Exclude<OsobaPytania['stan'], 'odpowiedz'>];
  return (
    <WierszOsoby
      imie={o.imie}
      ikona={odpowiedz ? <Check size={18} /> : o.stan === 'czeka' || o.stan === 'nowa' ? <Clock size={18} /> : <X size={18} />}
      cicho={!odpowiedz}
      podpis={podpis}
      powod={o.powod}
    >
      {o.wybor && <span className="kpo-wybor">{o.wybor}</span>}
      {o.slowa && <span className="kpo-slowa">{o.slowa}</span>}
    </WierszOsoby>
  );
}
