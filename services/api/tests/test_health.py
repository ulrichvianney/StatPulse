import pytest
from fastapi.testclient import TestClient

from statpulse_api import main
from statpulse_api.main import app
from statpulse_core.settings import Settings


def test_health_without_database(monkeypatch: pytest.MonkeyPatch) -> None:
    # Settings sans .env ni variable d'environnement : le test ne dépend pas du poste.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(main, "get_settings", lambda: Settings(_env_file=None))  # type: ignore[call-arg]
    with TestClient(app) as client:
        r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == "0.0.0"
    assert body["database"] == "unconfigured"
    assert body["status"] == "degraded"
