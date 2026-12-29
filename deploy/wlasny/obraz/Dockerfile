# Kamil na serwerze jednej osoby: zwykły obraz (Dockerfile w głównym folderze) i to, czego na Macu nie trzeba dokładać.
# Buduje deploy/wlasny/bake.hcl. Aktualizacje pakietów systemu wchodzą z każdym wydaniem obrazu, więc wydanie robimy co najmniej co miesiąc.
ARG BAZA=openkamil:baza
FROM node:24-bookworm-slim AS node

FROM ${BAZA}
USER root
# Publiczny obraz (bake.hcl) ma z kodu serwera tylko dwie części. Gdy w folderze jest inna, budowanie staje: obraz robimy
# z publicznego repozytorium, w którym jej nie ma.
ARG PUBLICZNY=
RUN if [ -n "$PUBLICZNY" ] && ls -d /app/src/openkamil/serwer_* | grep -vE '/serwer_(wspolny|wlasny)$'; then exit 1; fi
# bubblewrap i chromium: programy i strony Kamila w zamknięciu (seccomp.json i apparmor obok). tzdata: godziny człowieka, nie UTC.
# LibreOffice bez okien, OCR po polsku i angielsku (eng jest w tesseract-ocr) oraz czcionki o wymiarach Calibri i Cambrii,
# żeby Word i Excel wychodziły w PDF z tym samym podziałem na strony. Na Macu robi to system, tu trzeba je dołożyć.
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
        bubblewrap chromium fonts-liberation fonts-noto-core curl zip unzip tzdata \
        libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui \
        fonts-crosextra-carlito fonts-crosextra-caladea tesseract-ocr tesseract-ocr-pol \
    && rm -rf /var/lib/apt/lists/*
# Node i npm dla programów Kamila, tak jak na Macu (komputer.py). We własnym folderze, bo ten folder widzi piaskownica.
COPY --from=node /usr/local/bin/node /opt/node/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /opt/node/lib/node_modules/npm
RUN ln -s /opt/node/bin/node /usr/local/bin/node \
    && ln -s /opt/node/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s /opt/node/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
# Folder domowy na wolumenie: dom z obrazu (/app) jest tylko do odczytu, a Chromium bez zapisu w nim nie rusza i pliki
# pobrane kliknięciem nie mają gdzie trafić. Tu, a nie w poleceniu startu, żeby było tak samo w Compose i w `docker exec`.
ENV HOME=/dane/dom
USER kamil
