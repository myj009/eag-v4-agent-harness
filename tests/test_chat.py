from unittest.mock import ANY, Mock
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
    model.run.return_value = "Violet."

    assert ChatService(store, model).submit(conversation_id, turn_id, " Which color? ")

    store.start_turn.assert_called_once_with(conversation_id, turn_id, "Which color?")
    store.messages.assert_called_once_with(conversation_id, through_turn=turn_id)
    model.run.assert_called_once_with(messages, ANY)
    store.complete_turn.assert_called_once_with(turn_id, "Violet.")


def test_duplicate_turn_does_not_call_the_model():
    store = Mock()
    store.start_turn.return_value = False
    model = Mock()

    assert not ChatService(store, model).submit(uuid4(), uuid4(), "Hello")
    model.run.assert_not_called()
    store.complete_turn.assert_not_called()


def test_model_error_is_saved_for_the_user():
    store = Mock()
    model = Mock()
    turn_id = uuid4()
    model.run.side_effect = ModelError("Check your Gemini settings and try again.")

    assert ChatService(store, model).submit(uuid4(), turn_id, "Hello")

    store.fail_turn.assert_called_once_with(turn_id, "Check your Gemini settings and try again.")
    store.complete_turn.assert_not_called()


def test_activity_saved_and_displayed_with_credentials_redacted():
    from agent_app.activity import ActivityEvent

    store = Mock()
    model = Mock()
    callback = Mock()
    turn_id = uuid4()

    def complete(messages, emit):
        emit(ActivityEvent("tool_call", "started", None, {"query": "test-key", "api_key": "other-key"}))
        return "Reply includes test-key"

    model.run.side_effect = complete
    service = ChatService(store, model, secrets=("test-key",))

    assert service.submit(uuid4(), turn_id, "Hello", on_activity=callback)
    saved = store.record_activity.call_args.args[1]
    assert saved.details == {"query": "[redacted]", "api_key": "[redacted]"}
    callback.assert_called_once_with(saved)
    store.complete_turn.assert_called_once_with(turn_id, "Reply includes [redacted]")


def test_failed_turn_preserves_verified_activity_and_unsets_active():
    from agent_app.activity import ActivityEvent

    store = Mock()
    runner = Mock()
    turn_id = uuid4()
    service = ChatService(store, runner)

    def fail(messages, emit):
        assert service.is_active(turn_id)
        emit(ActivityEvent("tool_result", "ok", 1, {"name": "calculate", "result": {"value": 5}}))
        raise ModelError("The search timed out.")

    runner.run.side_effect = fail
    assert service.submit(uuid4(), turn_id, "Get a total.")
    assert not service.is_active(turn_id)
    store.record_activity.assert_called_once()
    store.fail_turn.assert_called_once_with(turn_id, "The search timed out. Verified results from calculate are available in Agent activity.")
