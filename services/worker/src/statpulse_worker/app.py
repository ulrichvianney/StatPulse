"""Application Celery connectée à Redis."""

import logging
import os
from typing import Any

from celery import Celery
from celery.schedules import crontab

from statpulse_core import clock
from statpulse_core.settings import Settings, get_settings

log = logging.getLogger(__name__)

# Lu directement dans l'environnement : le broker doit exister au démarrage du worker.
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

app = Celery("statpulse", broker=REDIS_URL, backend=REDIS_URL, include=["statpulse_worker.tasks"])
app.conf.timezone = "UTC"
app.conf.enable_utc = True

# Surveillance (docs/adr/0015) : alertes et battement de cœur vers le service externe. Sur le
# serveur de production, elle tourne même sans les tâches planifiées (STATPULSE_BEAT_ENABLED=false
# à la mise en service, avant la reprise de l'historique) : disque, quota, journal, battement.
WATCHDOG_SCHEDULE: dict[str, dict[str, Any]] = {
    "watchdog": {
        "task": "statpulse.watchdog",
        "schedule": crontab(minute="*/5"),
        "options": {"expires": 280},
    },
}
# Confidentialité (docs/adr/0017) : les avis de l'app sont supprimés après la durée de
# conservation, chaque nuit, dès qu'un Beat tourne (production, surveillance seule ou démo) : la
# table est commune aux deux modes et l'horloge est toujours réelle.
RETENTION_SCHEDULE: dict[str, dict[str, Any]] = {
    "purge-feedback": {"task": "statpulse.purge_feedback", "schedule": crontab(hour=2, minute=30)},
}
# Planification de production (heures UTC). Chaque tâche est idempotente et prend un verrou : deux
# déclenchements ne produisent jamais deux effets. Au démarrage du worker, `statpulse.catch_up`
# rattrape règlement et scellement (ADR 0011) ; un J-1 manqué part au recalcul H-45 (en retard).
# Beat est intégré au worker (-B) : UNE seule réplique du conteneur worker (docs/adr/0009).
PRODUCTION_SCHEDULE: dict[str, dict[str, Any]] = {
    "night-sync": {"task": "statpulse.night_sync", "schedule": crontab(hour=3, minute=0)},
    "day-before": {"task": "statpulse.day_before", "schedule": crontab(hour=18, minute=0)},
    "near-kickoff": {"task": "statpulse.near_kickoff", "schedule": crontab(minute="*/5")},
    "odds-snapshots": {
        "task": "statpulse.odds_snapshots",
        "schedule": crontab(minute="*/15"),
        "options": {"expires": 840},
    },
    "settle": {"task": "statpulse.settle", "schedule": crontab(minute="*/15")},
    "seal": {"task": "statpulse.seal", "schedule": crontab(hour=0, minute=5)},
    "send-notifications": {
        "task": "statpulse.send_notifications",
        "schedule": crontab(minute="*/5"),
        "options": {"expires": 280},
    },
    "publish-hashes": {"task": "statpulse.publish_hashes", "schedule": crontab(hour=0, minute=20)},
    "weekly-retrain": {
        "task": "statpulse.weekly_retrain",
        "schedule": crontab(day_of_week=1, hour=4, minute=0),
    },
    **WATCHDOG_SCHEDULE,
    **RETENTION_SCHEDULE,
}
# Mode démo : un tick par minute ; sans effet tant que la vitesse en base est nulle ou que la
# démo n'est pas démarrée. Aucune tâche de production, sauf la purge des avis (heure réelle).
DEMO_SCHEDULE: dict[str, dict[str, Any]] = {
    **RETENTION_SCHEDULE,
    "demo-tick": {"task": "statpulse.demo_tick", "schedule": 60.0, "options": {"expires": 55}},
    "demo-notifications": {
        "task": "statpulse.send_notifications",
        "schedule": 60.0,
        "options": {"expires": 55},
    },
}
EXAMPLE_BEAT_SCHEDULE = {
    "ping-every-minute": {"task": "statpulse.ping", "schedule": 60.0},
}


def beat_schedule(settings: Settings) -> dict[str, dict[str, Any]]:
    """Vide tant que `STATPULSE_BEAT_ENABLED` n'est pas vrai (activable par configuration), sauf
    la surveillance et la purge des avis sur le serveur de production
    (`STATPULSE_MODE=production`).

    Démonstration sur le serveur (docs/adr/0020) : planning démo et surveillance, quel que soit
    `STATPULSE_BEAT_ENABLED`, qui reste à false dans le .env jusqu'à la reprise de l'historique
    en production. Le tick est sans effet tant que `statpulse demo start` n'a pas été lancé."""
    if settings.server_role == "demo":
        return {**DEMO_SCHEDULE, **WATCHDOG_SCHEDULE}
    if not settings.statpulse_beat_enabled:
        return {**WATCHDOG_SCHEDULE, **RETENTION_SCHEDULE} if settings.statpulse_production else {}
    if settings.statpulse_mode == "demo":
        return DEMO_SCHEDULE  # la vitesse réelle est en base (statpulse demo start --speed)
    return PRODUCTION_SCHEDULE


def piloted_crontab(timing: crontab) -> crontab:
    """Copie d'un crontab jugée à l'heure de l'application (`statpulse_core.clock.now`, pilotée
    pendant la répétition). `nowfun` passe par le constructeur, et est une fonction de module :
    il survit au fichier de planning de Beat (`--schedule`, relu et réécrit par pickle, qui ne
    garde que les arguments du constructeur)."""
    # attributs privés de celery.schedules.crontab (celery 5.x, ceux de `__reduce__`) : une
    # montée de version qui les change fait échouer, dans
    # services/worker/tests/test_worker_piloted_clock.py, le test
    # test_piloted_crontabs_survive_the_beat_schedule_file
    return crontab(
        timing._orig_minute,
        timing._orig_hour,
        timing._orig_day_of_week,
        timing._orig_day_of_month,
        timing._orig_month_of_year,
        **{**timing._orig_kwargs, "nowfun": clock.now},
    )


def use_piloted_clock(celery: Celery, settings: Settings) -> bool:
    """Répétition locale (STATPULSE_REHEARSAL_CLOCK) : les crontabs de Beat (J-1, H-45,
    règlement, scellement...) sont jugés à l'heure pilotée, relue chaque seconde ; à la vitesse
    maximale (60), une échéance */5 min tombe toutes les 5 s réelles. `app.now` reste réel :
    l'expiration des tâches (`expires`) se juge à l'heure du système. Sans effet ailleurs."""
    piloted = settings.piloted_clock
    if piloted is None or settings.statpulse_mode == "demo":
        return False
    clock.set_clock(piloted)
    clock.shift_real_time(piloted)
    schedule: dict[str, dict[str, Any]] = {}
    for name, entry in celery.conf.beat_schedule.items():
        timing = entry["schedule"]
        if isinstance(timing, crontab):
            timing = piloted_crontab(timing)  # les plannings du module restent intacts
        schedule[name] = {**entry, "schedule": timing}
    celery.conf.beat_schedule = schedule
    celery.conf.beat_max_loop_interval = 1
    log.warning("horloge pilotée de répétition active : %s", settings.statpulse_rehearsal_clock)
    return True


app.conf.beat_schedule = beat_schedule(get_settings())
use_piloted_clock(app, get_settings())
