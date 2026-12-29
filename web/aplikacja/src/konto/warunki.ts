/* Zdanie o warunkach konta pod „Wyślij kod”. Tekst i adresy są tylko w słownikach (kontoKamila.mail.warunki), linki jako [napis](adres). */
export type Kawalek = { tekst: string; adres?: string };

export function kawalki(zdanie: string): Kawalek[] {
  return zdanie
    .split(/(\[[^\]]+\]\([^)]+\))/)
    .filter(Boolean)
    .map((k) => {
      const l = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(k);
      return l ? { tekst: l[1], adres: l[2] } : { tekst: k };
    });
}
