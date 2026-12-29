# syntax=docker/dockerfile:1
# Remplaçants locaux de la répétition (faux GitHub, faux service de surveillance) : bibliothèque
# standard seulement, git pour le dépôt local des hashes publiés. Depuis la racine du dépôt :
#   docker build -f tools/rehearsal-standins/Dockerfile -t statpulse-rehearsal-standins .
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY tools/rehearsal-standins/rehearsal_standins rehearsal_standins

RUN useradd --system --uid 10003 --create-home standin \
    && mkdir -p /data/ledger && chown standin /data/ledger
USER standin

ENTRYPOINT ["python", "-m", "rehearsal_standins"]
CMD ["heartbeat"]
