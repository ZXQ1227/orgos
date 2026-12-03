import os
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlparse

import pytest
from alembic import command
from alembic.config import Config
from orgos_api.config import settings
from orgos_api.models import Base
from sqlalchemy import create_engine, text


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

    # env.py resolves its migration target from the application settings. Keep
    # that setting pinned to the same validated URL used by async test engines.
    settings.database_url = validated

    # Resolve the ini file from the repository root rather than depending on
    # the process working directory.
    alembic_config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    alembic_config.set_main_option("sqlalchemy.url", validated.replace("%", "%%"))
    command.upgrade(alembic_config, "head")

    # Fail at fixture setup, not halfway through the PostgreSQL tests, if
    # migrations were applied to a different database or the schema is absent.
    engine = create_engine(validated)
    try:
        with engine.connect() as connection:
            required_tables = connection.execute(
                text(
                    "SELECT "
                    "to_regclass('public.agent_instances') IS NOT NULL "
                    "AND to_regclass('public.identity_subject_locks') IS NOT NULL "
                    "AND to_regclass('public.experience_extraction_jobs') IS NOT NULL"
                )
            ).scalar_one()
        if not required_tables:
            pytest.fail(
                "Alembic did not create the required OrgOS tables in ORGOS_TEST_DATABASE_URL"
            )
    finally:
        engine.dispose()

    yield validated


def reset_test_schema(engine) -> None:
    """Clear test rows without destroying Alembic-managed database objects.

    ORM metadata drop/create resets silently remove PostgreSQL triggers and
    other migration-only objects while leaving alembic_version unchanged.
    TRUNCATE preserves the migrated schema and all database-level guards.
    """
    preparer = engine.dialect.identifier_preparer
    table_names = [
        f"{preparer.quote(table.schema or 'public')}.{preparer.quote(table.name)}"
        for table in Base.metadata.tables.values()
    ]
    if not table_names:
        return
    with engine.begin() as connection:
        connection.execute(
            text(f"TRUNCATE TABLE {', '.join(table_names)} RESTART IDENTITY CASCADE")
        )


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
