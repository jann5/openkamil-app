"""Czy cała wiadomość jest prośbą o zatrzymanie pracy („stop”, „anuluj to”, „cancel that”), o wstrzymanie („czekaj”,
„pauza”, „hold on”) albo o dalszy ciąg („dalej”, „rób dalej”, „go on”).

Stop i pauza liczą się tylko wtedy, gdy poza tym w wiadomości nic nie ma. „Cancel the meeting with Anna”, „stop dla
nowych faktur” albo „czekaj, zmień jeszcze kolor” mówią, co zrobić, więc idą zwykłą drogą: jako zlecenie albo dopisek
do pracy."""

import re

_PL = (
    r"stop|stój|zatrzymaj(\s+(się|to|zlecenie|zadanie|pracę))?|przestań|przerwij(\s+(to|pracę))?|anuluj(\s+to)?"
    r"|nie\s+rób\s+tego|koniec"
)
_EN = (
    r"stop(\s+(it|this|that|working|the\s+(task|job|work)|(working\s+on|doing)\s+(it|this|that)))?"
    r"|(cancel|abort)(\s+(it|this|that))?"
    r"|(don'?t|do\s+not)\s+do\s+(it|this|that)"
)
_PROSZE = r"proszę|please"
_ZARAZ = r"już|teraz|natychmiast|now|right\s+now|immediately"
_CALA = re.compile(
    rf"\s*((kamil|{_PROSZE})[\s,]+)*({_PL}|{_EN})([\s,]+({_PROSZE}|{_ZARAZ}|kamil))*\s*[.!…]*\s*", re.IGNORECASE
)


_PAUZA = (
    r"czekaj|poczekaj|zaczekaj|pauza|wstrzymaj(\s+(się|to|pracę))?|chwila|chwileczkę|momencik|moment"
    r"|stop\s+na\s+(chwilę|chwilkę|moment)|wait|hold\s+on|hang\s+on|pause(\s+(it|this|that))?"
)
_CHWILE = (
    r"chwilę|chwilkę|chwileczkę|moment|momencik|sek|sekundę|na\s+chwilę|na\s+moment|a\s+(sec|second|moment|minute|bit)"
)
_WTRET = rf"kamil|ok|okej|dobra|ej|{_PROSZE}"
_CALA_PAUZA = re.compile(
    rf"\s*(({_WTRET})[\s,]+)*({_PAUZA})([\s,]+({_PROSZE}|{_CHWILE}|już|teraz|kamil))*\s*[.!…]*\s*", re.IGNORECASE
)
_DALEJ = (
    r"(rób|idź|jedź|leć|lecimy|działaj|pracuj)\s+dalej|dalej|kontynuuj|wznów|dokończ(\s+to)?"
    r"|continue|go\s+on|carry\s+on|keep\s+going|resume"
)
_POCZATEK = rf"\s*(({_WTRET}|dobrze|no|tak|już|możesz)[\s,]+)*({_DALEJ})"
_CALE_DALEJ = re.compile(rf"{_POCZATEK}([\s,]+({_PROSZE}|kamil))*\s*[.!…]*\s*", re.IGNORECASE)
# „dalej, tylko w euro”: dalszy ciąg od razu ze zmianą.
_DALEJ_ZE_ZMIANA = re.compile(
    rf"{_POCZATEK}(\s*[,:;.!–—-]\s*|\s+(?=(ale|tylko|i|and|but)\s))(?P<zmiana>\S.*)", re.IGNORECASE | re.DOTALL
)


def cala_wiadomosc(tekst: str) -> bool:
    return _CALA.fullmatch((tekst or "").replace("’", "'")) is not None


def pauza(tekst: str) -> bool:
    return _CALA_PAUZA.fullmatch(tekst or "") is not None


def dalej(tekst: str) -> str | None:
    """None: to nie prośba o dalszy ciąg. Inaczej to, co osoba dodała po „dalej” (zwykle nic)."""
    t = tekst or ""
    if _CALE_DALEJ.fullmatch(t):
        return ""
    m = _DALEJ_ZE_ZMIANA.fullmatch(t)
    return None if m is None else m["zmiana"].strip()
