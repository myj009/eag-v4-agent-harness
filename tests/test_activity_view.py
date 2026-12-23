from agent_app.activity import ActivityEvent
from agent_app.activity_view import activity_summaries


def test_summaries_pair_tool_events_using_call_id_and_attempt():
    def search_start(query, identifier, attempt=1):
        return ActivityEvent("tool_call", "started", None, {
            "name": "web_search", "id": identifier, "attempt": attempt, "arguments": {"query": query},
        })

    def search_result(identifier, result, attempt=1):
        return ActivityEvent("tool_result", "error" if "error" in result else "ok", 8, {
            "name": "web_search", "id": identifier, "attempt": attempt, "result": result,
        })

    events = [
        search_start("AAPL  quote", "first"),
        search_start("META quote", "second"),
        search_result("second", {"results": []}),
        search_result("first", {"error": {"code": "timeout", "message": "Provider timed out."}}),
        search_start("AAPL quote", "first", attempt=2),
        search_result("first", {"results": [{}]}, attempt=2),
    ]

    assert activity_summaries(events) == [
        "web_search · “META quote” · 0 results · OK · 8 ms",
        "web_search · “AAPL quote” · Provider timed out. · Error · 8 ms",
        "web_search · “AAPL quote” · Attempt 2 · 1 result · OK · 8 ms",
    ]


def test_summaries_keep_unmatched_and_malformed_activity():
    events = [
        ActivityEvent("model_request", "started", None, {"step": 1}),
        ActivityEvent("model_response", "ok", 80, {"step": 1, "tool_calls": ["web_search"] * 5}),
        ActivityEvent("tool_result", "ok", 3, {"name": "calculate", "result": {"value": 0}}),
        ActivityEvent("model_request", "started", None, {"step": 2, "attempt": 2}),
        ActivityEvent("tool_result", "ok", None, {"attempt": [], "result": {"results": None}}),
    ]
    assert activity_summaries(events) == [
        "Model 1 · 5 tool requests (web_search ×5) · OK · 80 ms",
        "calculate · 0 · OK · 3 ms",
        "Model 2 · Attempt 2 · Started",
        "Tool · OK",
    ]
