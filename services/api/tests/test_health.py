from fastapi.testclient import TestClient

from statpulse_api.main import app


def test_health_without_database(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from statpulse_core.settings import get_settings

    get_settings.cache_clear()
    with TestClient(app) as client:
        r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == "0.0.0"
    assert body["database"] == "unconfigured"
    assert body["status"] == "degraded"
