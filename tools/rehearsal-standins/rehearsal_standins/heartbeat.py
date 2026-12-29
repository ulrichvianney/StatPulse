"""Faux service de surveillance pour la répétition : le protocole de Healthchecks.io
(`statpulse_providers.heartbeat`) et ses alertes par e-mail (SMTP : Mailpit).

- `GET|POST /ping/{contrôle}` : tout va bien (rétabli après une alerte : e-mail « rétabli ») ;
- `GET|POST /ping/{contrôle}/fail` : échec signalé, e-mail immédiat avec le message reçu ;
- silence de plus de `timeout` secondes après le dernier battement : e-mail « silence » (worker
  ou serveur arrêtés), une seule fois jusqu'au retour ;
- `GET /checks` : état des contrôles (vérification de la répétition).

Délais par contrôle : `HEARTBEAT_TIMEOUTS=worker=120,backup=90000` ; sinon `HEARTBEAT_TIMEOUT`.
"""

from __future__ import annotations

import json
import logging
import smtplib
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

log = logging.getLogger("rehearsal_standins.heartbeat")

Send = Callable[[str, str], None]


@dataclass
class Check:
    name: str
    timeout: float
    status: str = "new"  # new | up | down
    last_ping: float | None = None
    last_message: str = ""
    alerts: int = 0


def smtp_sender(host: str, port: int, sender: str, to: str) -> Send:
    def send(subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = sender, to, subject
        message.set_content(body)
        with smtplib.SMTP(host, port, timeout=10) as smtp:
            smtp.send_message(message)

    return send


def parse_timeouts(value: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for part in value.split(","):
        if "=" in part:
            name, _, seconds = part.partition("=")
            out[name.strip()] = float(seconds)
    return out


class Monitor:
    def __init__(
        self,
        send: Send,
        *,
        default_timeout: float = 900.0,
        timeouts: dict[str, float] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.send, self.default_timeout = send, default_timeout
        self.timeouts = timeouts or {}
        self.clock = clock
        self.checks: dict[str, Check] = {}
        self.lock = threading.Lock()

    def _check(self, name: str) -> Check:
        if name not in self.checks:
            self.checks[name] = Check(name, self.timeouts.get(name, self.default_timeout))
        return self.checks[name]

    def _alert(self, subject: str, body: str) -> None:
        try:
            self.send(subject, body)
            log.info("alerte envoyée : %s", subject)
        except OSError as exc:  # SMTP injoignable : l'état reste, l'alerte est journalisée
            log.warning("alerte non envoyée (%s) : %s", type(exc).__name__, subject)

    def ping(self, name: str, *, fail: bool, message: str = "") -> None:
        with self.lock:
            check = self._check(name)
            was = check.status
            check.last_ping, check.last_message = self.clock(), message[:500]
            check.status = "down" if fail else "up"
            if fail:
                check.alerts += 1
        if fail:
            self._alert(f"[surveillance] {name} : échec signalé", message or "(sans message)")
        elif was == "down":
            self._alert(f"[surveillance] {name} : rétabli", message or "battement reçu")

    def sweep(self) -> None:
        """Contrôles silencieux depuis plus que leur délai : alerte, une seule fois."""
        late: list[Check] = []
        with self.lock:
            now = self.clock()
            for check in self.checks.values():
                silent = check.last_ping is not None and now - check.last_ping > check.timeout
                if check.status == "up" and silent:
                    check.status = "down"
                    check.alerts += 1
                    late.append(check)
        for check in late:
            last = datetime.fromtimestamp(check.last_ping or 0, UTC).isoformat()
            self._alert(
                f"[surveillance] {check.name} : silence",
                f"Aucun battement depuis {last} (délai {check.timeout:.0f} s).",
            )

    def state(self) -> list[dict[str, Any]]:
        with self.lock:
            return [asdict(c) for c in sorted(self.checks.values(), key=lambda c: c.name)]


def make_handler(monitor: Monitor) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "heartbeat-standin"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _json(self, status: int, data: object) -> None:
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _ping(self, body: str) -> None:
            parts = [p for p in urlsplit(self.path).path.split("/") if p]
            if len(parts) >= 2 and parts[0] == "ping" and parts[1]:
                fail = len(parts) == 3 and parts[2] == "fail"
                if len(parts) == 2 or fail:
                    monitor.ping(parts[1], fail=fail, message=body)
                    self._json(200, {"ok": True})
                    return
            if parts == ["checks"]:
                self._json(200, monitor.state())
                return
            self._json(404, {"error": "inconnu"})

        def do_GET(self) -> None:  # noqa: N802
            self._ping("")

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            self._ping(self.rfile.read(min(length, 10_000)).decode("utf-8", "replace"))

    return Handler


def serve(
    monitor: Monitor, host: str, port: int, *, sweep_every: float = 5.0
) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(monitor))
    server.daemon_threads = True

    def loop() -> None:
        while True:
            time.sleep(sweep_every)
            monitor.sweep()

    threading.Thread(target=loop, daemon=True).start()
    return server
