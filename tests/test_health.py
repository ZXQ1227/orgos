from fastapi.testclient import TestClient

import pytest

from orgos_api import database
from orgos_api.main import app

client = TestClient(app)


def test_liveness() -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_without_database_is_not_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(database.settings, "database_url", None)
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["detail"]["checks"]["database"] == "not_configured"


@pytest.mark.skipif(not database.settings.database_url, reason="DATABASE_URL is not configured")
def test_readiness_checks_postgresql() -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok"}}
