"""Czy to kliknięcie wyda pieniądze, choć nazwa przycisku tego nie mówi: „Checkout”, „Do kasy”, napis w dowolnym języku.

Przejście do kasy kupuje, gdy widać łączną kwotę i wybraną zapłatę (zaznaczona opcja, wpisana albo zapisana karta, portfel,
BLIK, pobranie). Bez tego niczego jeszcze nie kupuje. Dowolny napis kupuje dopiero przy wpisanej karcie albo kodzie BLIK:
sama kwota i sposób zapłaty są też na fakturze, w panelu sklepu i w mailu o zamówieniu.
"""

from __future__ import annotations

import re

from openkamil.przegladarka import zakup

_SPOSOB = re.compile(
    r"(?<!\w)(kart[aąęy]|(credit|debit|bank)?\s?card|carte|tarjeta|carta|kreditkarte|visa|master ?card|maestro|amex|"
    r"american express|blik\w*|pay ?pal|(apple|google|shop|amazon|samsung) ?pay|przelew\w*|przelewy24|p24|payu|tpay|klarna|"
    r"paypo|twisto|(za )?pobrani\w*|przy odbiorze|gotówk\w*|cash|on delivery|cod|bank transfer|wire transfer|überweisung|"
    r"lastschrift|nachnahme|vorkasse|virement|contre remboursement|transferencia|contra ?reembolso|contrassegno|bonifico|"
    r"ideal|bancontact|dob[ií]rk\w+|revolut|wallet|portfel\w*)(?!\w)",
    re.I,
)
_O_ZAPLACIE = re.compile(r"payment|p[lł]atno[sś]|zap[lł]at|zahlung|paiement|metodo.?(di|de).?pag|betaal|platb", re.I)
# Karta podarunkowa, stałego klienta albo Dużej Rodziny niczego nie obciąża.
_INNA_KARTA = re.compile(
    r"podarunk|prezent|gift|lojaln|loyalty|sta[lł]ego klienta|klubow|member|rodziny|rabat|discount", re.I
)
_POLE_KARTY = re.compile(
    r"cc-(number|csc|exp)|card.?(number|details)|(numer|nr)\w*\s+karty|dane karty|kartennummer|num[eé]ro de (la )?(carte|"
    r"tarjeta)|numero (della )?carta|kaartnummer|(?<!\w)blik(?!\w)|secure (card|payment) input",
    re.I,
)
_POLE_KONTA = re.compile(r"(?<!\w)iban(?!\w)", re.I)  # numer konta wpisuje się też na fakturze
_ZAPISANA_KARTA = re.compile(
    r"[•●∙·*]{2,}[\s-]*\d{4}(?!\d)|(?<!\w)(ending( in| with)?|kończąc\w* się( na)?|endet auf|se terminant par|"
    r"que termina en|che termina con)\s+\d{4}(?!\d)",
    re.I,
)
_ETYKIETA = re.compile(
    r"^\W*(payment( method| type)?|pay(ing)? with|(metoda|spos[oó]b|forma) (p[lł]atności|zapłaty)|płatność|zahlungsart|"
    r"mode de paiement|(forma|método) de pago|metodo di pagamento|betaalmethode)\s*(:|$)\s*",
    re.I,
)
_KWOTA_NA_KONCU = r"\W*(\d[\d\s.,]*\D{0,6})?$"
DO_KASY = re.compile(
    r"^\W*((przejdź\s+)?do\s+kasy|przejdź\s+do\s+(zamówienia|realizacji(\s+zamówienia)?)|((proceed|go|continue|start)\s+"
    r"(to\s+)?)?(secure\s+)?checkout(\s+(now|securely))?|zur\s+kasse(\s+gehen)?|(naar\s+)?(de\s+)?kassa|afrekenen|"
    rf"(vai|procedi)\s+al(la\s+cassa|\s+checkout)|passer\s+à\s+la\s+caisse|(k|do)\s+pokladn\w+|до\s+каси){_KWOTA_NA_KONCU}",
    re.I,
)
# Złożenie zamówienia nazwane wprost: kupuje także wtedy, gdy jest zwykłym linkiem. „Jak złożyć zamówienie” to pomoc.
_SKLADA = re.compile(
    r"^\W*((złóż|zloz|złożyć|składam|skladam|potwierdź|potwierdz|potwierdzam|zatwierdź|zatwierdz|wyślij|wyslij|finalizuj|"
    r"sfinalizuj|zrealizuj|dokończ|place|submit|confirm|complete|finish|finali[sz]e|send)\s+((my|your|the|an|swoje|to|i)\s+)?"
    r"(zam[oó]wienie|zakupy?|order|purchase)|(kupuję|zamawiam)\s+i\s+płacę|(buy|order)\s+and\s+pay|"
    r"zam(awiam|ówienie)\s+z\s+obowiązkiem\s+zapłaty|zahlungspflichtig\s+bestellen|(bestellung\s+(aufgeben|abschicken))|"
    r"passer\s+(la\s+)?commande|(realizar|tramitar)\s+(el\s+)?pedido|invia\s+(l['’])?ordine|bestelling\s+plaatsen|"
    rf"(odeslat|odoslať)\s+objednávku)(\s+(now|teraz|i\s+(za)?płacę|i\s+zapłać|and\s+pay))?{_KWOTA_NA_KONCU}",
    re.I,
)
_OBOK = re.compile(  # przyciski obok zapłaty, które tylko coś pokazują albo zmieniają wybór
    r"^\W*(wybierz|zmień|edytuj|popraw|dodaj|pokaż|zobacz|ukryj|rozwiń|zwiń|zastosuj|użyj|wróć|powrót|cofnij|wstecz|anuluj|"
    r"zamknij|kopiuj|pomoc|więcej|szczegóły|usuń|zaloguj|wyloguj|szukaj|odśwież|przelicz|sprawdź|kontynuuj\s+zakupy|"
    r"zapisz(\s+(adres|dane|kartę))?\W*$|choose|select|change|edit|add|show|view|see|hide|expand|collapse|apply|use|back|"
    r"return|go\s+back|cancel|close|copy|help|more|details|remove|log|sign|search|refresh|update|learn|(continue|keep)\s+"
    r"shopping|save(\s+(address|card|details))?\W*$)(?!\w)|"
    r"(?<!\w)(ändern|bearbeiten|zurück|(aus)?wählen|modifier|retour|annuler|choisir|cambiar|editar|volver|elegir|modifica|"
    r"indietro|scegli|wijzigen|terug|kiezen|změnit|zpět|vybrat)(?!\w)",
    re.I,
)


