"""Film składa się naprawdę: krótkie, małe filmy z obrazów i dźwięków zrobionych w teście, potem odczyt gotowego pliku."""

from fractions import Fraction

import av
import numpy as np
import pytest
from PIL import Image

from openkamil import film, film_obraz
from openkamil import film_dzwiek as fd
from openkamil import film_napisy as fn
from openkamil.pamiec import BladPamieci

CEL = (320, 180)
CZERWONY, ZIELONY, NIEBIESKI = (220, 20, 20), (20, 180, 30), (20, 40, 220)


@pytest.fixture(autouse=True)
def maly_film(monkeypatch):
    monkeypatch.setattr(film_obraz, "FORMATY", {"poziom": CEL, "pion": (180, 320), "kwadrat": (180, 180)})
    try:
        film.koder()
    except BladPamieci:  # serwer testów bez kodera systemu: kodek wbudowany w FFmpeg, droga ta sama
        monkeypatch.setattr(film, "KODERY", (("mpeg4", {}),))


def zdjecie(k, nazwa, kolor, rozmiar=(640, 360)):
    Image.new("RGB", rozmiar, kolor).save(k / nazwa)
    return k / nazwa


def ton(k, nazwa, sekundy, hz=440, moc=0.3, od=0.0):
    t = np.arange(round(sekundy * fd.HZ)) / fd.HZ
    x = np.where(t >= od, np.sin(2 * np.pi * hz * t) * moc, 0).astype(np.float32)
    with av.open(str(k / nazwa), "w", format="ipod") as m:
        z = fd.Zapis(m, 1)
        z.dopisz(x[:, None])
        z.koniec()
    return k / nazwa


def klip(k, nazwa, kolory, sekundy=1.0, rozmiar=(320, 180), obrot=0, z_dzwiekiem=False):
    """Po jednym kolorze na każdą `sekundy`."""
    with av.open(str(k / nazwa), "w") as m:
        s = m.add_stream("mpeg4", rate=30)
        s.width, s.height, s.pix_fmt, s.bit_rate = *rozmiar, "yuv420p", 2_000_000
        a = fd.Zapis(m, 1) if z_dzwiekiem else None
        n = 0
        for kolor in kolory:
            obraz = kolor if isinstance(kolor, Image.Image) else Image.new("RGB", rozmiar, kolor)
            for _ in range(round(sekundy * 30)):
                f = av.VideoFrame.from_image(obraz).reformat(format="yuv420p")
                f.pts, f.time_base = n, Fraction(1, 30)
                m.mux(s.encode(f))
                n += 1
        m.mux(s.encode())
        if a:
            t = np.arange(round(n / 30 * fd.HZ)) / fd.HZ
            a.dopisz((np.sin(2 * np.pi * 300 * t) * 0.3).astype(np.float32)[:, None])
            a.koniec()
    if obrot:
        _obroc(k / nazwa, obrot)
    return k / nazwa


def _obroc(plik, stopnie):
    """Wpisuje w MP4 macierz „obróć o tyle w prawo”, tak jak robi to telefon trzymany pionowo."""
    d = bytearray(plik.read_bytes())
    i = d.index(b"tkhd") + 4 + 4 + 20 + 16  # wersja 0: czasy, numer, długość, warstwa, głośność
    c, s = {90: (0, 1), 180: (-1, 0), 270: (0, -1)}[stopnie]
    m = [c, s, 0, -s, c, 0, 0, 0, 1]
    for j, x in enumerate(m):
        d[i + 4 * j : i + 4 * j + 4] = (x * (1 << 30 if j % 3 == 2 else 1 << 16)).to_bytes(4, "big", signed=True)
    plik.write_bytes(d)


def zloz(tmp_path, plan, postep=None):
    film.uloz(plan)
    (tmp_path / "t").mkdir(exist_ok=True)
    return film.zloz(plan, tmp_path / "wynik.mp4", tmp_path / "t", postep or film.Postep())


def barwa(plik, t, x=0.5, y=0.5):
    img = next(film.klatki_z_pliku(plik, [t]))[1]
    return img.getpixel((int(img.width * x), int(img.height * y)))


def blisko(a, b, ile=30):
    return all(abs(x - y) <= ile for x, y in zip(a, b, strict=True))


def glosnosc_w(plik, a, b):
    return float(np.sqrt(np.mean(fd.wczytaj(plik, a, b) ** 2)))


