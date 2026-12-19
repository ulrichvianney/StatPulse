"""Application Celery connectée à Redis."""

import os

from celery import Celery

# Lu directement dans l'environnement : le broker doit exister au démarrage du worker.
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

app = Celery("statpulse", broker=REDIS_URL, backend=REDIS_URL, include=["statpulse_worker.tasks"])
app.conf.timezone = "UTC"
app.conf.enable_utc = True

# Planification Beat d'exemple, désactivée par défaut (dictionnaire vide).
# Pour l'activer : app.conf.beat_schedule = EXAMPLE_BEAT_SCHEDULE
EXAMPLE_BEAT_SCHEDULE = {
    "ping-every-minute": {"task": "statpulse.ping", "schedule": 60.0},
}
app.conf.beat_schedule = {}
