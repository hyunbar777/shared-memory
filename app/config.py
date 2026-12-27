from urllib.parse import urlsplit

from pydantic_settings import BaseSettings, SettingsConfigDict

PLACEHOLDER_TOKENS = {"", "REPLACE_WITH_RANDOM_TOKEN", "REPLACE_ME", "CHANGE_ME"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = ""
    pghost: str = "postgres"
    pgport: int = 5432
    pguser: str = "shared_memory"
    pgpassword: str = ""
    pgdatabase: str = "shared_memory"

    mcp_auth_token: str = ""
    admin_agent: str = "admin"
    default_allowed_spaces: str = "shared:general"
    auto_migrate: bool = True

    # Public entry point used for Host/Origin checks, client config snippets, and smoke tests.
    public_base_url: str = "http://127.0.0.1:18080"
    public_path_prefix: str = ""
    cors_origins: str = ""

    embedding_base_url: str = ""
    embedding_api_key: str = ""
    embedding_model: str = ""
    embedding_dim: int = 1024

    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""

    runtime_user_max_bytes: int = 4096
    runtime_memory_max_bytes: int = 10240
    recall_max_items: int = 8
    recall_candidates: int = 20
    recall_max_tokens: int = 1500
    recency_lambda: float = 0.05


settings = Settings()


def public_origin() -> str:
    """Return scheme://host[:port] from PUBLIC_BASE_URL for Origin validation."""
    parts = urlsplit(settings.public_base_url)
    return f"{parts.scheme}://{parts.netloc}"


def public_host() -> str:
    """Return hostname from PUBLIC_BASE_URL for MCP Host header validation."""
    return urlsplit(settings.public_base_url).hostname or "127.0.0.1"


def public_api_base() -> str:
    """Return external REST base URL: PUBLIC_BASE_URL + PUBLIC_PATH_PREFIX."""
    return settings.public_base_url.rstrip("/") + settings.public_path_prefix.rstrip("/")


def default_spaces_list() -> list[str]:
    """Default spaces assigned by token_create when allowed_spaces is omitted."""
    spaces = [item.strip() for item in settings.default_allowed_spaces.split(",") if item.strip()]
    return spaces or ["shared:general"]


def cors_origins_list() -> list[str]:
    """Configured CORS origins (empty disables CORS middleware)."""
    return [item.strip() for item in settings.cors_origins.split(",") if item.strip()]


def validate_startup_security() -> None:
    """Fail fast if the admin bearer token is unset or still set to a placeholder."""
    token = settings.mcp_auth_token.strip()
    if token in PLACEHOLDER_TOKENS:
        raise RuntimeError(
            "MCP_AUTH_TOKEN must be set to a strong random value (e.g. `openssl rand -hex 32`)."
        )
