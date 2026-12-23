from uuid import UUID

from .gemini import GeminiModel, ModelError
from .store import PostgresStore


class ChatService:
    def __init__(self, store: PostgresStore, model: GeminiModel):
        self.store = store
        self.model = model

    def submit(self, conversation_id: UUID, turn_id: UUID, prompt: str) -> bool:
        prompt = prompt.strip()
        if not prompt or not self.store.start_turn(conversation_id, turn_id, prompt):
            return False
        messages = self.store.messages(conversation_id, through_turn=turn_id)
        try:
            reply = self.model.reply(messages)
        except ModelError as exc:
            self.store.fail_turn(turn_id, str(exc))
        else:
            self.store.complete_turn(turn_id, reply)
        return True
