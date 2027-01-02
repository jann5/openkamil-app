// Co aplikacja daje stronie w oknie: „pokaż okno na wierzchu” (np. po zalogowaniu w przeglądarce), przycisk „Aktualizuj”,
// „pokaż przeglądarkę Kamila”, „Co nowego” po aktualizacji i „Hasła Kamila” (sejf: hasła widzi tylko aplikacja).
'use strict';

const { contextBridge, ipcRenderer } = require('electron');

/** Nasłuch na prośbę z aplikacji; zwraca funkcję, która go wyłącza. */
const na = (kanal, f) => {
  const h = (_e, dane) => f(dane);
  ipcRenderer.on(kanal, h);
  return () => ipcRenderer.removeListener(kanal, h);
};

contextBridge.exposeInMainWorld('openkamil', {
  naWierzch: () => ipcRenderer.send('na-wierzch'),
  /** Powiadomienie systemowe (przypomnienie, gotowy wynik); kliknięcie pokazuje okno i, gdy podano, tę rozmowę. */
  powiadom: (tytul, tekst, zlecenie) => ipcRenderer.send('powiadom', { tytul, tekst, zlecenie }),
  /** Ile rzeczy czeka na człowieka: liczba na ikonie w Docku i w menu ikony na pasku. */
  czeka: (ile) => ipcRenderer.send('czeka-na-ciebie', ile),
  naZlecenie: (f) => na('zlecenie-otworz', f),
  /** Strona ustawień z linku openkamil://ekran?strona=… */
  naEkran: (f) => na('ekran-pokaz', f),
  /** Pliki upuszczone na ikonę aplikacji albo otwarte przez „Otwórz w programie”: znak, że są, i odbiór ich treści. */
  plikiZZewnatrz: {
    naNowe: (f) => na('pliki-z-zewnatrz', f),
    odbierz: (limit) => ipcRenderer.invoke('pliki-z-zewnatrz-odbierz', limit),
  },
  /** „Kawałek ekranu”: człowiek zaznacza coś na ekranie, a obraz przychodzi jak plik z zewnątrz. Na Macu na razie za przełącznikiem. */
  ...(process.platform === 'win32' || (process.platform === 'darwin' && process.env?.OPENKAMIL_KAWALEK_EKRANU === '1') ? { kawalekEkranu: () => ipcRenderer.send('kawalek-ekranu') } : {}),
  /** „Znajdź…” z menu Edycja. */
  naZnajdz: (f) => na('znajdz', f),
  /** Ekran aplikacji jest gotowy na prośby (np. „pokaż Hasła” z przeglądarki Kamila albo z linku od Kamila). */
  ekranGotowy: () => ipcRenderer.send('ekran-gotowy'),
  /** Zaproszenie do zespołu, z którym strona otworzyła aplikację: ekran odbiera je raz. */
  zaproszenie: {
    odbierz: () => ipcRenderer.invoke('zaproszenie-odbierz'),
    na: (f) => na('zaproszenie', f),
  },
  /** Przycisk „Połącz z tym komputerem” z Teams: ekran odbiera link raz i pyta, z kim łączyć. */
  teamsLink: {
    odbierz: () => ipcRenderer.invoke('teams-link-odbierz'),
    na: (f) => na('teams-link', f),
  },
  /** „Napraw” kliknięte w komunikatorze: co człowiek ma teraz połączyć. */
  naNapraw: (f) => na('napraw-pokaz', f),
  /** Kolor brzegu aplikacji (zależy od motywu): takim samym maluje się okno pod stroną. */
  tloOkna: (kolor, jakSystem) => ipcRenderer.send('tlo-okna', kolor, jakSystem),
  uruchomPonownie: () => ipcRenderer.send('uruchom-ponownie'),
  przegladarka: {
    pokaz: () => ipcRenderer.send('przegladarka-pokaz'),
    jest: () => ipcRenderer.invoke('przegladarka-jest'),
    /** Po „Usuń moje dane”: czyści profil przeglądarki Kamila; zwraca { wyczyszczone, nie_udalo_sie }. */
    wyczysc: () => ipcRenderer.invoke('przegladarka-wyczysc'),
  },
  /** Kamil pracuje na innym komputerze: człowiek loguje się na stronie tutaj, a okno przekazuje sam szyfrogram. */
  zalogujTutaj: {
    otworz: (strona) => ipcRenderer.invoke('zaloguj-tutaj-otworz', strona),
    paczka: (id, klucz) => ipcRenderer.invoke('zaloguj-tutaj-paczka', id, klucz),
    wynik: (id, w) => ipcRenderer.send('zaloguj-tutaj-wynik', id, w),
    pokaz: (id) => ipcRenderer.send('zaloguj-tutaj-pokaz', id),
    zamknij: (id) => ipcRenderer.send('zaloguj-tutaj-zamknij', id),
    na: (f) => na('zaloguj-tutaj', f),
  },
  nowosci: {
    stan: () => ipcRenderer.invoke('nowosci-stan'),
    przeczytane: () => ipcRenderer.send('nowosci-przeczytane'),
    naPokaz: (f) => na('nowosci-pokaz', f),
  },
  sejf: {
    stan: () => ipcRenderer.invoke('sejf-stan'),
    // dane: { strona, login, haslo, klucz2fa?, notatki? }; stary zapis (strona, login, haslo) też działa.
    dodaj: (dane, login, haslo) => ipcRenderer.invoke('sejf-dodaj', typeof dane === 'object' && dane ? dane : { strona: dane, login, haslo }),
    zmien: (id, dane) => ipcRenderer.invoke('sejf-zmien', id, dane),
    usun: (id) => ipcRenderer.invoke('sejf-usun', id),
    usunNieczytelne: (wszystkie) => ipcRenderer.invoke('sejf-usun-nieczytelne', wszystkie === true),
    importuj: (tekst) => ipcRenderer.invoke('sejf-importuj', tekst),
    notatki: (id) => ipcRenderer.invoke('sejf-notatki', id),
    naPokaz: (f) => na('sejf-pokaz', f),
  },
  wspolne: {
    /** Okno systemowe „wybierz folder” do puli udostępnionych zespołowi; zwraca ścieżkę albo null. */
    wybierzFolder: () => ipcRenderer.invoke('wspolne-wybierz-folder'),
  },
  wiedza: {
    /** Okno systemowe „wybierz plik” z bazą SQLite; zwraca ścieżkę albo null. */
    wybierzPlikBazy: () => ipcRenderer.invoke('wiedza-wybierz-plik-bazy'),
    /** Okno systemowe „wybierz folder” z sejfem Obsidian; zwraca ścieżkę albo null. */
    wybierzFolderObsidian: () => ipcRenderer.invoke('wiedza-wybierz-folder-obsidian'),
  },
  /** Ustawienia systemu na Macu: zgoda na mikrofon albo wybór mikrofonu. Gdzie indziej przycisku nie ma. */
  mikrofon: process.platform === 'darwin' ? { ustawienia: (co) => ipcRenderer.send('mikrofon-ustawienia', co) } : undefined,
  /** „Ten Mac pracuje całą dobę”: stan i przełącznik; ustawienia systemu tylko otwieramy. Gdzie indziej go nie ma. */
  calaDobe:
    process.platform === 'darwin'
      ? {
          stan: () => ipcRenderer.invoke('cala-dobe-stan'),
          ustaw: (wl) => ipcRenderer.invoke('cala-dobe-ustaw', wl === true),
          ustawienia: (co) => ipcRenderer.send('cala-dobe-ustawienia', co),
        }
      : undefined,
  /** Dostęp Kamila do tego Maca (zgody-maca.js): stan zgód i przejście przez brakujące; bez listy wszystkie naraz. */
  zgodyMaca:
    process.platform === 'darwin'
      ? {
          stan: () => ipcRenderer.invoke('zgody-maca-stan'),
          zalatw: (lista) => ipcRenderer.invoke('zgody-maca-zalatw', lista),
          /** Włączona zgoda, która nie działa: aplikacja pyta i dodaje ją na listę od nowa. */
          napraw: (id) => ipcRenderer.invoke('zgody-maca-napraw', id),
          naZmiane: (f) => na('zgody-maca', f),
        }
      : undefined,
  rutyny: {
    /** Okno systemowe „wybierz plik albo folder” do obserwowania; zwraca ścieżkę albo null. */
    wybierzPlik: () => ipcRenderer.invoke('rutyny-wybierz-plik'),
  },
  jezyk: {
    /** Język wybrany w oknie (pl albo en): menu na pasku i menu ikony mówią tym samym językiem. */
    ustaw: (j) => ipcRenderer.send('jezyk', j),
  },
  aktualizacja: {
    stan: () => ipcRenderer.invoke('aktualizacja-stan'),
    sprawdz: () => ipcRenderer.invoke('aktualizacja-sprawdz'),
    aktualizuj: () => ipcRenderer.invoke('aktualizuj'),
    naZmiane: (f) => na('aktualizacja', f),
  },
  // Windows: te same przyciski do ustawień mikrofonu co na Macu, prowadzą do Ustawień Windowsa.
  ...(process.platform === 'win32' ? { mikrofon: { ustawienia: (co) => ipcRenderer.send('mikrofon-ustawienia', co) } } : {}),
});
