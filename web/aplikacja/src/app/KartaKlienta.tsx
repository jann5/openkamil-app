/*
 * Karta klienta: następny krok, wpłaty, kontakt i to, co Kamil o nim wie. Składa się sama z pamięci i list
 * (karta_klienta.py), więc nie ma tu formularza: poprawia się krok, listę albo pisze zdanie do Kamila.
 */
import { useCallback, useId, useRef, useState } from 'react';
import { apiAi, type KartaKlientaApi, type KlientApi, type KontaktKlienta, type KrokKlienta, type SkadKlienta } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { Check, Dalej, Osoba } from '../ui/ikony';
import { T } from '../i18n';
import { dniDo, pasujacy, pieniadze, samaNazwa, stanWplaty, terminSlowem, zaleglosci, znakWaluty } from './klientDane';
import { PoleProsby, TabelaPanelu } from './paneleCzesci';
import { data, naTekst, pole } from './paneleDane';
import { useSwieze } from './swieze';
import type { UstCtx } from './Ustawienia';
import { Wczytuje } from './WiedzaKamila';

const t = T.klient;
const CO_ILE = 60_000;
const SZUKAJ_OD = 9; // przy kilku klientach widać wszystkich bez szukania
const NARAZ = 100;

export function SpisKlientow({ klienci, wybrany, onWybierz }: { klienci: KlientApi[]; wybrany: string | null; onWybierz: (nazwa: string) => void }) {
  const [szukane, setSzukane] = useState('');
  const id = useId();
  const pasuja = pasujacy(klienci, szukane);
  return (
    <section className="ka-sec" aria-labelledby={id}>
      <h2 id={id}>{t.klienci}</h2>
      {klienci.length >= SZUKAJ_OD && (
        <input className="kpn-szukaj" type="search" value={szukane} onChange={(e) => setSzukane(e.target.value)} placeholder={t.szukaj} aria-label={t.szukaj} autoComplete="off" />
      )}
      <ul>
        {pasuja.slice(0, NARAZ).map((k) => (
          <li key={k.nazwa} className="ka-item">
            <button type="button" className={`ka-chat${wybrany === k.nazwa ? ' is-on' : ''}`} aria-current={wybrany === k.nazwa || undefined} onClick={() => onWybierz(k.nazwa)}>
              <span className="ka-chat-st">{k.po_terminie ? <i className="ka-dot" aria-hidden="true" /> : <Osoba size={17} />}</span>
              <span>{k.nazwa}</span>
              {k.po_terminie && <span className="ka-sr">, {t.poTerminie}</span>}
            </button>
          </li>
        ))}
      </ul>
      {!pasuja.length && <p className="ka-side-empty">{t.nikogo}</p>}
      {pasuja.length > NARAZ && <p className="ka-side-empty">{t.dalsi(pasuja.length - NARAZ)}</p>}
    </section>
  );
}

type Props = { nazwa: string; toast: UstCtx['toast']; onPopros: (tekst: string, wpisane: string) => void; /** Bez tego nie ma przejścia do list: telefon poza serwerem ich nie ma. */ onLista?: (id: number) => void; /** Kropka w spisie zależy od tego, co właśnie odhaczono. */ onZmiana: () => void };

