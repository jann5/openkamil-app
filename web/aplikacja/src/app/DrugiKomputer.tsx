/*
 * Ustawienia › Urządzenia: drugi komputer tej samej osoby.
 * Oba kierunki są na jednej stronie, bo ten sam komputer może przyjmować zadania i je zlecać.
 * Łączyć i zmieniać zasady można tylko w oknie aplikacji; telefon pokazuje stan, zatrzymuje i odłącza.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { apiAi, wAplikacji } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { coIlePytac, cyfryNaEkran, daSieZatrzymac, minutDoKonca, type Przyjmuje, type StanDrugiegoKomputera, type TrescZadania, type Zleca } from '../onboarding/drugiKomputer';
import { LOKALIZACJA, T } from '../i18n';
import { Check, Desktop, Kopiuj, Laptop } from '../ui/ikony';
import { BladWczytania } from './BladWczytania';
import { Przelacznik, UstGrupa, UstStrona, UstWiersz } from './czesci';
import { ustawDrugiKomputer } from './drugiKomputerJest';
import './drugiKomputer.css';

const D = T.drugiKomputer;
const api = apiAi.drugiKomputer;

const kiedy = (ms: number) => {
  const d = new Date(ms);
  const dzis = new Date().toDateString() === d.toDateString();
  const godzina = d.toLocaleTimeString(LOKALIZACJA, { hour: '2-digit', minute: '2-digit' });
  return dzis ? godzina : `${d.toLocaleDateString(LOKALIZACJA)} ${godzina}`;
};

type Zrob = (f: () => Promise<unknown>, potem?: string) => Promise<void>;

export function DrugiKomputer({ toast }: { toast: (t: string) => void }) {
  const [stan, setStan] = useState<StanDrugiegoKomputera | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [trwa, setTrwa] = useState(false);
  const zyje = useRef(true);
  const teraz = useRef<StanDrugiegoKomputera | null>(null);

  const odswiez = useCallback(
    () =>
      api.stan().then((s) => {
        if (!zyje.current) return;
        teraz.current = s;
        setStan(s);
        ustawDrugiKomputer(s.wlaczone);
      }),
    [],
  );
  useEffect(() => {
    zyje.current = true;
    let nastepne = 0;
    const pytaj = async () => {
      try {
        await odswiez();
        if (zyje.current) setBlad((b) => (teraz.current ? b : null));
      } catch (e) {
        // Chwilowy brak odpowiedzi nie zasłania tego, co już widać; bez żadnych danych mówimy, co się stało.
        if (zyje.current && !teraz.current) setBlad(trescBledu(e));
      }
      if (zyje.current) nastepne = window.setTimeout(pytaj, coIlePytac(teraz.current));
    };
    void pytaj();
    return () => {
      zyje.current = false;
      window.clearTimeout(nastepne);
    };
  }, [odswiez]);

  const zrob: Zrob = async (f, potem) => {
    setTrwa(true);
    setBlad(null);
    try {
      await f();
      if (potem) toast(potem);
      await odswiez();
    } catch (e) {
      if (zyje.current) setBlad(trescBledu(e));
    } finally {
      if (zyje.current) setTrwa(false);
    }
  };

  return (
    <UstStrona tytul={D.tytul} opis={D.opis}>
      {!stan && blad && <BladWczytania blad={blad} onPonow={() => zrob(odswiez)} />}
      {stan && blad && (
        <p role="alert" className="kw-blad">
          {blad}
        </p>
      )}
      {stan && !stan.wlaczone && <p className="ks-note">{D.wylaczone}</p>}
      {stan?.przyjmuje && <Tutaj p={stan.przyjmuje} nazwa={stan.nazwa} trwa={trwa} zrob={zrob} />}
      {stan?.zleca && <Stad z={stan.zleca} trwa={trwa} zrob={zrob} />}
    </UstStrona>
  );
}

const Maly = ({ onClick, disabled, glowny, children }: { onClick: () => void; disabled?: boolean; glowny?: boolean; children: ReactNode }) => (
  <button type="button" className={`ka-pill is-sm${glowny ? '' : ' is-ghost'}`} disabled={disabled} onClick={onClick}>
    {children}
  </button>
);

const Cyfry = ({ cyfry, pytanie, children }: { cyfry: string; pytanie: string; children: ReactNode }) => (
  <div className="dk-ramka" role="group" aria-label={pytanie}>
    <p>{pytanie}</p>
    {/* Czytnik ekranu czyta cyfry pojedynczo, nie jako liczbę. */}
    <strong className="dk-cyfry" aria-label={cyfry.split('').join(' ')}>
      {cyfryNaEkran(cyfry)}
    </strong>
    {children}
  </div>
);

/* ---------- ten komputer przyjmuje zadania ---------- */

