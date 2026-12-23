import json
import threading
import time
from unittest.mock import MagicMock
from uuid import uuid4

from ddgs.exceptions import DDGSException, TimeoutException
from google.genai import types
import pytest

from agent_app.agent import Agent
from agent_app.store import Message
from agent_app.tools import ToolError, ToolRegistry
from agent_app.web_search import ensure_public_query, search_tool


@pytest.fixture
def ddgs(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr("agent_app.web_search.DDGS", lambda **kwargs: client)
    return client


ROW = {"title": "Quote", "href": "https://example.org/q", "body": "AAPL 200"}
ROW_OUT = {"title": "Quote", "url": "https://example.org/q", "snippet": "AAPL 200"}
KEY = "tvly-SECRET-KEY-123"


def by_backend(**outcomes):
    def text(query, max_results, backend):
        outcome = outcomes.get(backend, [])
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    return text


def test_provider_result_is_normalized_and_bounded(ddgs):
    ddgs.text.return_value = [
        {"title": "Official admission", "href": "https://example.org/admission", "body": "Tickets cost $30."},
        {"title": "Invalid URL", "href": "file:///tmp/foo", "body": ""},
    ]
    assert search_tool("auto").handler(query="  museum  tickets ") == {
        "results": [{"title": "Official admission", "url": "https://example.org/admission", "snippet": "Tickets cost $30."}]
    }
    assert {call.kwargs["backend"] for call in ddgs.text.call_args_list} <= {"yahoo", "bing", "google"}
    assert all(call.args == ("museum tickets",) and call.kwargs["max_results"] == 8 for call in ddgs.text.call_args_list)


@pytest.mark.parametrize("error, code", [
    (TimeoutException("upstream details"), "search_timeout"),
    (DDGSException("upstream details"), "search_unavailable"),
])
def test_provider_failures_have_safe_distinct_codes(ddgs, error, code):
    ddgs.text.side_effect = error
    with pytest.raises(ToolError) as raised:
        search_tool("auto").handler(query="museum tickets")
    assert raised.value.code == code
    assert "upstream details" not in str(raised.value)


def test_all_empty_reports_note(ddgs):
    ddgs.text.side_effect = DDGSException("No results found.")
    result = search_tool("auto").handler(query="museum tickets")
    assert result["results"] == [] and "blocked or rate-limited" in result["note"]
    assert ddgs.text.call_count == 3


def test_race_returns_first_non_empty_despite_errors_and_empties(ddgs):
    ddgs.text.side_effect = by_backend(yahoo=DDGSException("boom"), bing=[], google=[ROW])
    assert search_tool("auto").handler(query="aapl quote") == {"results": [ROW_OUT]}


def test_configured_backend_joins_race_once(ddgs):
    ddgs.text.side_effect = by_backend(brave=[ROW])
    assert search_tool("brave").handler(query="aapl quote") == {"results": [ROW_OUT]}
    names = [call.kwargs["backend"] for call in ddgs.text.call_args_list]
    assert "brave" in names and len(names) == len(set(names)) and set(names) <= {"brave", "yahoo", "bing", "google"}
    ddgs.text.reset_mock()
    ddgs.text.side_effect = by_backend()
    search_tool("yahoo").handler(query="aapl quote")
    assert sorted(call.kwargs["backend"] for call in ddgs.text.call_args_list) == ["bing", "google", "yahoo"]


def test_slow_loser_does_not_block_winner(ddgs):
    release = threading.Event()

    def text(query, max_results, backend):
        if backend == "yahoo":
            release.wait(5)
            return []
        return [ROW] if backend == "bing" else []
    ddgs.text.side_effect = text
    started = time.monotonic()
    try:
        assert search_tool("auto").handler(query="aapl quote") == {"results": [ROW_OUT]}
        assert time.monotonic() - started < 3
    finally:
        release.set()


def test_race_timeout_with_no_answer_raises_search_timeout(ddgs, monkeypatch):
    monkeypatch.setattr("agent_app.web_search.RACE_SECONDS", 0.2)
    release = threading.Event()
    ddgs.text.side_effect = lambda query, max_results, backend: release.wait(5)
    try:
        with pytest.raises(ToolError) as raised:
            search_tool("auto").handler(query="aapl quote")
        assert raised.value.code == "search_timeout"
    finally:
        release.set()


def test_ad_urls_are_filtered(ddgs):
    ddgs.text.return_value = [
        {"title": "Ad", "href": "https://www.bing.com/aclick?ld=abc", "body": ""},
        {"title": "Ad2", "href": "https://duckduckgo.com/y.js?ad=1", "body": ""},
        {"title": "Real", "href": "https://finance.yahoo.com/quote/AAPL/", "body": "x"},
    ]
    urls = [item["url"] for item in search_tool("auto").handler(query="aapl quote")["results"]]
    assert urls == ["https://finance.yahoo.com/quote/AAPL/"]


def fake_tavily(monkeypatch, status=200, payload=None, raises=None):
    seen = {}

    class Connection:
        def __init__(self, host, timeout):
            seen["host"], seen["timeout"] = host, timeout

        def request(self, method, path, body=None, headers=None):
            if raises:
                raise raises
            seen.update(method=method, path=path, body=body, headers=headers)

        def getresponse(self):
            data = json.dumps(payload).encode() if not isinstance(payload, bytes) else payload
            return MagicMock(status=status, read=lambda n=None: data)

        def close(self):
            pass

    monkeypatch.setattr("agent_app.web_search.HTTPSConnection", Connection)
    return seen


def test_tavily_success_is_normalized_and_key_only_in_header(ddgs, monkeypatch):
    seen = fake_tavily(monkeypatch, payload={"results": [
        {"title": "T", "url": "https://example.org/t", "content": "c" * 600, "score": 0.9},
        {"title": "Ad", "url": "https://www.googleadservices.com/x", "content": "ad", "score": 0.8},
        {"title": "Bad", "url": "file:///etc/passwd", "content": "", "score": 0.1},
    ]})
    result = search_tool("auto", KEY).handler(query="museum tickets")
    assert result == {"results": [{"title": "T", "url": "https://example.org/t", "snippet": "c" * 500}]}
    assert KEY not in json.dumps(result)
    assert seen["host"] == "api.tavily.com" and seen["timeout"] == 8
    assert (seen["method"], seen["path"]) == ("POST", "/search")
    assert seen["headers"]["Authorization"] == f"Bearer {KEY}"
    assert KEY not in seen["path"] and KEY not in seen["body"]
    assert json.loads(seen["body"]) == {
        "query": "museum tickets", "max_results": 8, "search_depth": "basic", "include_answer": False
    }
    ddgs.text.assert_not_called()


@pytest.mark.parametrize("status, payload", [
    (401, {"detail": "bad key"}), (429, {}), (500, {}), (200, {"results": []}), (200, b"not json"),
])
def test_tavily_failure_or_empty_falls_back_to_race(ddgs, monkeypatch, status, payload):
    fake_tavily(monkeypatch, status=status, payload=payload)
    ddgs.text.side_effect = by_backend(yahoo=[ROW])
    result = search_tool("auto", KEY).handler(query="aapl quote")
    assert result == {"results": [ROW_OUT]} and KEY not in json.dumps(result)


def test_tavily_network_error_falls_back_and_never_leaks_key(ddgs, monkeypatch):
    fake_tavily(monkeypatch, raises=OSError(f"boom {KEY}"))
    ddgs.text.side_effect = DDGSException(f"upstream {KEY}")
    with pytest.raises(ToolError) as raised:
        search_tool("auto", KEY).handler(query="aapl quote")
    assert raised.value.code == "search_unavailable" and KEY not in str(raised.value)


@pytest.mark.parametrize("query", ["name@example.org admission", "/Users/test/private.md rates", "museum AB42Z"])
def test_private_queries_are_blocked(query):
    with pytest.raises(ToolError, match="Use public topic terms"):
        ensure_public_query(query, ["My private booking code: ab42z."])


def tool_call(query):
    return types.Content(
        role="model",
        parts=[types.Part.from_function_call(name="web_search", args={"query": query})],
    )


def test_agent_corrects_a_private_query_and_filters_citations(ddgs):
    ddgs.text.return_value = [
        {"title": "Admission", "href": "https://example.org/admission", "body": "Tickets cost $30."}
    ]
    model = MagicMock()
    model.generate.side_effect = [
        tool_call("AB42Z museum admission"),
        tool_call("museum admission"),
        types.Content(role="model", parts=[types.Part.from_text(
            text="Tickets cost $30. [Official](https://example.org/admission) [Made up](https://elsewhere.invalid)"
        )]),
    ]
    events = []
    result = Agent(model, ToolRegistry([search_tool("auto")])).run(
        [Message("user", "Private booking code: AB42Z. What does museum admission cost?", uuid4())], events.append
    )
    assert all(call.args == ("museum admission",) for call in ddgs.text.call_args_list)
    assert "[Official](https://example.org/admission)" in result
    assert "https://elsewhere.invalid" not in result
    assert any(event.details.get("arguments") == {"query": "[blocked private query]"} for event in events)