export function KartaKlienta({ nazwa, toast, onPopros, onLista, onZmiana }: Props) {
  const wczytaj = useCallback(() => apiAi.klient(nazwa, naTekst(new Date())), [nazwa]);
  const { dane: k, blad, odswiez } = useSwieze(wczytaj, t.nieWczytano, { coMs: CO_ILE });
  const wToku = useRef(false);

  const poZmianie = async () => {
    await odswiez();
    onZmiana();
  };
  /** Zapisuje od razu; „Cofnij” w dymku. */
  const odhacz = async (krok: KrokKlienta) => {
    if (wToku.current) return;
    wToku.current = true;
    const { id, rodzaj, wiersz } = krok.skad;
    let cofnij: (() => Promise<unknown>) | undefined;
    try {
      if (rodzaj === 'pamiec') {
        await apiAi.zrobione(id, true);
        cofnij = () => apiAi.zrobione(id, false);
      } else {
        const { zmiana } = await apiAi.zapiszWiersz(id, { nr: wiersz ?? undefined, pola: { [krok.kolumna]: krok.gotowe }, bylo: { [krok.kolumna]: krok.teraz } });
        if (zmiana !== null) cofnij = () => apiAi.cofnijZmianeListy(id, zmiana);
      }
      const wroc = cofnij;
      toast(
        t.zrobione,
        wroc &&
          (() =>
            void wroc()
              .then(
                () => toast(t.cofniete),
                (e) => toast(trescBledu(e, t.nieZapisano)),
              )
              .then(poZmianie)),
      );
    } catch (e) {
      toast(trescBledu(e, t.nieZapisano));
    } finally {
      wToku.current = false;
    }
    await poZmianie();
  };

  if (!k)
    return (
      <div className="kpn-start">
        <Wczytuje blad={blad} co={t.co} onPonow={odswiez} />
      </div>
    );
  const [pierwszy, ...dalsze] = k.kroki;
  const pytaj = (
    <button type="button" className="kpn-link is-dalej" onClick={() => onPopros(t.sprawdzTekst(k.nazwa), '')}>
      {t.sprawdz} <Dalej size={16} />
    </button>
  );
  const bokiem = k.wiedza.length > 0 || k.inne.length > 0;
  return (
    <div className="kpn">
      <div className="ka-scroll">
        <div className="kpn-tresc kk">
          <header>
            <h1>{k.nazwa}</h1>
            {(k.opis || k.tez.length > 0) && <p className="kpn-dopisek">{[k.opis, k.tez.length ? t.tez(k.tez.join(', ')) : ''].filter(Boolean).join(' · ')}</p>}
            <Kontakt k={k} toast={toast} />
          </header>
          {samaNazwa(k) ? (
            <section className="kk-malo">
              <p className="kpn-tekst">{t.malo}</p>
              {pytaj}
            </section>
          ) : (
            <div className={`kk-uklad${bokiem ? '' : ' is-jedna'}`}>
              <div className="kk-kolumna">
                <section>
                  <h2>{t.nastepny}</h2>
                  {pierwszy ? <Krok krok={pierwszy} glowny onOdhacz={odhacz} onLista={onLista} /> : <p className="kpn-pusto">{t.bezKroku}</p>}
                  {!dalsze.length && <Zrobione kroki={k.zrobione} onLista={onLista} />}
                </section>
                {dalsze.length > 0 && (
                  <section>
                    <h2>{t.dalej}</h2>
                    <ul className="kk-kroki">
                      {dalsze.map((x) => (
                        <li key={klucz(x.skad)}>
                          <Krok krok={x} onOdhacz={odhacz} onLista={onLista} />
                        </li>
                      ))}
                    </ul>
                    <Zrobione kroki={k.zrobione} onLista={onLista} />
                  </section>
                )}
                {k.wplaty.length > 0 && <Wplaty k={k} onPopros={onPopros} onLista={onLista} />}
              </div>
              {bokiem && (
                <div className="kk-kolumna">
                  {k.wiedza.length > 0 && (
                    <section>
                      <h2>{t.wiedza}</h2>
                      <ul className="kk-wiedza">
                        {k.wiedza.map((w) => (
                          <li key={w.skad.id}>
                            {w.tekst}
                            <small>{[t.zdnia(data(new Date(w.zmieniono))), w.skad.prywatne ? t.tylkoTy : ''].filter(Boolean).join(' · ')}</small>
                          </li>
                        ))}
                      </ul>
                    </section>
                  )}
                  {k.inne.map((l) => (
                    <section key={l.skad.id}>
                      <h2>{l.skad.nazwa}</h2>
                      <ul className="kk-wiedza">
                        {l.wiersze.map((w) => (
                          <li key={w.nr}>
                            <dl>
                              {w.pola.map((p) => (
                                <div key={p.nazwa}>
                                  <dt>{p.nazwa}</dt>
                                  <dd>{pole(p.wartosc !== null && (p.typ === 'kwota' || p.typ === 'liczba') ? Number(p.wartosc) : p.wartosc)}</dd>
                                </div>
                              ))}
                            </dl>
                          </li>
                        ))}
                      </ul>
                      {onLista && (
                        <button type="button" className="kpn-link" onClick={() => onLista(l.skad.id)}>
                          {l.razem > l.wiersze.length ? t.reszta(l.razem) : t.otworzListe(l.skad.nazwa)}
                        </button>
                      )}
                    </section>
                  ))}
                  <section>{pytaj}</section>
                </div>
              )}
              {!bokiem && <section>{pytaj}</section>}
            </div>
          )}
        </div>
      </div>
      <PoleProsby podpowiedz={t.dopisz(k.nazwa)} etykieta={t.dopisz(k.nazwa)} onWyslij={(tekst) => onPopros(t.dopiszTekst(k.nazwa, tekst), tekst)} />
    </div>
  );
}

