/* „Zapisz jako” pod odpowiedzią Kamila: Word, PDF, a przy tabeli także Excel. Plik robi serwer (odpowiedz_plik.py), bez pytania modelu. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { T } from '../i18n';
import { apiAi, type PlikNaDysku, type RodzajPlikuOdpowiedzi } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { CircleNotch, FilePdf, FileText, FileXls, W_dol } from '../ui/ikony';
import { maTabele } from '../ui/maTabele';
import { MenuPoz, useZamykanie } from './czesci';

const WYSOKOSC_MENU = 260; // z zapasem na pole rozmowy, które leży pod odpowiedzią

export function ZapiszOdpowiedz({ zlecenie, tytul, tekst, onPlik }: { zlecenie: string; tytul: string; tekst: string; onPlik: (p: PlikNaDysku) => void }) {
  const [menu, setMenu] = useState<'' | 'is-up' | 'is-down'>('');
  const [stan, setStan] = useState<{ zapisuje?: boolean; blad?: string; gotowe?: boolean }>({});
  const wToku = useRef(false); // dwa szybkie kliknięcia to jeden zapis
  const przycisk = useRef<HTMLButtonElement>(null);
  const ref = useZamykanie<HTMLSpanElement>(!!menu, useCallback(() => setMenu(''), []));
  const tabela = useMemo(() => maTabele(tekst), [tekst]);
  useEffect(() => {
    if (menu) ref.current?.querySelector<HTMLElement>('[role=menuitem]')?.focus();
  }, [menu, ref]);
  useEffect(() => {
    if (!stan.gotowe) return;
    const t = window.setTimeout(() => setStan({}), 4000);
    return () => window.clearTimeout(t);
  }, [stan]);

  const zapisz = (rodzaj: RodzajPlikuOdpowiedzi) => {
    if (wToku.current) return;
    wToku.current = true;
    setMenu('');
    przycisk.current?.focus();
    setStan({ zapisuje: true });
    apiAi
      .odpowiedzDoPliku(zlecenie, { tekst, rodzaj, tytul: tytul.slice(0, 300) })
      .then(
        (p) => {
          onPlik(p);
          setStan({ gotowe: true });
        },
        (e: unknown) => setStan({ blad: trescBledu(e) }),
      )
      .finally(() => (wToku.current = false));
  };
  const strzalki = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') przycisk.current?.focus();
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const pozycje = [...e.currentTarget.querySelectorAll<HTMLElement>('[role=menuitem]')];
    const i = pozycje.indexOf(document.activeElement as HTMLElement) + (e.key === 'ArrowDown' ? 1 : -1);
    pozycje[(i + pozycje.length) % pozycje.length]?.focus();
  };
  return (
    <>
      <span className="ka-zapisz-jako" ref={ref}>
        <button
          ref={przycisk}
          type="button"
          className="ka-pill is-ghost is-sm"
          aria-haspopup="menu"
          aria-expanded={!!menu}
          disabled={stan.zapisuje}
          onClick={(e) => setMenu(menu ? '' : window.innerHeight - e.currentTarget.getBoundingClientRect().bottom < WYSOKOSC_MENU ? 'is-up' : 'is-down')}
        >
          {stan.zapisuje ? T.wspolne.zapisuje : T.ui.zapiszJako.przycisk}
          {stan.zapisuje ? <CircleNotch size={14} className="ka-spin" /> : <W_dol size={14} />}
        </button>
        {menu && (
          <div className={`km ${menu}`} role="menu" aria-label={T.ui.zapiszJako.przycisk} onKeyDown={strzalki}>
            <MenuPoz ikona={<FileText size={18} />} nazwa={T.ui.zapiszJako.word} onClick={() => zapisz('docx')} />
            <MenuPoz ikona={<FilePdf size={18} />} nazwa="PDF" onClick={() => zapisz('pdf')} />
            {tabela && <MenuPoz ikona={<FileXls size={18} />} nazwa={T.ui.zapiszJako.excel} onClick={() => zapisz('xlsx')} />}
          </div>
        )}
      </span>
      {stan.gotowe && <span role="status">{T.ui.zapiszJako.gotowe}</span>}
      {stan.blad && <span role="alert">{stan.blad}</span>}
    </>
  );
}
