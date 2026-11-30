from pathlib import Path

ROOT = Path(__file__).parents[1]
DOMAIN = ROOT / "packages/domain/src/orgos_domain"


def test_domain_does_not_depend_on_frameworks() -> None:
    forbidden = ("fastapi", "sqlalchemy", "langgraph", "openhands", "orgos_api")
    for source in DOMAIN.glob("*.py"):
        source_text = source.read_text(encoding="utf-8").lower()
        for dependency in forbidden:
            assert f"import {dependency}" not in source_text
            assert f"from {dependency}" not in source_text


def test_approval_policy_is_action_scoped() -> None:
    policy = (DOMAIN / "policy.py").read_text(encoding="utf-8")
    assert "action_hash: str" in policy
    assert "scope: str" in policy
    assert "expires_at" in policy
    assert "human_approved" not in policy
