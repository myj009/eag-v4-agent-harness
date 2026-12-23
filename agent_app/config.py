import os
from dataclasses import dataclass, field

from dotenv import load_dotenv


DEFAULT_DATABASE_URL = "postgresql://agent:agent_local@127.0.0.1:55432/agent"


class ConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    api_key: str = field(repr=False)
    model: str
    database_url: str = field(repr=False)
    web_search_backend: str = "auto"


def load_settings() -> Settings:
    load_dotenv()
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise ConfigurationError("Set GEMINI_API_KEY in the server environment or local .env file, then reload.")
    return Settings(
        api_key=key,
        model=os.environ.get("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite",
        database_url=os.environ.get("DATABASE_URL", "").strip() or DEFAULT_DATABASE_URL,
        web_search_backend=os.environ.get("WEB_SEARCH_BACKEND", "").strip() or "auto",
    )
