import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID


@dataclass(frozen=True)
class ActivityEvent:
    kind: str
    status: str
    duration_ms: int | None
    details: dict[str, Any]


@dataclass(frozen=True)
class StoredActivity(ActivityEvent):
    turn_id: UUID


_SECRET_FIELD = re.compile(r"(?:api[_-]?key|password|secret|token|authorization)", re.IGNORECASE)
_GOOGLE_KEY = re.compile(r"AIza[0-9A-Za-z_-]{30,}")


def redact(value: Any, secrets: tuple[str, ...], limit: int | None = None) -> Any:
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[redacted]")
        value = _GOOGLE_KEY.sub("[redacted]", value)
        return f"{value[:limit]}…" if limit and len(value) > limit else value
    if isinstance(value, dict):
        return {
            redact(str(key), secrets, limit): "[redacted]" if _SECRET_FIELD.search(str(key)) else redact(item, secrets, limit)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact(item, secrets, limit) for item in value]
    return value
