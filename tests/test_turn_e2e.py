"""AppTest coverage requiring an isolated PostgreSQL database."""

import os
from unittest.mock import Mock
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
