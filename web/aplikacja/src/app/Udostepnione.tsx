/*
 * „Udostępnione zespołowi” (Kamil–Kamil): co Kamil tego komputera oddaje Kamilom innych osób z firmy.
 * Ten sam ekran jest krokiem kreatora i stroną Ustawień. Każda zmiana zapisuje się od razu na serwerze Kamila
 * (src/openkamil/wspolne.py) i działa także dla próśb, które już czekają. Pliki zostają na dysku, tam gdzie są.
 */
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { apiAi, wAplikacji, type RodzajZrodla, type RzeczWPuli, type StanPuli, type TrybPuli, type WpisDziennikaPuli, type ZrodloPuli } from '../onboarding/apiAi';
import { Biblioteka, CircleNotch, File as Plik, Folder, FolderPlus, Historia, Iskry, MagnifyingGlass, Trash } from '../ui/ikony';
import { BladWczytania } from './BladWczytania';
import { Segmenty, UstGrupa, UstWiersz } from './czesci';
import { trescBledu } from '../onboarding/bledyApi';
import { pasujeDo } from '../ui/szukanie';
import { LOKALIZACJA, T } from '../i18n';

const U = T.udostepnione;

const TRYBY: { id: TrybPuli; nazwa: string }[] = (['bez_pytania', 'za_zgoda', 'nigdy'] as const).map((id) => ({ id, nazwa: U.tryby[id] }));

const OPIS_TRYBU: Record<TrybPuli, string> = U.opisTrybu;

/** Wyjaśnienie z dokumentu „Kamil–Kamil: wspólne dane zespołu”: to samo w kreatorze i w Ustawieniach. */
export function JakToDziala() {
  return (
    <div className="kw-jak">
      {U.jak.map((a) => (
        <p key={a.mocno}>
          <b>{a.mocno}</b> {a.reszta}
        </p>
      ))}
    </div>
  );
}

type Zestaw = { id: string; nazwa: string; opis: string; zrodla: (stare: ZrodloPuli[]) => ZrodloPuli[] };

const zTrybem = (zrodla: ZrodloPuli[], tryb: (z: ZrodloPuli) => TrybPuli) => zrodla.map((z) => ({ ...z, tryb: tryb(z) }));

const ZESTAWY: Zestaw[] = [
  { id: 'nic', ...U.zestawy.nic, zrodla: (s) => zTrybem(s, () => 'za_zgoda') },
  {
    id: 'dokumenty',
    ...U.zestawy.dokumenty,
    zrodla: (s) => zTrybem(s, (z) => (z.rodzaj === 'pamiec' ? 'za_zgoda' : 'bez_pytania')),
  },
  {
    id: 'wiedza',
    ...U.zestawy.wiedza,
    zrodla: (s) => zTrybem(s, (z) => (z.rodzaj === 'pamiec' ? 'bez_pytania' : 'za_zgoda')),
  },
];

const IKONA: Record<RodzajZrodla, ReactNode> = {
  folder: <Folder size={18} />,
  pliki_kamila: <Plik size={18} />,
  pamiec: <Iskry size={18} />,
};

const OPIS_ZRODLA: Record<RodzajZrodla, string> = U.opisZrodla;

const rozmiar = (b: number) => (b >= 1024 * 1024 ? `${(b / 1024 / 1024).toLocaleString(LOKALIZACJA, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} MB` : `${Math.max(1, Math.round(b / 1024))} KB`);

type Most = { wspolne?: { wybierzFolder?: () => Promise<string | null> } };
const wybierzFolder = () => (window as unknown as { openkamil?: Most }).openkamil?.wspolne?.wybierzFolder?.();

type Props = { toast: (t: string) => void; kreator?: boolean; onDalej?: () => void };
export function UdostepnioneZespolowi(props: Props) {
  return wAplikacji() ? <UstawieniaPuli {...props} /> : <p>{U.tylkoWAplikacji}</p>;
}

