from collections import Counter, defaultdict, deque
from collections.abc import Sequence

from .activity import ActivityEvent


_START_KINDS = {"model_request", "tool_call"}
_RESULT_KINDS = {"model_response", "tool_result"}
_INPUT_FIELDS = {
    "web_search": "query",
    "read_web_page": "url",
    "calculate": "expression",
    "stock_quote": "symbols",
    "find_files": "pattern",
    "read_file": "path",
}


def _short_text(value: object, limit: int = 96) -> str:
    if isinstance(value, str):
        cleaned = " ".join(value.split())
    elif isinstance(value, list) and all(isinstance(item, str) for item in value):
        cleaned = ", ".join(value)
    elif isinstance(value, (float, int)) and not isinstance(value, bool):
        cleaned = str(value)
    else:
        return ""
    return cleaned if len(cleaned) <= limit else f"{cleaned[:limit - 1]}…"


def _fields(event: ActivityEvent) -> dict:
    return event.details if isinstance(event.details, dict) else {}


def _identity(value: object) -> str:
    return str(value) if isinstance(value, (int, str)) else ""


def _operation_key(event: ActivityEvent) -> tuple[str, ...]:
    fields = _fields(event)
    if event.kind in {"model_request", "model_response"}:
        # The agent assigns a new step even on a retry.
        return "model", _identity(fields.get("step"))
    if operation_id := _identity(fields.get("operation_id")):
        return "tool", operation_id, _identity(fields.get("attempt")) or "1"
    return (
        "tool",
        _identity(fields.get("name")),
        _identity(fields.get("id")),
        _identity(fields.get("attempt")) or "1",
    )


def _count(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _model_summary(fields: dict) -> str:
    calls = fields.get("tool_calls")
    if isinstance(calls, list) and calls:
        names = Counter(_short_text(call, limit=40) or "unnamed tool" for call in calls)
        requested = ", ".join(f"{name} ×{count}" if count > 1 else name for name, count in names.items())
        return f"{_count(len(calls), 'tool request')} ({_short_text(requested)})"
    if _short_text(fields.get("text")):
        return "Reply ready"
    return _short_text(fields.get("summary"))


def _tool_summary(name: str, result: object) -> str:
    if not isinstance(result, dict):
        return ""
    error = result.get("error")
    if isinstance(error, dict):
        return _short_text(error.get("message")) or _short_text(error.get("code"))
    if name == "web_search" and isinstance(result.get("results"), list):
        return _count(len(result["results"]), "result")
    if name == "stock_quote" and isinstance(result.get("quotes"), list):
        return f"{sum('price' in item for item in result['quotes'])} of {len(result['quotes'])} quotes"
    if name == "find_files" and isinstance(result.get("paths"), list):
        return _count(len(result["paths"]), "file")
    if name in {"read_file", "read_web_page"} and isinstance(result.get("content"), str):
        return _count(len(result["content"]), "character")
    return _short_text(result.get("value"))


def _summary(event: ActivityEvent, start: ActivityEvent | None = None) -> str:
    fields = _fields(event)
    started = _fields(start) if start else fields
    attempt = _short_text(started.get("attempt"))

    if event.kind in {"model_request", "model_response"}:
        step = _short_text(fields.get("step"))
        segments = [f"Model {step}" if step else "Model"]
        detail = _short_text(fields.get("message")) or _model_summary(fields)
    elif event.kind in {"tool_call", "tool_result"}:
        name = _short_text(fields.get("name"))
        segments = [name or "Tool"]
        arguments = started.get("arguments")
        if isinstance(arguments, dict) and (field := _INPUT_FIELDS.get(name)):
            if argument := _short_text(arguments.get(field)):
                segments.append(f"“{argument}”")
        detail = _tool_summary(name, fields.get("result"))
    else:
        segments = [_short_text(event.kind) or "Activity"]
        detail = _short_text(fields.get("message"))

    if attempt and attempt != "1":
        segments.append(f"Attempt {attempt}")
    if detail:
        segments.append(detail)
    status = _short_text(event.status)
    if status:
        segments.append("OK" if status == "ok" else status.capitalize())
    if isinstance(event.duration_ms, (float, int)) and not isinstance(event.duration_ms, bool):
        duration = event.duration_ms
        segments.append(f"{duration / 1000:.2f} s" if duration >= 1000 else f"{duration} ms")
    return " · ".join(segments)


def activity_summaries(events: Sequence[ActivityEvent]) -> list[str]:
    pending = defaultdict(deque)
    rows = []
    for index, event in enumerate(events):
        if event.kind in _START_KINDS:
            pending[_operation_key(event)].append((index, event))
            continue
        start = None
        if event.kind in _RESULT_KINDS and (matching := pending.get(_operation_key(event))):
            _, start = matching.popleft()
        rows.append((index, _summary(event, start)))

    for unmatched in pending.values():
        rows.extend((index, _summary(event)) for index, event in unmatched)
    return [summary for _, summary in sorted(rows)]


def activity_payload(events: Sequence[ActivityEvent]) -> list[dict]:
    return [
        {
            "kind": event.kind,
            "status": event.status,
            "duration_ms": event.duration_ms,
            "details": event.details,
        }
        for event in events
    ]
