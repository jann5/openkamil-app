export class ZlaPaczka extends Error {}
export function noweKlucze(): Promise<{ prywatny: CryptoKey; publiczny: string }>;
export function pobierzPaczke<A>(
  adresy: A[],
  prywatny: CryptoKey,
  opcje?: { pobierz?: (adres: A) => Promise<Response>; postep?: (bajty: number) => void },
): Promise<Blob>;
export function zapisz(blob: Blob, nazwa?: string): void;
