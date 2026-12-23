"""AppTest coverage requiring an isolated PostgreSQL database."""

import json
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
from agent_app.ui import timeline_rows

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
    monkeypatch.setenv("TAVILY_API_KEY", "")  # a real key in .env would bypass the mocked DDGS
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
    assert attempts and set(attempts) == {"search"}  # each search races several backends
    assert [turn.status for turn in database.turns(conversation_id)] == ["failed"]
    assert "tool limit" in app.error[0].value
    assert "Verified results from calculate" in app.error[0].value
    reopened = _open(conversation_id)
    trace = "\n".join(json.value for json in reopened.json)
    assert '"value": 240' in trace
    assert "search_timeout" in trace
    assert "tool limit" in reopened.error[0].value
    assert attempts and set(attempts) == {"search"}  # each search races several backends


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


def test_model_limit_error_when_final_toolless_call_still_requests_a_tool(database, monkeypatch):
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
    assert requests == ["model", "model"]


def test_saved_legacy_activity_shows_summary_and_complete_details(database):
    conversation_id, turn_id = uuid4(), uuid4()
    assert database.start_turn(conversation_id, turn_id, "Find current quotes.")
    legacy_events = [
        ActivityEvent("model_request", "started", None, {"step": 1, "summary": "Initial request."}),
        ActivityEvent("model_response", "ok", 800, {
            "step": 1, "thinking_summary": "Look up the requested quote.",
            "text": "Checking results.", "tool_calls": ["web_search"],
        }),
        ActivityEvent("tool_call", "started", None, {
            "name": "web_search", "id": "search-1", "arguments": {"query": "GOOGL quote"},
        }),
        ActivityEvent("tool_result", "ok", 2300, {
            "name": "web_search", "id": "search-1", "result": {"results": []},
        }),
        ActivityEvent("model_response", "ok", 200, {"step": 2, "tool_calls": ["web_search"] * 4}),
    ]
    for event in legacy_events:
        database.record_activity(turn_id, event)
    database.fail_turn(turn_id, "This turn reached its tool limit.")

    reopened = _open(conversation_id)
    activity = reopened.expander[0]
    assert not reopened.exception
    assert timeline_rows(activity.markdown[0].value) == [
        "Model 1 · 1 tool request (web_search) · OK · 800 ms",
        "web_search · “GOOGL quote” · 0 results · OK · 2.30 s",
        "Model 2 · 4 tool requests (web_search ×4) · OK · 200 ms",
    ]
    assert len(activity.json) == 1
    assert activity.json[0].proto.expanded is False
    assert json.loads(activity.json[0].value) == [
        {"kind": event.kind, "status": event.status, "duration_ms": event.duration_ms, "details": event.details}
        for event in legacy_events
    ]
    assert "tool limit" in reopened.error[0].value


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
        assert {tool.name for tool in declarations} == {*names, "read_web_page", "stock_quote"}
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
    assert search_queries and set(search_queries) == {public_query}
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
    restored = timeline_rows(reopened.expander[0].markdown[0].value)
    for name in names:
        assert any(event.startswith(f"{name} · ") and " · OK · " in event for event in restored)
    assert any(event.startswith("Model 5 · Reply ready · OK · ") for event in restored)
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


def _complete(database, conversation_id, prompt):
    turn_id = uuid4()
    database.start_turn(conversation_id, turn_id, prompt)
    database.complete_turn(turn_id, "Done.")


def test_conversation_list_is_recent_first_titled_and_skips_empty_chats(database):
    first, second = uuid4(), uuid4()
    before = {chat.id for chat in database.conversations(limit=1000)}
    _complete(database, first, "First chat opener")
    _complete(database, second, "Second chat opener")
    _complete(database, first, "Follow-up in the first chat")
    listed = [chat for chat in database.conversations(limit=1000) if chat.id not in before]
    assert [(chat.id, chat.title) for chat in listed] == [(first, "First chat opener"), (second, "Second chat opener")]
    assert len(database.conversations(limit=1)) == 1


def test_sidebar_lists_chats_and_switches_between_them(database):
    first, second = uuid4(), uuid4()
    tag = uuid4().hex[:6]
    first_title, second_title = f"Sidebar first {tag}", f"Sidebar second {tag}"
    _complete(database, first, first_title)
    _complete(database, second, second_title)
    app = _open(second)
    assert not app.exception
    buttons = {button.label: button for button in app.sidebar.button}
    assert buttons[second_title].disabled and not buttons[first_title].disabled
    buttons[first_title].click().run(timeout=15)
    assert not app.exception
    assert app.query_params["conversation"] == str(first)
    assert any(first_title in message.value for message in app.chat_message[0].markdown)
