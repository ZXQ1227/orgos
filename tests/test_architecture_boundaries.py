from pathlib import Path
ROOT = Path(__file__).parents[1]
DOMAIN = ROOT / "packages/domain/src/orgos_domain"


def test_domain_does_not_depend_on_frameworks() -> None:
    forbidden = ("fastapi", "sqlalchemy", "langgraph", "openhands", "orgos_api")
    for source in DOMAIN.glob("*.py"):
        text = source.read_text(encoding="utf-8").lower()
        for dependency in forbidden:
            assert f"import {dependency}" not in text
            assert f"from {dependency}" not in text


def test_high_risk_policy_is_default_deny_without_approval() -> None:
    policy = (DOMAIN / "policy.py").read_text(encoding="utf-8")
    assert "human_approved: bool = False" in policy
    assert "Decision.REQUIRE_APPROVAL" in policy
