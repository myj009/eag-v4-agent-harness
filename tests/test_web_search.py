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


def test_provider_result_is_normalized_and_bounded(ddgs):
    ddgs.text.return_value = [
        {"title": "Official admission", "href": "https://example.org/admission", "body": "Tickets cost $30."},
        {"title": "Invalid URL", "href": "file:///tmp/foo", "body": ""},
    ]
    assert search_tool("auto").handler(query="  museum  tickets ") == {
        "results": [{"title": "Official admission", "url": "https://example.org/admission", "snippet": "Tickets cost $30."}]
    }
    ddgs.text.assert_called_once_with("museum tickets", max_results=8, backend="auto")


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


def test_empty_result_tries_fallback_backend_then_reports_note(ddgs):
    ddgs.text.side_effect = DDGSException("No results found.")
    result = search_tool("auto").handler(query="museum tickets")
    assert result["results"] == [] and "blocked or rate-limited" in result["note"]
    assert [call.kwargs["backend"] for call in ddgs.text.call_args_list] == ["auto", "duckduckgo"]


def test_fallback_backend_results_are_used(ddgs):
    ddgs.text.side_effect = [[], [{"title": "Quote", "href": "https://example.org/q", "body": "AAPL 200"}]]
    assert search_tool("auto").handler(query="aapl quote") == {
        "results": [{"title": "Quote", "url": "https://example.org/q", "snippet": "AAPL 200"}]
    }


def test_provider_error_is_not_retried_as_empty(ddgs):
    ddgs.text.side_effect = DDGSException("blocked")
    with pytest.raises(ToolError) as raised:
        search_tool("auto").handler(query="museum tickets")
    assert raised.value.code == "search_unavailable" and ddgs.text.call_count == 1


def test_ad_urls_are_filtered(ddgs):
    ddgs.text.return_value = [
        {"title": "Ad", "href": "https://www.bing.com/aclick?ld=abc", "body": ""},
        {"title": "Ad2", "href": "https://duckduckgo.com/y.js?ad=1", "body": ""},
        {"title": "Real", "href": "https://finance.yahoo.com/quote/AAPL/", "body": "x"},
    ]
    urls = [item["url"] for item in search_tool("auto").handler(query="aapl quote")["results"]]
    assert urls == ["https://finance.yahoo.com/quote/AAPL/"]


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
    ddgs.text.assert_called_once_with("museum admission", max_results=8, backend="auto")
    assert "[Official](https://example.org/admission)" in result
    assert "https://elsewhere.invalid" not in result
    assert any(event.details.get("arguments") == {"query": "[blocked private query]"} for event in events)
