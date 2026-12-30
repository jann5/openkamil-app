"""Zdania o miejscu, w którym pracuje Kamil: na komputerze człowieka albo na serwerze jednej osoby.

Kod pisze zdania tak, jak czyta je człowiek z aplikacją na Macu. Na serwerze (`serwer_osoby`) tej aplikacji może nie być,
więc `tu()` podaje drogę, która tam naprawdę działa: panel Kamila w przeglądarce, przycisk „Przejmij przeglądarkę”, ekran
„Twój serwer”. To jedyne miejsce, które wybiera wersję: krótkie zwroty zmienia `ZWROTY`, a zdania, w których trzeba podać
inną drogę, stoją w całości w `ZDANIA_SERWERA`. Wersja po angielsku powstaje tak samo z `teksty_en.py`."""

from __future__ import annotations

import re

from openkamil.config import ustawienia

_CZYJ = r"(?:(?:tym|Twoim|swoim) )?"
_THE = r"(?:the|this|your|their|that person’s|the owner’s)"

# Od najdłuższego: krótszy zwrot nie może zjeść początku dłuższego.
ZWROTY: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(wzor), nowe)
    for wzor, nowe in (
        (rf"aplikacji (?:OpenKamil )?na {_CZYJ}komputerze(?: właściciela| tej osoby)?", "panelu Kamila w przeglądarce"),
        (r"okn(?:ie|a) aplikacji OpenKamil", "panelu Kamila"),
        (r"okno aplikacji OpenKamil", "panel Kamila"),
        (r"aplikacji OpenKamil", "panelu Kamila"),
        # „w aplikacji: Ustawienia → …”, „w aplikacji (Wiedza › …)”: droga po ekranach Kamila, w panelu taka sama.
        (r"\bw aplikacji(?=: [A-Z„]| \((?:[A-Z„]|\{\}\))|, w „)", "w panelu Kamila"),
        (r"aplikac(?:ję|ja) OpenKamil", "panel Kamila"),
        (r"Aplikacja OpenKamil", "Panel Kamila"),
        (r"na tym komputerze", "na tym serwerze"),
        (r"z tego komputera", "z tego serwera"),
        (r"z komputera, na którym działa Kamil", "z panelu Kamila"),
        (r"komputerowi Kamila", "serwerowi Kamila"),
        (r"^Komputer nie ufa", "Serwer Kamila nie ufa"),
        (r"Na tym komputerze", "Na tym serwerze"),
        (r"from the computer where Kamil runs|on the computer Kamil runs on", "in Kamil’s panel"),
        (r"z tym komputerem", "z tym serwerem"),
        (r"z Twoim komputerem", "z Twoim serwerem"),
        (r"z Twojego komputera", "z Twojego serwera"),
        (r"na komputerze(?= Kamila\b|, na którym (?:pracuj|działa|Kamil pracuje))", "na serwerze"),
        (rf"the (?:OpenKamil )?app on {_THE} computer", "Kamil’s panel in the browser"),
        (r"(?:the )?OpenKamil app window", "Kamil’s panel"),
        (r"[Tt]he OpenKamil app\b", "Kamil’s panel"),
        (r"OpenKamil app\b", "Kamil’s panel"),
        (r"\bin the app(?=: [A-Z“]| \((?:[A-Z“]|\{\}\))|, under “)", "in Kamil’s panel"),
        (r"\b([Tt])his computer\b", r"\1his server"),
        (r"(?<=connected to )(your|a) computer", r"\1 server"),
        (r"(?<=from your )computer(?= I only)", "server"),
        (r"Kamil’s computer\b", "Kamil’s server"),
        (r"the computer(?= (?:where )?(?:Kamil (?:works|runs|is)|I’m working))", "the server"),
    )
)

