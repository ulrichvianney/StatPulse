"""`python -m rehearsal_standins github|heartbeat`.

github : `STANDIN_GITHUB_ROOT` (dossier des dépôts, défaut /data/ledger), `STANDIN_GITHUB_BRANCH`
(main), `STANDIN_PORT` (8090).

heartbeat : `HEARTBEAT_SMTP_HOST` (mailpit), `HEARTBEAT_SMTP_PORT` (1025), `HEARTBEAT_ALERT_TO`,
`HEARTBEAT_ALERT_FROM`, `HEARTBEAT_TIMEOUT` (900 s), `HEARTBEAT_TIMEOUTS` (par contrôle :
`worker=120,backup=90000`), `STANDIN_PORT` (8091).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from rehearsal_standins import github, heartbeat


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="rehearsal_standins")
    parser.add_argument("service", choices=["github", "heartbeat"])
    args = parser.parse_args(argv)
    host = _env("STANDIN_HOST", "0.0.0.0")
    if args.service == "github":
        repos = github.LedgerRepos(
            Path(_env("STANDIN_GITHUB_ROOT", "/data/ledger")), _env("STANDIN_GITHUB_BRANCH", "main")
        )
        server = github.serve(repos, host, int(_env("STANDIN_PORT", "8090")))
        logging.info(
            "faux GitHub sur %s:%s, dépôts dans %s", host, server.server_address[1], repos.root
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
