"""Faux GitHub pour la répétition : l'API « contents » que lit `GitHubLedgerPublisher`, écrite
dans un vrai dépôt Git local (un commit par fichier publié), qu'on inspecte avec `git log`.

- `GET /repos/{owner}/{repo}/contents/{path}?ref={branche}` : 200 et contenu en base64, ou 404 ;
- `PUT /repos/{owner}/{repo}/contents/{path}` : crée le fichier (201) ; déjà présent sans `sha` :
  422, comme GitHub ;
- `GET /__standin/log?repo=owner/repo` : les commits (vérification de la répétition).

Un jeton (`Authorization: Bearer …`) est exigé mais jamais vérifié ni journalisé.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

log = logging.getLogger("rehearsal_standins.github")

CONTENTS = re.compile(r"^/repos/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/contents/(.+)$")


class LedgerRepos:
    """Dépôts Git locaux, un par `owner/repo`, sous `root`."""

    def __init__(self, root: Path, branch: str = "main") -> None:
        self.root, self.branch = root, branch
        self.lock = threading.Lock()

    def _git(self, repo: Path, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    def repo(self, owner: str, name: str, *, create: bool = False) -> Path | None:
        path = self.root / owner / name
        if not (path / ".git").is_dir():
            if not create:
                return None
            path.mkdir(parents=True, exist_ok=True)
            self._git(path, "init", "-q", "-b", self.branch)
            self._git(path, "config", "user.name", "StatPulse (répétition)")
            self._git(path, "config", "user.email", "ledger@statpulse.localhost")
        return path

    @staticmethod
    def safe(path: str) -> PurePosixPath:
        rel = PurePosixPath(unquote(path))
        if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] == ".git":
            raise ValueError("chemin refusé")
        return rel

    def read(self, owner: str, name: str, path: str) -> bytes | None:
        repo = self.repo(owner, name)
        if repo is None:
            return None
        file = repo / self.safe(path)
        return file.read_bytes() if file.is_file() else None

    def write(self, owner: str, name: str, path: str, content: bytes, message: str) -> str | None:
        """Sha du commit ; None si le fichier existe déjà (jamais réécrit)."""
        with self.lock:
            repo = self.repo(owner, name, create=True)
            assert repo is not None
            rel = self.safe(path)
            file = repo / rel
            if file.exists():
                return None
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
            self._git(repo, "add", "--", rel.as_posix())
            self._git(repo, "commit", "-q", "-m", message or f"Ajout de {rel.as_posix()}")
            return self._git(repo, "rev-parse", "HEAD")

    def log(self, owner: str, name: str) -> list[dict[str, str]]:
        repo = self.repo(owner, name)
        if repo is None:
            return []
        out = self._git(repo, "log", "--format=@@%H%x09%s", "--name-only")
        commits: list[dict[str, str]] = []
        for line in out.splitlines():
            if line.startswith("@@") and "\t" in line:
                sha, subject = line[2:].split("\t", 1)
                commits.append({"sha": sha, "message": subject, "files": ""})
            elif line.strip() and commits:
                files = commits[-1]["files"]
                commits[-1]["files"] = f"{files},{line.strip()}" if files else line.strip()
        return commits


def _blob_sha(content: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()  # noqa: S324


def make_handler(repos: LedgerRepos) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "github-standin"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # jamais d'en-tête dans le journal (jeton)

        def _json(self, status: int, data: object) -> None:
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self) -> bool:
            auth = self.headers.get("Authorization") or ""
            if not auth.startswith("Bearer ") or not auth[7:].strip():
                self._json(401, {"message": "Bad credentials"})
                return False
            return True

        def _target(self) -> tuple[str, str, str, dict[str, str]] | None:
            url = urlsplit(self.path)
            match = CONTENTS.match(url.path)
            if match is None:
                self._json(404, {"message": "Not Found"})
                return None
            params = {k: v[-1] for k, v in parse_qs(url.query).items()}
            return match.group(1), match.group(2), match.group(3), params

        def do_GET(self) -> None:  # noqa: N802
            url = urlsplit(self.path)
            if url.path == "/__standin/log":
                owner, _, name = (parse_qs(url.query).get("repo", [""])[-1]).partition("/")
                self._json(200, repos.log(owner, name))
                return
            if not self._authorized():
                return
            target = self._target()
            if target is None:
                return
            owner, name, path, params = target
            if params.get("ref", repos.branch) != repos.branch:
                self._json(404, {"message": "No commit found for the ref"})
                return
            try:
                content = repos.read(owner, name, path)
            except ValueError:
                self._json(404, {"message": "Not Found"})
                return
            if content is None:
                self._json(404, {"message": "Not Found"})
                return
            self._json(
                200,
                {
                    "type": "file",
                    "path": path,
                    "sha": _blob_sha(content),
                    "encoding": "base64",
                    # GitHub coupe le base64 en lignes de 60 caractères
                    "content": base64.encodebytes(content).decode(),
                },
            )
            log.info("GET %s/%s %s -> 200", owner, name, path)

        def do_PUT(self) -> None:  # noqa: N802
            if not self._authorized():
                return
            target = self._target()
            if target is None:
                return
            owner, name, path, _ = target
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                content = base64.b64decode(str(body.get("content", "")), validate=True)
                if body.get("branch", repos.branch) != repos.branch:
                    self._json(422, {"message": "Branch not found"})
                    return
                sha = repos.write(owner, name, path, content, str(body.get("message") or ""))
            except (ValueError, binascii.Error, subprocess.CalledProcessError) as exc:
                self._json(422, {"message": f"Invalid request ({type(exc).__name__})"})
                return
            if sha is None:
                self._json(422, {"message": 'Invalid request. "sha" wasn\'t supplied.'})
                return
            log.info("PUT %s/%s %s -> 201 (commit %s)", owner, name, path, sha[:12])
            self._json(
                201, {"content": {"path": path, "sha": _blob_sha(content)}, "commit": {"sha": sha}}
            )

    return Handler


def serve(repos: LedgerRepos, host: str, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(repos))
    server.daemon_threads = True
    return server
