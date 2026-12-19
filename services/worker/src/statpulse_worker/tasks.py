"""Tâches Celery."""

from statpulse_worker.app import app


@app.task(name="statpulse.ping")
def ping() -> str:
    return "pong"
