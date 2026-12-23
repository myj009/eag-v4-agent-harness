from threading import Barrier, Lock, current_thread
from unittest.mock import Mock

from google.genai import types
import pytest

from agent_app.agent import Agent
from agent_app.gemini import ModelError
from agent_app.store import Message
from agent_app.tools import Tool, ToolArguments, ToolError, ToolRegistry
from agent_app.web_search import SearchArguments


def calls(*specifications):
    return types.Content(role="model", parts=[
        types.Part(
            function_call=types.FunctionCall(name=name, args=arguments, id=identifier),
            thought_signature=b"keep-signature",
        )
        for name, arguments, identifier in specifications
    ])


def search_call(query, identifier=None):
    return "web_search", {"query": query}, identifier


def search_tool(handler):
    return Tool("web_search", "Search", SearchArguments, handler)


def reply():
    return types.Content(role="model", parts=[types.Part.from_text(text="Finished.")])


def test_parallel_tools_overlap_and_send_one_ordered_response_on_main_thread():
    barrier = Barrier(2, timeout=3)
    counter_lock = Lock()
    pending = peak = 0
    runner = current_thread()
    result_events = []

    def handle(query):
        nonlocal pending, peak
        with counter_lock:
            pending += 1
            peak = max(peak, pending)
        try:
            barrier.wait()
            if query == "Broken search":
                raise ToolError("search_failed", "Unavailable")
            return {"results": [], "query": query}
        finally:
            with counter_lock:
                pending -= 1

    def emit(event):
        assert current_thread() is runner
        result_events.append(event)

    response = calls(
        search_call("First question", "first"),
        search_call("Broken search", "broken"),
        search_call("Third question"),
        search_call("Last question"),
    )
    model = Mock()
    model.generate.side_effect = [response, reply()]
    agent = Agent(model, ToolRegistry([search_tool(handle)]), max_parallel_tools=2)

    assert agent.run([Message("user", "Search please")], emit) == "Finished."
    assert peak == 2
    assert model.generate.call_count == 2
    contents, _ = model.generate.call_args.args
    assert contents[-2] is response
    assert contents[-2].parts[0].thought_signature == b"keep-signature"
    parts = [part.function_response for part in contents[-1].parts]
    assert [part.id for part in parts] == ["first", "broken", None, None]
    assert [part.response.get("query") for part in parts] == ["First question", None, "Third question", "Last question"]
    assert parts[1].response["error"]["code"] == "search_failed"
    assert [event.details["operation_id"] for event in result_events if event.kind == "tool_result"] == [
        "1:0", "1:1", "1:2", "1:3",
    ]


def test_first_attempts_take_priority_and_retries_use_remaining_budget_in_order():
    invoked = []

    def handler(query):
        invoked.append(query)
        if invoked.count(query) == 1:
            raise ToolError("search_timeout", "Timed out")
        return {"results": []}

    model = Mock()
    model.generate.side_effect = [calls(search_call("First search"), search_call("Second search")), reply()]
    agent = Agent(model, ToolRegistry([search_tool(handler)]), max_tool_calls=3, max_parallel_tools=1)

    assert agent.run([Message("user", "Search please")], lambda _: None) == "Finished."
    assert invoked == ["First search", "Second search", "First search"]
    parts = [part.function_response for part in model.generate.call_args.args[0][-1].parts]
    assert parts[0].response == {"results": []}
    assert parts[1].response["error"]["code"] == "search_timeout"


def test_budget_caps_executions_and_leaves_saved_results():
    handler = Mock(return_value={"results": []})
    model = Mock()
    model.generate.return_value = calls(*(search_call(f"Query {index}") for index in range(4)))
    events = []

    with pytest.raises(ModelError, match="tool limit"):
        Agent(model, ToolRegistry([search_tool(handler)]), max_tool_calls=2).run(
            [Message("user", "Search please")], events.append,
        )

    assert {invocation.kwargs["query"] for invocation in handler.call_args_list} == {"Query 0", "Query 1"}
    assert [event.status for event in events if event.kind == "tool_result"] == ["ok", "ok"]
    assert model.generate.call_count == 1


def test_mixed_file_and_web_round_checks_private_file_before_outbound_search():
    class ReadArguments(ToolArguments):
        path: str

    read_file = Tool("read_file", "Read", ReadArguments, lambda path: {"content": "API key: SECRET_123"})
    web_handler = Mock()
    model = Mock()
    model.generate.side_effect = [
        calls(search_call("Museum SECRET_123", "outbound"), ("read_file", {"path": "notes.txt"}, "file")),
        reply(),
    ]
    events = []

    assert Agent(model, ToolRegistry([read_file, search_tool(web_handler)])).run(
        [Message("user", "Search please")], events.append,
    ) == "Finished."
    web_handler.assert_not_called()
    parts = [part.function_response for part in model.generate.call_args.args[0][-1].parts]
    assert [part.id for part in parts] == ["outbound", "file"]
    assert parts[0].response["error"]["code"] == "private_search_query"
    assert all("Museum SECRET_123" not in str(event) for event in events)


def test_two_different_independent_tools_can_overlap():
    from agent_app.calculator import CALCULATOR

    barrier = Barrier(2, timeout=3)

    def search(query):
        barrier.wait()
        return {"results": []}

    def calculate(expression):
        barrier.wait()
        return CALCULATOR.handler(expression=expression)

    calculator = Tool("calculate", "Calculate", CALCULATOR.arguments, calculate)
    model = Mock()
    model.generate.side_effect = [
        calls(search_call("Museum information"), ("calculate", {"expression": "1+2"}, "sum")),
        reply(),
    ]

    assert Agent(model, ToolRegistry([search_tool(search), calculator])).run(
        [Message("user", "Search for a museum and calculate 1+2.")], lambda _: None,
    ) == "Finished."
    parts = [part.function_response for part in model.generate.call_args.args[0][-1].parts]
    assert [part.response for part in parts] == [{"results": []}, {"value": 3}]


def test_page_waits_for_earlier_search_to_authorize_its_url():
    class PageArguments(ToolArguments):
        url: str

    url = "https://quotes.example/XYZ"
    page_fetch = Mock(return_value={"url": url, "content": "Result"})
    page = Tool("read_web_page", "Read page", PageArguments, page_fetch)
    search_handler = Mock(side_effect=[
        ToolError("search_timeout", "Timed out"),
        {"results": [{"url": url}]},
    ])
    search = search_tool(search_handler)
    model = Mock()
    model.generate.side_effect = [
        calls(search_call("XYZ quotes"), ("read_web_page", {"url": url}, "page")),
        reply(),
    ]

    assert Agent(model, ToolRegistry([search, page])).run(
        [Message("user", "Look up XYZ.")], lambda _: None,
    ) == "Finished."
    assert search_handler.call_count == 2
    page_fetch.assert_called_once_with(url=url)
    parts = [part.function_response for part in model.generate.call_args.args[0][-1].parts]
    assert parts[1].response == {"url": url, "content": "Result"}
