from unittest.mock import Mock

import pytest

from agent_app.gemini import GeminiModel, ModelError
from agent_app.store import Message


def test_gemini_sends_saved_messages_in_model_order(monkeypatch):
    client = Mock()
    client.models.generate_content.return_value.text = " Here it is. "
    monkeypatch.setattr("agent_app.gemini.genai.Client", Mock(return_value=client))
    model = GeminiModel("unused-test-key", "test-model")

    assert model.reply([Message("user", "First"), Message("assistant", "Second")]) == "Here it is."

    call = client.models.generate_content.call_args.kwargs
    assert call["model"] == "test-model"
    assert [(part.role, part.parts[0].text) for part in call["contents"]] == [
        ("user", "First"),
        ("model", "Second"),
    ]


def test_provider_error_does_not_expose_raw_exception(monkeypatch):
    client = Mock()
    client.models.generate_content.side_effect = RuntimeError("provider diagnostic containing credential")
    monkeypatch.setattr("agent_app.gemini.genai.Client", Mock(return_value=client))

    with pytest.raises(ModelError, match="Gemini did not complete") as error:
        GeminiModel("unused-test-key", "test-model").reply([Message("user", "Hello")])

    assert "credential" not in str(error.value)
