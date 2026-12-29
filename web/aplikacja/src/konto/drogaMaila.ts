/* Wejście samym mailem na stronie w internecie. Włącza je dopiero budowa strony z VITE_KONTO=1, razem z kontem. */
import { wOknie } from '../onboarding/apiAi';
import { pilotAktywny } from '../onboarding/telefon';

export const WEJSCIE_MAILEM = import.meta.env.VITE_KONTO === '1';
export const ADRES_WEJSCIA_MAILEM = '?wejscie=mail';
/** Połączona przeglądarka ma już Kamila, więc od razu pokazuje rozmowy. */
export const wejscieMailemTutaj = () => WEJSCIE_MAILEM && !wOknie() && !pilotAktywny() && new URLSearchParams(location.search).get('wejscie') === 'mail';
/** Do rozmów z Kamilem albo na zwykły start strony, bez śladu po tej drodze w historii. */
export const naStart = () => location.replace(location.pathname);
