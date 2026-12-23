from unittest.mock import Mock
from uuid import uuid4

from agent_app.chat import ChatService
from agent_app.gemini import ModelError
from agent_app.store import Message


def test_followup_uses_saved_conversation_context():
    store = Mock()
    model = Mock()
    conversation_id, turn_id = uuid4(), uuid4()
    messages = [
        Message("user", "Remember the color violet."),
        Message("assistant", "I will remember violet."),
        Message("user", "Which color?"),
    ]
    store.messages.return_value = messages
    model.reply.return_value = "Violet."

    assert ChatService(store, model).submit(conversation_id, turn_id, " Which color? ")

    store.start_turn.assert_called_once_with(conversation_id, turn_id, "Which color?")
    store.messages.assert_called_once_with(conversation_id, through_turn=turn_id)
    model.reply.assert_called_once_with(messages)
    store.complete_turn.assert_called_once_with(turn_id, "Violet.")


def test_duplicate_turn_does_not_call_the_model():
    store = Mock()
    store.start_turn.return_value = False
    model = Mock()

    assert not ChatService(store, model).submit(uuid4(), uuid4(), "Hello")
    model.reply.assert_not_called()
    store.complete_turn.assert_not_called()


def test_model_error_is_saved_for_the_user():
    store = Mock()
    model = Mock()
    turn_id = uuid4()
    model.reply.side_effect = ModelError("Check your Gemini settings and try again.")

    assert ChatService(store, model).submit(uuid4(), turn_id, "Hello")

    store.fail_turn.assert_called_once_with(turn_id, "Check your Gemini settings and try again.")
    store.complete_turn.assert_not_called()
