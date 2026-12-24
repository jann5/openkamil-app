/*
 * Przypominanie o terminach z listy w Zaplanowanych: komu Kamil pisze, ile kto ma zadań i do kogo wiadomość nie doszła.
 * Zgoda dotyczyła dokładnie tych osób, tej listy i tej pory, więc zmienia się ją nową kartą, a nie na tym ekranie.
 */
import { useCallback, useEffect, useRef } from 'react';
import { apiAi, type PrzypominanaOsoba } from '../onboarding/apiAi';
import { useTuUstawiasz } from '../onboarding/powrotKomputera';
import { pilotAktywny } from '../onboarding/telefon';
import { Check, Clock, Kalendarz, Tabela, UsersThree, X } from '../ui/ikony';
import { T } from '../i18n';
import { UstGrupa, UstStrona, UstWiersz } from './czesci';
import { useSwieze } from './swieze';
import { kiedy, Wczytuje } from './WiedzaKamila';
import { AkcjeZadania, WierszOsoby } from './zadanieProgramu';
import type { NaZywo, Rutyna } from './Zaplanowane';

const t = T.przypomnieniaZListy;

type Props = {
  r: Rutyna;
  z: NaZywo;
  onZmien: (id: string, p: Partial<Rutyna>) => void;
  onUsun: (id: string) => void;
  onLista?: (id: number) => void;
};

export function PrzypomnieniaZListy({ r, z, onZmien, onUsun, onLista }: Props) {
  const tu = useTuUstawiasz() || !pilotAktywny();
  return (
    <UstStrona tytul={r.nazwa} opis={t.opis(r.kiedy)}>
      <AkcjeZadania r={r} onZmien={onZmien} onUsun={onUsun} />
      {tu ? <Osoby r={r} z={z} onLista={onLista} /> : <p className="kpo-info">{t.naKomputerze}</p>}
    </UstStrona>
  );
}

function Osoby({ r, z, onLista }: Pick<Props, 'r' | 'z' | 'onLista'>) {
  const id = Number(r.id);
  const pobierz = useCallback(() => apiAi.przypominanie(id), [id]);
  const { dane, blad, odswiez } = useSwieze(pobierz, t.nieWczytano, { coMs: 15_000 });
  const bylo = useRef(r.on);
  useEffect(() => {
    if (bylo.current === r.on) return;
    bylo.current = r.on;
    void odswiez();
  }, [r.on, odswiez]);

  if (!dane) return <Wczytuje blad={blad} co={t.co} onPonow={odswiez} />;
  const idLista = dane.lista_id;
  return (
    <>
      {blad && (
        <p role="alert" className="kw-blad">
          {blad}
        </p>
      )}
      {dane.powod && (
        <p role="alert" className="kw-blad">
          {t.klopot(dane.powod)}
        </p>
      )}
      <UstGrupa>
        <UstWiersz ikona={<Tabela size={18} />} nazwa={dane.lista || t.lista} opis={dane.kolumny.length ? t.widac(dane.kolumny.join(', ')) : undefined}>
          {idLista !== null && onLista && (
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => onLista(idLista)}>
              {t.otworz}
            </button>
          )}
        </UstWiersz>
        <UstWiersz ikona={<Kalendarz size={18} />} nazwa={r.on ? (z.nastepna ? t.nastepne(kiedy(z.nastepna)) : t.zaChwile) : t.wstrzymane} opis={t.dni(dane.dni)} />
      </UstGrupa>

      <UstGrupa tytul={t.osoby(dane.osob)} opis={dane.moje ? t.osobyOpis : undefined}>
        {!dane.moje && <p className="kpo-info">{t.cudze}</p>}
        {dane.osoby.map((o, i) => (
          <Osoba key={`${o.imie}:${i}`} o={o} liczby={!dane.powod} />
        ))}
        {dane.bez_osoby > 0 && <UstWiersz ikona={<UsersThree size={18} />} nazwa={t.bezOsoby(dane.bez_osoby)} opis={t.bezOsobyOpis} />}
        {dane.obce.length > 0 && <UstWiersz ikona={<X size={18} />} nazwa={t.obce(dane.obce.join(', '))} opis={t.obceOpis} />}
      </UstGrupa>

      {dane.moje && (
        <UstGrupa>
          <UstWiersz nazwa={t.zmianaTytul} opis={t.zmiana} />
        </UstGrupa>
      )}
    </>
  );
}

function Osoba({ o, liczby }: { o: PrzypominanaOsoba; liczby: boolean }) {
  return (
    <WierszOsoby
      imie={o.ja ? t.ty(o.imie) : o.imie}
      ikona={o.stan === 'wyslane' ? <Check size={18} /> : o.stan === 'nic' || o.stan === 'wysyla' ? <Clock size={18} /> : <X size={18} />}
      cicho={o.stan !== 'wyslane'}
      podpis={t.stan[o.stan]}
      powod={o.powod}
    >
      {liczby && <small>{t.zadan(o.zadan, o.pilne)}</small>}
    </WierszOsoby>
  );
}
