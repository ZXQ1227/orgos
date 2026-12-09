from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "local"
    log_level: str = "INFO"
    database_url: str | None = None
    test_database_url: str | None = None
    redis_url: str | None = None

    # Unified LLM provider settings (single key shared by planning and execution).
    llm_api_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None

    # Legacy env aliases kept as read-only fallbacks so existing .env/Keychain setups keep working.
    planner_api_base_url: str | None = None
    planner_api_key: str | None = None
    planner_model: str | None = None
    planner_timeout_seconds: float = 45.0
    agent_runtime_api_base_url: str | None = None
    agent_runtime_api_key: str | None = None
    agent_runtime_timeout_seconds: float = 90.0

    sandbox_socket_path: str = "/run/orgos-sandbox/sandbox.sock"
    sandbox_signing_private_key: str | None = None
    sandbox_invocation_ttl_seconds: int = 60
    sandbox_python_enabled: bool = False
    tool_lease_seconds: int = 180
    tool_lease_heartbeat_seconds: int = 30
    worker_delegation_ttl_seconds: int = 3600
    api_access_token_secret: str | None = None
    approval_token_secret: str | None = None
    recovery_evidence_hmac_keys: str | None = None

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    @property
    def resolved_llm_api_key(self) -> str | None:
        return self.llm_api_key or self.agent_runtime_api_key or self.planner_api_key

    @property
    def resolved_llm_api_base_url(self) -> str:
        return (
            self.llm_api_base_url
            or self.agent_runtime_api_base_url
            or self.planner_api_base_url
            or "https://api.openai.com/v1"
        )

    @property
    def resolved_llm_model(self) -> str | None:
        return self.llm_model or self.planner_model


settings = Settings()
