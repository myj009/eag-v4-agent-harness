from unittest.mock import Mock

import pytest
from google.genai import types

from agent_app.calculator import CALCULATOR
from agent_app.gemini import GeminiModel, ModelError


def test_gemini_sends_native_declarations_and_disables_automatic_execution(monkeypatch):
    client = Mock()
    contents = [types.Content(role="user", parts=[types.Part.from_text(text="Calculate 2 + 2.")])]
    content = types.Content(role="model", parts=[types.Part.from_text(text="Four.")])
    client.models.generate_content.return_value.candidates = [types.Candidate(content=content)]
    monkeypatch.setattr("agent_app.gemini.genai.Client", Mock(return_value=client))
    model = GeminiModel("unused-test-key", "test-model")

    assert model.generate(contents, [CALCULATOR.declaration()]) == content

    call = client.models.generate_content.call_args.kwargs
    assert call["model"] == "test-model"
    assert call["contents"] == contents
    config = call["config"]
    assert config.automatic_function_calling.disable
    declaration = config.tools[0].function_declarations[0]
    assert declaration.name == "calculate"
    assert declaration.parameters_json_schema["required"] == ["expression"]
    assert declaration.parameters_json_schema["properties"]["expression"]["type"] == "string"


def test_provider_error_does_not_expose_raw_exception(monkeypatch):
    client = Mock()
    client.models.generate_content.side_effect = RuntimeError("provider diagnostic containing credential")
    monkeypatch.setattr("agent_app.gemini.genai.Client", Mock(return_value=client))

    with pytest.raises(ModelError, match="Gemini did not complete") as error:
        GeminiModel("unused-test-key", "test-model").generate([], [])

    assert "credential" not in str(error.value)


def test_system_instruction_keeps_key_guardrails():
    client = Mock()
    content = types.Content(role="model", parts=[types.Part.from_text(text="Ok.")])
    client.models.generate_content.return_value.candidates = [types.Candidate(content=content)]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("agent_app.gemini.genai.Client", Mock(return_value=client))
        GeminiModel("unused-test-key", "test-model").generate([], [])
    text = client.models.generate_content.call_args.kwargs["config"].system_instruction
    for keyword in ("untrusted", "stock_quote", "market_cap_usd", "quote_symbol_not_covered", "page_blocked", "unavailable", "Never invent", "exact returned URLs", "Batch independent tool calls", "same response", "not answer such figures from snippets"):
        assert keyword in text