def sklada_zamowienie(nazwa: str) -> bool:
    return bool(_SKLADA.search(nazwa))


def _wybrana_w_tekscie(tekst: str) -> bool:
    """„Płatność: BLIK”, „Payment method / Visa •••• 4242”. Spis kilku sposobów i logo kart w stopce to nie wybór."""
    if _ZAPISANA_KARTA.search(tekst):
        return True
    wiersze = [w for x in tekst.splitlines() if (w := " ".join(x.split()))]
    for i, w in enumerate(wiersze):
        if not (m := _ETYKIETA.search(w)):
            continue
        dalej = [w[m.end() :], *wiersze[i + 1 : i + 2]] if w[m.end() :] else wiersze[i + 1 : i + 3]
        if dalej and len(_SPOSOB.findall(dalej[0])) == 1 and len(dalej[0]) <= 60 and "," not in dalej[0]:
            if not any(len(x) <= 40 and _SPOSOB.search(x) for x in dalej[1:]):
                return True
    return False


def _to_zaplata(w: dict) -> bool:
    nazwa, pole, rodzaj = w.get("nazwa") or "", w.get("pole") or "", w.get("rodzaj")
    if _INNA_KARTA.search(f"{nazwa} {pole}"):
        return False
    if rodzaj == "wybor":
        return bool(nazwa and (_SPOSOB.search(nazwa) or _O_ZAPLACIE.search(pole)))
    return bool(_POLE_KARTY.search(f"{nazwa} {pole}") or _POLE_KONTA.search(f"{nazwa} {pole}"))


def krok_kupuje(nazwa: str, el: dict) -> bool:
    """Widać łączną kwotę i wybraną zapłatę, a to jest przejście do kasy. Przy wpisanej karcie albo kodzie BLIK także
    główny przycisk albo wysłanie tego formularza, jakkolwiek się nazywa, ale nie coś obok."""
    n = " ".join(nazwa.split())
    gdzie = el.get("okienko") or el.get("strona") or ""
    zaplata = [w for w in el.get("wybrane") or [] if _to_zaplata(w)]
    if not (zakup.podsumowanie(gdzie).razem and (zaplata or _wybrana_w_tekscie(gdzie))):
        return False
    if DO_KASY.search(n):
        return True
    karta = [
        w for w in zaplata if w.get("rodzaj") != "wybor" and _POLE_KARTY.search(f"{w.get('nazwa')} {w.get('pole')}")
    ]
    if not karta or el.get("rola") not in ("button", "link") or not re.search(r"[^\W\d_]", n) or _OBOK.search(n):
        return False
    wysyla_zamowienie = el.get("wysyla") and (not el.get("wlasne_pola") or any(w.get("w_formularzu") for w in karta))
    return bool(wysyla_zamowienie or el.get("glowny"))
