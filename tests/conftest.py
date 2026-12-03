import os
from collections.abc import Iterator
from urllib.parse import urlparse

import pytest
from alembic import command
from alembic.config import Config
from orgos_api.config import settings


def validate_test_database_url(raw: str | None, application_url: str | None) -> str:
    if not raw:
        raise ValueError("ORGOS_TEST_DATABASE_URL must point to a dedicated test database")
    parsed = urlparse(raw)
    database_name = parsed.path.lstrip("/").lower()
    if parsed.scheme not in {"postgresql", "postgresql+psycopg"}:
        raise ValueError("Destructive integration tests require PostgreSQL")
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1", "postgres"}:
        raise ValueError("Refusing destructive tests against a non-local database host")
    if not (database_name.startswith("test_") or database_name.endswith("_test")):
        raise ValueError("Test database name must start with 'test_' or end with '_test'")
    if application_url != raw:
        raise ValueError("DATABASE_URL must exactly match ORGOS_TEST_DATABASE_URL during tests")
    return raw


@pytest.fixture(scope="session")
def test_database_url() -> Iterator[str]:
    raw = os.getenv("ORGOS_TEST_DATABASE_URL") or settings.test_database_url
    try:
        validated = validate_test_database_url(raw, settings.database_url)
    except ValueError as exc:
        pytest.fail(str(exc))

    # Pin migration execution to the exact database used by destructive tests.
    # This prevents Alembic's ini fallback URL from silently diverging from the
    # dedicated ORGOS_TEST_DATABASE_URL used by async test engines.
    alembic_config = Config("alembic.ini")
    alembic_config.set_main_option("sqlalchemy.url", validated.replace("%", "%%"))
    command.upgrade(alembic_config, "head")
    yield validated


@pytest.fixture(autouse=True)
def allow_test_api_principal():
    from orgos_api.api_authorization import authorize_api_request, current_actor_context
    from orgos_api.main import app

    principal = {
        "sub": "user:test-suite",
        "actor_type": "human",
        "org_ids": ["*"],
        "agent_ids": ["*"],
        "permissions": ["*"],
    }

    async def test_principal():
        current_actor_context.set(principal)
        return principal

    app.dependency_overrides[authorize_api_request] = test_principal
    yield
    app.dependency_overrides.pop(authorize_api_request, None)
