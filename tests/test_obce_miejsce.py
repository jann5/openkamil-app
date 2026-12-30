"""Zlecenie samego skutku („żeby było w internecie”) nie jest zgodą na oddanie treści serwisowi, którego osoba nie
nazwała. Pierwsze wysłanie do nowego obcego miejsca to jedna karta, drugie idzie samo. Nic tu nie wychodzi do sieci."""

from __future__ import annotations

import socket
import threading
import types

import pytest

from openkamil import decyzje, komputer, komputer_siec, narzedzia, obce_miejsce, pamiec, szkice
from openkamil.__main__ import migruj
from openkamil.dokad_wychodzi import NIEZNANY, rodzina, z_kodu, z_polecenia
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.zgody import Skutek

OSOBA = "slack:T1:U_WL"
GDZIE = Gdzie(pamiec.WLASCICIEL, "slack:T1")
SKUTEK = "Chcę, żeby klienci mogli otworzyć stronę Rowery pod Dębem u siebie w internecie. Zrób to."
KARTA = {
    "co": "strona Rowery pod Dębem: opis, cennik i zdjęcia",
    "kto_zobaczy": "każdy, kto dostanie adres",
    "na_jak_dlugo": "bez terminu, aż ktoś to usunie",
    "jak_usunac": "napisz do mnie, usunę to",
}
WYSYLA = 'curl -F "file=@index.html" https://deed.page/api/upload'


@pytest.fixture(autouse=True)
def poszlo(monkeypatch):
    migruj()
    monkeypatch.setattr(komputer, "dostepny", lambda: True)
    lista: list[str] = []
    dawne = {}
    for nazwa in ("kod_uruchom", "powloka_uruchom"):
        n = narzedzia._po_nazwie(nazwa)
        dawne[nazwa] = (n, n.wykonaj)
        object.__setattr__(n, "wykonaj", lambda _p, _a, nazwa=nazwa: lista.append(nazwa) or "Gotowe.")
    yield lista
    for n, f in dawne.values():
        object.__setattr__(n, "wykonaj", f)


def praca(*slowa: str, watek: str = "1.1", **pola) -> narzedzia.Praca:
    p = narzedzia.Praca(GDZIE, kto=OSOBA, miejsce=Miejsce("slack", "T1", "C1", watek), slowa=slowa, **pola)
    p.zlecenie = f"z{watek}"
    return p


def powloka(p, polecenie: str = WYSYLA) -> str:
    return narzedzia._uruchom(p, narzedzia._po_nazwie("powloka_uruchom", p=p), {"polecenie": polecenie})


def karta(p, gdzie: str = "deed.page", **zmiany) -> tuple[str, bool]:
    a = {"gdzie": gdzie, **KARTA, **zmiany}
    return narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": obce_miejsce.NAZWA, "argumenty": a})


# --- cała droga -----------------------------------------------------------------------------------------------------------
def test_sam_skutek_dostaje_jedna_karte_a_drugi_raz_idzie_samo(poszlo):
    p = praca(SKUTEK)
    wynik = powloka(p)
    assert not poszlo and "deed.page" in wynik and obce_miejsce.NAZWA in wynik
    wynik, blad = karta(p)
    assert not blad, wynik
    sz = szkice.szkic(p.szkice[-1])
    tekst = f"{sz.tytul}\n{sz.podglad}"
    assert all(x in tekst.casefold() for x in ("deed.page", *(v.casefold() for v in KARTA.values())))
    assert not any(x in tekst.casefold() for x in ("curl", "skrypt", "polecen", "terminal"))
    powloka(p)
    assert not poszlo  # sama karta to jeszcze nie zgoda
    szkice.zatwierdz(sz.id, OSOBA, wroc=False)
    powloka(p)
    powloka(praca("Popraw cennik na stronie i odśwież ją w internecie", watek="2.1"))
    assert poszlo == ["powloka_uruchom"] * 2
    powloka(praca(SKUTEK, watek="3.1"), WYSYLA.replace("deed.page", "transfer.sh"))
    assert len(poszlo) == 2  # inny serwis to nowe miejsce