const klucz = (s: SkadKlienta) => `${s.rodzaj}-${s.id}-${s.wiersz}`;

/** Osoba, telefon, mail: na komputerze kliknięcie kopiuje, na telefonie dzwoni albo otwiera pocztę. */
function Kontakt({ k, toast }: { k: KartaKlientaApi; toast: UstCtx['toast'] }) {
  const zPlikow = k.z_plikow ?? [];
  if (!k.kontakt.length && !zPlikow.length) return null;
  const dotyk = window.matchMedia('(pointer: coarse)').matches;
  const kopiuj = (v: string) =>
    void navigator.clipboard.writeText(v).then(
      () => toast(t.skopiowano(v)),
      () => toast(t.nieSkopiowano),
    );
  const pole = (x: KontaktKlienta) => (
    <li key={x.rodzaj + x.wartosc}>
      {x.rodzaj === 'osoba' ? (
        <span>{x.wartosc}</span>
      ) : dotyk && (x.rodzaj === 'telefon' || x.rodzaj === 'email') ? (
        <a href={x.rodzaj === 'telefon' ? `tel:${x.wartosc.replace(/[^+\d]/g, '')}` : `mailto:${x.wartosc}`}>{x.wartosc}</a>
      ) : (
        <button type="button" onClick={() => kopiuj(x.wartosc)} title={t.kopiuj(x.wartosc)} aria-label={t.kopiuj(x.wartosc)}>
          {x.rodzaj === 'nip' ? t.nip(x.wartosc) : x.wartosc}
        </button>
      )}
    </li>
  );
  return (
    <>
      {k.kontakt.length ? (
        <ul className="kk-kontakt" aria-label={t.kontakt}>
          {k.kontakt.map(pole)}
        </ul>
      ) : null}
      {zPlikow.map((z) => (
        <ul key={z.pliki.join() + z.wiersz + z.kontakt.map((x) => x.wartosc).join()} className="kk-kontakt" aria-label={`${t.kontakt} ${t.zPliku(z.pliki, z.wiersz)}`}>
          {z.kontakt.map(pole)}
          <li className="kk-zpliku">{t.zPliku(z.pliki, z.wiersz)}</li>
        </ul>
      ))}
      {(k.z_plikow_razem ?? 0) > zPlikow.length ? <p className="kk-zpliku">{t.wiecejWPlikach((k.z_plikow_razem ?? 0) - zPlikow.length)}</p> : null}
    </>
  );
}

function Skad({ skad, onLista }: { skad: SkadKlienta; onLista?: (id: number) => void }) {
  if (skad.rodzaj === 'pamiec') return skad.prywatne ? <span>{t.tylkoTy}</span> : null;
  if (!onLista) return <span>{t.zListy(skad.nazwa)}</span>;
  return (
    <button type="button" onClick={() => onLista(skad.id)} title={t.otworzListe(skad.nazwa)}>
      {t.zListy(skad.nazwa)}
    </button>
  );
}

function Krok({ krok, glowny, onOdhacz, onLista }: { krok: KrokKlienta; glowny?: boolean; onOdhacz: (k: KrokKlienta) => Promise<void>; onLista?: (id: number) => void }) {
  const [robi, setRobi] = useState(false);
  const da = krok.skad.rodzaj === 'pamiec' || !!krok.kolumna;
  const po = krok.termin !== null && dniDo(krok.termin) < 0;
  return (
    <div className={`kk-krok${glowny ? ' is-glowny' : ''}`}>
      {da && (
        <button
          type="button"
          className="kk-ptak"
          disabled={robi}
          aria-label={t.zrob(krok.tekst)}
          title={t.zrob(krok.tekst)}
          onClick={() => {
            setRobi(true);
            void onOdhacz(krok).finally(() => setRobi(false));
          }}
        >
          <Check size={14} />
        </button>
      )}
      <div>
        <p>{krok.tekst}</p>
        <small>
          {krok.termin && <b className={po ? 'is-zle' : undefined}>{terminSlowem(krok.termin)}</b>}
          {krok.kto && <span>{krok.kto}</span>}
          <Skad skad={krok.skad} onLista={onLista} />
        </small>
      </div>
    </div>
  );
}

