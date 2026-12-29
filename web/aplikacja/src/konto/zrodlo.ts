/*
 * Skąd ekrany wiedzą o urządzeniach i jak o nich decydują. Okno na komputerze pyta swojego Kamila, a zaufany telefon ten sam
 * komputer szyfrowanym kanałem i podpisuje każdą decyzję. Dla ekranów to jedno i to samo.
 */
import { jezyk, T } from '../i18n';
import { apiAi, BladApi, wAplikacji, wOknie, type DoUsuniecia, type KontoKomputera, type KontoZalozone, type PoUsunieciuKonta, type PoZmianieMaila, type StanUrzadzen, type WynikCyfr, type ZmianaKonta } from '../onboarding/apiAi';
import { bladCzlowieka } from '../onboarding/bledyApi';
import { kontoTutaj, listaUrzadzen, moje, odlaczNaKoncie, odwolajZmiane, potwierdzMail, usunKonto, wczytajKontoOkna, wyloguj, wylogujWszedzie, zapomnijKonto, zdecyduj, zmienMail, type ProsbaNaKomputerze, type UrzadzenieNaKomputerze } from '../onboarding/kontoUrzadzenia';
import type { Decyzja } from '../onboarding/urzadzeniaProtokol';

export type StanLaczenia = {
  /** Mail konta albo null, gdy Kamil działa bez konta. */
  konto: string | null;
  /** Wpis tego telefonu na komputerze; okno go nie ma. */
  ten: string | null;
  /** Niezaufany telefon nie widzi innych urządzeń i o nich nie decyduje. */
  zaufane: boolean;
  urzadzenia: UrzadzenieNaKomputerze[];
  prosby: ProsbaNaKomputerze[];
  /** Ile sekund działa jeszcze kod QR pokazany w oknie; 0: zużyty albo wygasł. */
  kod_s: number;
  /** Tylko okno na komputerze: jego program sam pilnuje konta (laczenie.ts). */
  zmiana?: ZmianaKonta | null;
  usuniecia?: DoUsuniecia[];
  zalozone?: KontoZalozone | null;
};

export interface Zrodlo {
  okno: boolean;
  /** null: nowe łączenie urządzeń jest tu wyłączone. */
  stan(): Promise<StanLaczenia | null>;
  konto(): Promise<KontoKomputera>;
  wpusc(nr: string, cyfry: string): Promise<WynikCyfr>;
  /** null: tej prośby już nie ma, więc nie było czego blokować. */
  toNieJa(nr: string): Promise<{ wylogowane: boolean } | null>;
  wstrzymaj(id: string): Promise<unknown>;
  wznow(id: string): Promise<unknown>;
  zaufaj(id: string, klucz: string): Promise<unknown>;
  odlacz(id: string): Promise<unknown>;
  odlaczNaKoncie(id: string): Promise<unknown>;
  wyloguj(): Promise<unknown>;
  wylogujWszedzie(): Promise<unknown>;
  zmienMail(nowy: string): Promise<unknown>;
  potwierdzMail(kod: string): Promise<PoZmianieMaila>;
  usunKonto(mail?: string): Promise<PoUsunieciuKonta>;
  odwolajZmiane(): Promise<unknown>;
}

const U = apiAi.urzadzenia;
const okno: Zrodlo = {
  okno: true,
  stan: () => U.stan().then((s: StanUrzadzen) => (s.wlaczone ? { konto: s.konto, ten: null, zaufane: true, urzadzenia: s.urzadzenia, prosby: s.prosby, kod_s: s.kod_s, zmiana: s.zmiana, usuniecia: s.usuniecia, zalozone: s.zalozone } : null)),
  konto: U.konto,
  wpusc: U.wpusc,
  toNieJa: (nr) =>
    U.toNieJa(nr).catch((e: unknown) => {
      if (e instanceof BladApi && e.kod === 409) return null;
      throw e;
    }),
  wstrzymaj: U.wstrzymaj,
  wznow: U.wznow,
  zaufaj: U.zaufaj,
  odlacz: U.odlacz,
  odlaczNaKoncie: U.odlaczNaKoncie,
  wyloguj: U.wyloguj,
  wylogujWszedzie: U.wylogujWszedzie,
  zmienMail: (nowy) => U.zmienMail(nowy, jezyk),
  potwierdzMail: (kod) => U.potwierdzMail(kod, jezyk),
  usunKonto: (mail) => U.usunKonto(jezyk, mail),
  odwolajZmiane: U.odwolajZmiane,
};

async function decyzja(co: Decyzja['co'], kogo: string, klucz?: string): Promise<void> {
  const w = (await zdecyduj(co, kogo, klucz ? { klucz } : {})) as { ok?: boolean };
  if (!w.ok) throw bladCzlowieka(T.kontoKamila.ustawienia.nieUdalo);
}

const telefon: Zrodlo = {
  okno: false,
  stan: async () => {
    if (wOknie() && !kontoTutaj()) await wczytajKontoOkna().catch(() => undefined);
    const l = await listaUrzadzen();
    return { konto: kontoTutaj()?.mail ?? null, ten: l.ten, zaufane: l.zaufane, urzadzenia: l.urzadzenia ?? [], prosby: l.prosby ?? [], kod_s: 0 };
  },
  konto: moje,
  wpusc: async (nr, cyfry) => {
    const w = (await zdecyduj('wpusc', nr, { cyfry })) as WynikCyfr;
    if (!w.ok && !['zle_cyfry', 'nie_czeka', 'pelno'].includes(w.kod ?? '')) throw bladCzlowieka(T.kontoKamila.ustawienia.nieUdalo);
    return w;
  },
  toNieJa: async (nr) => {
    const w = (await zdecyduj('odrzuc', nr)) as { ok?: boolean; kod?: string; wylogowane?: boolean };
    if (w.ok) return { wylogowane: w.wylogowane === true };
    if (w.kod === 'nie_czeka') return null;
    throw bladCzlowieka(T.kontoKamila.ustawienia.nieUdalo);
  },
  wstrzymaj: (id) => decyzja('wstrzymaj', id),
  wznow: (id) => decyzja('wznow', id),
  zaufaj: (id, klucz) => decyzja('klucz', id, klucz),
  odlacz: (id) => decyzja('odlacz', id),
  odlaczNaKoncie,
  wyloguj,
  wylogujWszedzie: async () => {
    await wylogujWszedzie();
    zapomnijKonto(); // ta sesja też się skończyła
  },
  zmienMail,
  potwierdzMail,
  usunKonto,
  odwolajZmiane,
};

export const zrodlo: Zrodlo = wAplikacji() ? okno : telefon;
