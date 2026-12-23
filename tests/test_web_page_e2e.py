"""Exercise page retrieval through the Streamlit UI with deterministic public source fixtures."""

from email.message import Message
from io import BytesIO
import os
from threading import Barrier
from unittest.mock import Mock
from uuid import uuid4

from google.genai import types
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from agent_app.store import PostgresStore
from agent_app.ui import timeline_rows


pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="set TEST_DATABASE_URL to run Streamlit/DB tests",
)


def _calls(name, key, values):
    return types.Content(role="model", parts=[
        types.Part(function_call=types.FunctionCall(name=name, args={key: value}))
        for value in values
    ])


def _reply(text):
    return types.Content(role="model", parts=[types.Part.from_text(text=text)])


def test_search_read_and_sum_five_sourced_quotes(monkeypatch):
    symbols = ["META", "AAPL", "AMZN", "NFLX", "GOOGL"]
    prices = dict(zip(symbols, [500, 210, 180, 980, 190], strict=True))
    urls = [f"https://quotes.example/{ticker}" for ticker in symbols]
    queries = [f"{ticker} share price" for ticker in symbols]
    as_of = "10:30 UTC"
    reply = (
        "Fixture estimate: $2,060 USD at 10:30 UTC. "
        + " ".join(f"[{ticker}]({url})" for ticker, url in zip(symbols, urls, strict=True))
    )
    sequence = iter([
        _calls("web_search", "query", queries),
        _calls("read_web_page", "url", urls),
        _calls("calculate", "expression", ["500+210+180+980+190"]),
        _reply(reply),
    ])
    dispatched = []
    # The first three requests must overlap for the fixture provider to release them.
    search_wave = Barrier(3, timeout=3)

    def generate(self, contents, declarations):
        assert "read_web_page" in {declaration.name for declaration in declarations}
        dispatched.append(contents)
        return next(sequence)

    def search(query, **kwargs):
        ticker = query.split()[0]
        if ticker in symbols[:3]:
            search_wave.wait()
        return [{"title": f"{ticker} share price", "href": f"https://quotes.example/{ticker}",
                 "body": "Current quote and company information."}]

    class Response(BytesIO):
        status = 200
        headers = Message()
        headers["Content-Type"] = "text/html; charset=utf-8"

    def page_request(host, port, timeout):
        assert host == "quotes.example"
        response_content = None

        def request(verb, target, **kwargs):
            nonlocal response_content
            ticker = target[1:]
            assert verb == "GET"
            response_content = (
                f"<title>{ticker} quote</title><main><p>{ticker} share price: "
                f"{prices[ticker]} USD</p><p>As of {as_of}</p></main>"
            ).encode()

        return Mock(request=request, getresponse=lambda: Response(response_content))

    url = os.environ["TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-token-not-used")
    monkeypatch.setenv("TAVILY_API_KEY", "")  # a real key in .env would bypass the mocked DDGS
    monkeypatch.delenv("AGENT_MAX_TOOL_CALLS", raising=False)
    monkeypatch.setenv("AGENT_MAX_PARALLEL_TOOLS", "3")
    monkeypatch.setattr("agent_app.gemini.GeminiModel.generate", generate)
    monkeypatch.setattr("agent_app.web_search.DDGS", lambda **kwargs: Mock(text=search))
    monkeypatch.setattr("agent_app.web_page.HTTPSConnection", page_request)
    conversation_id = uuid4()

    def open_session():
        app = AppTest.from_file("../app.py")
        app.query_params["conversation"] = str(conversation_id)
        return app.run(timeout=15)

    st.cache_resource.clear()
    try:
        app = open_session()
        app.chat_input[0].set_value("Find the five FAANG share prices and total them.").run(timeout=15)
        assert not app.exception
        assert not app.error
        assert app.chat_message[-1].markdown[0].value == reply
        events = PostgresStore(url).activity(conversation_id)
        results = [event.details for event in events if event.kind == "tool_result"]
        assert [event["name"] for event in results] == ["web_search"] * 5 + ["read_web_page"] * 5 + ["calculate"]
        for ticker, result in zip(symbols, results[5:10], strict=True):
            content = result["result"]["content"]
            assert f"{prices[ticker]} USD" in content and as_of in content
        assert results[-1]["result"] == {"value": 2060}

        reopened = open_session()
        activity = reopened.expander[0]
        assert sum(row.startswith("read_web_page · ") for row in timeline_rows(activity.markdown[0].value)) == 5
        assert reopened.chat_message[-1].markdown[0].value == reply
        assert len(dispatched) == 4
        search_responses = [part.function_response for part in dispatched[1][-1].parts]
        assert [result.response["results"][0]["url"] for result in search_responses] == urls
        page_responses = [part.function_response for part in dispatched[2][-1].parts]
        assert [result.response["url"] for result in page_responses] == urls
    finally:
        st.cache_resource.clear()
