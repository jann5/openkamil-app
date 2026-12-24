/*
 * „Na co Kamil ma zgodę”: zgody stałe (co Kamil robi bez pytania), przycisk „Cofnij” i dziennik tego, co poszło
 * bez karty. Zgody powstają ze słów osoby („wysyłaj bez pytania”), z kliknięcia karty albo przy zapisaniu rutyny
 * (src/openkamil/zgody.py). Cofnięcie działa od razu: następne takie działanie znowu czeka na „Zatwierdź”.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { apiAi, type CzekajacaWysylka, type StanZgod, type SwobodaKamila, type WpisBezPytania, type ZgodaStala } from '../onboarding/apiAi';
import { CircleNotch, Historia, Kalendarz, Tarcza } from '../ui/ikony';
import { BladWczytania } from './BladWczytania';
import { Segmenty, UstGrupa, UstWiersz } from './czesci';
import { trescBledu, wJezykuOkna } from '../onboarding/bledyApi';
import { useGdyKomputerWroci, useTuUstawiasz } from '../onboarding/powrotKomputera';
import { naZywo } from './Ustawienia';
import { LOKALIZACJA, T } from '../i18n';

const Z = T.zgody;

const ZRODLO: Record<ZgodaStala['zrodlo'], string> = Z.zrodla;

const kiedy = (iso: string) => new Date(iso).toLocaleString(LOKALIZACJA, { dateStyle: 'medium', timeStyle: 'short' });

function opisZgody(z: ZgodaStala): string {
  const czesci = [Z.opisZgody(z.osoba === 'Ty' ? Z.twoja : z.osoba, ZRODLO[z.zrodlo], kiedy(z.utworzono))];
  if (z.wazna_do) czesci.push(Z.waznaDo(kiedy(z.wazna_do)));
  if (z.cofnieto) czesci.push(Z.cofnieta(kiedy(z.cofnieto)));
  return czesci.join(' · ');
}

type Props = { toast: (t: string) => void };

export function NaCoKamilMaZgode(props: Props) {
  return naZywo() ? <Zgody {...props} /> : <p>{Z.tylkoWAplikacji}</p>;
}

function Zgody({ toast }: Props) {
  const tu = useTuUstawiasz();
  const [stan, setStan] = useState<StanZgod | null>(null);
  const [dziennik, setDziennik] = useState<WpisBezPytania[]>([]);
  const [swoboda, setSwoboda] = useState<SwobodaKamila | null>(null);
  const [cofniete, setCofniete] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  const [trwa, setTrwa] = useState<number | null>(null);
  const [czekaja, setCzekaja] = useState<CzekajacaWysylka[]>([]);
  const oCzekajacych = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (czekaja.length) oCzekajacych.current?.scrollIntoView({ block: 'nearest' });
  }, [czekaja]);

  const odswiez = useCallback(async () => {
    try {
      setStan(await apiAi.zgody(cofniete));
      setDziennik(await apiAi.dziennikZgod());
      setSwoboda(await apiAi.swoboda());
      setBlad(null);
    } catch (e) {
      setBlad(trescBledu(e, Z.nieWczytano));
    }
  }, [cofniete]);

  useEffect(() => {
    void odswiez();
  }, [odswiez]);
  useGdyKomputerWroci(stan ? null : odswiez);

  const ustawSwobode = async (klucz: keyof SwobodaKamila, sam: boolean) => {
    if (!swoboda) return;
    setBlad(null);
    try {
      const { czekaja = [], ...nowa } = await apiAi.zapiszSwobode({ ...swoboda, [klucz]: sam });
      setSwoboda(nowa);
      setCzekaja(czekaja);
      toast(Z.swoboda.zapisano);
      await odswiez();
    } catch (e) {
      setBlad(trescBledu(e, Z.swoboda.nieZapisano));
    }
  };

  const cofnij = async (z: ZgodaStala) => {
    setTrwa(z.id);
    try {
      setCzekaja((await apiAi.cofnijZgode(z.id)).czekaja ?? []);
      toast(Z.cofnietoToast);
      await odswiez();
    } catch (e) {
      setBlad(trescBledu(e, Z.nieCofnieto));
    } finally {
      setTrwa(null);
    }
  };

  if (stan === null)
    return blad ? (
      <BladWczytania blad={blad} onPonow={odswiez} />
    ) : (
      <p className="kw-pusto">
        <CircleNotch size={16} className="ka-spin" /> {T.wspolne.wczytuje}
      </p>
    );

  return (
    <div>
      {blad && (
        <p role="alert" className="kw-blad">
          {blad}
        </p>
      )}
      {swoboda && (
        <UstGrupa tytul={Z.swoboda.tytul} opis={Z.swoboda.opis}>
          {(['mail', 'wiadomosci', 'wpisy'] as const).map((k) => (
            <UstWiersz key={k} ikona={<Tarcza size={18} />} nazwa={Z.swoboda[k].nazwa} opis={Z.swoboda[k].opis}>
              {/* Telefon pokazuje, ile Kamil robi sam. Zmienia się to tylko przy komputerze (zgubiony telefon nie da mu wolnej ręki)
                  albo w panelu właściciela serwera, bo tam nie ma innego miejsca. */}
              {!tu ? (
                <span className="ks-val">{swoboda[k] ? Z.swoboda.sam : Z.swoboda.pytaj}</span>
              ) : (
                <Segmenty
                  etykieta={Z.swoboda[k].nazwa}
                  wartosc={swoboda[k] ? 'sam' : 'pytaj'}
                  onZmien={(v) => void ustawSwobode(k, v === 'sam')}
                  opcje={[
                    { id: 'pytaj' as const, nazwa: Z.swoboda.pytaj },
                    { id: 'sam' as const, nazwa: Z.swoboda.sam },
                  ]}
                />
              )}
            </UstWiersz>
          ))}
          <p className="kw-pusto">{!tu ? `${Z.swoboda.zawszePyta} ${Z.swoboda.zmianaNaKomputerze}` : Z.swoboda.zawszePyta}</p>
        </UstGrupa>
      )}
      {czekaja.length > 0 && (
        <div role="status" ref={oCzekajacych}>
          <UstGrupa tytul={Z.dalejWyjdzieTytul} opis={Z.dalejWyjdzie(czekaja.length)}>
            {czekaja.map((c) => (
              <UstWiersz key={c.id} ikona={<Kalendarz size={18} />} nazwa={c.co} opis={kiedy(c.kiedy)} />
            ))}
          </UstGrupa>
        </div>
      )}
      <UstGrupa
        tytul={Z.stale}
        opis={Z.staleOpis}
        akcja={
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setCofniete((c) => !c)}>
            {cofniete ? Z.tylkoAktywne : Z.pokazCofniete}
          </button>
        }
      >
        {stan.zgody.length === 0 ? (
          <p className="kw-pusto">{Z.oWszystkoPyta}</p>
        ) : (
          stan.zgody.map((z) => (
            <UstWiersz key={z.id} ikona={<Tarcza size={18} />} nazwa={Z.nazwaZgody(z.opis, z.id)} opis={z.cytat ? Z.zCytatem(opisZgody(z), z.cytat) : opisZgody(z)}>
              {!z.cofnieto && (
                <button type="button" className="ka-pill is-ghost is-sm" disabled={trwa === z.id} onClick={() => void cofnij(z)}>
                  {Z.cofnij}
                </button>
              )}
            </UstWiersz>
          ))
        )}
      </UstGrupa>

      <UstGrupa tytul={Z.bezPytania} opis={(stan.podsumowanie && wJezykuOkna(stan.podsumowanie.split('\n')[0])) || Z.ostatnie30}>
        {dziennik.length === 0 ? (
          <p className="kw-pusto">{Z.nicW30}</p>
        ) : (
          dziennik.slice(0, 100).map((w) => (
            <UstWiersz
              key={w.id}
              ikona={<Historia size={18} />}
              nazwa={w.tytul || w.rodzaj}
              opis={`${kiedy(w.kiedy)} · ${w.osoba === 'Ty' ? Z.dlaCiebie : Z.dla(w.osoba)} · ${w.powod}`}
            />
          ))
        )}
      </UstGrupa>
    </div>
  );
}
