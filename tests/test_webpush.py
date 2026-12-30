"""Web Push: szyfrowanie wg RFC 8291, podpis VAPID wg RFC 8292, lista dozwolonych usług i klucz tylko dla właściciela."""

import base64
import json
import urllib.error

import pytest
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from openkamil import webpush
from openkamil.webpush import WebPush, adres_dozwolony, czysta_subskrypcja, zaszyfruj
from tests.system import tylko_wlasciciel


def b(s: str) -> bytes:
    return base64.urlsafe_b64decode(s.replace(" ", "") + "=" * (-len(s.replace(" ", "")) % 4))


def klucz_z(d: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(b(d), "big"), ec.SECP256R1())


# Przykład z dodatku A do RFC 8291: te same klucze, sól i tekst muszą dać te same bajty.
AS_PRYWATNY = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
UA_PRYWATNY = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
UA_PUBLICZNY = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
SOL = "DGv6ra1nlYgDCS1FRnbzlw"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"  # gitleaks:allow (jawny przykład z RFC 8291)
NAGLOWEK = "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"
SZYFROGRAM = "8pfeW0KbunFT06SuDKoJH9Ql87S1QUrdirN6GcG7sFz1y1sqLgVi1VhjVkHsUoEsbI_0LpXMuGvnzQ"


def test_szyfrowanie_daje_dokladnie_przyklad_z_rfc_8291():
    wynik = zaszyfruj(
        b"When I grow up, I want to be a watermelon",
        b(UA_PUBLICZNY),
        b(AUTH),
        efemeryczny=klucz_z(AS_PRYWATNY),
        sol=b(SOL),
    )
    assert wynik == b(NAGLOWEK) + b(SZYFROGRAM)


def odszyfruj_jak_telefon(cialo: bytes, ua: ec.EllipticCurvePrivateKey, auth: bytes) -> bytes:
    """Strona telefonu (przeglądarki): z nagłówka bierze sól i klucz serwera, z własnego klucza i `auth` składa klucz."""
    sol, rs, idlen = cialo[:16], int.from_bytes(cialo[16:20], "big"), cialo[20]
    assert rs == 4096
    as_pub = cialo[21 : 21 + idlen]
    ua_pub = ua.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    wspolny = ua.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub))
    ikm = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\x00" + ua_pub + as_pub).derive(wspolny)
    cek = HKDF(hashes.SHA256(), 16, sol, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, sol, b"Content-Encoding: nonce\x00").derive(ikm)
    tekst = AESGCM(cek).decrypt(nonce, cialo[21 + idlen :], None)
    assert tekst.endswith(b"\x02")
    return tekst[:-1]


def test_telefon_odszyfruje_losowo_zaszyfrowana_tresc_a_obcy_klucz_nie():
    ua, auth = ec.generate_private_key(ec.SECP256R1()), b"0123456789abcdef"
    ua_pub = ua.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    cialo = zaszyfruj("Kamil skończył".encode(), ua_pub, auth)
    assert odszyfruj_jak_telefon(cialo, ua, auth).decode() == "Kamil skończył"
    assert b"Kamil" not in cialo  # usługa push widzi tylko szyfrogram
    assert zaszyfruj(b"x", ua_pub, auth) != zaszyfruj(b"x", ua_pub, auth)  # za każdym razem inna sól i klucz
    with pytest.raises(InvalidTag):
        odszyfruj_jak_telefon(cialo, ec.generate_private_key(ec.SECP256R1()), auth)
    with pytest.raises(ValueError, match="za długa"):
        zaszyfruj(b"x" * 3000, ua_pub, auth)


def test_klucz_vapid_jest_prywatny_trwały_i_ma_postac_dla_przegladarki(tmp_path):
    w = WebPush(tmp_path / "dane")
    pub = w.klucz_publiczny()
    plik = tmp_path / "dane" / "vapid.pem"
    tylko_wlasciciel(plik)
    assert len(b(pub)) == 65 and b(pub)[0] == 4  # punkt P-256 bez kompresji
    assert WebPush(tmp_path / "dane").klucz_publiczny() == pub  # po restarcie ten sam klucz
    plik.write_text("to nie jest klucz")  # uszkodzony plik: nowy klucz zamiast awarii
    assert WebPush(tmp_path / "dane").klucz_publiczny() != pub
    tylko_wlasciciel(plik)


