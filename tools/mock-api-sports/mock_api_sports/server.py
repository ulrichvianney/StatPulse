"""Serveur HTTP du simulateur (bibliothèque standard seulement : aucune dépendance).

Il répond comme API-Football v3 en plan Pro : enveloppe `get` / `parameters` / `errors` /
`results` / `paging` / `response`, en-têtes de quota (`x-ratelimit-requests-*` pour le jour,
`X-RateLimit-*` pour la minute), erreurs métier en HTTP 200 avec `errors`.

Administration (réseau local de la répétition seulement, jamais exposée) :
- `GET /__mock/state` : horloge, quota, pannes en attente, volumes ;
- `POST /__mock/clock` `{"now": "2026-12-30T18:00:00Z", "speed": 1}` (`now` nul : heure réelle) ;
- `POST /__mock/quota` `{"used": 6100, "limit": 7500}` ;
- `POST /__mock/faults` `{"mode": "errors|http429|http500|drop|slow|ratelimit|quota",
  "path": "/fixtures", "times": 1, "seconds": 40}` (`times` -1 : jusqu'à `DELETE`) ;
- `DELETE /__mock/faults`, `POST /__mock/reset`.

La clé reçue (`x-apisports-key`) n'est que vérifiée non vide : jamais journalisée.
"""

from __future__ import annotations

import contextlib
import json
import logging
import socket
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from mock_api_sports import synth
from mock_api_sports.world import World

log = logging.getLogger("mock_api_sports")

PAGE_SIZE = 20
IDS_MAX = 20
FREE_SEASONS = range(2022, 2025)
FAULT_MODES = {"errors", "http429", "http500", "drop", "slow", "ratelimit", "quota"}
MISSING_KEY = (
    "Error/Missing application key. Go to https://www.api-football.com/documentation-v3 to learn"
    " how to get your API application key."
)
DAILY_LIMIT_REACHED = (
    "You have reached the request limit for the day, Go to https://dashboard.api-football.com"
    " to upgrade your plan."
)


class SimClock:
    """Heure du simulateur : réelle, ou partie de `start` et avançant à `speed` x temps réel."""

    def __init__(self, start: datetime | None = None, speed: float = 1.0) -> None:
        self.set(start, speed)

    def set(self, start: datetime | None, speed: float = 1.0) -> None:
        if start is not None and start.tzinfo is None:
            start = start.replace(tzinfo=UTC)  # une heure sans fuseau est en UTC
        # un seul tuple : `now()`, lu sans verrou, ne voit jamais un réglage à moitié écrit
        self._setting = (start.astimezone(UTC) if start else None, speed, time.time())

    @property
    def start(self) -> datetime | None:
        return self._setting[0]

    @property
    def speed(self) -> float:
        return self._setting[1]

    def now(self) -> datetime:
        start, speed, anchor = self._setting
        if start is None:
            return datetime.now(UTC)
        return start + timedelta(seconds=(time.time() - anchor) * speed)


@dataclass
class Fault:
    mode: str
    path: str | None = None
    times: int = 1
    seconds: float = 40.0


@dataclass
class State:
    plan: str = "Pro"
    limit: int = 7500
    per_minute: int = 300
    used: int = 0
    day: date = field(default_factory=lambda: datetime.now(UTC).date())
    faults: list[Fault] = field(default_factory=list)
    minute: deque[float] = field(default_factory=deque)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def roll_day(self, today: date) -> None:
        """Quota par jour UTC de l'horloge du simulateur : jour réel, ou jour simulé quand
        l'horloge est pilotée, comme l'application pendant la répétition (heure pilotée)."""
        if today != self.day:
            self.day, self.used = today, 0
            self.minute.clear()

    def take_fault(self, path: str) -> Fault | None:
        for fault in self.faults:
            if fault.path is None or path.startswith(fault.path):
                if fault.times > 0:
                    fault.times -= 1
                    if fault.times == 0:
                        self.faults.remove(fault)
                return fault
        return None


def envelope(
    endpoint: str,
    params: dict[str, str],
    response: list[Any] | dict[str, Any],
    *,
    errors: dict[str, str] | None = None,
    page: int = 1,
    total: int = 1,
) -> dict[str, Any]:
    return {
        "get": endpoint.strip("/"),
        "parameters": params,
        "errors": errors or [],
        "results": len(response) if isinstance(response, list) else 1,
        "paging": {"current": page, "total": total},
        "response": [] if errors else response,
    }


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except ValueError:
        return None


