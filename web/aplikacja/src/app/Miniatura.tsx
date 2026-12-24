/*
 * Obrazek zamiast ikony: w polu wpisu, przy wysłanej wiadomości i pod odpowiedzią Kamila od razu widać, co to za zdjęcie.
 * Plik jeszcze niewysłany bierzemy z pamięci okna, wysłany i zrobiony przez Kamila z serwera (ten sam obraz co w podglądzie).
 * Gdy obrazka nie da się pokazać, zostaje to, co podano jako `zamiast` (zwykle ikona rodzaju pliku).
 */
import { useEffect, useState, type ReactNode } from 'react';
import { apiAi } from '../onboarding/apiAi';
import { toObraz } from './plikiZlecenia';

type Zrodlo = { nazwa: string; plik?: File; klucz?: string };

export function Miniatura({ p, className, zamiast }: { p: Zrodlo; className: string; zamiast: ReactNode }) {
  const [adres, setAdres] = useState<string | null>(null);
  const [zepsuty, setZepsuty] = useState(false);
  const obraz = toObraz(p.nazwa);
  useEffect(() => {
    setZepsuty(false);
    if (!obraz) return;
    if (!p.plik) {
      setAdres(p.klucz ? apiAi.adresStrony(p.klucz, 1) : null);
      return;
    }
    const url = URL.createObjectURL(p.plik);
    setAdres(url);
    return () => URL.revokeObjectURL(url);
  }, [obraz, p.plik, p.klucz]);
  if (!obraz || !adres || zepsuty) return zamiast;
  return <img className={className} src={adres} alt="" loading="lazy" decoding="async" onError={() => setZepsuty(true)} />;
}