# zdanie z aplikacji -> (na serwerze, na serwerze po angielsku). `{}` to miejsce na nazwę, liczbę albo powód.
_OD_NOWA = (
    "Otwórz „Twój serwer” i kliknij „Uruchom ponownie”.",
    "Open “Your server” and click “Restart”.",
)
_BRAK_HASEL = "na serwerze nie ma jeszcze Haseł Kamila; "
_NO_PASSWORDS = "Kamil’s passwords aren’t available on the server yet; "
# Krok, który ma sens tylko na serwerze (zamiast „uruchom aplikację”): (po polsku, po angielsku).
ZRZUT_EKRANU = (
    "Zrób zrzut ekranu i wrzuć go do rozmowy w panelu Kamila albo na Slacku.",
    "Take a screenshot and drop it into the conversation in Kamil’s panel or in Slack.",
)
ZDANIA_SERWERA: dict[str, tuple[str, str]] = {
    # --- konto AI i połączenia
    "Ten adres działa tylko na komputerze, na którym działa Kamil.": (
        "Ten adres działa tylko na samym serwerze Kamila. Otwórz panel Kamila w przeglądarce.",
        "This address only works on Kamil’s server itself. Open Kamil’s panel in the browser.",
    ),
    "Konta z tego komputera można używać tylko, otwierając Kamila bezpośrednio na tym komputerze.": (
        "Konta z tego serwera można używać tylko w panelu Kamila otwartym przez jego właściciela.",
        "The account on this server can only be used in Kamil’s panel opened by its owner.",
    ),
    "{} na tym komputerze nie odpowiada, komputer może być teraz zajęty. Spróbuj za chwilę.": (
        "{} na serwerze nie odpowiada, serwer może być teraz zajęty. Spróbuj za chwilę.",
        "{} on the server isn’t responding; the server may be busy right now. Try again in a moment.",
    ),
    "Dodałem {} do listy. Ta aplikacja wymaga zalogowania: właściciel klika „Zaloguj” w aplikacji OpenKamil na tym "
    "komputerze (Ustawienia → Aplikacje i poczta). ": (
        "Dodałem {} do listy. Ta aplikacja wymaga zalogowania: właściciel klika „Zaloguj” w panelu Kamila w przeglądarce "
        "(Ustawienia → Aplikacje i poczta). ",
        "I added {} to the list. This app needs a sign-in: the owner clicks “Sign in” in Kamil’s panel in the browser "
        "(Settings → Apps and email). ",
    ),
    "Uruchom aplikację OpenKamil na swoim komputerze.": _OD_NOWA,
    "Przeglądarka Kamila działa tylko w aplikacji OpenKamil na komputerze właściciela.": (
        "Przeglądarka Kamila na serwerze teraz nie działa.",
        "Kamil’s browser on the server isn’t working right now.",
    ),
    "Programy i polecenia Kamila działają tylko w aplikacji OpenKamil na komputerze właściciela.": (
        "Programy i polecenia Kamila na serwerze teraz nie działają.",
        "Kamil’s programs and commands on the server aren’t working right now.",
    ),
    "Strony otwiera tylko Kamil w aplikacji OpenKamil na komputerze właściciela.": (
        "Otwieranie stron na serwerze teraz nie działa.",
        "Opening web pages on the server isn’t working right now.",
    ),
    "Ekran komputera Kamil widzi tylko przez aplikację OpenKamil na komputerze właściciela.": (
        "Kamil na serwerze nie widzi ekranu Twojego komputera.",
        "Kamil on the server can’t see your computer’s screen.",
    ),
    "Programy na Windowsie Kamil obsługuje tylko przez aplikację OpenKamil na komputerze właściciela.": (
        "Kamil na serwerze nie obsługuje programów na Twoim komputerze.",
        "Kamil on the server can’t work in the apps on your computer.",
    ),
    "Otwórz w aplikacji OpenKamil Wiedza › Źródła wiedzy i wskaż folder sejfu.": (
        "Kamil na serwerze nie widzi folderów z Twojego komputera: wrzuć notatki z sejfu (pliki .md) do rozmowy.",
        "Kamil on the server can’t see folders on your computer: drop the notes from your vault (.md files) into the "
        "conversation.",
    ),
    "Foldery na Macu nie są udostępnione Kamilowi.": (
        "Kamil na serwerze nie widzi plików z Twojego komputera.",
        "Kamil on the server can’t see files on your computer.",
    ),
    "Kliknij ikonę OpenKamil na górnym pasku Maca › Pliki na Macu › „Folder domowy i podfoldery” (albo „Dodaj foldery…” "
    "i wybierz folder).": (
        "Wrzuć plik do rozmowy w panelu Kamila albo na Slacku.",
        "Drop the file into the conversation in Kamil’s panel or in Slack.",
    ),
    "Dysk komputera nie jest włączony: Kamil czyta pliki tylko z folderów wskazanych w aplikacji OpenKamil na komputerze, "
    "gdy sam tam pracuje (nie na serwerze). Wskaż foldery w aplikacji i zleć to jeszcze raz.": (
        "Kamil pracuje na serwerze i nie widzi plików z komputera człowieka. Poproś, żeby wrzucił plik do rozmowy w "
        "panelu Kamila albo na Slacku.",
        "Kamil works on a server and can’t see files on the person’s computer. Ask them to drop the file into the "
        "conversation in Kamil’s panel or in Slack.",
    ),
    "nothing went out, because this computer is offline right now.": (
        "nothing went out, because the server is offline right now.",
        "nothing went out, because the server is offline right now.",
    ),
    # --- komunikatory
    "Nie mogę połączyć się z Discordem. Sprawdź internet na tym komputerze.": (
        "Serwer nie może się teraz połączyć z Discordem. Spróbuj jeszcze raz za kilka minut.",
        "The server can’t connect to Discord right now. Try again in a few minutes.",
    ),
    "Nie mogę połączyć się z Telegramem. Sprawdź internet na tym komputerze.": (
        "Serwer nie może się teraz połączyć z Telegramem. Spróbuj jeszcze raz za kilka minut.",
        "The server can’t connect to Telegram right now. Try again in a few minutes.",
    ),
    "Discord nie jest połączony na tym komputerze: właściciel łączy go w aplikacji (Discord)": (
        "Discord nie jest połączony: właściciel łączy go w panelu Kamila (Ustawienia › Komunikatory)",
        "Discord isn’t connected: the owner connects it in Kamil’s panel (Settings › Messengers)",
    ),
    "Telegram nie jest połączony na tym komputerze: właściciel łączy go w aplikacji (Telegram)": (
        "Telegram nie jest połączony: właściciel łączy go w panelu Kamila (Ustawienia › Komunikatory)",
        "Telegram isn’t connected: the owner connects it in Kamil’s panel (Settings › Messengers)",
    ),
    "Ten Kamil jest już połączony z inną osobą. Jeśli to Twój komputer, odłącz Telegram w aplikacji OpenKamil "
    "(Ustawienia › Komunikatory) i połącz go jeszcze raz.": (
        "Ten Kamil jest już połączony z inną osobą. Jeśli to Twój serwer, odłącz Telegram w panelu Kamila (Ustawienia › "
        "Komunikatory) i połącz go jeszcze raz.",
        "This Kamil is already connected to someone else. If this is your server, disconnect Telegram in Kamil’s panel "
        "(Settings › Messengers) and connect it again.",
    ),
    "Kamil nie jest teraz połączony z komputerem. Otwórz aplikację OpenKamil i kliknij „Dodaj do Teams”.": (
        "Kamil nie jest teraz połączony z Teams. Otwórz panel Kamila w przeglądarce i kliknij „Dodaj do Teams”.",
        "Kamil isn’t connected to Teams right now. Open Kamil’s panel in the browser and click “Add to Teams”.",
    ),
    "Kamil isn’t connected to a computer right now. Open the OpenKamil app and click “Add to Teams”.": (
        "Kamil isn’t connected to Teams right now. Open Kamil’s panel in the browser and click “Add to Teams”.",
        "Kamil isn’t connected to Teams right now. Open Kamil’s panel in the browser and click “Add to Teams”.",
    ),
    "Sprawdzam to połączenie. Jeśli trzeba się zalogować, za chwilę otworzę okno na komputerze Kamila.": (
        "Sprawdzam to połączenie. Jeśli trzeba się zalogować, napiszę, gdzie to zrobić w panelu Kamila.",
        "I’m checking this connection. If you need to sign in, I’ll tell you where to do it in Kamil’s panel.",
    ),
    "Nie udało mi się wysłać pliku {}. Plik jest zapisany w OpenKamil na komputerze, na którym pracuję.": (
        "Nie udało mi się wysłać pliku {}. Pobierzesz go w panelu Kamila, na ekranie Pliki.",
        "I couldn’t send the file {}. You can download it in Kamil’s panel, on the Files screen.",
    ),
    "Uwaga: nie udało mi się wysłać pliku do wątku ({powod}). Plik {nazwy} jest zapisany w OpenKamil na komputerze, na "
    "którym pracuję.": (
        "Uwaga: nie udało mi się wysłać pliku do wątku ({powod}). Plik {nazwy} pobierzesz w panelu Kamila, na ekranie "
        "Pliki.",
        "Note: I couldn’t send the file to the thread ({powod}). You can download {nazwy} in Kamil’s panel, on the Files "
        "screen.",
    ),
    "Uwaga: załącznika tu nie ma, bo plik nie doszedł ({powod}). Jest w OpenKamil na komputerze, na którym pracuję, na "
    "ekranie Pliki: {nazwy}.": (
        "Uwaga: załącznika tu nie ma, bo plik nie doszedł ({powod}). Pobierzesz go w panelu Kamila, na ekranie Pliki: "
        "{nazwy}.",
        "Note: the attachment isn’t here because the file didn’t get through ({powod}). You can download it in Kamil’s "
        "panel, on the Files screen: {nazwy}.",
    ),
    # --- karta „Kamil potrzebuje pomocy” na Slacku, w Teams i w mailu
    "Kliknij na komputerze, na którym działa Kamil. Gdy podłączysz, sam dokończę zadanie.": (
        "Przycisk otworzy panel Kamila w przeglądarce. Gdy podłączysz, sam dokończę zadanie.",
        "The button opens Kamil’s panel in the browser. Once it’s connected, I’ll finish the task myself.",
    ),
    "Kliknij „Przejmij przeglądarkę” na komputerze, na którym działa Kamil, zrób to, o co prosi, i wróć tu kliknąć "
    "„Gotowe”. Kamil nie zobaczy Twojego hasła. Masz na to 10 minut.": (
        "Kliknij „Przejmij przeglądarkę”, zrób to, o co prosi Kamil, i wróć tu kliknąć „Gotowe”. Kamil nie zobaczy Twojego "
        "hasła. Masz na to 10 minut.",
        "Click “Take over the browser”, do what Kamil asks, and come back here to click “Done”. Kamil won’t see your "
        "password. You have 10 minutes.",
    ),
    "Zrób to w oknie przeglądarki Kamila na komputerze, na którym działa, i kliknij „Gotowe”. Kamil nie zobaczy Twojego "
    "hasła. Masz na to 10 minut.": (
        "Otwórz tę prośbę w panelu Kamila, kliknij „Przejmij przeglądarkę”, a na koniec „Gotowe”. Kamil nie zobaczy "
        "Twojego hasła. Masz na to 10 minut.",
        "Open this request in Kamil’s panel, click “Take over the browser”, then “Done”. Kamil won’t see your password. "
        "You have 10 minutes.",
    ),
    "Ten link pokaże stronę Kamila na żywo: logujesz się na niej bez Kamila, więc nie zobaczy on hasła. Działa na "
    "komputerze, na którym pracuje Kamil.": (
        "Ten link pokaże stronę Kamila na żywo: logujesz się na niej bez Kamila, więc nie zobaczy on hasła. Otwórz go na "
        "urządzeniu, na którym masz połączonego Kamila.",
        "This link shows Kamil’s page live: you sign in without Kamil, so he won’t see your password. Open it on a device "
        "where you have Kamil connected.",
    ),
    "Link działa na komputerze, na którym pracuję. Logujesz się sam, a ja nie widzę hasła.": (
        "Otwórz link na urządzeniu, na którym masz mnie połączonego. Logujesz się bez mojego udziału, a ja nie widzę hasła.",
        "Open the link on a device where you have me connected. You sign in yourself, and I don’t see the password.",
    ),
    "The link works on the computer I’m working on. You sign in yourself, and I don’t see the password.": (
        "Open the link on a device where you have me connected. You sign in yourself, and I don’t see the password.",
        "Open the link on a device where you have me connected. You sign in yourself, and I don’t see the password.",
    ),
    "Zrób to w oknie mojej przeglądarki na komputerze, na którym pracuję.": (
        "Otwórz tę prośbę w panelu Kamila i kliknij „Przejmij przeglądarkę”.",
        "Open this request in Kamil’s panel and click “Take over the browser”.",
    ),
    "Do it in my browser window on the computer I’m working on.": (
        "Open this request in Kamil’s panel and click “Take over the browser”.",
        "Open this request in Kamil’s panel and click “Take over the browser”.",
    ),
    "{napis}: {adres}\nKliknij na komputerze, na którym pracuję. Gdy podłączysz, sam dokończę zadanie.": (
        "{napis}: {adres}\nLink otworzy panel Kamila. Gdy podłączysz, sam dokończę zadanie.",
        "{napis}: {adres}\nThe link opens Kamil’s panel. Once it’s connected, I’ll finish the task myself.",
    ),
    "{napis}: {adres}\nClick it on the computer I’m working on. Once it’s connected, I’ll finish the task myself.": (
        "{napis}: {adres}\nThe link opens Kamil’s panel. Once it’s connected, I’ll finish the task myself.",
        "{napis}: {adres}\nThe link opens Kamil’s panel. Once it’s connected, I’ll finish the task myself.",
    ),
    "Otwórz ten link na komputerze, na którym działa Kamil.": (
        "Ten link nie działa stąd. Otwórz panel Kamila w przeglądarce i połącz to w Ustawieniach.",
        "This link doesn’t work from here. Open Kamil’s panel in the browser and connect it in Settings.",
    ),
    "Open this link on the computer where Kamil runs.": (
        "This link doesn’t work from here. Open Kamil’s panel in the browser and connect it in Settings.",
        "This link doesn’t work from here. Open Kamil’s panel in the browser and connect it in Settings.",
    ),
    # --- „Napraw” i przerwana praca
    "Łączę się od nowa: {}. Jeśli za minutę dalej nie działa, sprawdź internet na komputerze Kamila.": (
        "Łączę się od nowa: {}. Jeśli za minutę dalej nie działa, otwórz „Twój serwer” i kliknij „Uruchom ponownie”.",
        "Reconnecting: {}. If it still doesn’t work in a minute, open “Your server” and click “Restart”.",
    ),
    "Nie mogę otworzyć okna na komputerze Kamila. Otwórz tam aplikację OpenKamil i kliknij „Napraw” jeszcze raz.": (
        "Otwórz panel Kamila w przeglądarce i połącz to od nowa w Ustawieniach. Zlecenia, które na to czekają, ruszą same.",
        "Open Kamil’s panel in the browser and reconnect it in Settings. Tasks waiting for it will start on their own.",
    ),
    "Otworzyłem na komputerze Kamila okno: {}. Dokończ tam połączenie.": (
        "Dokończ to połączenie w panelu Kamila: {}.",
        "Finish this connection in Kamil’s panel: {}.",
    ),
    "Kliknij „Napraw” i {} w oknie, które otworzę na komputerze Kamila, {}.": (
        "W panelu Kamila, w Ustawienia → Konta AI, {}, {}.",
        "In Kamil’s panel, in Settings → AI accounts, {}, {}.",
    ),
    # --- przeglądarka Kamila
    "przeglądarka w aplikacji OpenKamil nie odpowiada. Spróbuj raz jeszcze za kilka sekund; gdy dalej nic, napisz "
    "człowiekowi dokładnie to: okno internetowe Kamila w aplikacji nie odpowiada, a pomoże zamknięcie aplikacji (menu "
    "ikony OpenKamil › Zakończ) i otwarcie jej jeszcze raz. Bez innych rad i bez zgadywania przyczyny": (
        "przeglądarka na serwerze nie odpowiada. Spróbuj raz jeszcze za kilka sekund; gdy dalej nic, napisz człowiekowi "
        "dokładnie to: moje okno internetowe nie odpowiada, a pomoże „Uruchom ponownie” na ekranie „Twój serwer”. Bez "
        "innych rad i bez zgadywania przyczyny",
        "the browser on the server isn’t responding. Try once more in a few seconds; if there’s still nothing, tell the "
        "person exactly this: my browser window isn’t responding, and “Restart” on the “Your server” screen will help. "
        "No other advice and no guessing at the cause",
    ),
    "Przeglądarka Kamila działa w aplikacji OpenKamil, a aplikacja jest wyłączona.": (
        "Przeglądarka Kamila na serwerze teraz nie działa. Otwórz „Twój serwer” i kliknij „Uruchom ponownie”.",
        "Kamil’s browser on the server isn’t working right now. Open “Your server” and click “Restart”.",
    ),
    "Ten link działa tylko na komputerze, na którym pracuje Kamil.": (
        "Ten link nie działa stąd. Otwórz panel Kamila i kliknij „Przejmij przeglądarkę”.",
        "This link doesn’t work from here. Open Kamil’s panel and click “Take over the browser”.",
    ),
    "Tego nie zrobisz stąd. Przejmij przeglądarkę na komputerze, na którym działa Kamil.": (
        "Przeglądarka Kamila na serwerze teraz nie działa. Otwórz „Twój serwer” i kliknij „Uruchom ponownie”.",
        "Kamil’s browser on the server isn’t working right now. Open “Your server” and click “Restart”.",
    ),
    "w osobnym oknie internetowym, które Kamil otwiera na tym komputerze": (
        "w oknie internetowym Kamila na serwerze: człowiek wchodzi do niego przyciskiem „Przejmij przeglądarkę”",
        "in Kamil’s browser window on the server: the person gets into it with the “Take over the browser” button",
    ),
    "Działa we własnym oknie internetowym Kamila na tym komputerze (osobny profil, człowiek loguje się sam).": (
        "Działa we własnym oknie internetowym Kamila na serwerze (osobny profil, człowiek loguje się sam przyciskiem "
        "„Przejmij przeglądarkę”).",
        "Works in Kamil’s own browser window on the server (separate profile; the person signs in themselves with the "
        "“Take over the browser” button).",
    ),
    "Hasła Kamila w aplikacji OpenKamil": ("Hasła Kamila", "Kamil’s passwords"),
    "na serwerze nie ma Haseł Kamila (są w aplikacji na komputerze). Otwórz stronę logowania i użyj tego samego narzędzia "
    "z co=logowanie: człowiek zaloguje się sam przyciskiem „Przejmij przeglądarkę”, a logowanie zostanie na stałe": (
        _BRAK_HASEL + "otwórz stronę logowania i użyj tego samego narzędzia z co=logowanie: człowiek zaloguje się sam "
        "przyciskiem „Przejmij przeglądarkę”, a logowanie zostanie na stałe",
        _NO_PASSWORDS + "open the sign-in page and use the same tool with co=logowanie: the person signs in themselves "
        "with the “Take over the browser” button, and stays signed in",
    ),
    "Haseł Kamila nie ma na tym serwerze, są w aplikacji na komputerze. Otwórz stronę logowania i użyj "
    "przegladarka_pokaz_czlowiekowi (co=logowanie): człowiek zaloguje się sam. Pozostałe pola możesz zadać formularzem": (
        _BRAK_HASEL + "otwórz stronę logowania i użyj przegladarka_pokaz_czlowiekowi (co=logowanie): człowiek zaloguje "
        "się sam. Pozostałe pola możesz zadać formularzem",
        _NO_PASSWORDS
        + "open the sign-in page and use przegladarka_pokaz_czlowiekowi (co=logowanie): the person signs in "
        "themselves. You can ask for the other fields with a form",
    ),
    "Hasła Kamila są tylko w aplikacji OpenKamil; tu człowiek loguje się sam w oknie Kamila": (
        _BRAK_HASEL + "człowiek loguje się sam przyciskiem „Przejmij przeglądarkę”",
        _NO_PASSWORDS + "the person signs in themselves with the “Take over the browser” button",
    ),
    "Hasła Kamila są tylko w aplikacji OpenKamil; tu kod wpisuje człowiek w oknie Kamila": (
        _BRAK_HASEL + "kod wpisuje człowiek, po kliknięciu „Przejmij przeglądarkę”",
        _NO_PASSWORDS + "the person enters the code after clicking “Take over the browser”",
    ),
    "Hasła Kamila są tylko w aplikacji OpenKamil; tu człowiek loguje się sam w oknie Kamila. Napisz mu jednym zdaniem, na "
    "jakiej stronie, i zakończ odpowiedź": (
        _BRAK_HASEL
        + "człowiek loguje się sam przyciskiem „Przejmij przeglądarkę”. Napisz mu jednym zdaniem, na jakiej "
        "stronie, i zakończ odpowiedź",
        _NO_PASSWORDS + "the person signs in themselves with the “Take over the browser” button. Tell them in one "
        "sentence on which page, and end your reply",
    ),
    "\nLink, który otworzy to samo (działa tylko na tym komputerze): {}": (
        "\nLink, który otworzy to samo (działa tylko na samym serwerze): {}",
        "\nA link that opens the same thing (works only on the server itself): {}",
    ),
    "Link jest nieważny albo otwarto go na innym komputerze. Poproś Kamila o nowy i otwórz go na komputerze, na którym "
    "Kamil pracuje.": (
        "Ten link nie działa stąd. Otwórz panel Kamila w przeglądarce i kliknij „Przejmij przeglądarkę”.",
        "This link doesn’t work from here. Open Kamil’s panel in the browser and click “Take over the browser”.",
    ),
    "Aplikacja OpenKamil nie działa": ("Kamil na serwerze nie odpowiada", "Kamil on the server isn’t responding"),
    "Uruchom aplikację OpenKamil i kliknij link jeszcze raz.": _OD_NOWA,
    "Aplikacja OpenKamil nie odpowiada. Uruchom ją ponownie i kliknij link jeszcze raz.": _OD_NOWA,
    "Są w oknie aplikacji OpenKamil. Wpisz tam login i hasło do strony: zostaną zaszyfrowane na tym komputerze, a Kamil "
    "wpisze je sam, nie widząc ich. Tę kartę możesz zamknąć.": (
        "Haseł Kamila nie ma jeszcze na serwerze. Zaloguj się na stronie sam przyciskiem „Przejmij przeglądarkę”.",
        "Kamil’s passwords aren’t available on the server yet. Sign in yourself with the “Take over the browser” button.",
    ),
    ", okno ukryte w aplikacji OpenKamil (człowiek otworzy je sam: {gdzie}); hasła do stron w sejfie Hasła Kamila.": (
        ", okno na serwerze (człowiek wchodzi do niego przyciskiem „Przejmij przeglądarkę”).",
        ", a window on the server (the person gets into it with the “Take over the browser” button).",
    ),
    ", własne okno na tym komputerze; człowiek loguje się w nim sam.": (
        ", własne okno na serwerze; człowiek loguje się w nim sam przyciskiem „Przejmij przeglądarkę”.",
        ", its own window on the server; the person signs in with the “Take over the browser” button.",
    ),
    "działa, gdy Kamil pracuje w aplikacji OpenKamil na komputerze właściciela": (
        "na serwerze teraz nie działa; pomoże „Uruchom ponownie” na ekranie „Twój serwer”",
        "not working on the server right now; “Restart” on the “Your server” screen will help",
    ),
    # --- pliki
    "na tym komputerze nie mam czym zamienić „{}” na PDF. {}. Gdy ma to działać zawsze, wystarczy zainstalować tu bezpłatny "
    "LibreOffice.{}": (
        "nie udało mi się zamienić „{}” na PDF. {}.{}",
        "I couldn’t turn “{}” into a PDF. {}.{}",
    ),
    "na tym komputerze nie ma czym narysować pliku {} (działa na Macu albo z LibreOffice). Treść sprawdź przez "
    "plik_czytaj, a człowiekowi napisz, że wyglądu nie obejrzałeś": (
        "nie udało się narysować pliku {}. Treść sprawdź przez plik_czytaj, a człowiekowi napisz, że wyglądu nie obejrzałeś",
        "couldn’t render the file {}. Check the content with plik_czytaj, and tell the person you haven’t seen how it looks",
    ),
    "Plik {} ma ponad {} MB. Zostaw go na komputerze i napisz mi, w jakim leży folderze: przeczytam go stamtąd po "
    "częściach.": (
        "Plik {} ma ponad {} MB. Podziel go na mniejsze części albo wklej link do pobrania: ściągnę go sam.",
        "The file {} is over {} MB. Split it into smaller parts or paste a download link: I’ll fetch it myself.",
    ),
    "Plik {} ma ponad 20 MB, a tyle przechodzi z telefonu. Dołącz go w aplikacji na komputerze.": (
        "Plik {} ma ponad 100 MB. Podziel go na mniejsze części albo wklej link do pobrania: ściągnę go sam.",
        "The file {} is over 100 MB. Split it into smaller parts or paste a download link: I’ll fetch it myself.",
    ),
    "Plik {} ma ponad 50 MB, więc otwórz go w aplikacji OpenKamil na komputerze.": (
        "Plik {} ma ponad 200 MB. Poproś Kamila, żeby podzielił go na mniejsze części.",
        "The file {} is over 200 MB. Ask Kamil to split it into smaller parts.",
    ),
    "pliki mają razem ponad {mb} MB, a tyle mieści jedno stałe zadanie. Gdy leżą na tym komputerze, wpisz do zadania ich "
    "pełną ścieżkę: Kamil przeczyta je z dysku": (
        "pliki mają razem ponad {mb} MB, a tyle mieści jedno stałe zadanie. Gdy są w internecie, wpisz do zadania link do "
        "nich: Kamil pobierze je za każdym razem",
        "the files are over {mb} MB in total, and that’s the most one recurring task can hold. If they’re online, put a "
        "link to them in the task: Kamil will download them each time",
    ),
    "plik {nazwa} ma ponad {mb} MB. Gdy leży na tym komputerze, wpisz do opisu zadania jego pełną ścieżkę": (
        "plik {nazwa} ma ponad {mb} MB. Gdy jest w internecie, wpisz do opisu zadania link do niego",
        "the file {nazwa} is over {mb} MB. If it’s online, put a link to it in the task description",
    ),
    # --- telefon i panel
    "…\n\n(Całość w aplikacji na komputerze.)": (
        "…\n\n(To skrót. Poproś Kamila o całość w pliku.)",
        "…\n\n(This is shortened. Ask Kamil for the full text as a file.)",
    ),
    "…\n\n(Odpowiedź jest dłuższa. Całość zobaczysz w aplikacji OpenKamil na komputerze.)": (
        "…\n\n(Odpowiedź jest dłuższa. Poproś Kamila o całość w pliku.)",
        "…\n\n(The answer is longer. Ask Kamil for the full text as a file.)",
    ),
    "Odpowiedź jest za duża dla telefonu. Zobacz ją w aplikacji OpenKamil na komputerze.": (
        "Odpowiedź jest za duża, żeby ją tu pokazać. Poproś Kamila o nią w pliku.",
        "The answer is too large to show here. Ask Kamil for it as a file.",
    ),
    "Szkice zatwierdzasz w aplikacji OpenKamil na komputerze.": (
        "Szkice zatwierdzisz teraz na karcie w Slacku albo w Teams.",
        "Right now you can approve drafts on the card in Slack or Teams.",
    ),
    "Pliki dołączasz i pobierasz w aplikacji OpenKamil na komputerze.": (
        "Pliki przyślij teraz i odbierz na Slacku.",
        "For now, send and get files in Slack.",
    ),
    "To zrobisz w aplikacji OpenKamil na komputerze.": (
        "Tego nie da się jeszcze zrobić na serwerze.",
        "This can’t be done on the server yet.",
    ),
    "Kamil na komputerze nie odpowiedział. Spróbuj jeszcze raz za chwilę.": (
        "Kamil na serwerze nie odpowiedział. Spróbuj jeszcze raz za chwilę.",
        "Kamil on the server didn’t respond. Try again in a moment.",
    ),
    # --- model w sieci właściciela (tylko własny serwer, providers/adres_modelu.py)
    "Model na tym komputerze": ("Model w Twojej sieci", "Model on your network"),
    "model na tym komputerze nie odpowiada": (
        "model w Twojej sieci nie odpowiada",
        "the model on your network isn’t responding",
    ),
    "Model na tym komputerze nie odpowiada.": (
        "Model w Twojej sieci nie odpowiada.",
        "The model on your network isn’t responding.",
    ),
    "Model na tym komputerze nie wymaga logowania. Wybierz go w Ustawieniach › Konta AI.": (
        "Model w Twojej sieci nie wymaga logowania. Podaj jego adres pod „Połącz konto AI”.",
        "A model on your network needs no sign-in. Enter its address under “Connect an AI account”.",
    ),
    # --- stałe zadania i zespół
    "na koncie próbnym w przeglądarce nie ma adresów dla sygnałów; działają w aplikacji OpenKamil na komputerze i na "
    "serwerze": (
        "nie ma teraz adresów dla sygnałów; pomoże „Uruchom ponownie” na ekranie „Twój serwer”",
        "there are no signal addresses right now; “Restart” on the “Your server” screen will help",
    ),
    "Jeśli Kamil działa na Twoim komputerze: otwórz aplikację OpenKamil › Ustawienia › Zespół, kliknij „To ja” {} i napisz "
    "jeszcze raz.": (
        "Jeśli to Twój Kamil: otwórz panel Kamila w przeglądarce › Ustawienia › Zespół, kliknij „To ja” {} i napisz "
        "jeszcze raz.",
        "If this is your Kamil: open Kamil’s panel in the browser › Settings › Team, click “That’s me” {} and write again.",
    ),
}
# Zdania z miejscem `{}` pasują też już wypełnione: część zdań powstaje w kodzie od razu z nazwą pliku albo powodem.
_WYPELNIONE = tuple(
    (re.compile(re.escape(pl).replace(r"\{\}", "(.+?)"), re.S), para)
    for pl, para in ZDANIA_SERWERA.items()
    if "{}" in pl
)


