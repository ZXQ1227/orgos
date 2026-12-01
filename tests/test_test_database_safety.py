import pytest

from conftest import validate_test_database_url


SAFE_URL = "postgresql+psycopg://orgos:secret@localhost:5432/orgos_test"


def test_accepts_matching_dedicated_local_test_database() -> None:
    assert validate_test_database_url(SAFE_URL, SAFE_URL) == SAFE_URL


@pytest.mark.parametrize(
    ("test_url", "application_url"),
    [
        (None, None),
        ("sqlite:///test.db", "sqlite:///test.db"),
        (
            "postgresql://u:p@db.example.com:5432/orgos_test",
            "postgresql://u:p@db.example.com:5432/orgos_test",
        ),
        (
            "postgresql://u:p@localhost:5432/orgos",
            "postgresql://u:p@localhost:5432/orgos",
        ),
        (SAFE_URL, "postgresql+psycopg://orgos:secret@localhost:5432/production"),
    ],
)
def test_rejects_unsafe_database_configuration(
    test_url: str | None, application_url: str | None
) -> None:
    with pytest.raises(ValueError):
        validate_test_database_url(test_url, application_url)
