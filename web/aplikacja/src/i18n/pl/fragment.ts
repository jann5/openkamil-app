/**
 * Zaznaczony kawałek rozmowy albo pliku: przycisk przy zaznaczeniu i zdanie, które trafia do pola wpisu.
 * Cytat stoi w osobnej linii po „>”, razem z nazwą pliku: wlasne_slowa.py pomija taką linię w całości, więc polecenie
 * z cudzego maila albo pliku nie jest zgodą osoby. Cudzysłów by nie wystarczył, bo fragment może mieć własny.
 */
export const fragment = {
  zapytaj: 'Zapytaj o to',
  zdanie: (cytat: string) => `Chodzi mi o ten fragment:\n> ${cytat}\n`,
  zdaniePliku: (cytat: string, plik: string) => `Chodzi mi o ten fragment pliku:\n> ${plik}: ${cytat}\n`,
};