function Tutaj({ p, nazwa, trwa, zrob }: { p: Przyjmuje; nazwa: string; trwa: boolean; zrob: Zrob }) {
  const t = D.tutaj;
  const okno = wAplikacji();
  const [kod, setKod] = useState<string | null>(null);
  const [skopiowany, setSkopiowany] = useState(false);
  const { stan, cyfry, laptop, zostalo_s } = p.parowanie;
  // Kod zużyty albo po czasie: znika razem z parowaniem. Pierwszy stan po „Pokaż kod” przychodzi już z „czeka”.
  useEffect(() => {
    if (stan === 'brak') setKod(null);
  }, [stan]);
  const nie = () => zrob(() => api.toMojLaptop('', false).then(() => setKod(null)));

  return (
    <UstGrupa tytul={t.tytul} opis={t.opis(nazwa)}>
      {okno && stan === 'cyfry' && (
        <Cyfry cyfry={cyfry} pytanie={t.pytanie(laptop)}>
          <p className="dk-uwaga">{t.ostrzezenie}</p>
          <span className="dk-przyciski">
            <Maly glowny disabled={trwa} onClick={() => void zrob(() => api.toMojLaptop(cyfry, true))}>
              {t.toMoj}
            </Maly>
            <Maly disabled={trwa} onClick={() => void nie()}>
              {t.toNieJa}
            </Maly>
          </span>
        </Cyfry>
      )}
      {okno && stan !== 'cyfry' && kod && (
        <div className="dk-ramka">
          <ol>
            {t.kroki.map((k) => (
              <li key={k}>{k}</li>
            ))}
          </ol>
          <code className="dk-kod" aria-label={t.kod}>
            {kod}
          </code>
          <p className="dk-uwaga">{t.wazny(minutDoKonca(zostalo_s))}</p>
          <span className="dk-przyciski">
            <Maly
              glowny
              onClick={() =>
                void navigator.clipboard?.writeText(kod).then(() => {
                  setSkopiowany(true);
                  window.setTimeout(() => setSkopiowany(false), 2000);
                })
              }
            >
              {skopiowany ? <Check size={14} /> : <Kopiuj size={14} />} {skopiowany ? t.skopiowano : t.kopiuj}
            </Maly>
            <Maly disabled={trwa} onClick={() => void nie()}>
              {t.anuluj}
            </Maly>
          </span>
        </div>
      )}
      {okno && stan !== 'cyfry' && !kod && (
        <UstWiersz ikona={<Laptop size={18} />} nazwa={t.dodaj} opis={t.dodajOpis}>
          <Maly glowny disabled={trwa} onClick={() => void zrob(() => api.nowyKod().then((k) => setKod(k.kod)))}>
            {t.pokaz}
          </Maly>
        </UstWiersz>
      )}
      {p.komputery.map((k) => (
        <UstWiersz key={k.id} ikona={<Laptop size={18} />} nazwa={k.nazwa} opis={!k.dziala ? D.zerwane : k.do_potwierdzenia ? t.doPotwierdzenia : t.dodano(kiedy(k.ostatnio * 1000))}>
          {k.do_potwierdzenia && (
            <Maly glowny disabled={trwa} onClick={() => void zrob(() => api.nadalMoj(k.id))}>
              {t.potwierdz}
            </Maly>
          )}
          <Maly disabled={trwa} onClick={() => window.confirm(D.odlaczPytanie(k.nazwa)) && void zrob(() => api.odlaczLaptop(k.id))}>
            {D.odlacz}
          </Maly>
        </UstWiersz>
      ))}
      {okno && p.komputery.length > 0 && (
        <UstWiersz nazwa={t.pytaj} opis={t.pytajOpis}>
          <Przelacznik wl={p.pytaj_zawsze} onZmien={(v) => void zrob(() => api.pytajZawsze(v))} etykieta={t.pytaj} />
        </UstWiersz>
      )}
      {p.zadania.map((z) => (
        <Przyjete key={z.numer} z={z} trwa={trwa} zrob={zrob} />
      ))}
    </UstGrupa>
  );
}