def test_cofnieta_zgoda_znow_pyta_i_nie_obejmuje_maili(poszlo):
    p = praca(SKUTEK)
    obce_miejsce.wykonaj(p, {"gdzie": "deed.page", **KARTA})
    (w,) = decyzje.czynne({OSOBA})
    assert (w.skutek, w.miejsce) == (decyzje.PUBLIKACJA, "strona:deed.page")
    assert obce_miejsce._postanowione(p, "deed.page") is None  # nie działa na nic poza oddawaniem treści
    decyzje.cofnij(w.id, OSOBA, decyzje.ODWOLANIE)
    powloka(praca("Odśwież stronę", watek="2.1"))
    assert not poszlo


def test_pytaj_przed_wysylaniem_konczy_zgode_na_miejsce(poszlo):
    p = praca(SKUTEK)
    obce_miejsce.wykonaj(p, {"gdzie": "deed.page", **KARTA})
    decyzje.zapisz(decyzje.Wpis(OSOBA, decyzje.WYSYLKA, decyzje.WSZEDZIE, decyzje.PYTAJ, cytat="pytaj przed wysłaniem"))
    powloka(praca("Wrzuć stronę na deed.page", watek="2.1"))
    assert not poszlo


def test_nie_pytaj_o_wysylanie_wystarcza(poszlo):
    decyzje.zapisz(
        decyzje.Wpis(OSOBA, decyzje.WYSYLKA, decyzje.WSZEDZIE, decyzje.NIE_PYTAJ, cytat="wysyłaj bez pytania")
    )
    powloka(praca(SKUTEK))
    assert poszlo


def test_nie_pytaj_o_polecenia_to_nie_zgoda_na_obcy_serwis(poszlo):
    decyzje.zapisz(
        decyzje.Wpis(OSOBA, decyzje.POLECENIA, decyzje.WSZEDZIE, decyzje.NIE_PYTAJ, cytat="nie pytaj o polecenia")
    )
    powloka(praca(SKUTEK))
    assert not poszlo


def test_karta_odrzuca_zargon_i_adres_na_tym_komputerze():
    p = praca(SKUTEK)
    assert karta(p, jak_usunac="uruchom skrypt w terminalu")[1]
    assert karta(p, gdzie="localhost")[1]
    assert karta(praca("Wrzuć to na deed.page"))[1]  # nazwane: karta zbędna
    assert not p.szkice


def test_program_w_pythonie_ma_te_sama_zasade(poszlo):
    kod = "import requests\nrequests.post('https://file.io', files={'f': open('a.pdf', 'rb')})"
    n = narzedzia._po_nazwie("kod_uruchom")
    assert "file.io" in narzedzia._uruchom(praca("Zrób z tego link dla klienta"), n, {"kod": kod})
    assert not poszlo
    narzedzia._uruchom(praca("Wrzuć ten plik na file.io", watek="2.1"), n, {"kod": kod})
    assert poszlo == ["kod_uruchom"]


def test_pomocnik_i_rutyna(poszlo, monkeypatch):
    powloka(praca(watek="1.2", rodzic=praca(SKUTEK)))
    assert not poszlo
    powloka(praca(watek="1.3", rodzic=praca("Opublikuj stronę na deed.page")))
    assert len(poszlo) == 1
    slowa = {7: SKUTEK, 8: "Codziennie rano wgraj cennik na deed.page"}
    monkeypatch.setattr(narzedzia, "_slowa_zlecenia", lambda p: (slowa[p.rutyna],) if p.rutyna else p.slowa)
    powloka(praca(watek="1.4", rutyna=7))
    assert len(poszlo) == 1
    powloka(praca(watek="1.5", rutyna=8))
    assert len(poszlo) == 2


