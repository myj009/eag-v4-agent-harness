from collections.abc import Sequence

from google import genai
from google.genai import types

from .store import Message


class ModelError(RuntimeError):
    pass


class GeminiModel:
    def __init__(self, api_key: str, model: str, timeout_seconds: int = 30):
        self.model = model
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=timeout_seconds * 1000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def reply(self, messages: Sequence[Message]) -> str:
        contents = [
            types.Content(
                role="model" if message.role == "assistant" else "user",
                parts=[types.Part.from_text(text=message.content)],
            )
            for message in messages
        ]
        try:
            response = self.client.models.generate_content(model=self.model, contents=contents)
            reply = response.text
        except Exception:
            raise ModelError(
                "Gemini did not complete the request. Check the API key, model, or quota, then try again."
            ) from None
        if not reply or not reply.strip():
            raise ModelError("Gemini returned no chat reply. Try rephrasing the message.")
        return reply.strip()