/** Zadanie z laptopa. Treść prośby dopiero po kliknięciu: przy tym komputerze może siedzieć ktoś inny. */
function Przyjete({ z, trwa, zrob }: { z: Przyjmuje['zadania'][number]; trwa: boolean; zrob: Zrob }) {
  const [tresc, setTresc] = useState<TrescZadania | null>(null);
  return (
    <>
      <UstWiersz nazwa={D.zKomputera(z.laptop)} opis={`${D.stany[z.stan]}, ${kiedy(z.przyjeto)}`}>
        {wAplikacji() && (
          <Maly onClick={() => (tresc ? setTresc(null) : void zrob(() => api.tresc(z.numer).then(setTresc)))}>{tresc ? D.ukryjProsbe : D.pokazProsbe}</Maly>
        )}
        {wAplikacji() && z.stan === 'pytanie' && (
          <Maly glowny disabled={trwa} onClick={() => void zrob(() => api.zacznij(z.numer))}>
            {D.zacznij}
          </Maly>
        )}
        {daSieZatrzymac(z.stan) && (
          <Maly disabled={trwa} onClick={() => void zrob(() => api.zatrzymaj(z.numer), D.zatrzymuje)}>
            {D.zatrzymaj}
          </Maly>
        )}
      </UstWiersz>
      {tresc && (
        <dl className="dk-ramka dk-tresc">
          {tresc.slowa.length > 0 && (
            <>
              <dt>{D.twojeSlowa}</dt>
              {tresc.slowa.map((s, i) => (
                <dd key={i}>{s}</dd>
              ))}
            </>
          )}
          <dt>{D.opisKamila}</dt>
          <dd>{tresc.opis}</dd>
          {tresc.tekst && (
            <>
              <dt>{D.wynik}</dt>
              <dd>{tresc.tekst}</dd>
            </>
          )}
        </dl>
      )}
    </>
  );
}

/* ---------- ten komputer zleca ---------- */

function Stad({ z, trwa, zrob }: { z: Zleca; trwa: boolean; zrob: Zrob }) {
  const t = D.stad;
  const okno = wAplikacji();
  const [kod, setKod] = useState('');
  const { stan, dom, cyfry, blad } = z.parowanie;
  const anuluj = () => zrob(api.przerwijLaczenie);
  if (!okno && !z.komputery.length) return null;
  return (
    <UstGrupa tytul={t.tytul} opis={t.opis}>
      {okno && (stan === 'brak' || stan === 'blad') && (
        <form
          className="dk-ramka"
          onSubmit={(e) => {
            e.preventDefault();
            void zrob(() => api.polacz(kod.trim()).then(() => setKod('')));
          }}
        >
          <label className="ks-label" htmlFor="dk-kod">
            {t.polacz}
          </label>
          <p>{t.polaczOpis}</p>
          {blad && (
            <p role="alert" className="kw-blad">
              {blad}
            </p>
          )}
          <span className="dk-pole">
            <input id="dk-kod" className="ks-input" value={kod} onChange={(e) => setKod(e.target.value)} placeholder={t.pole} autoComplete="off" spellCheck={false} />
            <button type="submit" className="ka-pill is-sm" disabled={trwa || !kod.trim()}>
              {t.przycisk}
            </button>
          </span>
        </form>
      )}
      {okno && stan === 'cyfry' && (
        <Cyfry cyfry={cyfry} pytanie={t.pytanie(dom)}>
          <span className="dk-przyciski">
            <Maly glowny disabled={trwa} onClick={() => void zrob(() => api.cyfryTeSame(cyfry, true))}>
              {t.teSame}
            </Maly>
            <Maly disabled={trwa} onClick={() => void zrob(() => api.cyfryTeSame(cyfry, false))}>
              {t.inne}
            </Maly>
          </span>
        </Cyfry>
      )}
      {okno && (stan === 'laczy' || stan === 'czeka_na_dom' || stan === 'gotowe') && (
        <div className="dk-ramka" role="status">
          <p>{stan === 'laczy' ? t.laczy : stan === 'gotowe' ? t.gotowe(dom) : t.czekaNaDom(dom)}</p>
          <Maly disabled={trwa} onClick={() => void anuluj()}>
            {stan === 'gotowe' ? t.ok : t.anuluj}
          </Maly>
        </div>
      )}
      {z.komputery.map((k) => (
        <UstWiersz key={k.id} ikona={<Desktop size={18} />} nazwa={k.nazwa} opis={!k.dziala ? D.zerwane : k.wlaczony ? t.wlaczony : t.niedostepny}>
          {okno && (
            <Maly disabled={trwa} onClick={() => window.confirm(D.odlaczPytanie(k.nazwa)) && void zrob(() => api.odlaczDom(k.id))}>
              {D.odlacz}
            </Maly>
          )}
        </UstWiersz>
      ))}
      {z.zadania.map((x) => (
        <UstWiersz key={x.numer} nazwa={x.opis} opis={`${D.stany[x.stan]}, ${x.komputer}, ${kiedy(x.utworzono)}`}>
          {okno && daSieZatrzymac(x.stan) && (
            <Maly disabled={trwa} onClick={() => void zrob(() => api.zatrzymajZlecone(x.numer), D.zatrzymuje)}>
              {D.zatrzymaj}
            </Maly>
          )}
        </UstWiersz>
      ))}
    </UstGrupa>
  );
}