def test_zdjecia_plansza_klip_i_lektor_w_jednym_pliku(tmp_path):
    k = tmp_path
    u = film.Ujecie
    plan = film.Plan(
        [
            u(zdjecie(k, "a.png", CZERWONY), sekundy=1.5),
            u(tekst="Nowa oferta\nod stycznia", tlo="#14B41E", sekundy=1.5),
            u(klip(k, "k.mp4", [NIEBIESKI, CZERWONY]), do=1.0, lektor=film.Glos(ton(k, "l.m4a", 1.2), "Jedno zdanie.")),
        ],
        muzyka=ton(k, "m.m4a", 1.0, 220),
        limit=10**9,
    )
    w = zloz(k, plan)
    assert w.sekundy == pytest.approx(1.5 + 1.5 + 1.2 + 2 * film.ODDECH_S, abs=0.1)
    assert blisko(barwa(w.plik, 0.7), CZERWONY)
    assert blisko(barwa(w.plik, 2.5, 0.05, 0.05), (20, 180, 30))
    assert blisko(barwa(w.plik, 3.9, 0.5, 0.3), NIEBIESKI)
    assert blisko(barwa(w.plik, 4.7, 0.5, 0.3), NIEBIESKI)  # klip krótszy niż lektor: stoi, a nie leci w wycięte
    assert [n.tekst for n in w.napisy] == ["Jedno zdanie."] and w.napisy[0].od >= 3.0
    with av.open(str(w.plik)) as m:
        v, a = m.streams.video[0], m.streams.audio[0]
        assert (v.width, v.height) == CEL and v.codec_context.pix_fmt == "yuv420p" and a.codec_context.name == "aac"
    dane = w.plik.read_bytes()
    assert dane.index(b"moov") < dane.index(b"mdat")  # otwiera się od razu, bez pobrania całości
    assert w.arkusz[:2] == b"\xff\xd8"


def test_koder_nigdy_nie_jest_z_biblioteki_gpl():
    assert not [n for n, _ in film.KODERY if "264" in n and "x264" in n or "x265" in n]


@pytest.mark.parametrize(("obrot", "rog"), [(90, (0.9, 0.1)), (180, (0.9, 0.9)), (270, (0.1, 0.9))])
def test_klip_z_telefonu_stoi_prosto(tmp_path, obrot, rog):
    """Telefon zapisuje obraz bokiem i dopisuje obrót. Lewy górny róg zapisu ląduje tam, gdzie widzi go człowiek."""
    obraz = Image.new("RGB", (320, 180), "white")
    obraz.paste(CZERWONY, (0, 0, 100, 60))
    plik = klip(tmp_path, "tel.mp4", [obraz], obrot=obrot)
    cel = (180, 320) if obrot != 180 else CEL
    kl = film_obraz.Klip(plik, cel)
    img = kl.klatka(0.2)
    kl.zamknij()
    assert img.size == cel
    assert blisko(img.getpixel((int(cel[0] * rog[0]), int(cel[1] * rog[1]))), CZERWONY, 60)
    assert blisko(img.getpixel((int(cel[0] * (1 - rog[0])), int(cel[1] * (1 - rog[1])))), (255, 255, 255), 40)
    z_pliku = next(film.klatki_z_pliku(plik, [0.2]))[1]
    assert (z_pliku.height > z_pliku.width) == (cel[1] > cel[0])


def test_pionowe_zdjecie_w_poziomym_filmie_jest_cale(tmp_path):
    obraz = Image.new("RGB", (360, 640), "white")
    obraz.paste(CZERWONY, (0, 0, 360, 60))
    obraz.save(tmp_path / "p.png")
    film_pion = film_obraz.Nieruchome(film_obraz.otworz_obraz(tmp_path / "p.png", 640), CEL, 2, ruch=1).klatka(0)
    assert blisko(film_pion.getpixel((160, 4)), CZERWONY)  # góra zdjęcia nie została odcięta


def test_muzyka_cichnie_pod_mowa_i_na_koncu(tmp_path):
    k = tmp_path
    plan = film.Plan(
        [
            film.Ujecie(zdjecie(k, "a.png", CZERWONY), sekundy=3),
            film.Ujecie(zdjecie(k, "b.png", ZIELONY), lektor=film.Glos(ton(k, "l.m4a", 3, moc=0.0005, od=0))),
            film.Ujecie(zdjecie(k, "c.png", ZIELONY), sekundy=4),
        ],
        muzyka=ton(k, "m.m4a", 1.0, 220),
    )
    # Prawie niesłyszalny „lektor” o normalnej głośności po wyrównaniu nie istnieje, więc mierzymy sam mechanizm ścieżki.
    s = fd.Sciezka(k / "s.raw", 10)
    x = np.zeros((3 * fd.HZ, 2), np.float32)
    x[:] = 0.2
    s.dodaj(x, 3, mowa=True)
    m = fd.Muzyka(plan.muzyka, 1.0, s)
    cz = [float(np.sqrt(np.mean(m.kawalek(i * fd.HZ, (i + 1) * fd.HZ) ** 2))) for i in range(10)]
    s.zamknij()
    assert cz[4] < cz[1] * 0.45 and cz[8] > cz[4] * 1.5
    assert cz[9] < cz[8]


