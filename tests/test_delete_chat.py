"""Chat deletion: store contract and sidebar confirm flow (needs TEST_DATABASE_URL)."""

import os
from uuid import uuid4

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from agent_app.activity import ActivityEvent
from agent_app.store import PostgresStore

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="set TEST_DATABASE_URL to run Streamlit/DB tests",
)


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


def _chat(store, prompt, *, finish=True):
    conversation_id, turn_id = uuid4(), uuid4()
    store.start_turn(conversation_id, turn_id, prompt)
    store.record_activity(turn_id, ActivityEvent("model_request", "OK", 1, {"step": 1}))
    if finish:
        store.complete_turn(turn_id, "answer")
    return conversation_id, turn_id


def _count(store, table):
    with store.connect() as connection:
        return connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def _open(conversation_id):
    app = AppTest.from_file("../app.py")
    app.query_params["conversation"] = str(conversation_id)
    return app.run(timeout=15)


def _keys(app):
    return {button.key for button in app.button}


def test_delete_removes_everything_and_leaves_others(database):
    doomed, _ = _chat(database, "delete me")
    kept, kept_turn = _chat(database, "keep me")
    before = {t: _count(database, t) for t in ("messages", "turns", "activity", "conversations")}
    assert database.delete_conversation(doomed) is True
    assert database.turns(doomed) == [] and database.messages(doomed) == [] and database.activity(doomed) == []
    assert {t: _count(database, t) for t in before} == {"messages": before["messages"] - 2, "turns": before["turns"] - 1, "activity": before["activity"] - 1, "conversations": before["conversations"] - 1}
    assert [m.content for m in database.messages(kept)] == ["keep me", "answer"]
    assert len(database.activity(kept)) == 1
    assert kept in {c.id for c in database.conversations()}


def test_delete_missing_returns_false(database):
    assert database.delete_conversation(uuid4()) is False


def test_delete_refuses_running_turn_and_deletes_nothing(database):
    conversation_id, _ = _chat(database, "still going", finish=False)
    with pytest.raises(ValueError, match="still running"):
        database.delete_conversation(conversation_id)
    assert len(database.turns(conversation_id)) == 1
    assert len(database.messages(conversation_id)) == 1


def test_delete_button_shows_confirm_then_cancel_keeps_chat(database):
    chat_id, _ = _chat(database, "cancel test")
    app = _open(uuid4())
    assert f"delete-{chat_id}" in _keys(app)
    app.button(key=f"delete-{chat_id}").click().run(timeout=15)
    assert f"confirm-delete-{chat_id}" in _keys(app) and f"chat-{chat_id}" not in _keys(app)
    assert any("Delete this chat?" in c.value for c in app.sidebar.caption)
    app.button(key=f"cancel-delete-{chat_id}").click().run(timeout=15)
    assert f"chat-{chat_id}" in _keys(app) and f"confirm-delete-{chat_id}" not in _keys(app)
    assert database.turns(chat_id)


def test_confirm_deletes_other_chat_and_keeps_current(database):
    chat_id, _ = _chat(database, "remove from list")
    current = uuid4()
    app = _open(current)
    app.button(key=f"delete-{chat_id}").click().run(timeout=15)
    app.button(key=f"confirm-delete-{chat_id}").click().run(timeout=15)
    assert f"chat-{chat_id}" not in _keys(app) and not database.turns(chat_id)
    assert app.query_params["conversation"] == [str(current)] or app.query_params["conversation"] == str(current)


def test_confirm_deleting_open_chat_switches_to_new_conversation(database):
    chat_id, _ = _chat(database, "currently open")
    app = _open(chat_id)
    app.query_params["theme"] = "light"
    app.button(key=f"delete-{chat_id}").click().run(timeout=15)
    app.button(key=f"confirm-delete-{chat_id}").click().run(timeout=15)
    assert not database.turns(chat_id)
    new_id = app.query_params["conversation"]
    new_id = new_id[0] if isinstance(new_id, list) else new_id
    assert new_id != str(chat_id)
    assert f"chat-{chat_id}" not in _keys(app)
    theme = app.query_params["theme"]
    assert (theme[0] if isinstance(theme, list) else theme) == "light"


def test_running_turn_shows_warning_in_sidebar(database):
    chat_id, _ = _chat(database, "busy", finish=False)
    app = _open(uuid4())
    app.button(key=f"delete-{chat_id}").click().run(timeout=15)
    app.button(key=f"confirm-delete-{chat_id}").click().run(timeout=15)
    assert any("still running" in w.value for w in app.sidebar.warning)
    assert database.turns(chat_id)
