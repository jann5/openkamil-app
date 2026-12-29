/* Zgody: karta szkicu do zatwierdzenia i lista zgód stałych (app/Zgoda.tsx, app/Zgody.tsx). */
export const zgody = {
  /** Odznaka na karcie szkicu po decyzji. */
  odznaki: { zatwierdzony: 'Wykonuję', wykonany: 'Zrobione', odrzucony: 'Odrzucone', blad: 'Nie udało się', zastapiony: 'Zastąpiona nowszą', wygasl: 'Wygasło' },
  /** Kartę zdjęto bez kliknięcia: na prośbę osoby w wiadomości albo z usuniętym stałym zadaniem. */
  wycofane: 'Wycofane',
  juzRozstrzygniety: 'Ten szkic jest już rozstrzygnięty. Nic się nie wykonało.',
  /** Podpis pod tytułem karty: bez numeru szkicu (numer to sprawa serwera, nie człowieka). */
  szkic: 'Szkic',
  doPoprawy: 'Do poprawy',
  co: 'Co',
  komu: 'Komu',
  gdzie: 'Gdzie',
  uwagaPole: 'Napisz, co zmienić. Kamil przygotuje nowy szkic, a ten odrzuci.',
  uwagaEtykieta: 'Co poprawić w szkicu',
  popraw: 'Popraw',
  odrzuc: 'Odrzuć',
  zatwierdz: 'Zatwierdź',
  /** Przycisk obok zdania o tym, czego brakuje: prowadzi na ekran ustawień o tej nazwie. */
  otworz: (ekran: string) => `Otwórz: ${ekran}`,
  zrobione: 'Zrobione.',
  nieWykonano: 'Zatwierdzone, ale wykonanie się nie udało.',
  wykonuje: 'Zatwierdzone, wykonuję.',
  nowySzkic: 'Nic nie zrobiłem. Przygotowuję nowy szkic według Twojej uwagi.',
  nicNieZrobilem: 'Nic nie zrobiłem.',
  zastapiona: 'Nic nie zrobiłem. Aktualna wersja jest na nowszej karcie.',
  wygasla: 'Zgoda wygasła. Nic nie zrobiłem. Napisz „przygotuj jeszcze raz”.',
  bezTego: 'Robię dalej bez tego.',
  czekaNaZgode: 'Czeka na Twoją zgodę',
  /** Mała linijka na ekranie głównym: otwiera rozmowę, w której stoi karta. */
  czekaNaDecyzje: (n: number) => {
    const kilka = n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14);
    return `${n} ${n === 1 ? 'rzecz czeka' : kilka ? 'rzeczy czekają' : 'rzeczy czeka'} na Twoją decyzję`;
  },
  /** Skąd się wzięła zgoda stała. */
  zrodla: { slowa: 'z wiadomości', przycisk: 'po kliknięciu karty', rutyna: 'przy zapisaniu stałego zadania', pamiec: 'z dawnego wpisu w pamięci' },
  twoja: 'Twoja',
  opisZgody: (kto: string, skad: string, kiedy: string) => `${kto}, ${skad} ${kiedy}`,
  waznaDo: (kiedy: string) => `ważna do ${kiedy}`,
  cofnieta: (kiedy: string) => `cofnięta ${kiedy}`,
  tylkoWAplikacji: 'Zgody Kamila zobaczysz w aplikacji OpenKamil na komputerze.',
  nieWczytano: 'Nie udało się wczytać zgód.',
  cofnietoToast: 'Zgoda cofnięta. Od teraz Kamil znowu zapyta.',
  dalejWyjdzieTytul: 'To i tak wyjdzie o swojej porze',
  dalejWyjdzie: (ile: number): string =>
    ile === 1
      ? 'Ta wiadomość jest zaplanowana wcześniej i dalej wyjdzie sama. Ma zostać? Jeśli nie, usuń ją w zakładce Zaplanowane.'
      : 'Te wiadomości są zaplanowane wcześniej i dalej wyjdą same. Mają zostać? Jeśli nie, usuń je w zakładce Zaplanowane.',
  nieCofnieto: 'Nie udało się cofnąć zgody.',
  swoboda: {
    tytul: 'Ile swobody ma Kamil',
    opis: 'Domyślnie Kamil pyta kartą „Zatwierdź” przed każdą wysyłką. Tu pozwalasz mu wysyłać samemu. Zmianę cofniesz tym samym przyciskiem, a w liście niżej widać ją jako zgodę stałą.',
    mail: { nazwa: 'Maile', opis: 'Kamil wysyła maile z Twoich skrzynek do każdego, bez karty.' },
    wiadomosci: { nazwa: 'Wiadomości prywatne', opis: 'Prywatne wiadomości w Slacku, Teams, Telegramie i Discordzie do każdego, bez karty.' },
    wpisy: { nazwa: 'Wpisy na kanałach', opis: 'Wpisy na kanałach Slacka i Teams, w grupach Telegrama i na serwerach Discorda, bez karty.' },
    pytaj: 'Pytaj',
    sam: 'Bez pytania',
    zawszePyta: 'Usuwanie i płatności zawsze czekają na Twoje „Zatwierdź”. Oferta, umowa, zobowiązanie pieniężne albo dane osobowe w treści też dostają kartę, nawet gdy wysyłanie jest bez pytania.',
    zmianaNaKomputerze: 'Zmienisz to w aplikacji OpenKamil na komputerze.',
    zapisano: 'Zapisano. Kamil działa według nowych ustawień od razu.',
    nieZapisano: 'Nie udało się zapisać. Spróbuj jeszcze raz.',
  },
  stale: 'Zgody stałe',
  staleOpis:
    'To Kamil robi bez pytania. Płatności i usuwanie zawsze czekają na Twoje „Zatwierdź”. Nowy odbiorca albo oferta, umowa czy zobowiązanie pieniężne w treści też dostaje kartę.',
  tylkoAktywne: 'Tylko aktywne',
  pokazCofniete: 'Pokaż cofnięte',
  oWszystkoPyta: 'Kamil o wszystko pyta. Zgodę stałą dasz w wiadomości, np. „wysyłaj raport na #sprzedaz bez pytania”.',
  nazwaZgody: (opis: string, id: number) => `${opis} (nr ${id < 0 ? `d${-id}` : id})`,
  zCytatem: (opis: string, cytat: string) => `${opis} · „${cytat}”`,
  cofnij: 'Cofnij',
  bezPytania: 'Co poszło bez pytania',
  /** Karta zadania, które Kamil robi sam (app/ZadanieSamo.tsx). */
  zadanie: {
    robiSam: 'Kamil robi to sam',
    zatrzymane: 'Zatrzymane',
    zmienione: 'Zmienione, aktualna wersja jest niżej',
    zrobione: (n: number) => `Zrobione do tej pory: ${n}.`,
    zmien: 'Zmień',
    zatrzymaj: 'Zatrzymaj',
    coZmienic: 'Co ma być inaczej? Na przykład „tylko do piątku” albo „najwyżej 20 dziennie”.',
    coZmienicEtykieta: 'Co zmienić w zadaniu',
    jakRuszyc: 'Kamil już tego nie robi. Żeby ruszył znowu, napisz mu to w tej rozmowie.',
    nieUdaloSie: 'To zadanie jest już zatrzymane.',
  },
  ostatnie30: 'Ostatnie 30 dni.',
  nicW30: 'W ostatnich 30 dniach nic.',
  dlaCiebie: 'dla Ciebie',
  dla: (osoba: string) => `dla: ${osoba}`,
};
