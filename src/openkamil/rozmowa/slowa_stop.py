"""Czy cała wiadomość jest prośbą o zatrzymanie pracy: „stop”, „zatrzymaj się!”, „anuluj to”, „stop it”, „cancel that”.

Liczy się tylko wiadomość, w której poza tym nic nie ma. „Cancel the meeting with Anna”, „stop dla nowych faktur”
albo „stop it and send what you have” mówią, co zrobić, więc idą zwykłą drogą: jako zlecenie albo dopisek do pracy."""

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


def cala_wiadomosc(tekst: str) -> bool:
    return _CALA.fullmatch((tekst or "").replace("’", "'")) is not None
