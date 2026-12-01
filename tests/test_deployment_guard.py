import pytest

from orgos_api import main
from orgos_api.config import settings


@pytest.mark.parametrize("environment", ["production", "staging", "prod"])
def test_non_local_deployment_is_blocked_until_authz_is_complete(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setattr(settings, "app_env", environment)
    with pytest.raises(RuntimeError, match="authentication and tenant/resource authorization"):
        main.assert_safe_deployment_mode()


@pytest.mark.parametrize("environment", ["local", "test"])
def test_local_and_test_deployment_modes_remain_available(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setattr(settings, "app_env", environment)
    main.assert_safe_deployment_mode()
