# openkamil.providers: warstwa dostawców AI

Kamil uruchamia oficjalne CLI dostawcy (Claude, Codex, Copilot, Gemini `agy`, Cursor i Grok) jako podproces na koncie osoby zlecającej. Nasze
narzędzia trafiają do CLI przez MCP, strumień jest zamieniany na wspólne zdarzenia (`events.py`). Subskrypcja użytkownika jest
główną ścieżką. Kamil nie czyta poświadczeń: logowanie, odświeżanie i wylogowanie robi samo CLI.

## Moduły
- `accounts.py`: konto = osobny katalog domowy i stanu (0700), środowisko procesu budowane od zera.
- `policy.py`: bramka warunków: gdzie wolno pracować na koncie danego dostawcy.
- `base.py`, `claude.py`, `codex.py`, `copilot.py`, `gemini_agy.py`, `cursor.py`, `grok.py`: adaptery i parsery. `opisy.py`: opisy modeli po polsku.
- `uzycie.py`: zużycie limitów kont. `login.py`: logowanie przez pseudoterminal.
- `sandbox.py`, `egress_proxy.py` (z `policy.py`): kontener bez uprawnień i proxy wyjścia z listą domen. Na razie
  używane tylko w testach; zostają na hosting u nas.

Przechowywanie i usuwanie danych osoby nie mieszka tutaj: `openkamil/przechowywanie.py` i `openkamil/dane_osoby.py`.

## Testy
`uv run pytest tests/providers`. Testy używają atrap CLI (`tests/providers/fakes/fake_provider.py`).
Testy na prawdziwych programach (`test_live_cli.py`) i testy kontenerowe pomijają się same, gdy programu lub lokalnego obrazu
z powłoką nie ma. Ścieżka do programów: zmienna `KAMIL_CLI_TOOLS` (katalog z `bin/`). Żaden test nie loguje się do prawdziwego konta.
Docker na macOS (Colima) widzi tylko katalog domowy, dlatego katalogi montowane w testach leżą pod `~/.kamil-test-mounts`.
