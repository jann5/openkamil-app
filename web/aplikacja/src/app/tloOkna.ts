/*
 * Tło pod aplikacją: widać je przez chwilę w nowym kawałku okna, gdy okno rośnie szybciej, niż strona się rysuje.
 * Musi być takie jak brzeg aplikacji (--k-rail w app.css), inaczej przy powiększaniu migają paski w innym kolorze.
 */
export const TLO_JASNE = '#f3f3f3';
export const TLO_CIEMNE = '#0f0f0f';

export const tloAplikacji = (ciemny: boolean) => (ciemny ? TLO_CIEMNE : TLO_JASNE);

/**
 * Aplikacja na komputer maluje tym samym kolorem samo okno i następny ekran startu (desktop/tlo-okna.js). `jakSystem`: motyw
 * idzie za systemem, więc start sam sprawdzi, czy jest teraz ciemno. W przeglądarce nic nie robi.
 */
export const powiedzOknu = (kolor: string, jakSystem: boolean) =>
  (globalThis as unknown as { openkamil?: { tloOkna?: (k: string, jakSystem: boolean) => void } }).openkamil?.tloOkna?.(kolor, jakSystem);