def test_lektor_dluzszy_niz_obrazy_nie_jest_uciety(tmp_path):
    k = tmp_path
    zdj = [film.Ujecie(zdjecie(k, f"{i}.png", CZERWONY)) for i in range(3)]
    plan = film.Plan(zdj, lektor=film.Glos(ton(k, "l.m4a", 15)))
    film.uloz(plan)
    assert plan.sekundy == pytest.approx(15 + 2 * film.ODDECH_S, abs=0.1)
    assert max(u.ile for u in zdj) - min(u.ile for u in zdj) < 0.1
    plan = film.Plan([film.Ujecie(zdj[0].plik, sekundy=2)], lektor=film.Glos(k / "l.m4a"))
    film.uloz(plan)
    assert plan.sekundy > 15 and "dłuższy niż obrazy" in plan.uwagi[0]


def test_dzwiek_klipu_zostaje_a_wyciszony_znika(tmp_path):
    plik = klip(tmp_path, "k.mp4", [CZERWONY, ZIELONY], z_dzwiekiem=True)
    w = zloz(tmp_path, film.Plan([film.Ujecie(plik, od=0.5)]))
    assert w.sekundy == pytest.approx(1.5, abs=0.1) and glosnosc_w(w.plik, 0.3, 1.2) > 0.05
    w = zloz(tmp_path, film.Plan([film.Ujecie(plik, glosno=0)]))
    assert not fd.ma_dzwiek(w.plik)


@pytest.mark.parametrize("rodzaj", ["przenikanie", "czern", "ciecie"])
def test_przejscia(tmp_path, rodzaj):
    a, b = zdjecie(tmp_path, "a.png", CZERWONY), zdjecie(tmp_path, "b.png", NIEBIESKI)
    plan = film.Plan([film.Ujecie(a, sekundy=2), film.Ujecie(b, sekundy=2)], przejscie=rodzaj)
    film.uloz(plan)
    kl = film.Klatki(plan, [])
    w_polowie = [kl.klatka(t) for t in (1.9, 2.0 + film.PRZEJSCIA[rodzaj] / 2, 3.0)]
    kl.zamknij()
    srodek = w_polowie[1].getpixel((160, 90))
    assert blisko(w_polowie[0].getpixel((160, 90)), CZERWONY) and blisko(w_polowie[2].getpixel((160, 90)), NIEBIESKI)
    if rodzaj == "czern":
        assert sum(srodek) < 60
    elif rodzaj == "przenikanie":
        assert 80 < srodek[0] < 160 and 80 < srodek[2] < 160
    else:
        assert blisko(srodek, NIEBIESKI)


def test_zatrzymanie_konczy_prace_i_nie_zostawia_pliku(tmp_path):
    ile = 0

    def stop():
        nonlocal ile
        ile += 1
        return ile > 6

    plan = film.Plan([film.Ujecie(zdjecie(tmp_path, "a.png", CZERWONY), sekundy=20)])
    with pytest.raises(film.Przerwany):
        zloz(tmp_path, plan, film.Postep(stop))
    assert not (tmp_path / "wynik.mp4").exists()


def test_za_dlugi_film_na_to_miejsce_mowi_co_dalej(tmp_path):
    plan = film.Plan([film.Ujecie(zdjecie(tmp_path, "a.png", CZERWONY), sekundy=600)], limit=25 * 1024**2)
    with pytest.raises(BladPamieci, match="podziel go na części"):
        zloz(tmp_path, plan)
    with pytest.raises(BladPamieci, match="podziel na części"):
        film.uloz(film.Plan([film.Ujecie(tekst="x", sekundy=1200), film.Ujecie(tekst="y", sekundy=60)]))


def test_uszkodzony_klip_i_zdjecie(tmp_path):
    (tmp_path / "zly.mp4").write_bytes(b"to nie film" * 100)
    (tmp_path / "zly.png").write_bytes(b"to nie obraz")
    with pytest.raises(BladPamieci, match="MP4"):
        film.uloz(film.Plan([film.Ujecie(tmp_path / "zly.mp4")]))
    plan = film.Plan([film.Ujecie(tmp_path / "zly.png")])
    film.uloz(plan)
    with pytest.raises(BladPamieci, match="zly.png"):
        film.szkic(plan)


