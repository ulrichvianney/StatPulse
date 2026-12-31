import pytest
from fastapi.testclient import TestClient

from statpulse_api import __version__, main
from statpulse_api.main import app
from statpulse_core.settings import Settings


def test_health_without_database(monkeypatch: pytest.MonkeyPatch) -> None:
    # Settings sans .env ni variable d'environnement : le test ne dépend pas du poste.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("STATPULSE_VERSION", raising=False)
    monkeypatch.setattr(main, "get_settings", lambda: Settings(_env_file=None))  # type: ignore[call-arg]
    with TestClient(app) as client:
        r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == "0.0.0"
    assert body["database"] == "unconfigured"
    assert body["status"] == "degraded"


def test_health_gives_the_deployed_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sur le serveur, compose.prod.yml passe le tag en service (IMAGE_TAG) ; l'OpenAPI, lui,
    garde la version du paquet (le client généré ne change pas d'un déploiement à l'autre)."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("STATPULSE_VERSION", "v0.2.0")
    monkeypatch.setattr(main, "get_settings", lambda: Settings(_env_file=None))  # type: ignore[call-arg]
    with TestClient(app) as client:
        assert client.get("/health").json()["version"] == "v0.2.0"
        assert client.get("/openapi.json").json()["info"]["version"] == __version__


def test_health_is_503_when_the_database_is_down() -> None:
    """Base configurée mais injoignable : 503, vu par la surveillance externe et Docker."""
    from sqlalchemy.ext.asyncio import create_async_engine

    from statpulse_api.runtime import MemoryStore

    engine = create_async_engine("postgresql+asyncpg://u:p@127.0.0.1:1/x")
    down = main.create_app(
        engine=engine,
        mode="normal",
        store=MemoryStore(),
        settings=Settings(_env_file=None),  # type: ignore[call-arg]
    )
    with TestClient(down) as client:
        r = client.get("/health")
    assert r.status_code == 503
    assert r.json()["database"] == "error" and r.json()["status"] == "degraded"


def test_demo_is_refused_in_production() -> None:
    # « production » est lu comme « normal » + statpulse_production (valeur hors du Literal)
    production = Settings(_env_file=None, statpulse_mode="production")  # type: ignore[call-arg, arg-type]
    assert production.statpulse_mode == "normal" and production.statpulse_production
    app = main.create_app(mode="demo", store=None, settings=production)
    with pytest.raises(RuntimeError, match="mode démo désactivé"), TestClient(app):
        pass


def test_server_api_refuses_a_base_of_the_other_role(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pile du serveur (docs/adr/0020) : l'API vérifie au démarrage le rôle de la base (une
    pile démo ne démarre pas sur la base de production) ; hors serveur, aucune vérification."""
    from statpulse_core import server_role

    seen: list[str | None] = []

    async def wrong_base(engine: object, role: str | None) -> None:
        seen.append(role)
        if role is not None:
            raise server_role.RoleError("cette base est celle de la production")

    monkeypatch.setattr(server_role, "ensure", wrong_base)
    url = "postgresql+asyncpg://u:p@127.0.0.1:1/x"
    demo = Settings(_env_file=None, database_url=url, statpulse_mode="demo", statpulse_server=True)  # type: ignore[call-arg]
    app = main.create_app(settings=demo)
    with pytest.raises(RuntimeError, match="celle de la production"), TestClient(app):
        pass
    local = Settings(_env_file=None, database_url=url)  # type: ignore[call-arg]
    with TestClient(main.create_app(settings=local)) as client:
        assert client.get("/health").status_code == 503
    assert seen == ["demo", None]
