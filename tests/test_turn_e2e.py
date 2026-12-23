"""AppTest coverage requiring an isolated PostgreSQL database."""

import os
from unittest.mock import Mock
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
import streamlit as st
from ddgs.exceptions import TimeoutException
from google.genai import types
from streamlit.testing.v1 import AppTest

from agent_app.activity import ActivityEvent
from agent_app.store import PostgresStore

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="set TEST_DATABASE_URL to run Streamlit/DB tests",
)


def _call(name, **args):
    return types.Content(role="model", parts=[
        types.Part(function_call=types.FunctionCall(name=name, args=args)),
    ])


def _reply(text):
    return types.Content(role="model", parts=[types.Part.from_text(text=text)])


@pytest.fixture
def database(monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-token-not-used")
    st.cache_resource.clear()
    store = PostgresStore(url)
    store.initialize()
    yield store
    st.cache_resource.clear()


def _open(conversation_id):
    app = AppTest.from_file("../app.py")
    app.query_params["conversation"] = str(conversation_id)
    return app.run(timeout=15)


def test_timeout_retry_cap_and_saved_partial_activity(database, monkeypatch):
    attempts = []

    def timeout_search(*args, **kwargs):
        attempts.append("search")
        raise TimeoutException("fixture")

    turns = iter([
        _call("calculate", expression="2 * 120"),
        _call("web_search", query="Field Museum admission"),
        _call("web_search", query="Field Museum hours"),
    ])
    monkeypatch.setenv("AGENT_MAX_TOOL_CALLS", "3")
    monkeypatch.setattr("agent_app.gemini.GeminiModel.generate", lambda *args: next(turns))
    monkeypatch.setattr("agent_app.web_search.DDGS", lambda **kwargs: Mock(text=timeout_search))

    conversation_id = uuid4()
    app = _open(conversation_id)
    app.chat_input[0].set_value("Estimate Chicago trip costs.").run(timeout=15)
    assert not app.exception
    assert attempts == ["search", "search"]
    assert [turn.status for turn in database.turns(conversation_id)] == ["failed"]
    assert "tool limit" in app.error[0].value
    assert "Verified results from calculate" in app.error[0].value
    reopened = _open(conversation_id)
    trace = "\n".join(json.value for json in reopened.json)
    assert '"value": 240' in trace
    assert "search_timeout" in trace
    assert "tool limit" in reopened.error[0].value
    assert attempts == ["search", "search"]


def test_interrupted_turn_restores_activity_without_rerunning(database, monkeypatch):
    conversation_id, turn_id = uuid4(), uuid4()
    assert database.start_turn(conversation_id, turn_id, "Estimate lodging.")
    database.record_activity(turn_id, ActivityEvent(
        "tool_result", "ok", 1, {"name": "calculate", "result": {"value": 240}},
    ))
    requests = []

    def generate(*args):
        requests.append("model")
        return _reply("Your lodging estimate is $240.")

    monkeypatch.setattr("agent_app.gemini.GeminiModel.generate", generate)
    app = _open(conversation_id)
    assert not app.exception
    assert "interrupted" in app.warning[0].value
    assert '"value": 240' in "\n".join(json.value for json in app.json)
    assert not requests
    app.chat_input[0].set_value("Estimate lodging again.").run(timeout=15)
    assert requests == ["model"]
    assert [turn.status for turn in database.turns(conversation_id)] == ["running", "completed"]


def test_model_limit_does_not_dispatch_unanswerable_tool(database, monkeypatch):
    requests = []

    def generate(*args):
        requests.append("model")
        return _call("calculate", expression="2 + 2")

    monkeypatch.setattr("agent_app.gemini.GeminiModel.generate", generate)
    monkeypatch.setenv("AGENT_MAX_MODEL_CALLS", "1")
    conversation_id = uuid4()
    app = _open(conversation_id)
    app.chat_input[0].set_value("Calculate two plus two.").run(timeout=15)
    assert not app.exception
    assert "model call limit" in app.error[0].value
    assert requests == ["model"]
    assert not any(event.kind == "tool_call" for event in database.activity(conversation_id))


def test_chicago_demo_uses_all_tools_and_restores_the_trace(database, monkeypatch):
    monkeypatch.delenv("WORKSPACE_DIR", raising=False)
    search_queries = []
    public_query = "Field Museum adult general admission Chicago official"
    sample_source = "https://example.com/field-museum-admission"
    names = ["find_files", "read_file", "web_search", "calculate"]
    model_requests = []

    def search(query, **kwargs):
        search_queries.append(query)
        return [{"title": "Sample admissions page", "href": sample_source, "body": "Adult admission is $30."}]

    def generate(model, contents, declarations):
        assert {tool.name for tool in declarations} == set(names)
        model_requests.append(contents)
        step = len(model_requests)
        if step == 1:
            return _call("find_files", pattern="*chicago*")

        result = contents[-1].parts[0].function_response.response
        if step == 2:
            assert result["paths"] == ["trips/chicago.md"]
            return _call("read_file", path=result["paths"][0])
        if step == 3:
            assert "$120" in result["content"]
            assert "three adults" in result["content"]
            assert "DEMO-CHI-842" in result["content"]
            return _call("web_search", query=public_query)
        if step == 4:
            assert result["results"][0]["snippet"] == "Adult admission is $30."
            return _call("calculate", expression="2 * 120 + 3 * 30")
        assert step == 5
        assert result == {"value": 330}
        return _reply(
            f"Sample estimate: ${result['value']} before taxes and fees. "
            f"Lodging is $240 and three [sample admissions]({sample_source}) cost $90."
        )

    monkeypatch.setattr("agent_app.gemini.GeminiModel.generate", generate)
    monkeypatch.setattr("agent_app.web_search.DDGS", lambda **kwargs: Mock(text=search))
    conversation_id = uuid4()
    app = _open(conversation_id)
    app.chat_input[0].set_value(
        "Find my Chicago trip plan, look up adult admission for the museum it names, "
        "and calculate the total with lodging."
    ).run(timeout=15)

    assert not app.exception
    assert not app.error
    assert search_queries == [public_query]
    assert len(model_requests) == 5
    reply = app.chat_message[-1].markdown[0].value
    assert all(part in reply for part in ("Sample estimate", "$330", "$240", "$90", sample_source))
    events = database.activity(conversation_id)
    assert [event.kind for event in events] == (
        ["model_request", "model_response", "tool_call", "tool_result"] * 4
        + ["model_request", "model_response"]
    )
    assert [event.details["name"] for event in events if event.kind == "tool_call"] == names
    assert [event.details["step"] for event in events if event.kind == "model_request"] == [1, 2, 3, 4, 5]

    reopened = _open(conversation_id)
    assert not reopened.exception
    assert reopened.chat_message[-1].markdown[0].value == reply
    assert reopened.expander[0].label == "Agent activity"
    restored = "\n".join(event.value for event in reopened.expander[0].markdown)
    for name in names:
        assert f"Tool result · {name} · ok" in restored
    assert "Model response 5 · ok" in restored
    assert len(model_requests) == 5


@pytest.mark.skipif(
    os.environ.get("RUN_LIVE_AGENT_SMOKE") != "1", reason="set RUN_LIVE_AGENT_SMOKE=1 to call Gemini and DDGS",
)
def test_live_gemini_and_public_web_search(monkeypatch):
    from dotenv import dotenv_values

    dotenv_path = os.environ.get("LIVE_GEMINI_ENV_FILE", ".env")
    key = os.environ.get("GEMINI_API_KEY") or dotenv_values(dotenv_path).get("GEMINI_API_KEY")
    assert key, "Set GEMINI_API_KEY in the environment or local .env"
    url = os.environ["TEST_DATABASE_URL"]
    monkeypatch.setenv("GEMINI_API_KEY", key)
    monkeypatch.setenv("DATABASE_URL", url)
    st.cache_resource.clear()
    conversation_id = uuid4()
    try:
        app = _open(conversation_id)
        app.chat_input[0].set_value(
            "Use the web search tool to find NASA's public official homepage. "
            "Reply with its name and a Markdown link using the exact search result URL."
        ).run(timeout=90)
        assert not app.exception
        assert not app.error
        events = PostgresStore(url).activity(conversation_id)
        results = [
            event.details["result"]["results"]
            for event in events
            if event.kind == "tool_result"
            and event.details["name"] == "web_search"
            and event.status == "ok"
        ]
        nasa_urls = [
            hit["url"] for hits in results for hit in hits
            if urlsplit(hit["url"]).hostname in {"www.nasa.gov", "nasa.gov"}
        ]
        assert nasa_urls, "No official NASA link in live search results"
        reply = app.chat_message[-1].markdown[0].value
        assert "NASA" in reply
        assert any(f"]({source})" in reply for source in nasa_urls)
    finally:
        st.cache_resource.clear()
