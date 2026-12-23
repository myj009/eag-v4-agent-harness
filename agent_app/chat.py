from collections.abc import Callable
from threading import Lock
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
        self._active: set[UUID] = set()
        self._lock = Lock()

    def is_active(self, turn_id: UUID) -> bool:
        with self._lock:
            return turn_id in self._active

    def submit(
        self,
        conversation_id: UUID,
        turn_id: UUID,
        prompt: str,
        on_activity: Callable[[ActivityEvent], None] | None = None,
    ) -> bool:
        prompt = prompt.strip()
        with self._lock:
            if not prompt or not self.store.start_turn(conversation_id, turn_id, redact(prompt, self.secrets)):
                return False
            self._active.add(turn_id)
        try:
            self._run_turn(conversation_id, turn_id, on_activity)
        finally:
            with self._lock:
                self._active.discard(turn_id)
        return True

    def _run_turn(self, conversation_id, turn_id, on_activity):
        messages = self.store.messages(conversation_id, through_turn=turn_id)
        verified = []

        def record(event: ActivityEvent) -> None:
            safe_event = ActivityEvent(event.kind, event.status, event.duration_ms, redact(event.details, self.secrets, limit=4000))
            self.store.record_activity(turn_id, safe_event)
            if safe_event.kind == "tool_result" and safe_event.status == "ok":
                verified.append(safe_event.details["name"])
            if on_activity:
                on_activity(safe_event)

        try:
            reply = self.agent.run(messages, record)
        except ModelError as exc:
            error = redact(str(exc), self.secrets)
            if verified:
                tools = ", ".join(dict.fromkeys(verified))
                error += f" Verified results from {tools} are available in Agent activity."
            self.store.fail_turn(turn_id, error)
        else:
            self.store.complete_turn(turn_id, redact(reply, self.secrets))
