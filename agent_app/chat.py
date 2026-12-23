from collections.abc import Callable
from uuid import UUID

from .activity import ActivityEvent, redact
from .agent import Agent
from .gemini import ModelError
from .store import PostgresStore


class ChatService:
    def __init__(self, store: PostgresStore, agent: Agent, secrets: tuple[str, ...] = ()):
        self.store = store
        self.agent = agent
        self.secrets = secrets

    def submit(
        self,
        conversation_id: UUID,
        turn_id: UUID,
        prompt: str,
        on_activity: Callable[[ActivityEvent], None] | None = None,
    ) -> bool:
        prompt = prompt.strip()
        if not prompt or not self.store.start_turn(conversation_id, turn_id, redact(prompt, self.secrets)):
            return False
        messages = self.store.messages(conversation_id, through_turn=turn_id)

        def record(event: ActivityEvent) -> None:
            safe_event = ActivityEvent(event.kind, event.status, event.duration_ms, redact(event.details, self.secrets, limit=4000))
            self.store.record_activity(turn_id, safe_event)
            if on_activity:
                on_activity(safe_event)

        try:
            reply = self.agent.run(messages, record)
        except ModelError as exc:
            self.store.fail_turn(turn_id, redact(str(exc), self.secrets))
        else:
            self.store.complete_turn(turn_id, redact(reply, self.secrets))
        return True