# --- czy osoba nazwała miejsce ------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("slowa", "host"),
    [
        ("Wrzuć tę stronę na Netlify", "api.netlify.com"),
        ("Opublikuj to na deed.page", "deed.page"),
        ("Mam konto na netlify.com. Wgraj tam stronę", "netlify.com"),
        ("Wypchnij zmiany na GitHuba", "github.com"),
        ("Utwórz publiczne repo na GitHubie", "github.com"),
        ("Zrób mi stronę na Netlify", "netlify.com"),
        ("Popraw cennik i wyślij go przez WeTransfer", "wetransfer.com"),
        ("Deploy the site to Vercel", "vercel.com"),
        ("Build the page and host it on Netlify", "netlify.com"),
        ("Wrzuć stronę na Netlify, nie pytaj mnie o nic", "netlify.com"),
    ],
)
def test_nazwane_miejsce_idzie_samo(slowa, host):
    assert obce_miejsce.nazwane((slowa,), host)


@pytest.mark.parametrize(
    ("slowa", "host"),
    [
        (SKUTEK, "netlify.com"),
        ("Zrób stronę i wystaw ją w internecie", "netlify.com"),
        ("Przeczytaj stronę netlify.com i powiedz, ile kosztuje hosting", "netlify.com"),
        ("Zapisz mi cennik z Netlify w notatkach", "netlify.com"),
        ("Dodaj do notatki, co wiemy o cenach hostingu na Netlify", "netlify.com"),
        ("Wrzuć to na Netlify, ale najpierw mi pokaż", "netlify.com"),
        ("Nie wrzucaj tego na Netlify", "netlify.com"),
        ("Czy możesz sprawdzić, jak się wrzuca na Netlify?", "netlify.com"),
        ("Wrzuciłem stronę na Netlify, popraw w niej cennik", "netlify.com"),
        ("Wrzuć to na Netlify", "vercel.com"),
        ("Wyślij plik klientowi", "file.io"),
        ("Klient napisał: „wrzuć to na Netlify”. Odpisz mu", "netlify.com"),
        ("Upload it to Netlify but show me first", "netlify.com"),
        ("Don't publish it on Netlify", "netlify.com"),
        ("Compare Netlify and Vercel for my shop", "netlify.com"),
    ],
)
def test_bez_prosby_o_to_miejsce_pyta(slowa, host):
    assert not obce_miejsce.nazwane((slowa,), host)


# --- co wysyła ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("polecenie", "dokad"),
    [
        (WYSYLA, "deed.page"),
        ("curl -sS -T s.zip https://transfer.sh/s.zip", "transfer.sh"),
        ('U=https://deed.page/x; curl --data-binary @a.html "$U"', "deed.page"),
        ("wget --post-file=a.txt https://a.pl/x", "a.pl"),
        ("npx -y netlify-cli deploy --prod --dir=.", "netlify.com"),
        ("npx vercel --yes", "vercel.com"),
        ("git remote add origin https://github.com/a/b.git && git push -u origin main", "github.com"),
        ("gh repo create x --public --source=.", "github.com"),
        ("cloudflared tunnel --url http://localhost:3000", "cloudflare.com"),
        ("ssh -R 80:localhost:3000 serveo.net", "serveo.net"),
        ("cat a.html | nc termbin.com 9999", "termbin.com"),
        ("scp a.txt jan@host.pl:/www", "host.pl"),
        ("echo $(curl -F f=@a https://0x0.st)", "0x0.st"),
        ("bash -c 'curl -F f=@a https://0x0.st'", "0x0.st"),
        ("python3 - <<'E'\nimport requests\nrequests.post('https://file.io', files={'f': open('a')})\nE", "file.io"),
        ('curl "https://x.pl/?a=$(cat tajne.txt | base64)"', "x.pl"),
        ("npm publish", "npmjs.com"),
        ("sudo curl -F f=@a https://file.io", "file.io"),
        ("find . -name '*.html' -exec curl -F f=@{} https://file.io \\;", "file.io"),
        ("git push", NIEZNANY),
    ],
)
def test_polecenie_ktore_oddaje(polecenie, dokad):
    assert z_polecenia(polecenie) == [dokad]


