from unittest.mock import Mock

from google.genai import types

from agent_app.agent import Agent
from agent_app.calculator import CALCULATOR
from agent_app.store import Message
from agent_app.tools import ToolRegistry


def _call(name, arguments, identifier):
    return types.Content(role="model", parts=[types.Part(
        function_call=types.FunctionCall(name=name, args=arguments, id=identifier),
        thought_signature=b"preserve-exactly",
    )])


def test_invalid_and_unknown_calls_are_returned_before_valid_execution():
    invalid = _call("calculate", {"expression": 360}, "invalid")
    unknown = _call("invented", {}, "unknown")
    valid = _call("calculate", {"expression": "2 + 2"}, "valid")
    messages = [Message("user", "Calculate two plus two.")]
    observed = []
    events = []

    def receive(contents, declarations):
        observed.append(list(contents))
        if len(observed) == 1:
            return invalid
        if len(observed) == 2:
            return unknown
        if len(observed) == 3:
            return valid
        return types.Content(role="model", parts=[
            types.Part(text="This is a provided thinking summary.", thought=True),
            types.Part.from_text(text="Four."),
        ])

    model = Mock()
    model.generate.side_effect = receive

    assert Agent(model, ToolRegistry([CALCULATOR])).run(messages, events.append) == "Four."
    assert observed[1][-2] is invalid
    assert observed[1][-2].parts[0].thought_signature == b"preserve-exactly"
    assert observed[1][-1].parts[0].function_response.id == "invalid"
    assert observed[1][-1].parts[0].function_response.response["error"]["code"] == "invalid_arguments"
    assert observed[2][-1].parts[0].function_response.response["error"]["code"] == "unknown_tool"
    assert observed[3][-1].parts[0].function_response.response == {"value": 4}
    assert [event.status for event in events if event.kind == "tool_result"] == ["error", "error", "ok"]
    assert events[-1].details["thinking_summary"] == "This is a provided thinking summary."


def test_search_retries_once_and_uses_tool_budget():
    import pytest

    from agent_app.gemini import ModelError
    from agent_app.tools import Tool, ToolError
    from agent_app.web_search import SearchArguments

    search = Mock(side_effect=ToolError("search_timeout", "Search timed out."))
    tool = Tool("web_search", "Search the web.", SearchArguments, search)
    model = Mock()
    model.generate.side_effect = [
        _call("web_search", {"query": "museum admission"}, "search"),
        _call("web_search", {"query": "museum opening hours"}, "extra"),
    ]
    events = []

    with pytest.raises(ModelError, match="tool limit"):
        Agent(model, ToolRegistry([tool]), max_tool_calls=2).run([Message("user", "Museum facts.")], events.append)

    assert search.call_count == 2
    assert [event.details["attempt"] for event in events if event.kind == "tool_result"] == [1, 2]


def test_provider_retry_counts_as_model_call():
    import pytest

    from agent_app.gemini import ModelError, TransientModelError

    model = Mock()
    model.generate.side_effect = TransientModelError("Gemini timed out.")
    events = []
    with pytest.raises(ModelError, match="Gemini timed out"):
        Agent(model, ToolRegistry([]), max_model_calls=2, retry_delay=0).run([Message("user", "Hello.")], events.append)
    assert model.generate.call_count == 2
    assert [event.details["attempt"] for event in events if event.kind == "model_request"] == [1, 2]


def test_context_drops_old_turn_and_preserves_current_protocol():
    model = Mock()
    call = _call("calculate", {"expression": "2 + 2"}, "tool")
    model.generate.side_effect = [
        call,
        types.Content(role="model", parts=[types.Part.from_text(text="Four.")]),
    ]
    messages = [
        Message("user", "Past user message " * 200),
        Message("assistant", "Past assistant answer " * 200),
        Message("user", "Two plus two?"),
    ]

    assert Agent(model, ToolRegistry([CALCULATOR]), context_bytes=1200).run(messages, lambda _: None) == "Four."
    sent_history = model.generate.call_args.args[0]
    assert len(sent_history) == 3
    assert sent_history[0].parts[0].text == "Two plus two?"
    assert sent_history[1] is call
    assert sent_history[2].parts[0].function_response.id == "tool"


def test_handler_deadline_does_not_repeat_in_flight_call():
    from threading import Event

    from agent_app.tools import Tool
    from agent_app.web_search import SearchArguments

    entered, unblock = Event(), Event()
    search = Mock(side_effect=lambda **kwargs: (entered.set(), unblock.wait(2), {"results": []})[-1])
    tool = Tool("web_search", "Search the web.", SearchArguments, search)
    model = Mock()
    model.generate.side_effect = [
        _call("web_search", {"query": "museum admission"}, "search"),
        types.Content(role="model", parts=[types.Part.from_text(text="Search timed out.")]),
    ]

    try:
        assert Agent(model, ToolRegistry([tool]), tool_timeout=0.05).run(
            [Message("user", "Museum facts.")], lambda _: None
        ) == "Search timed out."
        assert entered.is_set() and search.call_count == 1
        assert model.generate.call_args.args[0][-1].parts[0].function_response.response["error"]["code"] == "tool_timeout"
    finally:
        unblock.set()


def test_final_step_asks_for_an_answer_without_tools():
    seen = []

    def receive(contents, declarations):
        seen.append((list(contents), declarations))
        if declarations:
            return _call("calculate", {"expression": "2 + 2"}, f"c{len(seen)}")
        return types.Content(role="model", parts=[types.Part.from_text(text="Partial answer.")])

    model = Mock()
    model.generate.side_effect = receive
    events = []
    reply = Agent(model, ToolRegistry([CALCULATOR]), max_model_calls=2).run([Message("user", "Go.")], events.append)
    assert reply == "Partial answer."
    assert [bool(declarations) for _, declarations in seen] == [True, True, False]
    assert "Answer now without calling tools" in seen[-1][0][-1].parts[-1].text
    assert [event.details["step"] for event in events if event.kind == "model_response"] == [1, 2, 3]


def test_transient_error_sleeps_once_then_succeeds(monkeypatch):
    from agent_app.gemini import TransientModelError

    sleeps = []
    monkeypatch.setattr("agent_app.agent.sleep", sleeps.append)
    model = Mock()
    model.generate.side_effect = [TransientModelError("down"), types.Content(role="model", parts=[types.Part.from_text(text="Hi.")])]
    assert Agent(model, ToolRegistry([]), retry_delay=0.7).run([Message("user", "Hello.")], lambda _: None) == "Hi."
    assert sleeps == [0.7]


def test_no_sleep_for_non_transient_or_after_final_failure(monkeypatch):
    import pytest

    from agent_app.gemini import ModelError, TransientModelError

    sleeps = []
    monkeypatch.setattr("agent_app.agent.sleep", sleeps.append)
    model = Mock()
    model.generate.side_effect = ModelError("bad key")
    with pytest.raises(ModelError):
        Agent(model, ToolRegistry([])).run([Message("user", "Hello.")], lambda _: None)
    assert sleeps == []
    model = Mock()
    model.generate.side_effect = TransientModelError("down")
    with pytest.raises(ModelError):
        Agent(model, ToolRegistry([])).run([Message("user", "Hello.")], lambda _: None)
    assert model.generate.call_count == 2
    assert len(sleeps) == 1
