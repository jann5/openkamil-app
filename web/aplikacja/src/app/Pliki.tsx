/*
 * Pliki: wszystko, co Kamil oddał w zleceniach, i to, co do niego wysłałeś. Wzór: Biblioteka w ChatGPT.
 * Panel ma filtry, główna część listę z rodzajem pliku, zleceniem i datą. Kliknięcie pokazuje plik (PodgladPliku.tsx).
 */
import { ArrowUp, Biblioteka, Check, Clock, DownloadSimple, File as FileIcon, FilePdf, FileText, FileXls, Folder, FolderOpen, MagnifyingGlass, Obraz, Osoba, Przywroc, Trash } from '../ui/ikony';
import { apiAi, type UsunietyPlik } from '../onboarding/apiAi';
import { PUSTE_PLIKI, dniDo, folderFiltra, folderyPlikow, kiedy, pasujeDoFiltra as pasuje, poKliknieciu, widoczneFiltry, type FiltrPlikow } from './plikiZlecenia';
import { Tile } from '../ui/Logo';
import { useContext, useEffect, useRef, useState, type MouseEvent, type ReactNode } from 'react';
import { Kontekst, type PlikBiblioteki } from './kontekst';
import { MenuPoz, UstStrona } from './czesci';
import { MenuElementu } from './MenuElementu';
import { menuPliku } from './menuElementow';
import { pobierz, zIkonami } from './ikonyMenu';
import { Miniatura } from './Miniatura';
import { OknoFolderu } from './FolderyPlikow';
import { UsunNaZawsze } from './WiedzaKamila';
import { AkcjePlikuZKomputera } from './plikZKomputera';
import { pilotAktywny } from '../onboarding/telefon';
import { trescBledu } from '../onboarding/bledyApi';
import { pasujeDo } from '../ui/szukanie';
import { LOKALIZACJA, T } from '../i18n';

export type { FiltrPlikow };

const F = T.pliki.filtry;
const U = T.pliki.usuwanie;
const FILTRY: { id: FiltrPlikow; nazwa: string; ikona: React.ReactNode }[] = [
  { id: 'wszystkie', nazwa: F.wszystkie, ikona: <Biblioteka size={17} /> },
  { id: 'kamil', nazwa: F.kamil, ikona: <Tile size={16} /> },
  { id: 'ty', nazwa: F.ty, ikona: <Osoba size={17} /> },
  { id: 'arkusze', nazwa: F.arkusze, ikona: <FileXls size={17} /> },
  { id: 'dokumenty', nazwa: F.dokumenty, ikona: <FileText size={17} /> },
  { id: 'pdf', nazwa: F.pdf, ikona: <FilePdf size={17} /> },
  { id: 'obrazy', nazwa: F.obrazy, ikona: <Obraz size={17} /> },
  { id: 'znikna', nazwa: F.znikna, ikona: <Clock size={17} /> },
  { id: 'usuniete', nazwa: F.usuniete, ikona: <Trash size={17} /> },
];

const ext = (n: string) => n.split('.').pop()?.toLowerCase() ?? '';

