from streamlit.testing.v1 import AppTest

from agent_app.ui import EXAMPLE_PROMPTS, live_status_html, parse_summary, timeline_html, timeline_rows


def test_parse_summary_extracts_status_and_duration():
    item = parse_summary("web_search · “GOOGL quote” · 3 results · OK · 2.30 s")
    assert item == {"name": "web_search", "detail": "“GOOGL quote” · 3 results", "status": "ok", "duration": "2.30 s"}
    assert parse_summary("Model 2 · Reply ready · Error · 800 ms")["status"] == "error"


def test_parse_summary_falls_back_to_plain_text():
    assert parse_summary("")["name"] == ""
    item = parse_summary("Something odd")
    assert item == {"name": "Something odd", "detail": "", "status": "", "duration": ""}


def test_timeline_escapes_html_and_round_trips():
    nasty = '<script>alert(1)</script> · "q" · OK · 5 ms'
    markup = timeline_html([nasty, "plain"])
    assert "<script>" not in markup
    assert "&lt;script&gt;" in markup
    assert timeline_rows(markup) == [nasty, "plain"]


def test_live_status_escapes_label():
    assert "<b>" not in live_status_html("<b>x</b>")


def _welcome_app():
    from agent_app.ui import render_welcome
    render_welcome()


def test_example_card_queues_prompt_like_typed_input():
    app = AppTest.from_function(_welcome_app).run()
    assert len(app.button) == len(EXAMPLE_PROMPTS)
    app.button[0].click().run()
    turn_id, prompt = app.session_state["pending_message"]
    assert prompt == EXAMPLE_PROMPTS[0][1]
    assert turn_id
