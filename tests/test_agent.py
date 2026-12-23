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