class Simulator:
    """Le routage, sans HTTP (testable directement)."""

    def __init__(self, world: World, state: State, clock: SimClock) -> None:
        self.world, self.state, self.clock = world, state, clock

    def route(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        handlers: dict[str, Callable[[dict[str, str]], dict[str, Any]]] = {
            "/leagues": self._leagues,
            "/teams": self._teams,
            "/fixtures": self._fixtures,
            "/fixtures/lineups": self._lineups,
            "/injuries": self._injuries,
            "/players": self._players,
            "/odds": self._odds,
        }
        handler = handlers.get(path.rstrip("/"))
        if handler is None:
            return envelope(path, params, [], errors={"endpoint": "This endpoint do not exist."})
        refused = self._plan_refusal(path, params)
        if refused:
            return envelope(path, params, [], errors={"plan": refused})
        return handler(params)

    def status(self) -> dict[str, Any]:
        end = (self.clock.now() + timedelta(days=30)).date().isoformat()
        return envelope(
            "/status",
            {},
            {
                "account": {"firstname": "Simulateur", "lastname": "StatPulse", "email": None},
                "subscription": {"plan": self.state.plan, "end": end, "active": True},
                "requests": {"current": self.state.used, "limit_day": self.state.limit},
            },
        )

    def _plan_refusal(self, path: str, params: dict[str, str]) -> str | None:
        if self.state.plan.strip().lower() != "free":
            return None
        if "ids" in params:
            return "Free plans do not have access to the Ids parameter."
        season = _int(params.get("season"))
        if season is not None and season not in FREE_SEASONS:
            return "Free plans do not have access to this season, try from 2022 to 2024."
        if path.startswith("/players") and (_int(params.get("page")) or 1) > 3:
            return "Free plans do not have access to this page, try from 1 to 3."
        return None

    def _leagues(self, params: dict[str, str]) -> dict[str, Any]:
        return envelope("/leagues", params, self.world.leagues(_int(params.get("id"))))

    def _teams(self, params: dict[str, str]) -> dict[str, Any]:
        league, season = _int(params.get("league")), _int(params.get("season"))
        if league is None or season is None:
            return envelope("/teams", params, [], errors={"required": "league and season"})
        return envelope("/teams", params, self.world.teams(league, season))

    def _fixtures(self, params: dict[str, str]) -> dict[str, Any]:
        if "ids" in params:
            try:
                ids = [int(i) for i in params["ids"].split("-") if i]
            except ValueError:
                return envelope(
                    "/fixtures", params, [], errors={"ids": "The Ids field is invalid."}
                )
            if not 0 < len(ids) <= IDS_MAX:
                return envelope(
                    "/fixtures", params, [], errors={"ids": "Maximum of 20 fixtures ids allowed."}
                )
            return envelope("/fixtures", params, self.world.fixtures_ids(ids))
        if "date" in params:
            try:
                day = date.fromisoformat(params["date"])
            except ValueError:
                return envelope(
                    "/fixtures", params, [], errors={"date": "The Date field is invalid."}
                )
            return envelope("/fixtures", params, self.world.fixtures_on(day))
        league, season = _int(params.get("league")), _int(params.get("season"))
        if league is None or season is None:
            return envelope(
                "/fixtures", params, [], errors={"required": "ids, date, or league and season"}
            )
        return envelope("/fixtures", params, self.world.fixtures_of(league, season))

    def _lineups(self, params: dict[str, str]) -> dict[str, Any]:
        fixture = _int(params.get("fixture"))
        if fixture is None:
            return envelope("/fixtures/lineups", params, [], errors={"fixture": "required"})
        return envelope("/fixtures/lineups", params, self.world.lineups(fixture))

    def _injuries(self, params: dict[str, str]) -> dict[str, Any]:
        league, season = _int(params.get("league")), _int(params.get("season"))
        if league is None or season is None:
            return envelope("/injuries", params, [], errors={"required": "league and season"})
        return envelope("/injuries", params, self.world.injuries(league, season))

    def _players(self, params: dict[str, str]) -> dict[str, Any]:
        team, season = _int(params.get("team")), _int(params.get("season"))
        page = _int(params.get("page")) or 1
        if team is None or season is None:
            return envelope("/players", params, [], errors={"required": "team and season"})
        items = self.world.players(team, season)
        total = max(1, -(-len(items) // PAGE_SIZE))
        chunk = items[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        return envelope("/players", params, chunk, page=page, total=total)

    def _odds(self, params: dict[str, str]) -> dict[str, Any]:
        fixture = _int(params.get("fixture"))
        if fixture is None:
            return envelope("/odds", params, [], errors={"fixture": "required"})
        response = self.world.odds(fixture, _int(params.get("bet")))
        return envelope("/odds", params, response, page=_int(params.get("page")) or 1)

    def snapshot(self) -> dict[str, Any]:
        latest = self.world.latest_day()
        return {
            "now": self.clock.now().isoformat(),
            "speed": self.clock.speed,
            "simulated_clock": self.clock.start is not None,
            "plan": self.state.plan,
            "quota": {
                "used": self.state.used,
                "limit": self.state.limit,
                "per_minute": self.state.per_minute,
            },
            "faults": [asdict(f) for f in self.state.faults],
            "shift_years": self.world.shift_years,
            "matches": len(self.world.matches),
            "latest_day": latest.isoformat() if latest else None,
        }


def make_handler(sim: Simulator) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "mock-api-sports"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # journal maison ci-dessous (jamais d'en-tête, donc jamais la clé)

        def _send(
            self, status: int, body: bytes, content_type: str, headers: dict[str, str]
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, data: object, headers: dict[str, str] | None = None) -> None:
            self._send(status, json.dumps(data).encode(), "application/json", headers or {})

        def _drop(self) -> None:
            self.close_connection = True
            with contextlib.suppress(OSError):
                self.connection.shutdown(socket.SHUT_RDWR)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            data = json.loads(self.rfile.read(length) or b"{}")
            return data if isinstance(data, dict) else {}

        # --- administration -------------------------------------------------------

        def _admin(self, method: str, path: str) -> None:
            try:
                body = self._read_json() if method in ("POST", "DELETE") else {}
            except ValueError:
                self._json(400, {"error": "JSON invalide"})
                return
            try:
                with sim.state.lock:
                    error = self._apply(method, path, body)
                    snapshot = sim.snapshot()
            except (TypeError, ValueError) as exc:
                self._json(400, {"error": f"valeur invalide ({type(exc).__name__})"})
                return
            if error is not None:  # réponse écrite hors du verrou : un client lent ne bloque rien
                self._json(error[0], {"error": error[1]})
                return
            if method != "GET":  # l'état est lu toutes les 10 s par le contrôle de santé
                log.info("admin %s %s", method, path)
            self._json(200, snapshot)

        def _apply(self, method: str, path: str, body: dict[str, Any]) -> tuple[int, str] | None:
            """Réglage demandé, sous le verrou ; (code, message) s'il est refusé."""
            if method == "GET" and path == "/__mock/state":
                return None
            if method == "POST" and path == "/__mock/clock":
                start = body.get("now")
                sim.clock.set(
                    datetime.fromisoformat(str(start)) if start else None,
                    float(body.get("speed", 1.0)),
                )
            elif method == "POST" and path == "/__mock/quota":
                for key in ("used", "limit", "per_minute"):
                    if key in body and int(body[key]) < 0:
                        return (400, f"{key} négatif")
                if "used" in body:
                    sim.state.used = int(body["used"])
                if "limit" in body:
                    sim.state.limit = int(body["limit"])
                if "per_minute" in body:
                    sim.state.per_minute = int(body["per_minute"])
            elif method == "POST" and path == "/__mock/plan":
                sim.state.plan = str(body.get("plan") or "Pro")
            elif method == "POST" and path == "/__mock/faults":
                mode = str(body.get("mode"))
                times = int(body.get("times", 1))
                if mode not in FAULT_MODES:
                    return (400, f"mode inconnu : {mode}")
                if times == 0 or times < -1:
                    return (400, "times : 1 ou plus, ou -1 (jusqu'à DELETE)")
                path_filter = body.get("path")
                sim.state.faults.append(
                    Fault(
                        mode,
                        str(path_filter) if path_filter else None,
                        times,
                        float(body.get("seconds", 40.0)),
                    )
                )
            elif method == "DELETE" and path == "/__mock/faults":
                sim.state.faults.clear()
            elif method == "POST" and path == "/__mock/reset":
                sim.state.faults.clear()
                sim.state.used = 0
                sim.state.minute.clear()
                sim.clock.set(None)
            else:
                return (404, "inconnu")
            return None

        def do_POST(self) -> None:  # noqa: N802
            self._admin("POST", urlsplit(self.path).path)

        def do_DELETE(self) -> None:  # noqa: N802
            self._admin("DELETE", urlsplit(self.path).path)

        # --- API --------------------------------------------------------------------

        def do_GET(self) -> None:  # noqa: N802
            url = urlsplit(self.path)
            path = url.path
            params = {k: v[-1] for k, v in parse_qs(url.query).items()}
            if path.startswith("/__mock"):
                self._admin("GET", path)
                return
            with sim.state.lock:
                sim.state.roll_day(sim.clock.now().astimezone(UTC).date())
                fault = sim.state.take_fault(path)
            if fault is not None:
                log.info("GET %s %s -> panne simulée %s", path, sorted(params.items()), fault.mode)
                if self._fault(fault, path, params):
                    return
            if path.startswith("/football/teams/") and path.endswith(".png"):
                self._logo(path)
                return
            if not (self.headers.get("x-apisports-key") or "").strip():
                self._json(200, envelope(path, params, [], errors={"token": MISSING_KEY}))
                return
            if path.rstrip("/") == "/status":  # ne consomme rien
                self._json(200, sim.status(), self._quota_headers())
                return
            with sim.state.lock:
                if sim.state.used >= sim.state.limit:
                    body = envelope(path, params, [], errors={"requests": DAILY_LIMIT_REACHED})
                    self._json(200, body, self._quota_headers())
                    return
                window = sim.state.minute
                moment = time.time()
                while window and moment - window[0] > 60:
                    window.popleft()
                if sim.state.per_minute and len(window) >= sim.state.per_minute:
                    limit = sim.state.per_minute
                    message = f"Too many requests. Your rate limit is {limit} requests per minute."
                    self._json(
                        200,
                        envelope(path, params, [], errors={"rateLimit": message}),
                        self._quota_headers(),
                    )
                    return
                sim.state.used += 1
                window.append(moment)
            try:
                body = sim.route(path, params)
            except Exception:  # une erreur du simulateur reste une erreur serveur, jamais un 200
                log.exception("GET %s : erreur du simulateur", path)
                self._json(500, {"message": "simulator error"})
                return
            log.info(
                "GET %s %s -> %s élément(s)%s",
                path,
                sorted(params.items()),
                body["results"],
                " (errors)" if body["errors"] else "",
            )
            self._json(200, body, self._quota_headers())

        def _quota_headers(self) -> dict[str, str]:
            state = sim.state
            remaining_minute = max(state.per_minute - len(state.minute), 0)
            return {
                "x-ratelimit-requests-limit": str(state.limit),
                "x-ratelimit-requests-remaining": str(max(state.limit - state.used, 0)),
                "X-RateLimit-Limit": str(state.per_minute),
                "X-RateLimit-Remaining": str(remaining_minute),
            }

        def _fault(self, fault: Fault, path: str, params: dict[str, str]) -> bool:
            """Applique une panne ; vrai si la requête s'arrête là."""
            if fault.mode == "drop":
                self._drop()
                return True
            if fault.mode == "slow":
                time.sleep(fault.seconds)
                return False
            if fault.mode in ("http429", "http500"):
                status = 429 if fault.mode == "http429" else 500
                self._json(status, {"message": "simulated"})
                return True
            errors = {
                "errors": {"bug": "Simulated provider error, try again later."},
                "ratelimit": {
                    "rateLimit": "Too many requests. Your rate limit is 10 requests per minute."
                },
                "quota": {"requests": DAILY_LIMIT_REACHED},
            }[fault.mode]
            self._json(200, envelope(path, params, [], errors=errors), self._quota_headers())
            return True

        def _logo(self, path: str) -> None:
            team = _int(path.rsplit("/", 1)[-1].removesuffix(".png"))
            if team is None:
                self._json(404, {"message": "not found"})
                return
            self._send(200, synth.logo_png(team), "image/png", {})

    return Handler


def serve(sim: Simulator, host: str, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(sim))
    server.daemon_threads = True
    return server
