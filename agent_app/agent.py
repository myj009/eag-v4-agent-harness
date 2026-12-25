from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from itertools import islice
from time import monotonic, sleep
from urllib.parse import unquote
import json

from google.genai import types

from .activity import ActivityEvent
from .deadlines import CallDeadlineExceeded, within_deadline
from .gemini import GeminiModel, ModelError, TransientModelError
from .store import Message
from .tools import Tool, ToolError, ToolRegistry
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


_FINAL_ANSWER = (
    "Tool budget exhausted. Answer now without calling tools, using only the evidence gathered. "
    "Label any value you could not source as unavailable, and mark any total built from partial data as partial."
)
_WEB_TOOLS = {"web_search", "read_web_page"}
_PARALLEL_TOOLS = _WEB_TOOLS | {"read_file", "find_files", "calculate", "stock_quote"}


@dataclass(frozen=True)
class _ToolCall:
    index: int
    step: int
    call: types.FunctionCall
    tool: Tool | None
    arguments: dict
    logged_arguments: dict
    rejection: dict | None = None

    @property
    def name(self) -> str:
        return self.call.name or ""

    def event(self, attempt: int) -> dict:
        return {"name": self.name, "id": self.call.id, "attempt": attempt,
                "operation_id": f"{self.step}:{self.index}"}


