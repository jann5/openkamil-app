"""Formularz w Teams: wszystkie pola na jednej karcie i jeden przycisk „Wyślij”.

Tu jest tylko rysowanie i odczyt pól. Co wolno wpisać, kto może wysłać i co dalej, wie `formularz.py`."""

from __future__ import annotations

from openkamil import formularz, pytania
from openkamil.jezyk_okna import wersja
from openkamil.kanaly import slowa_kart
from openkamil.kanaly.slack_formularz import NIE_ZGADUJE

SAM = "sam"  # „Zdecyduj sam” w danych przycisku


def _pole(a: pytania.Ankieta, i: int, p: pytania.Pytanie) -> dict:
    j = slowa_kart.w_jezyku(a)
    etykieta = p.tekst.translate({91: "(", 93: ")"})  # etykieta czyta Markdown: bez linku-pułapki
    # Kartę na kanale widzą też inni, więc propozycja zostaje u Kamila (`_wartosci`).
    propozycja = "" if a.prywatne else p.propozycja
    pole = {"id": f"pole_{i}", "label": etykieta, **({"value": propozycja} if propozycja else {})}
    if p.rodzaj == formularz.PLIK:  # karta w Teams nie ma pola na plik
        return {"type": "TextBlock", "text": f"{etykieta}: {j('dołącz plik do wiadomości')}", "wrap": True}
    if p.cel:
        return {"type": "TextBlock", "text": slowa_kart.haslo_na_karcie(a, p), "wrap": True}
    if p.opcje:
        slowa = j if p.rodzaj == formularz.TAK_NIE else str
        opcje = [{"title": slowa(o), "value": str(n)} for n, o in enumerate(p.opcje)]
        kilka = p.rodzaj == formularz.WYBOR_KILKA
        zaznaczone = propozycja.split(formularz.KILKA) if kilka else [propozycja]
        if numery := [str(n) for n, o in enumerate(p.opcje) if o in zaznaczone]:
            pole["value"] = ",".join(numery)
        wiele = {"isMultiSelect": True} if kilka else {}
        return {"type": "Input.ChoiceSet", **pole, **wiele, "choices": opcje, "placeholder": j("Wybierz")}
    if p.rodzaj in ("data", "godzina"):
        return {"type": "Input.Date" if p.rodzaj == "data" else "Input.Time", **pole}
    return {"type": "Input.Text", **pole, "maxLength": pytania.MAX_WLASNA, "isMultiline": p.rodzaj == "dlugi_tekst"}


def karta(a: pytania.Ankieta) -> dict:
    from openkamil.kanaly.teams import PYTANIE, _drobny, _karta, _surowy, _wykonaj

    j, dane = slowa_kart.w_jezyku(a), {"a": a.id, "n": 0}
    body = [_drobny("💬 " + slowa_kart.licznik_pytan(a)), _surowy((a.tytul, True))]
    for i, p in enumerate(a.pytania):
        body.append(_pole(a, i, p))
        if p.na_zewnatrz and not p.cel:
            body.append(_drobny(j(NIE_ZGADUJE)))
    przyciski = [
        _wykonaj(j("Wyślij"), PYTANIE, dane),
        _wykonaj(slowa_kart.zdecyduj_sam(a), PYTANIE, {**dane, SAM: "1"}),
    ]
    return _karta([*body, {"type": "ActionSet", "actions": przyciski}])


def _wartosci(a: pytania.Ankieta, dane: dict) -> dict[int, str]:
    wynik: dict[int, str] = {}
    for i, p in enumerate(a.pytania):
        w = str(dane.get(f"pole_{i}") or "")
        if p.opcje:
            w = formularz.KILKA.join(p.opcje[int(n)] for n in w.split(",") if n.isdigit() and int(n) < len(p.opcje))
        if not w and a.prywatne and not p.na_zewnatrz:
            w = p.propozycja  # na karcie jej nie było widać; to, co wychodzi na zewnątrz, zostaje puste
        wynik[i] = w
    return wynik


def klik(a: pytania.Ankieta, dane: dict, kto: str) -> formularz.WynikFormularza:
    """„Wyślij” albo „Zdecyduj sam”. Błąd mówi, którego pola dotyczy; wpisane wartości zostają na karcie."""
    if dane.get(SAM):
        return formularz.zdecyduj_sam(a.id, kto)
    r = formularz.wyslij(a.id, _wartosci(a, dane), kto)
    if not r.bledy:
        return r
    zdania = (
        [f"{a.pytania[i].tekst}: {wersja(t, a.en)}" for i, t in r.bledy.items()]
        if any(dane.get(f"pole_{i}") for i in range(len(a.pytania)))
        else [str(wersja(t, a.en)) for t in r.bledy.values()]
    )
    return formularz.WynikFormularza(False, " ".join(zdania), r.bledy, a)
