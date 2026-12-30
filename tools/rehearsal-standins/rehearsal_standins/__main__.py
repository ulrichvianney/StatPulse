"""`python -m rehearsal_standins github|heartbeat|revenuecat`.

github : `STANDIN_GITHUB_ROOT` (dossier des dépôts, défaut /data/ledger), `STANDIN_GITHUB_BRANCH`
(main), `STANDIN_PORT` (8090).

heartbeat : `HEARTBEAT_SMTP_HOST` (mailpit), `HEARTBEAT_SMTP_PORT` (1025), `HEARTBEAT_ALERT_TO`,
`HEARTBEAT_ALERT_FROM`, `HEARTBEAT_TIMEOUT` (900 s), `HEARTBEAT_TIMEOUTS` (par contrôle :
`worker=120,backup=90000`), `STANDIN_PORT` (8091).

revenuecat : `REVENUECAT_STANDIN_WEBHOOK_URL` (défaut
http://127.0.0.1:8000/v1/webhooks/revenuecat), `REVENUECAT_STANDIN_AUTH` (en-tête
Authorization envoyé, la valeur de REVENUECAT_WEBHOOK_SECRET de l'API visée ; jamais
journalisé), `REVENUECAT_STANDIN_ENVIRONMENT` (SANDBOX), `STANDIN_PORT` (8092).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from rehearsal_standins import github, heartbeat, revenuecat


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="rehearsal_standins")
    parser.add_argument("service", choices=["github", "heartbeat", "revenuecat"])
    args = parser.parse_args(argv)
    # le faux RevenueCat envoie des webhooks authentifiés pour n'importe quel compte : boucle
    # locale par défaut (l'émulateur Android la joint par 10.0.2.2)
    host = _env("STANDIN_HOST", "127.0.0.1" if args.service == "revenuecat" else "0.0.0.0")
    if args.service == "github":
        repos = github.LedgerRepos(
            Path(_env("STANDIN_GITHUB_ROOT", "/data/ledger")), _env("STANDIN_GITHUB_BRANCH", "main")
        )
        server = github.serve(repos, host, int(_env("STANDIN_PORT", "8090")))
        logging.info(
            "faux GitHub sur %s:%s, dépôts dans %s", host, server.server_address[1], repos.root
        )
    elif args.service == "revenuecat":
        url = _env("REVENUECAT_STANDIN_WEBHOOK_URL", "http://127.0.0.1:8000/v1/webhooks/revenuecat")
        auth = os.environ.get("REVENUECAT_STANDIN_AUTH", "").strip()
        if not auth:
            parser.error("REVENUECAT_STANDIN_AUTH vide : l'API refuserait chaque webhook")
        store = revenuecat.Store(
            revenuecat.http_deliver(url, auth),
            environment=_env("REVENUECAT_STANDIN_ENVIRONMENT", "SANDBOX"),
        )
        server = revenuecat.serve(store, host, int(_env("STANDIN_PORT", "8092")))
        logging.info(
            "faux RevenueCat sur %s:%s, webhooks vers %s", host, server.server_address[1], url
        )
    else:
        send = heartbeat.smtp_sender(
            _env("HEARTBEAT_SMTP_HOST", "mailpit"),
            int(_env("HEARTBEAT_SMTP_PORT", "1025")),
            _env("HEARTBEAT_ALERT_FROM", "surveillance@statpulse.localhost"),
            _env("HEARTBEAT_ALERT_TO", "exploitation@statpulse.localhost"),
        )
        monitor = heartbeat.Monitor(
            send,
            default_timeout=float(_env("HEARTBEAT_TIMEOUT", "900")),
            timeouts=heartbeat.parse_timeouts(os.environ.get("HEARTBEAT_TIMEOUTS", "")),
        )
        server = heartbeat.serve(monitor, host, int(_env("STANDIN_PORT", "8091")))
        logging.info("faux service de surveillance sur %s:%s", host, server.server_address[1])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
