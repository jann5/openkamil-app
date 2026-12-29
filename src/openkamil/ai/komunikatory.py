"""Osobne ustawienia lokalnego właściciela, dostępne po przejściu bramki zespołu."""

import os
import tempfile
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from openkamil.providers import opisy
from openkamil.telefon import wczytaj_wybor

Kanal = Literal["slack", "teams", "telegram", "discord"]
# Dostawcy, których id przyjmujemy z okna i z zapisanego wyboru; które naprawdę działają, mówi logowanie.DOSTAWCY.
Dostawca = Literal["claude", "chatgpt", "gemini", "lokalny", "copilot", "cursor", "grok"]


class WyborPracy(BaseModel):
    dostawca: Dostawca
    konto: str | None = Field(default=None, max_length=40, pattern=r"^[a-z0-9_-]+$")
    model: str | None = Field(default=None, max_length=120, pattern=r"^[A-Za-z0-9._:/@-]+$")
    wysilek: str | None = Field(default=None, max_length=20, pattern=r"^[a-z]+$")

    def argumenty(self):
        return dict(dostawca=self.dostawca, konto_ai=self.konto, model=self.model, wysilek=self.wysilek)


class UstawieniaKanalu(BaseModel):
    wybor: WyborPracy
    limit: Literal["pytaj", "stop", "zapasowe"] = "pytaj"
    zapasowe: WyborPracy | None = None

    @model_validator(mode="after")
    def sprawdz(self):
        z = self.zapasowe
        if (self.limit == "zapasowe") != bool(z):
            raise ValueError("Wybierz konto zapasowe.")
        if z and (not z.konto or (z.dostawca, z.konto) == (self.wybor.dostawca, self.wybor.konto)):
            raise ValueError("Wybierz inne konto.")
        return self


def wczytaj(katalog: Path, kanal: Kanal) -> UstawieniaKanalu | None:
    try:
        return UstawieniaKanalu.model_validate_json((katalog / f"model-{kanal}.json").read_bytes())
    except FileNotFoundError:
        # Przed pierwszym zapisem obowiązuje wybór z okna aplikacji.
        w = wczytaj_wybor(katalog)
        return UstawieniaKanalu(wybor=WyborPracy(**w)) if w else None


def dla_innej(u: Any, dane: UstawieniaKanalu | None) -> tuple[UstawieniaKanalu | None, str | None] | None:
    """Ustawienia dla prośby kogoś innego niż właściciel kont: bez kont, z których korzysta tylko on. Drugi element: nazwa
    wybranego konta, które przez to odpadło. None: nie ma konta, na którym wolno to zrobić."""
    from openkamil.ai.logowanie import tylko_wlasciciela

    wybor = dane.wybor if dane else None
    na = u.konto_dla_innej(*((wybor.dostawca, wybor.konto) if wybor else (None, None)))
    if na is None:
        return None
    dostawca, konto, zamiast = na
    if zamiast:
        zapas = dane.zapasowe if dane else None
        ten_zapas = zapas is not None and (zapas.dostawca, zapas.konto) == (dostawca, konto)
        return UstawieniaKanalu(wybor=zapas if ten_zapas else WyborPracy(dostawca=dostawca, konto=konto)), zamiast
    if dane and dane.zapasowe and tylko_wlasciciela(dane.zapasowe.dostawca):
        return UstawieniaKanalu(wybor=dane.wybor), None
    return dane, None


def odmowa(u: Any, dane: UstawieniaKanalu) -> str | None:
    """Czemu tego wyboru nie da się zapisać (zdanie dla człowieka). `u`: usługa kont AI (logowanie.LogowanieAi)."""
    for w in (dane.wybor, dane.zapasowe):
        if w is None:
            continue
        if not w.konto or not u.konto_do_pracy(w.dostawca, w.konto):
            return "Wybierz połączone konto AI."
        if not u.zna_model(w.dostawca, w.konto, w.model):
            nazwa = opisy.nazwa_modelu(w.model or "")
            return f"Model „{nazwa}” nie jest teraz dostępny na tym koncie. Wybierz inny z listy."
        # „plan” (opisy.MODEL_PLANU) idzie do programu dostawcy bez modelu.
        model = None if w.model == opisy.MODEL_PLANU else w.model
        slug, wysilek = u.ustawienia_pracy(w.dostawca, w.konto, w.model, w.wysilek)
        # Bez wybranego modelu Kamil bierze zalecany: sprawdzamy tylko, czy ma ten poziom.
        if wysilek != w.wysilek or (w.model and slug != model):
            return "Ten model nie ma wybranego poziomu „Thinking”. Wybierz inny z listy."
    return None


def zapisz(katalog: Path, kanal: Kanal, dane: UstawieniaKanalu):
    katalog.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=katalog)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(dane.model_dump_json())
        os.replace(tmp, katalog / f"model-{kanal}.json")
    finally:
        Path(tmp).unlink(missing_ok=True)
