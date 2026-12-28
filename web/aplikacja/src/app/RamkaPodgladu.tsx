/*
 * Jedna ramka na strony zrobione przez Kamila, bez dostępu do okna OpenKamil, jego danych i kont:
 * - `html`: strona podana jako tekst (np. własny widok panelu). Nie ma adresu ani sieci, dostaje tylko `dane`;
 * - `projekt`: strona albo aplikacja działająca na tym komputerze pod własnym adresem http://<nazwa>.localhost:<port>.
 *   To dla przeglądarki inna strona niż okno, więc może mieć własne ciasteczka i zapisy, a naszych nie widzi.
 *
 * Rozmowa z ramką: my wysyłamy {typ: 'dane', dane} po wczytaniu, po zmianie i na {typ: 'gotowa'};
 * strona może odesłać tylko {typ: 'blad', tekst}.
 */
import { useEffect, useEffectEvent, useMemo, useRef } from 'react';
import { odStrony, zZabezpieczeniem } from './podgladLogika';
import './ramka-podgladu.css';

export type ZrodloPodgladu = { html: string } | { projekt: string };

type Props = {
  zrodlo: ZrodloPodgladu;
  tytul: string;
  /** W pikselach; bez niej ramka wypełnia rodzica. */
  wysokosc?: number;
  dane?: unknown;
  naBlad?: (tekst: string) => void;
  naWczytana?: () => void;
};

const PRAWA_PROJEKTU = 'allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads';

export function RamkaPodgladu({ zrodlo, tytul, wysokosc, dane, naBlad, naWczytana }: Props) {
  const ramka = useRef<HTMLIFrameElement>(null);
  const html = 'html' in zrodlo ? zrodlo.html : null;
  const tresc = useMemo(() => (html === null ? undefined : zZabezpieczeniem(html)), [html]);
  const wyslij = useEffectEvent(() => {
    if (dane !== undefined) ramka.current?.contentWindow?.postMessage({ typ: 'dane', dane }, '*');
  });
  const odbierz = useEffectEvent((e: MessageEvent) => {
    if (!ramka.current || e.source !== ramka.current.contentWindow) return;
    const w = odStrony(e.data);
    if (w?.typ === 'gotowa') wyslij();
    else if (w) naBlad?.(w.tekst);
  });
  useEffect(() => {
    const sluchaj = (e: MessageEvent) => odbierz(e);
    window.addEventListener('message', sluchaj);
    return () => window.removeEventListener('message', sluchaj);
  }, []);
  useEffect(() => wyslij(), [dane]);
  const wspolne = {
    ref: ramka,
    className: 'rp-ramka',
    title: tytul,
    style: wysokosc === undefined ? undefined : { height: wysokosc },
    referrerPolicy: 'no-referrer' as const,
    onLoad: () => {
      wyslij();
      naWczytana?.();
    },
  };
  if ('projekt' in zrodlo) return <iframe {...wspolne} sandbox={PRAWA_PROJEKTU} src={zrodlo.projekt} allow="fullscreen; clipboard-write" />;
  return <iframe {...wspolne} sandbox="allow-scripts" srcDoc={tresc} />;
}