export function PanelPlikow({ filtr, onFiltr, pliki, usunietych }: { filtr: FiltrPlikow; onFiltr: (f: FiltrPlikow) => void; pliki: PlikBiblioteki[]; usunietych?: number }) {
  const foldery = folderyPlikow(pliki, LOKALIZACJA);
  return (
    <div className="ka-side-scroll">
      <ul>
        {widoczneFiltry(pliki, filtr, usunietych).map(({ id, ile }) => {
          const f = FILTRY.find((x) => x.id === id)!;
          return (
            <li key={id}>
              <button type="button" className={`ka-chat${filtr === id ? ' is-on' : ''}`} onClick={() => onFiltr(id)}>
                <span className="ka-chat-st">{f.ikona}</span>
                <span>{f.nazwa}</span>
                {ile !== null && <small className="ka-count">{ile}</small>}
              </button>
            </li>
          );
        })}
      </ul>
      {foldery.length > 0 && (
        <section className="ka-sec">
          <h2>{T.pliki.foldery.naglowek}</h2>
          <ul>
            {foldery.map((f) => (
              <li key={f.nazwa}>
                <button type="button" className={`ka-chat${folderFiltra(filtr) === f.nazwa ? ' is-on' : ''}`} onClick={() => onFiltr(`folder:${f.nazwa}`)}>
                  <span className="ka-chat-st">
                    <Folder size={17} />
                  </span>
                  <span>{f.nazwa}</span>
                  <small className="ka-count">{f.ile}</small>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

export function IkonaRodzaju({ nazwa, size = 20 }: { nazwa: string; size?: number }) {
  const e = ext(nazwa);
  if (e === 'pdf') return <FilePdf size={size} weight="fill" className="ka-ext is-pdf" />;
  if (['xls', 'xlsx', 'xlsm', 'csv', 'ods'].includes(e)) return <FileXls size={size} weight="fill" className="ka-ext is-xls" />;
  if (['doc', 'docx', 'odt', 'rtf', 'txt', 'md'].includes(e)) return <FileText size={size} weight="fill" className="ka-ext is-doc" />;
  if (['png', 'jpg', 'jpeg', 'webp', 'gif', 'heic', 'tif', 'tiff', 'bmp', 'svg'].includes(e)) return <Obraz size={size} weight="fill" className="ka-ext" />;
  return <FileIcon size={size} weight="fill" className="ka-ext" />;
}

/** Rozmiar pliku: 500 B, 12 KB, 1,4 MB. Jedna funkcja dla Plików i pola wpisu. */
export function rozmiar(b: number): string {
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${Math.round(b / 1024)} KB`;
  return `${(b / 1024 / 1024).toLocaleString(LOKALIZACJA, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} MB`;
}

/** Tyle plików naraz w menu „+”; dalsze znajduje szukanie. */
const W_MENU = 30;

/** Wybór pliku z „Plików” do pola wpisu: od najnowszych, z szukaniem po nazwie i po zleceniu. */
export function WyborPliku({ pliki, onWybierz }: { pliki: PlikBiblioteki[]; onWybierz: (p: PlikBiblioteki) => void }) {
  const [q, setQ] = useState('');
  const lista = pliki.filter((p) => pasujeDo(`${p.nazwa} ${p.skad}`, q)).slice(0, W_MENU);
  return (
    <>
      {pliki.length > 6 && (
        <label className="ka-find">
          <MagnifyingGlass size={16} />
          <input
            value={q}
            autoFocus
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== 'Enter') return;
              e.preventDefault(); // menu leży w polu wpisu: Enter wybiera plik, a nie wysyła wiadomość
              if (q.trim() && lista[0]) onWybierz(lista[0]);
            }}
            placeholder={T.pliki.szukaj}
            aria-label={T.pliki.szukaj}
          />
        </label>
      )}
      {lista.map((p, i) => (
        <MenuPoz
          key={p.klucz ?? `${p.zlecenie ?? 'x'}-${p.nazwa}-${i}`}
          ikona={<Miniatura p={pilotAktywny() ? { nazwa: p.nazwa } : p} className="kf-mini" zamiast={<IkonaRodzaju nazwa={p.nazwa} size={18} />} />}
          nazwa={p.nazwa}
          opis={`${p.skad} · ${p.kiedy}`}
          onClick={() => onWybierz(p)}
        />
      ))}
      {!lista.length && <p className="ka-none">{q.trim() ? T.pliki.nicNiePasuje(q.trim()) : PUSTE_PLIKI}</p>}
    </>
  );
}

/** Zaznaczanie wielu wierszy naraz. `ids` to wiersze widoczne teraz: działania obejmują tylko to, co widać. */
function useZaznaczanie(ids: string[]) {
  const [wlaczone, setWlaczone] = useState(false);
  const [wybrane, setWybrane] = useState<ReadonlySet<string>>(new Set());
  const ostatnia = useRef<number | null>(null);
  const zakoncz = () => {
    setWlaczone(false);
    setWybrane(new Set());
    ostatnia.current = null;
  };
  useEffect(() => {
    if (!wlaczone) return;
    const f = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !e.defaultPrevented) zakoncz();
    };
    window.addEventListener('keydown', f);
    return () => window.removeEventListener('keydown', f);
  }, [wlaczone]);
  const zaznaczone = ids.filter((id) => wybrane.has(id));
  return {
    wlaczone,
    zaznaczone,
    wlacz: () => setWlaczone(true),
    zakoncz,
    wszystkie: () => setWybrane(new Set(zaznaczone.length === ids.length ? [] : ids)),
    kliknij: (e: MouseEvent, i: number) => {
      const od = ostatnia.current;
      ostatnia.current = i;
      setWybrane((w) => poKliknieciu(ids, w, i, od, e.shiftKey));
    },
  };
}
type Zaznaczanie = ReturnType<typeof useZaznaczanie>;

/** Szukanie i „Zaznacz” nad listą, a w trakcie zaznaczania pasek z liczbą i tym, co można zrobić. */
function PasekPlikow({ q, setQ, z, ile, children, obok }: { q: string; setQ: (q: string) => void; z?: Zaznaczanie; ile: number; children?: ReactNode; obok?: ReactNode }) {
  return (
    <>
      <div className="kf-gora">
        <label className="ka-find is-page">
          <MagnifyingGlass size={16} />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={T.pliki.szukaj} aria-label={T.pliki.szukaj} />
        </label>
        {z && !z.wlaczone && ile > 0 && (
          <button type="button" className="ka-pill is-ghost" onClick={z.wlacz}>
            {U.zaznacz}
          </button>
        )}
        {!z?.wlaczone && obok}
      </div>
      {z?.wlaczone && (
        <div className="kf-pasek" role="toolbar" aria-label={U.zaznacz}>
          <span role="status">{U.zaznaczono(z.zaznaczone.length)}</span>
          {ile > 0 && (
            <button type="button" className="ka-pill is-ghost is-sm" onClick={z.wszystkie}>
              {z.zaznaczone.length === ile ? U.odznaczWszystkie : U.zaznaczWszystkie}
            </button>
          )}
          {z.zaznaczone.length > 0 && children}
          <button type="button" className="ka-pill is-ghost is-sm" onClick={z.zakoncz}>
            {U.zakoncz}
          </button>
        </div>
      )}
    </>
  );
}

/** Kratka przy wierszu; kliknąć można cały wiersz. */
const Kratka = ({ tak }: { tak: boolean }) => (
  <span className={`kf-kratka${tak ? ' is-on' : ''}`} aria-hidden>
    {tak && <Check size={13} />}
  </span>
);

export function PlikiWidok({ filtr, pliki, onPlik, onBlad, onUsun, onZachowaj, onPrzenies, onPdf }: { onPrzenies?: (klucze: string[], folder: string, zFolderu?: string) => void; onPdf?: (klucz: string) => void; filtr: FiltrPlikow; pliki: PlikBiblioteki[]; onPlik: (p: PlikBiblioteki) => void; onBlad?: (tekst: string) => void; onUsun?: (klucze: string[]) => void; onZachowaj?: (klucze: string[], tak: boolean) => void }) {
  const [q, setQ] = useState('');
  const dajPlik = useContext(Kontekst)?.dajPlik;
  const lista = pliki.filter((p) => pasuje(p, filtr) && pasujeDo(`${p.nazwa} ${p.skad} ${p.folder ?? ''}`, q));
  const zKluczem = lista.flatMap((p) => (p.klucz ? [p.klucz] : []));
  const z = useZaznaczanie(zKluczem);
  // „Zachowaj” bierze tylko pliki jeszcze niezachowane, żeby „Cofnij” nie ruszyło tych, które już były zachowane.
  const doZachowania = z.zaznaczone.filter((k) => !lista.find((p) => p.klucz === k)?.zachowany);
  // „Przenieś do folderu”: dla zaznaczonych albo dla jednego z menu. „Zmień nazwę” i „Rozwiąż” biorą cały folder, nie tylko to, co widać po szukaniu.
  const folder = folderFiltra(filtr);
  const [przenoszone, setPrzenoszone] = useState<{ klucze: string[]; nazwa?: boolean } | null>(null);
  const caly = pliki.flatMap((p) => (folder && p.folder === folder && p.klucz ? [p.klucz] : []));
  const wybrane = przenoszone ? pliki.filter((p) => p.klucz && przenoszone.klucze.includes(p.klucz)) : [];
  return (
    <UstStrona tytul={folder || FILTRY.find((f) => f.id === filtr)!.nazwa} opis={folder ? T.pliki.foldery.opis : onZachowaj ? `${T.pliki.opis} ${T.pliki.zachowywanie.opis}` : T.pliki.opis}>
      <PasekPlikow q={q} setQ={setQ} z={onUsun ? z : undefined} ile={zKluczem.length} obok={folder && onPrzenies && (
        <>
          <button type="button" className="ka-pill is-ghost" onClick={() => setPrzenoszone({ klucze: caly, nazwa: true })}>
            {T.pliki.foldery.zmienNazwe}
          </button>
          <button type="button" className="ka-pill is-ghost kf-rozwiaz" title={T.pliki.foldery.rozwiazOpis} onClick={() => onPrzenies(caly, '', folder)}>
            {T.pliki.foldery.rozwiaz}
          </button>
        </>
      )}>
        {dajPlik && (
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => lista.forEach((p) => p.klucz && z.zaznaczone.includes(p.klucz) && dajPlik({ klucz: p.klucz, nazwa: p.nazwa, rozmiar: p.rozmiar }))}>
            <ArrowUp size={16} /> {T.pliki.dajKamilowi}
          </button>
        )}
        {onPrzenies && (
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setPrzenoszone({ klucze: z.zaznaczone })}>
            <Folder size={16} /> {T.pliki.foldery.doFolderu}
          </button>
        )}
        {onZachowaj && (
          <button
            type="button"
            className="ka-pill is-ghost is-sm"
            onClick={() => {
              onZachowaj(doZachowania.length ? doZachowania : z.zaznaczone, doZachowania.length > 0);
              z.zakoncz();
            }}
          >
            {doZachowania.length ? T.pliki.zachowywanie.zachowaj : T.pliki.zachowywanie.nieZachowuj}
          </button>
        )}
        <button
          type="button"
          className="ka-pill is-ghost is-sm"
          onClick={() => {
            onUsun?.(z.zaznaczone);
            z.zakoncz();
          }}
        >
          <Trash size={16} /> {U.usun}
        </button>
      </PasekPlikow>
      <ul className="kf-list">
        {lista.map((p, i) => (
          <li key={p.klucz ?? `${p.zlecenie ?? 'x'}-${p.nazwa}-${i}`} className={p.klucz ? 'kf-item' : undefined}>
            <button
              type="button"
              className={`kf-row${z.wlaczone && p.klucz ? ' is-wybor' : ''}`}
              {...(z.wlaczone && p.klucz ? { role: 'checkbox', 'aria-checked': z.zaznaczone.includes(p.klucz) } : {})}
              onClick={(e) => (z.wlaczone && p.klucz ? z.kliknij(e, zKluczem.indexOf(p.klucz)) : onPlik(p))}
            >
              {z.wlaczone && p.klucz && <Kratka tak={z.zaznaczone.includes(p.klucz)} />}
              <Miniatura p={pilotAktywny() ? { nazwa: p.nazwa } : p} className="kf-mini" zamiast={<IkonaRodzaju nazwa={p.nazwa} />} />
              <span className="kf-name">
                <b>{p.nazwa}</b>
                <small>{[p.znika !== undefined && U.zniknie(p.znika), p.zachowany && T.pliki.zachowywanie.zachowany, !folder && p.folder, p.skad].filter(Boolean).join(' · ')}</small>
              </span>
              <span className="kf-meta">{p.od === 'kamil' ? T.pliki.odKamila : T.pliki.odCiebie}</span>
              <span className="kf-meta">{p.kiedy}</span>
              <span className="kf-meta is-num">{rozmiar(p.rozmiar)}</span>
            </button>
            {p.klucz && pilotAktywny() && (
              <span className="kf-akcje">
                <AkcjePlikuZKomputera klucz={p.klucz} nazwa={p.nazwa} onBlad={onBlad} />
              </span>
            )}
            {p.klucz && !pilotAktywny() && !z.wlaczone && (
              <span className="kf-akcje">
                {onZachowaj && p.znika !== undefined && (
                  <button type="button" className="ka-pill is-ghost is-sm" aria-label={T.pliki.zachowywanie.zachowajPlik(p.nazwa)} onClick={() => onZachowaj([p.klucz!], true)}>
                    {T.pliki.zachowywanie.zachowaj}
                  </button>
                )}
                {dajPlik && (
                  <button
                    type="button"
                    className="kf-akcja"
                    aria-label={T.pliki.dajPlik(p.nazwa)}
                    title={T.pliki.dajKamilowi}
                    onClick={() => dajPlik({ klucz: p.klucz!, nazwa: p.nazwa, rozmiar: p.rozmiar })}
                  >
                    <ArrowUp size={17} />
                  </button>
                )}
                <a className="kf-akcja" href={apiAi.adresPobrania(p.klucz)} download={p.nazwa} aria-label={T.pliki.pobierzPlik(p.nazwa)} title={T.pliki.pobierz}>
                  <DownloadSimple size={17} />
                </a>
                <button
                  type="button"
                  className="kf-akcja"
                  aria-label={T.pliki.pokazPlikWFolderze(p.nazwa)}
                  title={T.pliki.pokazWFolderze}
                  onClick={() => void apiAi.pokazPlik(p.klucz!).catch((e: unknown) => onBlad?.(trescBledu(e)))}
                >
                  <FolderOpen size={17} />
                </button>
                {onUsun && (
                  <button type="button" className="kf-akcja" aria-label={U.usunPlik(p.nazwa)} title={U.usun} onClick={() => onUsun([p.klucz!])}>
                    <Trash size={17} />
                  </button>
                )}
                <MenuElementu
                  etykieta={T.aplikacja.menuZlecenia.wiecej(p.nazwa)}
                  obszar=".kf-item"
                  klasa="ka-wiecej"
                  pozycje={() =>
                    zIkonami(
                      menuPliku(p, {
                        otworz: () => onPlik(p),
                        pokaz: () => void apiAi.pokazPlik(p.klucz!).catch((e: unknown) => onBlad?.(trescBledu(e))),
                        daj: dajPlik && ((zdanie) => dajPlik({ klucz: p.klucz!, nazwa: p.nazwa, rozmiar: p.rozmiar }, zdanie)),
                        pdf: onPdf && (() => onPdf(p.klucz!)),
                        pobierz: () => pobierz(apiAi.adresPobrania(p.klucz!), p.nazwa),
                        folder: onPrzenies && (() => setPrzenoszone({ klucze: [p.klucz!] })),
                        zachowaj: onZachowaj && ((tak) => onZachowaj([p.klucz!], tak)),
                        usun: onUsun && (() => onUsun([p.klucz!])),
                      }),
                    )
                  }
                />
              </span>
            )}
          </li>
        ))}
      </ul>
      {lista.length === 0 && <p className="ka-none">{q.trim() ? T.pliki.nicNiePasuje(q.trim()) : pliki.length ? filtr === 'znikna' ? T.pliki.zachowywanie.nicNieZniknie : T.pliki.brakRodzaju : PUSTE_PLIKI}</p>}
      {przenoszone && onPrzenies && wybrane.length > 0 && (
        <OknoFolderu
          co={przenoszone.nazwa ? folder : wybrane.length > 1 ? T.pliki.foldery.ile(wybrane.length) : wybrane[0].nazwa}
          foldery={folderyPlikow(pliki, LOKALIZACJA)}
          teraz={wybrane.every((p) => p.folder === wybrane[0].folder) ? wybrane[0].folder ?? '' : ''}
          zmienNazwe={przenoszone.nazwa}
          onWybierz={(f) => {
            onPrzenies(przenoszone.klucze, f, przenoszone.nazwa ? folder : undefined);
            z.zakoncz();
          }}
          onClose={() => setPrzenoszone(null)}
        />
      )}
    </UstStrona>
  );
}

/** „Ostatnio usunięte”: przywrócenie jednym kliknięciem, na zawsze dopiero po potwierdzeniu. */
export function UsunieteWidok({ pliki, onPrzywroc, onNaZawsze }: { pliki: UsunietyPlik[]; onPrzywroc: (id: string[]) => void; onNaZawsze: (id: string[]) => void }) {
  const [q, setQ] = useState('');
  const lista = pliki.filter((p) => pasujeDo(p.nazwa, q));
  const ids = lista.map((p) => p.id);
  const z = useZaznaczanie(ids);
  const naZawsze = (id: string[], napis: string) => (
    <UsunNaZawsze
      key={id.length}
      co=""
      naZawsze={napis}
      tak={U.pewny(id.length)}
      onUsun={() => {
        onNaZawsze(id);
        z.zakoncz();
      }}
    />
  );
  return (
    <UstStrona tytul={F.usuniete} opis={U.opis}>
      <PasekPlikow q={q} setQ={setQ} z={z} ile={lista.length} obok={!q.trim() && lista.length > 0 && naZawsze(ids, U.wszystkieNaZawsze)}>
        <button
          type="button"
          className="ka-pill is-ghost is-sm"
          onClick={() => {
            onPrzywroc(z.zaznaczone);
            z.zakoncz();
          }}
        >
          <Przywroc size={16} /> {U.przywroc}
        </button>
        {naZawsze(z.zaznaczone, U.naZawsze)}
      </PasekPlikow>
      <ul className="kf-list">
        {lista.map((p, i) => {
          const tak = z.zaznaczone.includes(p.id);
          const srodek = (
            <>
              {z.wlaczone && <Kratka tak={tak} />}
              <IkonaRodzaju nazwa={p.nazwa} />
              <span className="kf-name">
                <b>{p.nazwa}</b>
                <small>
                  {U.usuniete(kiedy(p.usunieto))} · {U.zniknie(dniDo(p.zniknie))}
                </small>
              </span>
              <span className="kf-meta is-num">{rozmiar(p.rozmiar)}</span>
            </>
          );
          return (
            <li key={p.id} className="kf-item">
              {z.wlaczone ? (
                <button type="button" className="kf-row is-usuniety is-wybor" role="checkbox" aria-checked={tak} onClick={(e) => z.kliknij(e, i)}>
                  {srodek}
                </button>
              ) : (
                <div className="kf-row is-usuniety">{srodek}</div>
              )}
              {!z.wlaczone && (
                <button type="button" className="ka-pill is-ghost is-sm" aria-label={U.przywrocPlik(p.nazwa)} onClick={() => onPrzywroc([p.id])}>
                  <Przywroc size={16} /> {U.przywroc}
                </button>
              )}
            </li>
          );
        })}
      </ul>
      {lista.length === 0 && <p className="ka-none">{q.trim() ? T.pliki.nicNiePasuje(q.trim()) : U.pusto}</p>}
    </UstStrona>
  );
}
