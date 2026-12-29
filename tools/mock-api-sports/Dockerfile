# syntax=docker/dockerfile:1
# Simulateur API-Sports (plan Pro) pour la répétition locale : bibliothèque standard seulement.
# Construire depuis la racine du dépôt :
#   docker build -f tools/mock-api-sports/Dockerfile -t statpulse-mock-api-sports .
# La source réelle (hors du dépôt) se monte en lecture seule et se désigne par
# MOCK_API_SPORTS_SOURCE ; sans elle, les fixtures synthétiques des tests sont rejouées.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MOCK_API_SPORTS_PORT=8080

WORKDIR /app
COPY tools/mock-api-sports/mock_api_sports mock_api_sports
COPY packages/py/ingest/tests/fixtures mock_api_sports/fixtures

RUN useradd --system --uid 10002 --no-create-home mock
USER mock

EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/__mock/state', timeout=2)"]
CMD ["python", "-m", "mock_api_sports", "serve"]
