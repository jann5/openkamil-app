"""NIP i konto firmy: cyfry kontrolne oraz wykaz podatników VAT Ministerstwa Finansów (biała lista).

Użycie: python sprawdz.py --nip 1234567890 [--konto "PL12 3456 ..."] [--data 2026-01-31]
"""

import argparse
import json
import re
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

ADRES = "https://wykazpodatnikowvat.mf.gov.pl/api/search/nip/{nip}?date={data}"


def nip_ok(nip):
    if not re.fullmatch(r"\d{10}", nip):
        return False
    return sum(int(a) * b for a, b in zip(nip, (6, 5, 7, 2, 3, 4, 5, 6, 7), strict=False)) % 11 == int(nip[9])


def konto_ok(k):
    return bool(re.fullmatch(r"\d{26}", k)) and int(k[2:] + "2521" + k[:2]) % 97 == 1


def na_liscie(konto, lista):
    """Zwykłe konto wprost, a wirtualne według maski z wykazu (np. XX10101010YYY123XXXXXXXXXXX: X i Y to dowolne)."""
    for wzor in lista:
        w = re.sub(r"\s", "", str(wzor)).upper()
        if len(w) == len(konto) and all(a == b or a in "XY" for a, b in zip(w, konto, strict=True)):
            return True
    return False


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--nip", required=True)
    a.add_argument("--konto", default="")
    a.add_argument("--data", default=f"{datetime.now(ZoneInfo('Europe/Warsaw')):%Y-%m-%d}")
    o = a.parse_args()
    nip = re.sub(r"\D", "", o.nip)
    konto = re.sub(r"\D", "", o.konto)
    print(f"NIP {nip}: {'cyfra kontrolna w porządku' if nip_ok(nip) else 'NIEPOPRAWNY'}")
    if o.konto:
        print(f"Konto {konto}: {'cyfry kontrolne w porządku' if konto_ok(konto) else 'NIEPOPRAWNE'}")
    if not nip_ok(nip):
        raise SystemExit("Popraw NIP i uruchom jeszcze raz.")
    try:
        with urllib.request.urlopen(ADRES.format(nip=nip, data=o.data), timeout=30) as r:  # noqa: S310
            wynik = json.load(r)["result"]
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Wykaz nie odpowiedział (kod {e.code}): {e.read().decode('utf-8', 'replace')[:300]}") from e
    except (OSError, ValueError, KeyError) as e:
        raise SystemExit(f"Wykaz nie odpowiedział: {e}. Firma NIE jest sprawdzona.") from e
    f = wynik.get("subject")
    print(f"Wykaz podatników VAT na dzień {o.data}, identyfikator zapytania: {wynik.get('requestId')}")
    if not f:
        raise SystemExit("Tej firmy NIE MA w wykazie podatników VAT.")
    print(f"Nazwa: {f.get('name')}")
    print(f"Status VAT: {f.get('statusVat')}")
    print(f"Adres: {f.get('workingAddress') or f.get('residenceAddress')}")
    print(f"KRS: {f.get('krs') or 'brak'}, REGON: {f.get('regon') or 'brak'}")
    lista = f.get("accountNumbers") or []
    print(f"Konta w wykazie: {len(lista)}")
    if konto:
        print("Podane konto JEST w wykazie." if na_liscie(konto, lista) else "Podanego konta NIE MA w wykazie.")


if __name__ == "__main__":
    main()