def _independent_groups(calls, source_urls, user_urls):
    batch = []
    for call in calls:
        web_waits_for_file = call.name in _WEB_TOOLS and any(item.name == "read_file" for item in batch)
        page_waits_for_search = (
            call.name == "read_web_page"
            and call.arguments.get("url") not in source_urls
            and call.arguments.get("url") not in user_urls
            and any(item.name == "web_search" for item in batch)
        )
        serial = call.name not in _PARALLEL_TOOLS
        if batch and (web_waits_for_file or page_waits_for_search or serial):
            yield batch
            batch = []
        if serial:
            yield [call]
        else:
            batch.append(call)
    if batch:
        yield batch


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
        context_bytes: int = 400_000,
        max_parallel_tools: int = 3,
        retry_delay: float = 1.5,
    ):
        self.model = model
        self.tools = tools
        self.max_model_calls = max_model_calls
        self.max_tool_calls = max_tool_calls
        self.model_timeout = model_timeout
        self.tool_timeout = tool_timeout
        self.context_bytes = context_bytes
        self.max_parallel_tools = max_parallel_tools
        self.retry_delay = retry_delay

    def _generate(self, history, active_rounds, declarations, emit, steps):
        for attempt in (1, 2):
            step = next(steps, None)
            if step is None:
                raise ModelError("This turn reached its model call limit. Try asking for one step at a time.")
            final = step == self.max_model_calls + 1
            if final and active_rounds:
                # Last call: no tools, so the model must answer with the evidence gathered so far.
                last = active_rounds[-1]
                rounds = [*active_rounds[:-1], types.Content(role=last.role, parts=[*last.parts, types.Part.from_text(text=_FINAL_ANSWER)])]
                step_declarations = []
            else:
                rounds, step_declarations = active_rounds, declarations
            contents = _bounded_context(history, rounds, step_declarations, self.context_bytes)
            emit(ActivityEvent("model_request", "started", None, {
                "step": step, "attempt": attempt,
                "summary": "Ask Gemini for a final answer without tools." if final and active_rounds
                else "Send the conversation and available tools." if not active_rounds else "Send tool results back to Gemini.",
            }))
            started = monotonic()
            try:
                content = within_deadline(lambda: self.model.generate(contents, step_declarations), self.model_timeout)
            except CallDeadlineExceeded:
                error = ModelError("Gemini timed out. Try a shorter request or try again.")
            except ModelError as exc:
                error = exc
            else:
                return step, content, started
            emit(ActivityEvent("model_response", "error", _elapsed_ms(started), {"step": step, "message": str(error)}))
            if not isinstance(error, TransientModelError) or attempt == 2 or final:
                raise error
            sleep(self.retry_delay)

    def _invoke(self, call: _ToolCall) -> tuple[dict, int]:
        started = monotonic()
        try:
            result = within_deadline(lambda: call.tool.handler(**call.arguments), self.tool_timeout)
        except CallDeadlineExceeded:
            result = ToolError("tool_timeout", "The tool timed out. Try a smaller request or try again.").as_result()
        except ToolError as exc:
            result = exc.as_result()
        except Exception:
            result = ToolError("tool_failed", "The tool failed while processing this request. Try again.").as_result()
        return result, _elapsed_ms(started)

    def _attempts(self, calls, attempt, emit, results):
        pending = iter(calls)
        while batch := list(islice(pending, self.max_parallel_tools)):
            for call in batch:
                emit(ActivityEvent("tool_call", "started", None, {
                    **call.event(attempt), "arguments": call.logged_arguments,
                }))
            if len(batch) == 1:
                outcomes = [self._invoke(batch[0])]
            else:
                with ThreadPoolExecutor(max_workers=len(batch), thread_name_prefix="agent-tool") as pool:
                    outcomes = list(pool.map(self._invoke, batch))
            for call, (result, elapsed) in zip(batch, outcomes, strict=True):
                results[call.index] = result
                emit(ActivityEvent("tool_result", "error" if "error" in result else "ok", elapsed, {
                    **call.event(attempt), "result": result,
                }))

    def _prepare(self, calls, step):
        prepared = []
        for index, call in enumerate(calls):
            if not call.name:
                raise ModelError("Gemini requested a tool without a name. Please try again.")
            arguments = call.args if call.args is not None else {}
            try:
                tool, validated = self.tools.validate(call.name, arguments)
            except ToolError as exc:
                prepared.append(_ToolCall(index, step, call, None, {}, arguments, exc.as_result()))
            else:
                prepared.append(_ToolCall(index, step, call, tool, validated, arguments))
        return prepared

    def _guard(self, call, private_context, source_urls, user_urls):
        if call.rejection is not None:
            return call
        try:
            if call.name == "web_search":
                ensure_public_query(call.arguments["query"], private_context)
            elif call.name == "read_web_page":
                url = call.arguments["url"]
                ensure_public_query(unquote(url), private_context)
                if url not in source_urls and url not in user_urls:
                    raise ToolError("page_url_not_provided", "Use a URL from the user or a web search result.")
        except ToolError as exc:
            arguments = call.logged_arguments
            if exc.code == "private_search_query":
                if call.name == "read_web_page":
                    arguments = {"url": "[blocked private URL]"}
                    exc = ToolError("private_page_url", "Leave private identifiers and credentials out of web page URLs.")
                else:
                    arguments = {"query": "[blocked private query]"}
            elif exc.code == "page_url_not_provided":
                arguments = {"url": "[URL omitted]"}
            return replace(call, logged_arguments=arguments, rejection=exc.as_result())
        return call

    def _dispatch(self, prepared, available, private_context, source_urls, user_urls, emit):
        results = {}
        executed = 0
        retries = []
        # Protect a first attempt for every valid call before spending spare slots on retries.
        retry_slots = max(0, available - sum(call.rejection is None for call in prepared))
        pending = prepared
        while pending:
            admitted, overflow = [], []
            remaining = available - executed
            for call in pending:
                if call.rejection is not None:
                    admitted.append(call)
                elif remaining:
                    admitted.append(call)
                    remaining -= 1
                else:
                    overflow.append(call)
            if not admitted:
                raise ModelError("This turn reached its tool limit. Try asking for one step at a time.")
            if any(call.name in _WEB_TOOLS for call in admitted):
                # Inspect local file results before evaluating any outbound argument.
                admitted.sort(key=lambda call: call.name != "read_file")
            for group in _independent_groups(admitted, source_urls, user_urls):
                ready = []
                for call in group:
                    guarded = self._guard(call, private_context, source_urls, user_urls)
                    if guarded.rejection is None:
                        ready.append(guarded)
                        continue
                    payload = guarded.event(1)
                    emit(ActivityEvent("tool_call", "started", None, {
                        **payload, "arguments": guarded.logged_arguments,
                    }))
                    emit(ActivityEvent("tool_result", "error", 0, {**payload, "result": guarded.rejection}))
                    results[guarded.index] = guarded.rejection

                executed += len(ready)
                self._attempts(ready, 1, emit, results)
                timed_out = []
                for call in ready:
                    result = results[call.index]
                    if result.get("error", {}).get("code") == "search_timeout":
                        timed_out.append(call)
                    self._track_result(call, result, private_context, source_urls)

                # Retry a completed provider timeout while a dependent page may still be waiting.
                retry_now = timed_out[:retry_slots]
                retries.extend(timed_out[retry_slots:])
                self._attempts(retry_now, 2, emit, results)
                executed += len(retry_now)
                retry_slots -= len(retry_now)
                for call in retry_now:
                    self._track_result(call, results[call.index], private_context, source_urls)
            pending = overflow

        retry_batch = sorted(retries, key=lambda call: call.index)[:available - executed]
        self._attempts(retry_batch, 2, emit, results)
        for call in retry_batch:
            self._track_result(call, results[call.index], private_context, source_urls)
        return results, executed + len(retry_batch)

    @staticmethod
    def _track_result(call, result, private_context, source_urls):
        if "error" in result:
            return
        if call.name == "read_file":
            private_context.extend(_file_text(result))
        elif call.name == "web_search":
            source_urls.update(item["url"] for item in result.get("results", ()))
        elif call.name == "read_web_page" and "url" in result:
            source_urls.add(result["url"])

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
        steps = iter(range(1, self.max_model_calls + 2))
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
            if step > self.max_model_calls:
                break

            # Reuse the full model content so Gemini receives unmodified thought signatures.
            active_rounds.append(content)
            prepared = self._prepare(calls, step)
            used_web = used_web or any(call.name in _WEB_TOOLS and call.tool is not None for call in prepared)
            outcomes, dispatched = self._dispatch(
                prepared, self.max_tool_calls - executions, private_context, source_urls, user_urls, emit,
            )
            executions += dispatched
            results = [
                types.Part.from_function_response(name=call.name, response=outcomes[call.index], id=call.call.id)
                for call in prepared
            ]
            active_rounds.append(types.Content(role="user", parts=results))
        raise ModelError("This turn reached its model call limit. Try asking for one step at a time.")
