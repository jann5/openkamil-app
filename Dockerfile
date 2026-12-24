# Serwer zespołu OpenKamil: API + bot w Slacku. Bez sekretów w obrazie; tokeny przychodzą z ENV.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_HTTP_TIMEOUT=300 \
    PYTHONUNBUFFERED=1 \
    OPENKAMIL_KATALOG_DANYCH=/dane \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Najpierw zależności (warstwa cache), potem kod.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project

COPY src ./src
COPY migrations ./migrations
COPY alembic.ini README.md ./
RUN uv sync --locked --no-dev

# Bez roota. /dane to trwały wolumin zespołu (baza, pamięć, pliki zadań).
RUN useradd --system --uid 10001 --home /app kamil && mkdir -p /dane && chown kamil /dane
USER kamil
VOLUME ["/dane"]
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD ["/app/.venv/bin/python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/zdrowie', timeout=2).status == 200 else 1)"]

CMD ["/app/.venv/bin/openkamil", "serwer", "--host", "0.0.0.0", "--port", "8000"]