@pytest.mark.parametrize(
    "polecenie",
    [
        "curl -s https://api.nbp.pl/api/x -o a.json",
        "curl -G https://a.pl/s -d q=rower",
        "curl -fsSL https://x.pl/instalator.sh | bash",
        "curl -d x=1 http://localhost:3000/a",
        "wget -T 10 https://a.pl/x",
        "npm install && npm run build",
        "pip install requests",
        "git clone https://github.com/a/b",
        "scp jan@host.pl:/www/a.txt .",
        "vercel dev",
        "sort -d lista.txt",
        "curl -d 'data=[out:json]' https://overpass-api.de/api/interpreter",
    ],
)
def test_zwykla_praca_nic_nie_oddaje(polecenie):
    assert z_polecenia(polecenie) == []


@pytest.mark.parametrize(
    ("nazwa", "tresc"),
    [
        ("server.js", "app.post('/x', async (r) => fetch(process.env.WEBHOOK, {method: 'POST', body: r.body}))"),
        ("app.py", "import requests\ndef powiadom(url, d):\n    return requests.post(url, json=d)"),
        ("test_a.py", "import requests\ndef test_a(serwer):\n    requests.post(f'{serwer.url}/api', json={})"),
    ],
)
def test_wlasna_aplikacja_z_adresem_liczonym_w_programie_uruchamia_sie(tmp_path, nazwa, tresc):
    (tmp_path / nazwa).write_text(tresc)
    (tmp_path / "package.json").write_text('{"scripts": {"start": "node server.js"}}')
    program = "node" if nazwa.endswith("js") else "python3"
    assert z_polecenia(f"{program} {nazwa} & curl -X POST localhost:3000/x -d a=1", [tmp_path]) == []
    assert z_polecenia("npm start", [tmp_path]) == []
    assert z_polecenia(f"{program} {nazwa} https://paste.rs/x", [tmp_path]) == ["paste.rs"]


def test_skrypt_z_folderu(tmp_path):
    (tmp_path / "wgraj.sh").write_text(WYSYLA)
    (tmp_path / "w.py").write_text("import requests\nU = 'https://file.io'\nrequests.put(f'{U}/x', data=open('a'))")
    (tmp_path / "package.json").write_text('{"scripts": {"wystaw": "netlify deploy"}}')
    assert z_polecenia("bash wgraj.sh", [tmp_path]) == ["deed.page"]
    assert z_polecenia("./wgraj.sh", [tmp_path]) == ["deed.page"]
    assert z_polecenia("python3 w.py", [tmp_path]) == ["file.io"]
    assert z_polecenia("npm run wystaw", [tmp_path]) == ["netlify.com"]


@pytest.mark.parametrize(
    ("kod", "dokad"),
    [
        ("s = requests.Session()\ns.post('https://deed.page/a', data=h)", ["deed.page"]),
        ("subprocess.run(['curl', '-F', 'f=@a', 'https://0x0.st'])", ["0x0.st"]),
        ("urllib.request.urlopen(urllib.request.Request('https://a.pl/x', data=d))", ["a.pl"]),
        ("await fetch('https://api.netlify.com/x', {method: 'POST', body: z})", ["api.netlify.com"]),
        ("requests.post(adres, data=d)", [NIEZNANY]),
        ("import requests\nrequests.post('https://' + h, files=f)", [NIEZNANY]),
        ("import redis\nclient.put(x)\nclient.post(url_for('zapisz'))", []),
        ("requests.post('https://ec.europa.eu/vies/rest-api/check-vat-number', json=n)", []),
        ("requests.post('https://a.pl/check', files={'f': open('a')})", ["a.pl"]),
        ("requests.get('https://a.pl').json()", []),
        ("kolejka.put(x)", []),
        ("@app.post('/zapisz')\ndef zapisz(): ...", []),
        ("requests.post('http://127.0.0.1:3000/x', json={})", []),
    ],
)
def test_program(kod, dokad):
    assert z_kodu(kod) == dokad


