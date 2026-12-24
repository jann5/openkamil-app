import { bloki, type Blok } from './bloki.ts';

const zTabela = (b: Blok): boolean => (b.typ === 'tabela' ? b.wiersze.length > 0 : b.typ === 'lista' && b.punkty.some((p) => p.some(zTabela)));

/** Czy w odpowiedzi jest tabela z choć jednym wierszem, także w punkcie listy: tylko wtedy jest z czego zrobić arkusz. */
export const maTabele = (tekst: string) => bloki(tekst).some(zTabela);
