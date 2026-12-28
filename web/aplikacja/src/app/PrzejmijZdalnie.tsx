/* „Przejmij przeglądarkę”, gdy Kamil działa na serwerze. Obraz karty i ruchy człowieka idą tym samym zaszyfrowanym
   kanałem co rozmowa (telefon.ts), więc hasła nie zna ani przekaźnik, ani Kamil. */
import { useEffect, useId, useRef, useState } from 'react';
import { CircleNotch, Oko, X } from '../ui/ikony';
import { tloZamyka, useOkno } from '../onboarding/parts';
import type { KanalOkna } from '../onboarding/pomoc';
import { pilot } from '../onboarding/telefon';
import { trescBledu } from '../onboarding/bledyApi';
import { BladPrzejecia, KLAWISZE, czyLista, miejsce, zbierajLitery, type Klatka, type ListaStrony as Lista, type OkienkoStrony, type Ruch } from './przejecieZdalnie';
import { ListaStrony } from './ListaStrony';
import { T } from '../i18n';

const CO_MS = 700;
const W_TLE_MS = 3000;

/** `kanal`: jednorazowe wejście osoby z zespołu (pomoc.ts), inaczej sparowany telefon. */
type Props = { bilet: string; kanal?: KanalOkna; onKoniec: (stan: 'zrobione' | 'anulowane' | null) => void; onClose: () => void; /** „Pokaż Kamilowi” (PokazKamilowi.tsx): Kamil patrzy, a człowiek może wpisać inny adres. */ pokaz?: { adres: (adres: string) => Promise<unknown> } };