function Zrobione({ kroki, onLista }: { kroki: KrokKlienta[]; onLista?: (id: number) => void }) {
  if (!kroki.length) return null;
  return (
    <details className="kk-zrobione">
      <summary>{t.pokazZrobione(kroki.length)}</summary>
      <ul className="kk-kroki">
        {kroki.map((x) => (
          <li key={klucz(x.skad)} className="kk-krok">
            <Check size={16} aria-hidden="true" />
            <div>
              <p>{x.tekst}</p>
              <small>
                {x.kto && <span>{x.kto}</span>}
                <Skad skad={x.skad} onLista={onLista} />
              </small>
            </div>
          </li>
        ))}
      </ul>
    </details>
  );
}

function Wplaty({ k, onPopros, onLista }: { k: KartaKlientaApi; onPopros: (tekst: string, wpisane: string) => void; onLista?: (id: number) => void }) {
  const zostalo = k.sumy.filter((s) => s.zostalo > 0);
  const zalegle = zaleglosci(k.wplaty);
  const listy = new Map(k.wplaty.map((w) => [w.skad.id, w.skad.nazwa]));
  const kol = t.kolumny;
  const waluty = new Set(k.wplaty.map((w) => w.waluta));
  const wiersze = (
    <TabelaPanelu
      nazwa={t.wplaty}
      jednostka=""
      dane={{
        kolumny: [
          { nazwa: kol.co, typ: 'tekst' },
          { nazwa: kol.termin, typ: 'data' },
          { nazwa: kol.stan, typ: 'tekst' },
          { nazwa: waluty.size === 1 ? `${kol.kwota} (${znakWaluty(k.wplaty[0].waluta)})` : kol.kwota, typ: waluty.size === 1 ? 'kwota' : 'tekst' },
        ],
        wiersze: k.wplaty.map((w) => [w.nazwa || t.bezNazwy, w.termin, stanWplaty(w), waluty.size === 1 ? w.kwota : pieniadze(w.kwota, w.waluta)]),
        razem: k.wplat_razem,
      }}
    />
  );
  return (
    <section className="kk-wplaty">
      <h2>{t.wplaty}</h2>
      {zostalo.length > 0
        ? zostalo.map((s) => (
            <div key={s.waluta} className="kk-suma">
              <p className="kpn-liczba">{pieniadze(s.zostalo, s.waluta)}</p>
              <p className="kpn-porownanie">
                {t.doZaplaty}
                {s.po_terminie > 0 && (
                  <>
                    , <b className="is-zle">{t.wTymPo(pieniadze(s.po_terminie, s.waluta))}</b>
                  </>
                )}
                {s.zaplacono > 0 && `, ${t.zaplacono(pieniadze(s.zaplacono, s.waluta))}`}
              </p>
            </div>
          ))
        : k.sumy.length > 0 &&
          !k.bez_statusu && (
            <p className="kpn-porownanie kk-suma">
              {t.rozliczony}, {k.sumy.map((s) => pieniadze(s.zaplacono, s.waluta)).join(' + ')}
            </p>
          )}
      {wiersze}
      {k.bez_statusu > 0 && <p className="kpn-pusto">{t.bezStatusu(k.bez_statusu)}</p>}
      <div className="kk-czynnosci">
        {zalegle && (
          <button type="button" className="kpn-link is-dalej" onClick={() => onPopros(t.przypomnijTekst(k.nazwa, zalegle), '')}>
            {t.przypomnij} <Dalej size={16} />
          </button>
        )}
        {onLista &&
          [...listy].map(([id, nazwa]) => (
            <button key={id} type="button" className="kpn-link" onClick={() => onLista(id)}>
              {t.otworzListe(nazwa)}
            </button>
          ))}
      </div>
    </section>
  );
}
