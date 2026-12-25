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
    quote_api_key: str = field(default="", repr=False)
    tavily_api_key: str = field(default="", repr=False)
    max_model_calls: int = 6
    max_tool_calls: int = 12
    max_parallel_tools: int = 3
    model_timeout: int = 30
    tool_timeout: int = 20
    context_bytes: int = 400_000


def positive_setting(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value <= 0:
        raise ConfigurationError(f"{name} must be a positive integer. Update it and reload.")
    return value


def load_settings() -> Settings:
    load_dotenv()
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise ConfigurationError("Set GEMINI_API_KEY in the server environment or local .env file, then reload.")
    max_parallel_tools = positive_setting("AGENT_MAX_PARALLEL_TOOLS", 3)
    if max_parallel_tools > 4:
        raise ConfigurationError("AGENT_MAX_PARALLEL_TOOLS must be between 1 and 4. Update it and reload.")
    return Settings(
        api_key=key,
        model=os.environ.get("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite",
        database_url=os.environ.get("DATABASE_URL", "").strip() or DEFAULT_DATABASE_URL,
        max_model_calls=positive_setting("AGENT_MAX_MODEL_CALLS", 6),
        max_tool_calls=positive_setting("AGENT_MAX_TOOL_CALLS", 12),
        max_parallel_tools=max_parallel_tools,
        model_timeout=positive_setting("AGENT_MODEL_TIMEOUT", 30),
        tool_timeout=positive_setting("AGENT_TOOL_TIMEOUT", 20),
        context_bytes=positive_setting("AGENT_CONTEXT_BYTES", 400_000),
        web_search_backend=os.environ.get("WEB_SEARCH_BACKEND", "").strip() or "auto",
        quote_api_key=os.environ.get("FINNHUB_API_KEY", "").strip(),
        tavily_api_key=os.environ.get("TAVILY_API_KEY", "").strip(),
    )
