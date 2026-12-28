/* Wspólne dodatki do menu z menuElementow.ts: ikony, pobieranie z menu i skok do pola na otwieranym ekranie. */
import type { ReactNode } from 'react';
import { ArrowsClockwise, Check, Clock, DownloadSimple, EnvelopeSimple, FilePdf, Folder, FolderOpen, Graj, Historia, Iskry, Kopiuj, Naprawa, NotePencil, Odlacz, Oko, Paperclip, Pauza, PencilSimple, Pin, Piorun, Plus, Dzwonek, Przywroc, Trash, UsersThree } from '../ui/ikony';
import { ID_WIECEJ, type ListaMenu } from './menuLogika';

const S = 16;
const IKONY: Record<string, ReactNode> = {
  otworz: <Oko size={S} />,
  pokaz: <FolderOpen size={S} />,
  podsumuj: <Iskry size={S} />,
  popraw: <PencilSimple size={S} />,
  pdf: <FilePdf size={S} />,
  dolacz: <Paperclip size={S} />,
  wyslij: <EnvelopeSimple size={S} />,
  pobierz: <DownloadSimple size={S} />,
  folder: <Folder size={S} />,
  przypnij: <Pin size={S} />,
  odepnij: <Pin size={S} />,
  wlacz: <Graj size={S} />,
  wylacz: <Pauza size={S} />,
  zachowaj: <Pin size={S} />,
  usun: <Trash size={S} />,
  uruchom: <Graj size={S} />,
  wstrzymaj: <Pauza size={S} />,
  wznow: <Graj size={S} />,
  pora: <Clock size={S} />,
  wyniki: <Piorun size={S} />,
  kopia: <Kopiuj size={S} />,
  widzi: <UsersThree size={S} />,
  historia: <Historia size={S} />,
  przywroc: <Przywroc size={S} />,
  zapomnij: <Trash size={S} />,
  uzyj: <NotePencil size={S} />,
  dodaj: <Plus size={S} />,
  przypomnij: <Dzwonek size={S} />,
  polacz: <Plus size={S} />,
  sprawdz: <Naprawa size={S} />,
  ponownie: <ArrowsClockwise size={S} />,
  domyslne: <Check size={S} />,
  odlacz: <Odlacz size={S} />,
};

export const zIkonami = (lista: ListaMenu): ListaMenu => lista.map((p) => (p && p !== '-' && p.id !== ID_WIECEJ && !p.ikona ? { ...p, ikona: IKONY[p.id] } : p));

/** To samo co odnośnik „Pobierz”: przeglądarka albo aplikacja zapisuje plik po swojemu. */
export function pobierz(adres: string, nazwa = '') {
  const a = document.createElement('a');
  a.href = adres;
  a.download = nazwa;
  document.body.append(a);
  a.click();
  a.remove();
}

/** Po otwarciu ekranu przewija do miejsca z `data-cel` i ustawia tam kursor. Ekran może się jeszcze rysować. */
export function skoczDo(cel: string, prob = 30) {
  requestAnimationFrame(() => {
    const el = document.querySelector<HTMLElement>(`[data-cel="${cel}"]`);
    if (!el) return void (prob > 0 && skoczDo(cel, prob - 1));
    el.scrollIntoView({ block: 'center' });
    el.focus({ preventScroll: true });
    if (el instanceof HTMLInputElement && el.type === 'text') el.select();
  });
}
