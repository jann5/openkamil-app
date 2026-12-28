# Serwer zespołu OpenKamil: API + bot w Slacku. Bez sekretów w obrazie; tokeny przychodzą z ENV.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS podstawa

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_HTTP_TIMEOUT=300 \
    PYTHONUNBUFFERED=1 \
    OPENKAMIL_KATALOG_DANYCH=/dane \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Biblioteki filmów i zdjęć HEIC bez x264 i x265 (licencja GPL), które przychodzą w gotowych pakietach av i pillow-heif.
# Budują się raz (ok. 10 minut), potem leżą w pamięci podręcznej Dockera, aż zmieni się ten skrypt.
FROM podstawa AS media
COPY desktop/media_bez_gpl.sh /media/
RUN /media/media_bez_gpl.sh linux /media/linux && apt-get install -y --no-install-recommends patchelf

# Zależności (warstwa cache) z podmienionymi bibliotekami. Osobny etap: żadna warstwa gotowego obrazu nie ma x264 ani x265.
FROM media AS zaleznosci
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project
COPY desktop/media_podmien.py /media/
RUN .venv/bin/python /media/media_podmien.py .venv/lib/python3.12/site-packages /media/linux && \
    .venv/bin/python -c 'import av, pillow_heif'

# Ta sama kontrola co w aplikacji na Maca i Windowsa. Obraz bierze biblioteki stąd, więc bez niej się nie zbuduje.
FROM node:24-bookworm-slim AS kontrola
COPY desktop/bez-gpl.js /
COPY --from=zaleznosci /app/.venv /app/.venv
RUN node /bez-gpl.js /app/.venv

FROM podstawa
COPY --from=kontrola /app/.venv ./.venv
COPY --from=media /media/linux/licencje ./licencje
COPY pyproject.toml uv.lock .python-version ./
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
