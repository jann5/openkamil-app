"""„Zatrzymaj” i dopisek w trakcie w wykonawcy: prawdziwy proces (udawany program AI) kończy się w kilka sekund,
a dopisek idzie dalszym ciągiem tej samej sesji."""

import json
import threading
import time

from test_wykonawca import srodowisko, zaloguj  # noqa: F401  (fikstura)

from openkamil import wykonawca as w
from openkamil.sterowanie import Sterowanie, nota_dopisku
from openkamil.wykonawca import wykonaj_tekst


def wznowienia(d):
    plik = d / "wznowienia.jsonl"
    return [json.loads(x) for x in plik.read_text().splitlines()] if plik.exists() else []


def test_zatrzymaj_konczy_dzialajacy_program_ai(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    st = Sterowanie(1)
    threading.Timer(1.0, st.zatrzymaj).start()
    start = time.monotonic()
    wynik = wykonaj_tekst("SLEEP długi raport", usluga=u, katalog_pracy=d, sterowanie=st)
    assert time.monotonic() - start < 6  # program AI śpi 60 s, a zlecenie kończy się zaraz po „Zatrzymaj”
    assert wynik.tekst == w.ZATRZYMANE
    assert wznowienia(d) == []  # po zatrzymaniu żadnego dalszego ciągu


def test_dopisek_po_odpowiedzi_idzie_dalszym_ciagiem_tej_samej_sesji(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    st = Sterowanie(2)
    prawdziwy, przebiegi = w._przebieg, []

    def przebieg(*a, **k):
        p = prawdziwy(*a, **k)
        if not przebiegi:  # osoba dopisuje, gdy pierwszy przebieg właśnie się kończy: model już tego nie zobaczył
            st.dopisz("dodaj też kwoty brutto")
        przebiegi.append(p)
        return p

    monkeypatch.setattr(w, "_przebieg", przebieg)
    wynik = wykonaj_tekst("Zestawienie faktur", usluga=u, katalog_pracy=d, sterowanie=st)
    (wz,) = wznowienia(d)
    assert wz["sesja"] == "sess-claude" and wz["prompt"] == nota_dopisku(["dodaj też kwoty brutto"])
    assert wynik.tekst == "Raport gotowy: 3 arkusze zebrane, wykres w pliku."


def test_dopisek_sprzed_startu_jest_od_razu_w_poleceniu(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    st = Sterowanie(2)
    st.dopisz("dodaj też kwoty brutto")  # czekał na start (kolejka), więc nie potrzeba dla niego drugiej tury
    wynik = wykonaj_tekst("Zestawienie faktur", usluga=u, katalog_pracy=d, sterowanie=st)
    assert wznowienia(d) == [] and st.dopiski[0].dostarczona
    assert wynik.tekst == "odpowiedź claude"


def test_bez_sterowania_jak_dawniej(srodowisko):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    assert wykonaj_tekst("Cześć", usluga=u, katalog_pracy=d).tekst == "odpowiedź claude"


def test_zatrzymaj_w_oknie_aplikacji_i_przebieg_pod_odpowiedzia(srodowisko):  # noqa: F811
    from test_wykonawca import H

    from openkamil.ai import api

    c, u, _ = srodowisko
    zaloguj(c, u, "claude")
    wynik: dict = {}

    def zlec():
        r = c.post("/ai/zlecenie", json={"tekst": "SLEEP długi raport", "zlecenie": "z-okno-1"}, headers=H)
        wynik.update(r.json())

    t = threading.Thread(target=zlec)
    t.start()
    for _ in range(100):
        if c.get("/ai/zlecenie/z-okno-1/postep", headers=H).json()["pracuje"]:
            break
        time.sleep(0.05)
    r = c.post("/ai/zlecenie/z-okno-1/zatrzymaj", headers=H)
    assert r.status_code == 200 and r.json() == {"ok": True, "tekst": api.ZATRZYMUJE_OKNO}
    t.join(10)
    assert not t.is_alive()
    assert wynik["tekst"] == w.ZATRZYMANE and wynik["zatrzymane"] is True
    # Zapis pracy pod odpowiedzią: czas i model (bez wyboru: domyślny, nie najmocniejszy z planu).
    assert wynik["przebieg"]["model"] == "Sonnet 5.6" and wynik["przebieg"]["sekundy"] > 0
    # Po końcu: nic nie pracuje, a drugie „Zatrzymaj” mówi, że jest za późno.
    assert c.get("/ai/zlecenie/z-okno-1/postep", headers=H).json()["pracuje"] is False
    assert c.post("/ai/zlecenie/z-okno-1/zatrzymaj", headers=H).json() == {"ok": False, "tekst": api.ZA_POZNO}


def test_zatrzymaj_w_oknie_tylko_z_tego_komputera(srodowisko):  # noqa: F811
    from test_wykonawca import H

    c, _, _ = srodowisko
    r = c.post("/ai/zlecenie/z1/zatrzymaj", headers={**H, "Origin": "https://example.com"})
    assert r.status_code == 403
