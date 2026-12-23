from collections.abc import Callable, Sequence
from time import monotonic
from urllib.parse import unquote
import json

from google.genai import types

from .activity import ActivityEvent
from .deadlines import CallDeadlineExceeded, within_deadline
from .gemini import GeminiModel, ModelError, TransientModelError
from .store import Message
from .tools import ToolError, ToolRegistry
from .web_search import URL_TEXT, ensure_public_query, verified_search_links


def _file_text(result: dict) -> list[str]:
    return [value for value in result.values() if isinstance(value, str)]


def _elapsed_ms(started: float) -> int:
    return int((monotonic() - started) * 1000)


def _context_size(contents, declarations) -> int:
    payloads = [item.model_dump(mode="python", exclude_none=True) for item in (*contents, *declarations)]
    return len(json.dumps(payloads, default=repr).encode("utf-8"))


def _bounded_context(saved_history, active_rounds, declarations, limit):
    selected = list(saved_history)
    while _context_size([*selected, *active_rounds], declarations) > limit:
        if len(selected) <= 1:
            raise ModelError("This turn reached its context limit. Try a smaller file or a shorter request.")
        # Discard a prior user message and any following assistant messages together.
        del selected[0]
        while selected and selected[0].role == "model":
            del selected[0]
    return [*selected, *active_rounds]


class Agent:
    def __init__(
        self,
        model: GeminiModel,
        tools: ToolRegistry,
        max_model_calls: int = 6,
        max_tool_calls: int = 12,
        *,
        model_timeout: float = 30,
        tool_timeout: float = 20,
        context_bytes: int = 96_000,
    ):
        self.model = model
        self.tools = tools
        self.max_model_calls = max_model_calls
        self.max_tool_calls = max_tool_calls
        self.model_timeout = model_timeout
        self.tool_timeout = tool_timeout
        self.context_bytes = context_bytes

    def _generate(self, history, active_rounds, declarations, emit, steps):
        contents = _bounded_context(history, active_rounds, declarations, self.context_bytes)
        for attempt in (1, 2):
            step = next(steps, None)
            if step is None:
                raise ModelError("This turn reached its model call limit. Try asking for one step at a time.")
            emit(ActivityEvent("model_request", "started", None, {
                "step": step, "attempt": attempt,
                "summary": "Send the conversation and available tools." if not active_rounds else "Send tool results back to Gemini.",
            }))
            started = monotonic()
            try:
                content = within_deadline(lambda: self.model.generate(contents, declarations), self.model_timeout)
            except CallDeadlineExceeded:
                error = ModelError("Gemini timed out. Try a shorter request or try again.")
            except ModelError as exc:
                error = exc
            else:
                return step, content, started
            emit(ActivityEvent("model_response", "error", _elapsed_ms(started), {"step": step, "message": str(error)}))
            if not isinstance(error, TransientModelError) or attempt == 2 or step == self.max_model_calls:
                raise error

    def _execute(self, tool, kwargs, name, identifier, arguments, emit, executions):
        for attempt in (1, 2):
            if executions >= self.max_tool_calls:
                raise ModelError("This turn reached its tool limit. Try asking for one step at a time.")
            executions += 1
            started = monotonic()
            emit(ActivityEvent("tool_call", "started", None, {
                "name": name, "arguments": arguments, "id": identifier, "attempt": attempt,
            }))
            try:
                result = within_deadline(lambda: tool.handler(**kwargs), self.tool_timeout)
            except CallDeadlineExceeded:
                result = ToolError("tool_timeout", "The tool timed out. Try a smaller request or try again.").as_result()
            except ToolError as exc:
                result = exc.as_result()
            except Exception:
                result = ToolError("tool_failed", "The tool failed while processing this request. Try again.").as_result()
            emit(ActivityEvent("tool_result", "error" if "error" in result else "ok", _elapsed_ms(started), {
                "name": name, "result": result, "id": identifier, "attempt": attempt,
            }))
            # Only retry a provider timeout when its first execution has already returned.
            if result.get("error", {}).get("code") != "search_timeout" or attempt == 2 or executions == self.max_tool_calls:
                return result, executions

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
        used_web = False
        source_urls: set[str] = set()
        private_context = [message.content for message in messages if message.role == "user"]
        user_urls = {match.rstrip(".,;!?") for message in private_context for match in URL_TEXT.findall(message)}
        active_rounds = []
        steps = iter(range(1, self.max_model_calls + 1))
        while True:
            step, content, started = self._generate(history, active_rounds, declarations, emit, steps)
            parts = content.parts or []
            calls = [part.function_call for part in parts if part.function_call]
            reply = "\n".join(part.text for part in parts if part.text and not part.thought)
            if used_web and not calls:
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
            active_rounds.append(content)
            results = []
            for call in calls:
                name = call.name or ""
                arguments = call.args if call.args is not None else {}
                logged_arguments = arguments
                rejected = None
                try:
                    tool, kwargs = self.tools.validate(name, arguments)
                    if name == "web_search":
                        used_web = True
                        ensure_public_query(kwargs["query"], private_context)
                    if name == "read_web_page":
                        used_web = True
                        url = kwargs["url"]
                        ensure_public_query(unquote(url), private_context)
                        if url not in source_urls and url not in user_urls:
                            raise ToolError("page_url_not_provided", "Use a URL from the user or a web search result.")
                except ToolError as exc:
                    rejected = exc.as_result()
                    if exc.code == "private_search_query":
                        if name == "read_web_page":
                            logged_arguments = {"url": "[blocked private URL]"}
                            rejected = ToolError(
                                "private_page_url", "Leave private identifiers and credentials out of web page URLs.",
                            ).as_result()
                        else:
                            logged_arguments = {"query": "[blocked private query]"}
                    elif exc.code == "page_url_not_provided":
                        logged_arguments = {"url": "[URL omitted]"}
                if rejected is not None:
                    emit(ActivityEvent("tool_call", "started", None, {"name": name, "arguments": logged_arguments, "id": call.id}))
                    result = rejected
                    emit(ActivityEvent("tool_result", "error", 0, {"name": name, "result": result, "id": call.id}))
                else:
                    result, executions = self._execute(tool, kwargs, name, call.id, logged_arguments, emit, executions)
                if name == "read_file" and "error" not in result:
                    private_context.extend(_file_text(result))
                if name == "web_search" and "error" not in result:
                    source_urls.update(item["url"] for item in result.get("results", ()))
                if name == "read_web_page" and "url" in result:
                    source_urls.add(result["url"])
                if not name:
                    raise ModelError("Gemini requested a tool without a name. Please try again.")
                results.append(types.Part.from_function_response(name=name, response=result, id=call.id))
            active_rounds.append(types.Content(role="user", parts=results))
        raise ModelError("This turn reached its model call limit. Try asking for one step at a time.")
