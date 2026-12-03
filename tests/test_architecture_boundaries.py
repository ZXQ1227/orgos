import ast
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



def test_destructive_integration_fixtures_require_validated_test_database() -> None:
    for source in (ROOT / "tests").glob("test_*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in {"drop_all", "truncate"}:
                    fixture = next(
                        (
                            item for item in tree.body
                            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                            and item.name == "clean_database"
                        ),
                        None,
                    )
                    assert fixture is not None, (
                        f"{source} has destructive DB operation without clean_database"
                    )
                    assert any(
                        arg.arg == "test_database_url" for arg in fixture.args.args
                    ), (
                        f"{source} destructive DB fixture must depend on validated test_database_url"
                    )
                    yield_node = next(
                        (item for item in ast.walk(fixture) if isinstance(item, ast.Yield)),
                        None,
                    )
                    assert yield_node is not None, (
                        f"{source} destructive DB fixture must yield before test execution"
                    )
                    assert all(
                        node.lineno < yield_node.lineno
                        for node in ast.walk(fixture)
                        if isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute)
                        and node.func.attr in {"drop_all", "truncate"}
                    ), (
                        f"{source} must not destroy the shared database during fixture teardown"
                    )


def test_web_api_proxy_forwards_authorization_header() -> None:
    proxy = ROOT / "apps/web/app/api/orgos/[...path]/route.ts"
    source = proxy.read_text(encoding="utf-8")
    assert 'request.headers.get("authorization")' in source
    assert 'headers.set("authorization", authorization)' in source