def test_napisy_z_pliku_srt_i_vtt(tmp_path):
    srt = "1\n00:00:00,500 --> 00:00:02,000\n<i>Zażółć</i> gęślą\n\n2\n00:00:02,500 --> 00:00:04,000\njaźń\n"
    (tmp_path / "a.srt").write_bytes(srt.encode("cp1250"))
    (tmp_path / "b.vtt").write_text("WEBVTT\n\n00:00.500 --> 00:02.000 align:start\nHello\n", encoding="utf-8")
    a = fn.z_pliku(tmp_path / "a.srt")
    assert [(n.od, n.do, n.tekst) for n in a] == [(0.5, 2.0, "Zażółć gęślą"), (2.5, 4.0, "jaźń")]
    assert fn.z_pliku(tmp_path / "b.vtt")[0].tekst == "Hello"
    (tmp_path / "c.srt").write_text("nic tu nie ma")
    with pytest.raises(BladPamieci):
        fn.z_pliku(tmp_path / "c.srt")


def test_znany_tekst_ulozony_po_pauzach():
    """Dwa zdania z przerwą w nagraniu: drugie zaczyna się tam, gdzie głos wraca, nie w połowie przerwy."""
    x = np.zeros(6 * fd.HZ, np.float32)
    t = np.arange(2 * fd.HZ) / fd.HZ
    x[: 2 * fd.HZ] = x[4 * fd.HZ :] = np.sin(2 * np.pi * 200 * t) * 0.3
    n = fn.uloz("Pierwsze zdanie jest tutaj. Drugie zdanie jest potem.", x, fd.HZ)
    assert [z.tekst for z in n] == ["Pierwsze zdanie jest tutaj.", "Drugie zdanie jest potem."]
    assert n[0].do <= 3.0 and n[1].od == pytest.approx(4.0, abs=0.35)


def test_napisy_mieszcza_sie_i_nie_nachodza_na_siebie():
    dlugi = "To jest bardzo długie zdanie, które ma wiele słów i na pewno nie zmieści się na ekranie telefonu w jednym kawałku. "
    kawalki = fn.w_czasie(dlugi * 2, 0, 20)
    assert all(len(n.tekst) <= 80 for n in kawalki) and " ".join(n.tekst for n in kawalki) == (dlugi * 2).strip()
    u = fn.uporzadkuj([fn.Napis(0, 3, "a"), fn.Napis(2, 5, "b"), fn.Napis(9, 12, "c")], 10)
    assert all(x.do <= y.od + 1e-6 for x, y in zip(u, u[1:], strict=False)) and u[-1].do <= 10


def test_brakujace_znaki_w_czcionce():
    assert film_obraz.bez_znakow("Zażółć gęślą jaźń 100 € „tak” → 25%") == ""
    assert film_obraz.bez_znakow("Cześć 𓀀") == "𓀀"


def test_napis_lamie_sie_rowno_i_nie_konczy_wiersza_jedna_litera():
    font = film_obraz.czcionka(46, True)
    dwa = film_obraz.lam("Potem tydzień wśród zielonych wzgórz, bez pośpiechu i bez tłumów.", font, 1536)
    assert len(dwa) == 2 and not dwa[0].endswith(" i")
    assert font.getlength(dwa[1]) > font.getlength(dwa[0]) * 0.6
    assert film_obraz.lam("Krótko.\nDalej.", font, 1536) == ["Krótko.", "Dalej."]


def test_za_krotka_mowa_na_tyle_zdjec_jest_w_uwagach(tmp_path):
    a = zdjecie(tmp_path, "a.png", CZERWONY)
    plan = film.Plan([film.Ujecie(a) for _ in range(3)], lektor=film.Glos(ton(tmp_path, "l.m4a", 3.5)))
    film.uloz(plan)
    assert any("migną" in x for x in plan.uwagi)


@pytest.mark.parametrize(("system", "slowo"), [("win32", "Media Feature Pack"), ("linux", "prezentacja_utworz")])
def test_bez_dzialajacego_kodera_czlowiek_wie_co_dalej(monkeypatch, system, slowo):
    monkeypatch.setattr(film, "KODERY", (("nie_ma_takiego", {}),))
    monkeypatch.setattr(film.sys, "platform", system)
    with pytest.raises(film.BladPamieci, match=slowo):
        film.koder()