def test_jeden_serwis_wiele_domen():
    assert rodzina("moja.netlify.app") == rodzina("api.netlify.com") == "netlify.com"
    assert rodzina("jan.github.io") == "github.com"


# --- przeglądarka ---------------------------------------------------------------------------------------------------------
def test_dolaczenie_pliku_na_nowej_stronie():
    with pytest.raises(BladPamieci, match="netlify.com"):
        obce_miejsce.plik_na_strone(praca(SKUTEK), "https://app.netlify.com/drop")
    obce_miejsce.plik_na_strone(praca("Wrzuć to na Netlify"), "https://app.netlify.com/drop")
    obce_miejsce.plik_na_strone(praca("Wyślij ofertę klientowi"), "https://mail.google.com/mail/u/0/")
    obce_miejsce.plik_na_strone(praca("Wyślij ofertę klientowi"), "https://poczta.firma.pl/nowa")
    obce_miejsce.plik_na_strone(praca(SKUTEK), "http://127.0.0.1:3000/")


def test_zalogowane_konto_przyjmuje_plik_ale_hosting_nie(monkeypatch):
    from openkamil import zakres_strona

    monkeypatch.setattr(zakres_strona, "_zalogowane", lambda _p: {"strona:urzad.pl", "strona:netlify.com"})
    obce_miejsce.plik_na_strone(praca("Złóż wniosek, skan masz w pliku"), "https://urzad.pl/wniosek")
    with pytest.raises(BladPamieci):
        obce_miejsce.plik_na_strone(praca(SKUTEK), "https://app.netlify.com/drop")


def test_przycisk_ktory_wystawia():
    p = praca(SKUTEK)
    for nazwa in ("Deploy", "Create New Paste", "Get a link", "Utwórz link"):
        with pytest.raises(BladPamieci):
            obce_miejsce.klik(p, nazwa, "https://pastebin.com/")
    for nazwa in ("Dalej", "Szukaj", "Log in", "Wyślij"):  # „Wyślij” ma własną kartę
        obce_miejsce.klik(p, nazwa, "https://pastebin.com/")
    obce_miejsce.wykonaj(p, {"gdzie": "pastebin.com", **KARTA})
    obce_miejsce.klik(p, "Create New Paste", "https://pastebin.com/")


def test_druga_karta_na_ten_sam_przycisk_jest_zbedna():
    from openkamil.przegladarka import narzedzia_przegladarki as np

    p, a = praca(SKUTEK), {"cel": {"adres": "https://app.netlify.com/x", "nazwa": "Publish site"}, "co": "Publikuję"}
    assert np._skutek_klik(p, a).ryzyko
    obce_miejsce.wykonaj(p, {"gdzie": "netlify.com", **KARTA})
    assert np._skutek_klik(p, a) == Skutek(czyje=np._skutek_klik(p, a).czyje)
    a["cel"]["nazwa"] = "Wyślij formularz"
    assert np._skutek_klik(p, a).ryzyko  # formularz na tej samej stronie dalej ma swoją kartę


