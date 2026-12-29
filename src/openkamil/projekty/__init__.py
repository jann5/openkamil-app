"""Projekty Kamila: strony i małe aplikacje, które buduje, uruchamia, sprawdza i pokazuje człowiekowi.

Projekt to zwykły folder `projekty/<nazwa>/` w folderze zespołu, z ustawieniami w `projekt.json`. Zostaje między
zleceniami, więc „zmień kolor” za tydzień pracuje na tych samych plikach.

- `rejestr`: jakie projekty są, ich ustawienia i losowy adres;
- `serwer`: program projektu w piaskownicy komputera Kamila (dziennik, budzenie, zatrzymywanie nieużywanych);
- `bramka`: jedyne wejście z przeglądarki, tylko z tego komputera. Każdy projekt ma osobny adres
  `http://<id>.localhost:<port>/`, więc strona nie sięga do okna OpenKamila, jego ciasteczek ani do innych projektów;
- `wersje`: kopia do prób (`<id>--proba.localhost`), na której Kamil wszystko sprawdza, wersja ludzi z ich wpisami, kopie
  zapasowe i powrót;
- `zapisy`: co ludzie zapisali przez własny program strony (baza SQLite, JSON, CSV, pliki) i czy nowa wersja tego nie gubi;
- `kopiuj`: kopiowanie folderów, od ręki i bez zajmowania miejsca, gdy dysk to umie;
- `dane`: `/api/dane/<zbiór>`, w którym strona bez własnego serwera zapisuje wpisy;
- `dla_innych`: kto otworzy gotową stronę, co działa u wszystkich i przycisk na kanale;
- `oddaj_program`: aplikacja jako plik do uruchomienia na innym komputerze, sprawdzona przed oddaniem;
- `paczka`: gotowe pliki strony dla wersji pod linkiem;
- `kod`: zmiana fragmentu pliku i szukanie po projekcie;
- `narzedzia_projektow`, `narzedzia_wersji`: narzędzia Kamila.
"""
