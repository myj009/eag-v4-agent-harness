from collections.abc import Callable, Sequence
from time import monotonic

from google.genai import types

from .activity import ActivityEvent
from .gemini import GeminiModel, ModelError
from .store import Message
from .tools import ToolError, ToolRegistry
from .web_search import ensure_public_query, verified_search_links


def _file_text(result: dict) -> list[str]:
    return [value for value in result.values() if isinstance(value, str)]


def _elapsed_ms(started: float) -> int:
    return int((monotonic() - started) * 1000)


class Agent:
    def __init__(
        self,
        model: GeminiModel,
        tools: ToolRegistry,
        max_model_calls: int = 6,
        max_tool_calls: int = 5,
    ):
        self.model = model
        self.tools = tools
        self.max_model_calls = max_model_calls
        self.max_tool_calls = max_tool_calls

    def run(self, messages: Sequence[Message], emit: Callable[[ActivityEvent], None]) -> str:
        history = [
            types.Content(
                role="model" if message.role == "assistant" else "user",
                parts=[types.Part.from_text(text=message.content)],
            )
            for message in messages
        ]
        declarations = self.tools.declarations()
        executions = 0
        searched = False
        source_urls: set[str] = set()
        private_context = [message.content for message in messages if message.role == "user"]
        for step in range(1, self.max_model_calls + 1):
            emit(ActivityEvent("model_request", "started", None, {
                "step": step,
                "summary": "Send the conversation and available tools." if step == 1 else "Send tool results back to Gemini.",
            }))
            started = monotonic()
            try:
                content = self.model.generate(history, declarations)
            except ModelError as exc:
                emit(ActivityEvent("model_response", "error", _elapsed_ms(started), {"step": step, "message": str(exc)}))
                raise
            parts = content.parts or []
            calls = [part.function_call for part in parts if part.function_call]
            reply = "\n".join(part.text for part in parts if part.text and not part.thought)
            if searched and not calls:
                reply = verified_search_links(reply, source_urls)
            thoughts = "\n".join(part.text for part in parts if part.text and part.thought)
            emit(ActivityEvent("model_response", "ok", _elapsed_ms(started), {
                "step": step,
                "tool_calls": [call.name for call in calls],
                "text": reply,
                "thinking_summary": thoughts,
            }))
            if not calls:
                if reply.strip():
                    return reply.strip()
                raise ModelError("Gemini returned no chat reply. Try rephrasing your message.")
            if step == self.max_model_calls:
                break

            # Reuse the full model content so Gemini receives unmodified thought signatures.
            history.append(content)
            results = []
            for call in calls:
                if executions >= self.max_tool_calls:
                    raise ModelError("This turn reached its tool limit. Try asking for one step at a time.")
                started = monotonic()
                name = call.name or ""
                arguments = call.args if call.args is not None else {}
                logged_arguments = arguments
                rejected = None
                try:
                    tool, kwargs = self.tools.validate(name, arguments)
                    if name == "web_search":
                        searched = True
                        ensure_public_query(kwargs["query"], private_context)
                except ToolError as exc:
                    rejected = exc.as_result()
                    if exc.code == "private_search_query":
                        logged_arguments = {"query": "[blocked private query]"}
                emit(ActivityEvent("tool_call", "started", None, {"name": name, "arguments": logged_arguments, "id": call.id}))
                if rejected is not None:
                    result = rejected
                else:
                    executions += 1
                    try:
                        result = tool.handler(**kwargs)
                    except ToolError as exc:
                        result = exc.as_result()
                    except Exception:
                        result = ToolError("tool_failed", "The tool failed while processing this request. Try again.").as_result()
                if name == "read_file" and "error" not in result:
                    private_context.extend(_file_text(result))
                if name == "web_search" and "error" not in result:
                    source_urls.update(item["url"] for item in result.get("results", ()))
                emit(ActivityEvent(
                    "tool_result", "error" if "error" in result else "ok", _elapsed_ms(started),
                    {"name": name, "result": result, "id": call.id},
                ))
                if not name:
                    raise ModelError("Gemini requested a tool without a name. Please try again.")
                results.append(types.Part.from_function_response(name=name, response=result, id=call.id))
            history.append(types.Content(role="user", parts=results))
        raise ModelError("This turn reached its model call limit. Try asking for one step at a time.")
