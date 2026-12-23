from collections.abc import Sequence

from google import genai
from google.genai import types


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

    def generate(
        self, contents: Sequence[types.Content], declarations: list[types.FunctionDeclaration]
    ) -> types.Content:
        config = types.GenerateContentConfig(
            tools=[types.Tool(function_declarations=declarations)] if declarations else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            thinking_config=types.ThinkingConfig(include_thoughts=True),
        )
        try:
            response = self.client.models.generate_content(model=self.model, contents=list(contents), config=config)
        except Exception:
            raise ModelError(
                "Gemini did not complete the request. Check the API key, model, or quota, then try again."
            ) from None
        if not response.candidates or not response.candidates[0].content:
            raise ModelError("Gemini returned no chat reply. Try rephrasing the message.")
        return response.candidates[0].content
