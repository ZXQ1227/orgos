import os
from collections.abc import Iterator
from urllib.parse import urlparse

import pytest
from orgos_api.config import settings


@pytest.fixture(scope="session")
def test_database_url() -> Iterator[str]:
    raw = os.getenv("ORGOS_TEST_DATABASE_URL") or settings.test_database_url
    if not raw:
        pytest.skip("ORGOS_TEST_DATABASE_URL must point to a dedicated test database")
    parsed = urlparse(raw)
    database_name = parsed.path.lstrip("/").lower()
    if parsed.scheme not in {"postgresql", "postgresql+psycopg"}:
        pytest.fail("Destructive integration tests require PostgreSQL")
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1", "postgres"}:
        pytest.fail("Refusing destructive tests against a non-local database host")
    if not (database_name.startswith("test_") or database_name.endswith("_test")):
        pytest.fail("Test database name must start with 'test_' or end with '_test'")
    if settings.database_url != raw:
        pytest.fail("DATABASE_URL must exactly match ORGOS_TEST_DATABASE_URL during tests")
    yield raw
