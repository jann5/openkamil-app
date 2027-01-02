/** Czy Kamil może się ruszać. Na słabym komputerze i przy wyłączonych animacjach stoi. Czego przeglądarka nie podaje, tego nie zgadujemy. */
export function wolnoSieRuszac(k: { bezRuchu: boolean; ukryte: boolean; pamiecGb?: number; rdzenie?: number }): boolean {
  if (k.bezRuchu || k.ukryte) return false;
  return (k.pamiecGb ?? 8) > 4 && (k.rdzenie ?? 8) >= 4;
}