export function PrzejmijZdalnie({ bilet, kanal = pilot, onKoniec, onClose: zamknijOkno, pokaz }: Props) {
  // Pokazu nie da się zgubić przypadkiem: zamknięcie w trakcie pyta i kasuje zapis.
  const onClose = () => {
    if (!pokaz || koniec) return zamknijOkno();
    if (!k?.krokow || window.confirm(T.pokaz.porzucic)) porzuc();
  };
  const okno = useOkno(() => onClose());
  const tid = useId();
  const [k, setK] = useState<Klatka>();
  const [obraz, setObraz] = useState<string>();
  const [stan, setStan] = useState<string>();
  const [koniec, setKoniec] = useState<string>();
  const [konczy, setKonczy] = useState(false);
  const [tekst, setTekst] = useState('');
  const [lista, setLista] = useState<Lista>();
  const [adres, setAdres] = useState('');
  const ekran = useRef<HTMLDivElement>(null);
  const img = useRef<HTMLImageElement>(null);
  const zywy = useRef(true);
  const nr = useRef(0);
  const skrot = useRef('');
  const kolejka = useRef<Promise<void>>(Promise.resolve());
  const okienko = useRef('');
  const odswiez = useRef(() => {});

  const zamknij = (zdanie: string) => {
    if (!zywy.current) return;
    zywy.current = false;
    setKoniec(zdanie);
  };
  const blad = (e: unknown) => {
    if (!zywy.current) return;
    if (e instanceof BladPrzejecia && e.koniec) zamknij(e.message);
    else setStan(trescBledu(e));
  };

  const wyslij = (r: Ruch) => {
    kolejka.current = kolejka.current.then(async () => {
      if (!zywy.current) return;
      try {
        await kanal.ruchOkna(bilet, nr.current, r);
        setStan(undefined);
        odswiez.current();
      } catch (e) {
        if (r.rodzaj === 'okienko') okienko.current = skrot.current = ''; // odpowiedź nie doszła: zapytamy jeszcze raz
        blad(e);
      }
    });
  };
  const wyslijRef = useRef(wyslij);
  wyslijRef.current = wyslij;
  const [litery] = useState(() => zbierajLitery((r) => wyslijRef.current(r)));

  const pokazListe = (l: Lista) => {
    if (l.id !== okienko.current) setLista((byla) => (l.opcje ? l : byla));
  };
  const zListy = (l: Lista, ok: boolean, tekst = '') => {
    if (!tekst.startsWith('od:')) {
      okienko.current = l.id;
      setLista(undefined);
    }
    litery.ruch({ rodzaj: 'okienko', okienko: l.id, ok, tekst });
  };

  // Strona pyta w okienku (alert, confirm, prompt): pokazujemy je tak, jak zrobiłaby to przeglądarka człowieka.
  const zapytaj = (o: OkienkoStrony) => {
    if (o.id === okienko.current) return;
    okienko.current = o.id;
    const tresc = `${o.strona ? `${o.strona}:\n\n` : ''}${o.typ === 'wyjscie' ? T.przejmij.zdalnie.wyjscie : o.tekst}`;
    if (o.typ === 'komunikat') return window.alert(tresc);
    const wpis = o.typ === 'pole' ? window.prompt(tresc, o.domyslny) : null;
    const ok = o.typ === 'pole' ? wpis !== null : window.confirm(tresc);
    litery.ruch({ rodzaj: 'okienko', okienko: o.id, ok, tekst: (wpis ?? '').slice(0, 1000) });
  };
  const zapytajRef = useRef(zapytaj);
  zapytajRef.current = zapytaj;
  const bladRef = useRef(blad);
  bladRef.current = blad;

  useEffect(() => {
    zywy.current = true;
    let zegar = 0;
    let trwa = false;
    let jeszcze = false;
    const klatka = async () => {
      window.clearTimeout(zegar);
      if (!zywy.current) return;
      if (trwa) return void (jeszcze = true); // po ruchu chcemy obraz sprzed chwili, nie ten w drodze
      trwa = true;
      jeszcze = false;
      try {
        const nowa = await kanal.klatkaOkna(bilet, skrot.current);
        if (!zywy.current) return;
        nr.current = nowa.nr;
        setK(nowa);
        setStan(undefined);
        if (nowa.okienko && czyLista(nowa.okienko)) {
          skrot.current = nowa.skrot ?? '';
          pokazListe(nowa.okienko);
          return;
        }
        setLista(undefined);
        if (nowa.okienko) zapytajRef.current(nowa.okienko);
        else if (nowa.obraz) {
          skrot.current = nowa.skrot ?? '';
          setObraz(`data:image/jpeg;base64,${nowa.obraz}`);
        }
      } catch (e) {
        bladRef.current(e);
      } finally {
        trwa = false;
        if (zywy.current) zegar = window.setTimeout(() => void klatka(), jeszcze ? 0 : document.hidden ? W_TLE_MS : CO_MS);
      }
    };
    odswiez.current = () => void klatka();
    const wrocil = () => !document.hidden && void klatka();
    document.addEventListener('visibilitychange', wrocil);
    void klatka();
    return () => {
      zywy.current = false;
      window.clearTimeout(zegar);
      document.removeEventListener('visibilitychange', wrocil);
    };
  }, [bilet, kanal]);

  // Kółko: React słucha biernie, a tu strona Kamila ma się przewijać zamiast okienka.
  useEffect(() => {
    const el = ekran.current;
    if (!el) return;
    const kolko = (e: WheelEvent) => {
      if (!img.current) return;
      e.preventDefault();
      litery.ruch({ rodzaj: 'kolko', ...miejsce(e, img.current.getBoundingClientRect()), dy: Math.max(-3000, Math.min(3000, e.deltaY)) });
    };
    el.addEventListener('wheel', kolko, { passive: false });
    return () => el.removeEventListener('wheel', kolko);
  }, [litery]);

  const klawisz = (e: React.KeyboardEvent) => {
    if (e.nativeEvent.isComposing || e.metaKey || e.ctrlKey || e.altKey) return; // wklejanie ma osobne zdarzenie
    if (KLAWISZE.includes(e.key)) litery.ruch({ rodzaj: 'klawisz', klawisz: e.key, shift: e.shiftKey });
    else if (e.key.length === 1) litery.litera(e.key);
    else return;
    e.preventDefault();
    e.stopPropagation(); // Tab idzie do strony Kamila, nie do przycisków okienka
  };

  const zakoncz = async (jak: 'zrobione' | 'anulowane') => {
    setKonczy(true);
    litery.oproznij();
    try {
      await kolejka.current;
      await kanal.koniecOkna(bilet, jak);
      zywy.current = false;
      onKoniec(jak);
    } catch (e) {
      blad(e);
      setKonczy(false);
    }
  };

  const porzuc = () => {
    zywy.current = false;
    void kanal.koniecOkna(bilet, 'anulowane').catch(() => {}); // gdy nie dojdzie, Kamil sam skasuje zapis po kilku minutach
    zamknijOkno();
  };
  const przejdz = () => {
    const cel = adres.trim();
    if (!cel || !pokaz) return;
    litery.oproznij();
    kolejka.current = kolejka.current.then(() =>
      pokaz.adres(cel).then(() => {
        setAdres('');
        odswiez.current();
      }, blad),
    );
  };

  const t = T.przejmij.zdalnie;
  return (
    <div className="ka-modal" {...(pokaz ? {} : tloZamyka(onClose))}>
      <div ref={okno} tabIndex={-1} className="ka-dlg ka-podglad" role="dialog" aria-modal="true" aria-labelledby={tid}>
        <header className="ka-dlg-head">
          <div>
            <h2 id={tid}>
              {k?.barwa && <span className="ka-barwa" style={{ background: k.barwa }} aria-hidden="true" />}
              {pokaz ? T.pokaz.nazwa : (k?.tytul ?? T.przejmij.przegladarka)}
            </h2>
            <p>{koniec ? '' : pokaz ? T.pokaz.jak : t.jak}</p>
          </div>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={T.przejmij.zamknijPodglad}>
            <X size={18} />
          </button>
        </header>
        {koniec ? (
          <>
            <p className="ka-podglad-koniec" role="status">
              {koniec}
            </p>
            <footer className="ka-podglad-stopka">
              <button type="button" className="ka-pill" onClick={() => onKoniec(null)}>
                {T.wspolne.zamknij}
              </button>
            </footer>
          </>
        ) : (
          <>
            {pokaz && (
              <div className="ka-pokaz-pasek">
                <span className="ka-pokaz-znak">
                  <Oko size={16} /> {T.pokaz.patrzy}
                </span>
                <span>{T.pokaz.kroki(k?.krokow ?? 0)}</span>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    przejdz();
                  }}
                >
                  <input value={adres} onChange={(e) => setAdres(e.target.value)} placeholder={T.pokaz.innaStrona} aria-label={T.pokaz.innaStrona} inputMode="url" autoComplete="off" autoCapitalize="off" autoCorrect="off" spellCheck={false} />
                  <button type="submit" className="ka-tool-btn" disabled={!adres.trim()}>
                    {T.pokaz.przejdz}
                  </button>
                </form>
              </div>
            )}
            <p className="ka-podglad-strona" aria-live="polite">
              <b>{k?.strona}</b>
              {stan && <span role="alert">{stan}</span>}
            </p>
            <div
              ref={ekran}
              className="ka-podglad-ekran"
              tabIndex={0}
              role="application"
              aria-label={T.przejmij.strona}
              onKeyDown={klawisz}
              onPaste={(e) => {
                const wklejone = e.clipboardData.getData('text');
                if (!wklejone) return;
                e.preventDefault();
                [...wklejone].forEach(litery.litera);
                litery.oproznij();
              }}
            >
              {obraz ? (
                <img
                  ref={img}
                  src={obraz}
                  alt=""
                  draggable={false}
                  onClick={(e) => litery.ruch({ rodzaj: 'klik', ...miejsce(e, e.currentTarget.getBoundingClientRect()) })}
                />
              ) : (
                <span className="ka-podglad-laczy">
                  <CircleNotch size={16} className="ka-spin" /> {t.lacze}
                </span>
              )}
            </div>
            <form
              className="ka-podglad-pisz"
              onSubmit={(e) => {
                e.preventDefault();
                if (!tekst) return;
                [...tekst].forEach(litery.litera);
                litery.oproznij();
                setTekst('');
                ekran.current?.focus(); // przycisk zaraz się wyłączy, a dalsze pisanie ma trafiać do strony
              }}
            >
              <input value={tekst} onChange={(e) => setTekst(e.target.value)} placeholder={t.wpisz} aria-label={t.tekst} autoComplete="off" autoCapitalize="off" autoCorrect="off" spellCheck={false} />
              <button type="submit" className="ka-tool-btn" disabled={!obraz || !tekst}>
                {t.wyslij}
              </button>
              <button type="button" className="ka-tool-btn" onClick={() => litery.ruch({ rodzaj: 'klawisz', klawisz: 'Enter', shift: false })} disabled={!obraz}>
                Enter
              </button>
            </form>
            <footer className="ka-podglad-stopka">
              <button type="button" className="ka-tool-btn" onClick={() => (pokaz ? onClose() : void zakoncz('anulowane'))} disabled={konczy}>
                {T.wspolne.anuluj}
              </button>
              <button type="button" className="ka-pill" onClick={() => void zakoncz('zrobione')} disabled={konczy || (!obraz && !pokaz)}>
                {konczy && <CircleNotch size={14} className="ka-spin" />} {pokaz ? T.pokaz.zakoncz : T.wspolne.gotowe}
              </button>
            </footer>
          </>
        )}
      </div>
      {lista && !koniec && (
        <ListaStrony key={`${lista.id}-${lista.od}`} lista={lista} onWybor={(nr) => zListy(lista, true, String(nr))} onOd={(nr) => zListy(lista, true, `od:${nr}`)} onClose={() => zListy(lista, false)} />
      )}
    </div>
  );
}