def test_podpis_vapid_sprawdza_sie_kluczem_publicznym_i_obejmuje_tylko_usluge_push(tmp_path):
    w = WebPush(tmp_path)
    naglowek = w._naglowek_vapid("https://fcm.googleapis.com/fcm/send/abc", teraz=1_000_000)
    assert naglowek.startswith("vapid t=") and f", k={w.klucz_publiczny()}" in naglowek
    token = naglowek.removeprefix("vapid t=").split(",")[0]
    h, c, sig = token.split(".")
    assert json.loads(b(h)) == {"typ": "JWT", "alg": "ES256"}
    assert json.loads(b(c)) == {
        "aud": "https://fcm.googleapis.com",
        "exp": 1_000_000 + 12 * 3600,
        "sub": "https://openkamil.com",
    }
    assert len(b(sig)) == 64
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b(w.klucz_publiczny()))
    r, s = int.from_bytes(b(sig)[:32], "big"), int.from_bytes(b(sig)[32:], "big")
    pub.verify(encode_dss_signature(r, s), f"{h}.{c}".encode(), ec.ECDSA(hashes.SHA256()))
    with pytest.raises(InvalidSignature):
        pub.verify(encode_dss_signature(r, s), f"{h}.{c}x".encode(), ec.ECDSA(hashes.SHA256()))


@pytest.mark.parametrize(
    ("adres", "ok"),
    [
        ("https://fcm.googleapis.com/fcm/send/abc", True),
        ("https://updates.push.services.mozilla.com/wpush/v2/abc", True),
        ("https://web.push.apple.com/abc", True),
        ("https://wns2-par02p.notify.windows.com/w/?token=x", True),
        ("http://fcm.googleapis.com/fcm/send/abc", False),  # bez szyfrowania połączenia
        ("https://fcm.googleapis.com.zly.example/abc", False),
        ("https://zly-fcm.googleapis.com.example/abc", False),
        ("https://evilfcm.googleapis.com/abc", False),  # tylko sama usługa, nie dowolny host o podobnej nazwie
        ("https://notfcm.googleapis.org/abc", False),
        ("https://fcm.googleapis.com@zly.example/abc", False),
        ("https://uzytkownik:haslo@fcm.googleapis.com/abc", False),
        ("https://fcm.googleapis.com:8443/abc", False),
        ("https://127.0.0.1/abc", False),
        ("https://localhost/abc", False),
        ("https://169.254.169.254/latest/meta-data", False),
        ("file:///etc/passwd", False),
        ("", False),
        (None, False),
        (12, False),
    ],
)
def test_telefon_nie_moze_kazac_komputerowi_laczyc_sie_z_dowolnym_adresem(adres, ok):
    assert adres_dozwolony(adres) is ok


def poprawna_subskrypcja(endpoint="https://fcm.googleapis.com/fcm/send/abc"):
    ua = ec.generate_private_key(ec.SECP256R1())
    pub = ua.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    kodek = lambda x: base64.urlsafe_b64encode(x).rstrip(b"=").decode()  # noqa: E731
    return {"endpoint": endpoint, "keys": {"p256dh": kodek(pub), "auth": kodek(b"0123456789abcdef")}}, ua