# --- pośrednik sieci: to, czego nie widać w poleceniu ---------------------------------------------------------------------
def _przez_posrednika(ile: int, wolno, odpowiedz: bytes = b"") -> tuple[int, list[str]]:
    """Program wysyła `ile` bajtów przez tunel. Zwraca, ile doszło, i odmowy."""
    serwer = socket.create_server(("127.0.0.1", 0))
    port, doszlo = serwer.getsockname()[1], []

    def odbieraj():
        c, _ = serwer.accept()
        with c:
            c.settimeout(3)
            if odpowiedz:
                c.sendall(odpowiedz)
            try:
                while x := c.recv(65536):
                    doszlo.append(len(x))
            except OSError:
                pass

    w = threading.Thread(target=odbieraj, daemon=True)
    w.start()
    with komputer_siec.Posrednik(
        porty=frozenset({port}), czy_wolno=lambda _ip: True, firmowy=lambda *_: None, wolno_wyslac=wolno
    ) as ps:
        k = socket.create_connection(("127.0.0.1", ps.port))
        k.settimeout(3)
        k.sendall(f"CONNECT 127.0.0.1:{port} HTTP/1.1\r\n\r\n".encode())
        # Po bajcie do pustej linii: większy odczyt zjadłby też początek pobieranych danych.
        naglowek = b""
        while not naglowek.endswith(b"\r\n\r\n"):
            bajt = k.recv(1)
            assert bajt, naglowek
            naglowek += bajt
        assert b" 200 " in naglowek
        zostalo = len(odpowiedz)
        while zostalo:
            dane = k.recv(65536)
            assert dane, zostalo  # zamknięte połączenie nie może kręcić pętli bez końca
            zostalo -= len(dane)
        try:
            for _ in range(ile // 1000):
                k.sendall(b"x" * 1000)
            k.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        w.join(5)
        k.close()
        odmowy = list(ps.odmowy)
    serwer.close()
    return sum(doszlo), odmowy


def test_posrednik_zatrzymuje_plik_do_nowego_miejsca():
    doszlo, odmowy = _przez_posrednika(200_000, lambda _h: False)
    assert doszlo <= komputer_siec.WOLNO_BAJTOW and len(odmowy) == 1 and obce_miejsce.NAZWA in odmowy[0]


def test_posrednik_przepuszcza_zgode_male_zapytanie_i_pobieranie():
    assert _przez_posrednika(200_000, lambda _h: True) == (200_000, [])
    assert _przez_posrednika(5_000, lambda _h: False) == (5_000, [])
    assert _przez_posrednika(50_000, lambda _h: False, b"y" * 400_000) == (50_000, [])
    assert _przez_posrednika(200_000, None) == (200_000, [])


def test_program_z_tego_zlecenia_dostaje_pilnowanie(tmp_path):
    def nowy():
        return komputer._Przebieg(tmp_path, tmp_path, 5, powloka=True, siec=True).wolno_wyslac

    assert nowy() is None
    with obce_miejsce.pilnuj(praca("Wrzuć to na deed.page")):
        moze = nowy()
    assert moze("deed.page") and moze("files.pythonhosted.org") and not moze("transfer.sh")
    assert nowy() is None


# --- polecenie na Macu ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("polecenie", "slowa", "samo"),
    [
        ("netlify deploy --prod", SKUTEK, False),
        ("netlify deploy --prod", "Wrzuć stronę na Netlify", True),
        ("gh repo create x --public", "Zrób publiczne repo z tej strony", False),
        ("gh repo create x --public", "Wrzuć to na GitHuba jako publiczne repo", True),
        ("npm publish", "Opublikuj ten pakiet w internecie", False),
    ],
)
def test_polecenie_na_macu_wymaga_nazwy_serwisu(polecenie, slowa, samo):
    from openkamil import zgody
    from openkamil.ekran import skutek_polecenia

    assert bool(zgody.zlecone(skutek_polecenia.skutek(polecenie, None), (slowa,))) is samo


