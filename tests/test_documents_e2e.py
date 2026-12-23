import os
from uuid import uuid4

import pytest
import streamlit as st
from google.genai import types
from streamlit.testing.v1 import AppTest

from agent_app.store import PostgresStore
from agent_app.ui import timeline_rows


@pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="set TEST_DATABASE_URL to run Streamlit/DB tests",
)
def test_reads_three_document_formats_and_restores_the_trace(document_workspace, monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-gemini-key-not-used")
    monkeypatch.setenv("TAVILY_API_KEY", "")  # a real key in .env would bypass the mocked DDGS
    monkeypatch.setenv("WORKSPACE_DIR", str(document_workspace))
    files = {
        "receipt.pdf": "PDF receipt total 120 USD",
        "trip.docx": "Travelers\tThree adults",
        "budget.xlsx": "Sheet: Admission\nRow 1\tPrice\t30",
    }

    def generate(_model, contents, declarations):
        assert any(item.name == "read_file" for item in declarations)
        if len(contents) == 1:
            return types.Content(role="model", parts=[
                types.Part(function_call=types.FunctionCall(name="read_file", args={"path": name}))
                for name in files
            ])
        results = {part.function_response.response["path"]: part.function_response.response["content"]
                   for part in contents[-1].parts}
        assert results.keys() == files.keys()
        assert all(expected in results[path] for path, expected in files.items())
        return types.Content(role="model", parts=[
            types.Part.from_text(text="The receipt is $120, there are three adults, and admission is $30."),
        ])

    def open_app():
        app = AppTest.from_file("../app.py")
        app.query_params["conversation"] = str(conversation_id)
        return app.run(timeout=15)

    monkeypatch.setattr("agent_app.gemini.GeminiModel.generate", generate)
    conversation_id = uuid4()
    st.cache_resource.clear()
    try:
        app = open_app()
        app.chat_input[0].set_value("Read my PDF receipt, Word trip plan, and Excel budget.").run(timeout=15)
        assert not app.exception
        assert not app.error
        assert "The receipt is $120" in app.chat_message[-1].markdown[0].value

        stored = PostgresStore(url).activity(conversation_id)
        saved_reads = [event.details["result"]["path"] for event in stored if event.kind == "tool_result"]
        assert saved_reads == list(files)

        reopened = open_app()
        assert not reopened.exception
        assert reopened.chat_message[-1].markdown[0].value == app.chat_message[-1].markdown[0].value
        summary = timeline_rows(reopened.expander[0].markdown[0].value)
        assert all(any(f"read_file · “{name}”" in row for row in summary) for name in files)
        assert reopened.expander[0].json[0].value == app.expander[0].json[0].value
    finally:
        st.cache_resource.clear()