def test_subskrypcja_z_telefonu_jest_sprawdzana_i_odchudzana():
    sub, _ = poprawna_subskrypcja()
    sub["expirationTime"] = None
    sub["cokolwiek"] = "x" * 100000
    c = czysta_subskrypcja(sub)
    assert c is not None and set(c) == {"endpoint", "p256dh", "auth"}
    zly = [
        None,
        {},
        {"endpoint": sub["endpoint"]},
        {"endpoint": sub["endpoint"], "keys": {"p256dh": "AAAA", "auth": sub["keys"]["auth"]}},  # za krótki klucz
        {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["keys"]["p256dh"], "auth": "AAAA"}},
        {"endpoint": "https://zly.example/x", "keys": sub["keys"]},
        {"endpoint": sub["endpoint"], "keys": {"p256dh": "A" * 87, "auth": sub["keys"]["auth"]}},  # nie leży na krzywej
    ]
    for z in zly:
        assert czysta_subskrypcja(z) is None


class AtrapaOdpowiedzi:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class AtrapaOtwieracza:
    def __init__(self, wynik):
        self.wynik, self.zapytania = wynik, []

    def open(self, req, timeout=None):
        self.zapytania.append((req, timeout))
        if isinstance(self.wynik, Exception):
            raise self.wynik
        return AtrapaOdpowiedzi(self.wynik)


def test_wysylka_idzie_do_uslugi_push_z_podpisem_i_bez_tresci_jawnej(tmp_path, monkeypatch):
    sub, ua = poprawna_subskrypcja()
    c = czysta_subskrypcja(sub)
    otw = AtrapaOtwieracza(201)
    monkeypatch.setattr(webpush, "_otwieracz", otw)
    w = WebPush(tmp_path)
    assert w.wyslij(c, {"tekst": "Kamil skończył", "tag": "z1"}, pilne=True) == "ok"
    ((req, limit),) = otw.zapytania
    assert req.full_url == sub["endpoint"] and req.get_method() == "POST" and 0 < limit <= 15
    naglowki = {k.lower(): v for k, v in req.header_items()}
    assert naglowki["content-encoding"] == "aes128gcm" and naglowki["urgency"] == "high" and int(naglowki["ttl"]) > 0
    assert naglowki["authorization"].startswith("vapid t=")
    assert b"Kamil" not in req.data
    odszyfrowane = odszyfruj_jak_telefon(req.data, ua, b"0123456789abcdef")
    assert json.loads(odszyfrowane) == {"tekst": "Kamil skończył", "tag": "z1"}


@pytest.mark.parametrize(
    ("odpowiedz", "oczekiwane"),
    [
        (urllib.error.HTTPError("https://x", 404, "n", {}, None), "wygasla"),
        (urllib.error.HTTPError("https://x", 410, "g", {}, None), "wygasla"),
        (urllib.error.HTTPError("https://x", 429, "t", {}, None), "blad"),
        (urllib.error.HTTPError("https://x", 503, "s", {}, None), "blad"),
        (urllib.error.HTTPError("https://x", 302, "r", {}, None), "blad"),  # przekierowań nie wykonujemy
        (urllib.error.URLError("brak sieci"), "blad"),
        (TimeoutError(), "blad"),
        (500, "blad"),
    ],
)
def test_wygasla_subskrypcja_jest_oznaczana_a_chwilowy_blad_nie(tmp_path, monkeypatch, odpowiedz, oczekiwane):
    monkeypatch.setattr(webpush, "_otwieracz", AtrapaOtwieracza(odpowiedz))
    c = czysta_subskrypcja(poprawna_subskrypcja()[0])
    assert WebPush(tmp_path).wyslij(c, {"tekst": "x"}) == oczekiwane


def test_adres_spoza_listy_nigdy_nie_jest_wolany(tmp_path, monkeypatch):
    otw = AtrapaOtwieracza(201)
    monkeypatch.setattr(webpush, "_otwieracz", otw)
    c = czysta_subskrypcja(poprawna_subskrypcja()[0])
    assert WebPush(tmp_path).wyslij({**c, "endpoint": "https://127.0.0.1/x"}, {"tekst": "x"}) == "wygasla"
    assert otw.zapytania == []


def test_przekierowanie_nie_jest_wykonywane():
    import urllib.request

    req = urllib.request.Request("https://fcm.googleapis.com/x")
    assert webpush._BezPrzekierowan().redirect_request(req, None, 302, "F", {}, "http://127.0.0.1/") is None