# Ekran „Twój serwer” jest na stronie tylko dla serwerów od nas. Na własnym serwerze to samo robi polecenie na maszynie.
_OD_NOWA_U_SIEBIE = "„sudo openkamil restart” albo „docker compose restart”"
_OD_NOWA_U_SIEBIE_EN = "“sudo openkamil restart” or “docker compose restart”"
U_SIEBIE: tuple[tuple[str, str], ...] = (
    (
        "twórz „Twój serwer” i kliknij „Uruchom ponownie”",
        f"twórz terminal na swoim serwerze i wpisz {_OD_NOWA_U_SIEBIE}",
    ),
    ("pomoże „Uruchom ponownie” na ekranie „Twój serwer”", f"pomoże {_OD_NOWA_U_SIEBIE} w terminalu serwera"),
    (
        "pen “Your server” and click “Restart”",
        f"pen a terminal on your server and type {_OD_NOWA_U_SIEBIE_EN}",
    ),
    ("“Restart” on the “Your server” screen will help", f"{_OD_NOWA_U_SIEBIE_EN} in the server’s terminal will help"),
)


def _u_siebie(t: str) -> str:
    if ustawienia().wlasny_serwer:
        for skad, nowe in U_SIEBIE:
            t = t.replace(skad, nowe)
    return t