function UstawieniaPuli({ toast, kreator, onDalej }: Props) {
  const [stan, setStan] = useState<StanPuli | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [zapis, setZapis] = useState(false);
  const [rzeczy, setRzeczy] = useState<RzeczWPuli[] | null>(null);
  const [szukaj, setSzukaj] = useState('');
  const [dziennik, setDziennik] = useState<WpisDziennikaPuli[]>([]);
  const [sciezka, setSciezka] = useState('');
  const [opis, setOpis] = useState('');

  const odswiez = useCallback(async () => {
    try {
      const s = await apiAi.wspolne();
      setStan(s);
      setOpis(s.opis);
      setBlad(null);
      setRzeczy(await apiAi.podgladWspolnych());
      setDziennik(await apiAi.dziennikWspolnych());
    } catch (e) {
      setBlad(trescBledu(e, U.nieWczytano));
    }
  }, []);

  useEffect(() => {
    void odswiez();
  }, [odswiez]);

  const zapisz = async (zmiana: Partial<StanPuli>, komunikat?: string) => {
    if (!stan) return;
    setZapis(true);
    try {
      const s = await apiAi.zapiszWspolne({ opis: zmiana.opis ?? stan.opis, zrodla: zmiana.zrodla ?? stan.zrodla, wykluczone: zmiana.wykluczone ?? stan.wykluczone });
      setStan(s);
      setBlad(null);
      setRzeczy(await apiAi.podgladWspolnych(szukaj || undefined));
      if (komunikat) toast(komunikat);
    } catch (e) {
      setBlad(trescBledu(e, U.nieZapisano));
    } finally {
      setZapis(false);
    }
  };

  const zmienZrodlo = (i: number, z: Partial<ZrodloPuli>) => stan && zapisz({ zrodla: stan.zrodla.map((x, j) => (j === i ? { ...x, ...z } : x)) });

  const dodajFolder = async (s?: string | null) => {
    const wybrany = s ?? (await wybierzFolder());
    if (!wybrany || !stan) return;
    await zapisz({ zrodla: [...stan.zrodla, { rodzaj: 'folder', tryb: 'za_zgoda', sciezka: wybrany }] }, U.folderDodany);
    setSciezka('');
  };

  const wyklucz = async (r: RzeczWPuli) => {
    try {
      setStan(await apiAi.wykluczZWspolnych(r.id, !r.wykluczona));
      setRzeczy((rs) => rs?.map((x) => (x.id === r.id ? { ...x, wykluczona: !r.wykluczona } : x)) ?? null);
    } catch (e) {
      setBlad(trescBledu(e, U.nieZmieniono));
    }
  };

  if (!stan) {
    return blad ? (
      <><BladWczytania blad={blad} onPonow={odswiez} />
      {kreator && <button type="button" className="ok-save" onClick={onDalej}>{U.pominKrok}</button>}</>
    ) : (
      <p role="status" className="kw-wczytuje">
        <CircleNotch size={16} className="ka-spin" /> {U.wczytuje}
      </p>
    );
  }

  const maMost = Boolean((window as unknown as { openkamil?: Most }).openkamil?.wspolne?.wybierzFolder);
  const typyDoWyboru = Object.entries(stan.typy);
  const widoczne = rzeczy?.filter((r) => pasujeDo(r.nazwa, szukaj)) ?? [];

  return (
    <div className="kw">
      {!kreator && <JakToDziala />}
      {!stan.dostepne && (
        <div className="ks-alert">
          <i className="ka-dot" aria-hidden="true" />
          <span>{U.przezSlacka}</span>
        </div>
      )}
      {blad && (
        <p role="alert" className="kw-blad">
          {blad}
        </p>
      )}

      <UstGrupa tytul={U.gotoweZestawy} opis={U.gotoweZestawyOpis}>
        {ZESTAWY.map((z) => (
          <UstWiersz key={z.id} nazwa={z.nazwa} opis={z.opis}>
            <button type="button" className="ka-pill is-ghost is-sm" disabled={zapis} onClick={() => zapisz({ zrodla: z.zrodla(stan.zrodla) }, U.ustawiono(z.nazwa))}>
              {U.ustaw}
            </button>
          </UstWiersz>
        ))}
      </UstGrupa>

      <UstGrupa
        tytul={U.zrodla}
        opis={U.zrodlaOpis}
        akcja={zapis ? <CircleNotch size={16} className="ka-spin" aria-label={T.wspolne.zapisuje} /> : undefined}
      >
        {stan.zrodla.map((z, i) => (
          <div key={z.id ?? i} className="kw-zrodlo">
            <UstWiersz
              ikona={IKONA[z.rodzaj]}
              nazwa={z.nazwa ?? z.rodzaj}
              opis={
                <>
                  {z.rodzaj === 'folder' ? z.sciezka : OPIS_ZRODLA[z.rodzaj]} {typeof z.ile === 'number' && z.tryb !== 'nigdy' && <>{U.wPuli(z.ile)}</>}
                  <br />
                  {OPIS_TRYBU[z.tryb]}
                </>
              }
            >
              <Segmenty etykieta={U.tryb(z.nazwa ?? z.rodzaj)} wartosc={z.tryb} opcje={TRYBY} onZmien={(t) => zmienZrodlo(i, { tryb: t })} />
              {z.rodzaj === 'folder' && (
                <button type="button" className="ka-ib" aria-label={U.usun(z.nazwa ?? '')} onClick={() => zapisz({ zrodla: stan.zrodla.filter((_, j) => j !== i) }, U.folderUsuniety)}>
                  <Trash size={16} />
                </button>
              )}
            </UstWiersz>
            {z.rodzaj !== 'pamiec' && z.tryb !== 'nigdy' && (
              <div className="kw-typy" role="group" aria-label={U.rodzajePlikow(z.nazwa ?? '')}>
                {typyDoWyboru.map(([id, nazwa]) => {
                  const wl = (z.typy ?? Object.keys(stan.typy)).includes(id);
                  return (
                    <label key={id} className={`kw-typ${wl ? ' is-on' : ''}`}>
                      <input
                        type="checkbox"
                        checked={wl}
                        onChange={() => {
                          const teraz = z.typy ?? Object.keys(stan.typy);
                          zmienZrodlo(i, { typy: wl ? teraz.filter((t) => t !== id) : [...teraz, id] });
                        }}
                      />
                      {nazwa}
                    </label>
                  );
                })}
              </div>
            )}
          </div>
        ))}
        {maMost ? (
          <UstWiersz ikona={<FolderPlus size={18} />} nazwa={U.dodajFolder} opis={U.wybierzFolder} onClick={() => dodajFolder()} />
        ) : (
          <UstWiersz ikona={<FolderPlus size={18} />} nazwa={U.dodajFolder} opis={U.wpiszSciezke}>
            <form
              className="kw-dodaj"
              onSubmit={(e) => {
                e.preventDefault();
                void dodajFolder(sciezka.trim());
              }}
            >
              <input className="ks-input" value={sciezka} onChange={(e) => setSciezka(e.target.value)} placeholder={U.przykladSciezki} aria-label={U.sciezka} />
              <button type="submit" className="ka-pill is-sm" disabled={!sciezka.trim() || zapis}>
                {T.wspolne.dodaj}
              </button>
            </form>
          </UstWiersz>
        )}
      </UstGrupa>

      <UstGrupa tytul={U.opisDlaInnych} opis={U.opisDlaInnychOpis}>
        <div className="kw-opis">
          <input
            className="ks-input is-wide"
            maxLength={200}
            value={opis}
            placeholder={U.przykladOpisu}
            aria-label={U.opisPole}
            onChange={(e) => setOpis(e.target.value)}
            onBlur={() => opis !== stan.opis && zapisz({ opis }, U.opisZapisany)}
          />
        </div>
      </UstGrupa>

      <UstGrupa tytul={U.coZobacza} opis={U.coZobaczaOpis}>
        <label className="kw-szukaj">
          <MagnifyingGlass size={16} aria-hidden="true" />
          <input value={szukaj} onChange={(e) => setSzukaj(e.target.value)} placeholder={U.szukaj} aria-label={U.szukaj} />
        </label>
        {rzeczy === null ? (
          <p className="kw-pusto">
            <CircleNotch size={16} className="ka-spin" /> {T.wspolne.wczytuje}
          </p>
        ) : widoczne.length === 0 ? (
          <p className="kw-pusto">{szukaj ? U.nicNiePasuje : U.naRazieNic}</p>
        ) : (
          widoczne.slice(0, 100).map((r) => (
            <UstWiersz
              key={r.id}
              ikona={r.rodzaj === 'plik' ? <Plik size={18} /> : <Biblioteka size={18} />}
              nazwa={<span className={r.wykluczona ? 'kw-wykluczona' : undefined}>{r.nazwa}</span>}
              opis={`${r.rodzaj === 'plik' ? rozmiar(r.rozmiar) : U.wiedzaZespolu} · ${r.wykluczona ? U.wykluczone : TRYBY.find((t) => t.id === r.tryb)?.nazwa}`}
            >
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => wyklucz(r)}>
                {r.wykluczona ? U.przywroc : U.wyklucz}
              </button>
            </UstWiersz>
          ))
        )}
      </UstGrupa>

      {!kreator && (
        <UstGrupa tytul={U.coWzieli} opis={U.coWzieliOpis}>
          {dziennik.length === 0 ? (
            <p className="kw-pusto">{U.nikt}</p>
          ) : (
            dziennik.slice(0, 50).map((w, i) => (
              <UstWiersz
                key={`${w.czas}${i}`}
                ikona={<Historia size={18} />}
                nazwa={`${w.nazwa}: ${w.elementy.map((e) => e.nazwa).join(', ')}`}
                opis={`${new Date(w.czas).toLocaleString(LOKALIZACJA, { dateStyle: 'medium', timeStyle: 'short' })} · ${w.jak === 'bez_pytania' ? U.bezPytania : U.poZgodzie}${w.po_co ? ` · ${w.po_co}` : ''}`}
              />
            ))
          )}
        </UstGrupa>
      )}

      {kreator && (
        <div className="ok-actions">
          <button type="button" className="ok-save" onClick={onDalej}>
            {T.wspolne.dalej}
          </button>
        </div>
      )}
    </div>
  );
}