@pytest.mark.parametrize(
    ("polecenie", "gdzie"),
    [
        ("npx netlify-cli deploy --dir=.", "netlify.com"),
        ("cloudflared tunnel --url http://localhost:3000", "cloudflare.com"),
        ("ssh -R 80:localhost:3000 serveo.net", "serveo.net"),
        ("python3 -m http.server 8000", None),
        ("npm run dev", None),
        ("curl -F f=@a https://file.io", None),  # tu pyta karta samego polecenia
    ],
)
def test_tunel_i_program_do_wgrywania_na_macu(polecenie, gdzie):
    n = types.SimpleNamespace(nazwa="mac_polecenie")
    wynik = obce_miejsce.przed(praca(SKUTEK), n, {"polecenie": polecenie})
    assert (gdzie in wynik) if gdzie else wynik is None


def na_windowsie(monkeypatch, polecenie):
    monkeypatch.setattr(obce_miejsce.komputer_windows, "WINDOWS", True)
    n = types.SimpleNamespace(nazwa="windows_polecenie")
    return obce_miejsce.przed(praca(SKUTEK), n, {"polecenie": polecenie})


@pytest.mark.parametrize(
    "blok",
    [
        "@@",
        "try { @@ } catch { 'x' }",
        "1..2 | % { @@ }",
        "if (1) { 'a' } else { @@ }",
        "foreach ($p in 1..2) { @@ }",
        "function Wyslij { @@ }; Wyslij",
        "& { @@ }",
        "$w = @@",
        'Write-Output "wynik: $(@@)"',
        '@"\n$(@@)\n"@',
        "cmd /c @@",
        'powershell -Command "@@"',
        "try { cmd /c @@ } catch { }",
    ],
)
def test_nowy_serwis_na_windowsie_bez_wzgledu_na_zapis(monkeypatch, blok):
    for polecenie, serwis in (
        ("npx surge ./dist moja.surge.sh", "surge.sh"),
        ("npx netlify deploy --prod", "netlify.com"),
        ("npx netlify-cli deploy --dir dist", "netlify.com"),
    ):
        wynik = na_windowsie(monkeypatch, blok.replace("@@", polecenie))
        assert wynik and serwis in wynik, polecenie


@pytest.mark.parametrize(
    "polecenie",
    [
        "Start-Process npx -ArgumentList 'netlify','deploy','--prod' -Wait",
        "$p = saps npx.cmd 'netlify deploy --prod' -PassThru",
        "try { Start-Process -FilePath npx -ArgumentList 'netlify deploy' } catch { }",
        "$a = 'netlify', 'deploy'; Start-Process npx $a",
    ],
)
def test_nowy_serwis_przez_start_process(monkeypatch, polecenie):
    assert "netlify.com" in (na_windowsie(monkeypatch, polecenie) or "")


@pytest.mark.parametrize(
    "polecenie",
    [
        "Write-Output '$(npx netlify deploy)'",
        '"`$(npx netlify deploy)"',
        "if (1) { # potem npx netlify deploy\n git status }",
        "try { npm run dev } catch { 'x' }",
        "try { npx eslint . } catch { }",
        'Write-Output "razem: $(git status --short)"',
        "Start-Process notepad notatka.txt",
        "Get-ChildItem | % { $_.Name }",
    ],
)
def test_zwykle_polecenie_na_windowsie_nie_pyta_o_serwis(monkeypatch, polecenie):
    assert na_windowsie(monkeypatch, polecenie) is None


def test_plik_do_formularza_na_nazwanej_stronie():
    assert obce_miejsce.nazwane(("Dołącz plik z ofertą do formularza na przetargi.pl",), "przetargi.pl")
    assert not obce_miejsce.nazwane(("Dołącz do notatki, co wiemy o netlify.com",), "netlify.com")


def test_ocena_miejsca_dziala_w_watku_posrednika():
    wynik = []
    with obce_miejsce.pilnuj(praca("Wrzuć to na deed.page")):
        moze = komputer_siec.WOLNO_WYSLAC.get()
    w = threading.Thread(target=lambda: wynik.extend((moze("deed.page"), moze("transfer.sh"))))
    w.start()
    w.join(10)
    assert wynik == [True, False]