def _w_calosci(tekst: str) -> tuple[str, str] | None:
    if (para := ZDANIA_SERWERA.get(tekst)) is not None:
        return _u_siebie(para[0]), _u_siebie(para[1])
    for wzor, para in _WYPELNIONE:
        if m := wzor.fullmatch(tekst):
            return _u_siebie(para[0]).format(*m.groups()), _u_siebie(para[1]).format(*m.groups())
    return None


def _wprost(t: str) -> str:
    for wzor, nowe in ZWROTY:
        t = wzor.sub(nowe, t)
    return t


def serwerowe(tekst: str) -> str:
    """To samo zdanie w wersji na serwer. Bez zmian, gdy nie ma w nim nic o aplikacji ani komputerze człowieka."""
    if (para := _w_calosci(tekst)) is not None:
        return para[0]
    return _wprost(tekst)


def serwerowe_en(pl: str, en: str) -> str:
    """Angielska wersja zdania `serwerowe(pl)`."""
    para = _w_calosci(pl)
    return para[1] if para is not None else _wprost(en)


def z_serwerowymi(lista: dict[str, str]) -> dict[str, str]:
    """Lista zdań „po polsku -> po angielsku” z dopisanymi wersjami na serwer."""
    return (
        {n: serwerowe_en(pl, en) for pl, en in lista.items() if (n := serwerowe(pl)) != pl}
        | dict((ZRZUT_EKRANU, *ZDANIA_SERWERA.values()))
        | lista
    )


def na_serwerze() -> bool:
    return ustawienia().serwer_osoby


def tu[T](tekst: T, *pola: object) -> T:
    """Zdanie programu takie, jakie jest prawdziwe tam, gdzie Kamil teraz pracuje. `pola` wchodzą w miejsca `{}`."""
    if na_serwerze() and isinstance(tekst, str):
        nowy = serwerowe(tekst)
        en = getattr(tekst, "en", None)  # jezyk_okna.Dwujezyczny
        if nowy != tekst or en is not None:
            zwykly, tekst = str(tekst), nowy if en is None else type(tekst)(nowy)
            if en is not None:
                tekst.en = serwerowe_en(zwykly, en)
    return tekst.format(*pola) if pola else tekst  # type: ignore[attr-defined]
