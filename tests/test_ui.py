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


def test_light_css_differs_from_dark_and_sets_light_background():
    from agent_app.ui import css_for
    dark, light = css_for("dark"), css_for("light")
    assert light != dark and light.startswith(dark)
    assert "--bg:#f6f6fb" in light and "--bg:#f6f6fb" not in dark
    assert css_for() == dark


def test_theme_param_parsing_defaults_to_dark():
    from agent_app.ui import theme_from_param
    assert theme_from_param("light") == "light"
    for value in (None, "", "dark", "LIGHT", "blue", "light "):
        assert theme_from_param(value) == "dark"


def _hex_luminance(value: str) -> float:
    channels = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_hex_luminance(a), _hex_luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_palettes_meet_wcag_aa_for_body_text():
    pairs = {
        "dark": [("#e7e7ee", "#0b0b10"), ("#e7e7ee", "#15151d"), ("#8b8ba0", "#0b0b10"), ("#c9c9d6", "#15151d"),
                 ("#e7e7ee", "#2a2563")],
        "light": [("#1a1a24", "#f6f6fb"), ("#1a1a24", "#ffffff"), ("#5b5b72", "#f6f6fb"), ("#5b5b72", "#ffffff"),
                  ("#33334a", "#ffffff"), ("#45455c", "#ffffff"), ("#1a1a24", "#e6e2ff"), ("#4a3fc2", "#ffffff"),
                  ("#1a1a24", "#fdecec"), ("#1a1a24", "#fff6e0")],
    }
    for theme, items in pairs.items():
        for fg, bg in items:
            assert _contrast(fg, bg) >= 4.5, (theme, fg, bg, _contrast(fg, bg))


def _theme_app():
    from agent_app.ui import current_theme, inject_css, render_header
    theme = current_theme()
    inject_css(theme)
    render_header(theme)


def test_toggle_reflects_theme_param():
    app = AppTest.from_function(_theme_app)
    assert not app.run().main.toggle(key="theme-toggle").value
    app = AppTest.from_function(_theme_app)
    app.query_params["theme"] = "light"
    assert app.run().main.toggle(key="theme-toggle").value
    app = AppTest.from_function(_theme_app)
    app.query_params["theme"] = "bogus"
    assert not app.run().main.toggle(key="theme-toggle").value


def test_flipping_toggle_sets_param_and_preserves_conversation():
    app = AppTest.from_function(_theme_app)
    app.query_params["conversation"] = "11111111-1111-1111-1111-111111111111"
    app.run()
    app.main.toggle(key="theme-toggle").set_value(True).run()
    assert app.query_params["theme"] == ["light"] or app.query_params["theme"] == "light"
    assert app.query_params["conversation"] in ("11111111-1111-1111-1111-111111111111", ["11111111-1111-1111-1111-111111111111"])
    assert app.main.toggle(key="theme-toggle").value
    app.main.toggle(key="theme-toggle").set_value(False).run()
    assert "theme" not in app.query_params
    assert "conversation" in app.query_params
    assert not app.main.toggle(key="theme-toggle").value


def test_topbar_css_uses_variables_only():
    import re
    from agent_app.ui import css_for
    for theme in ("dark", "light"):
        rules = [line for line in css_for(theme).splitlines() if "st-key-topbar" in line]
        assert rules
        assert not any(re.search(r"#[0-9a-fA-F]{3,8}\b", line) for line in rules)


def test_header_renders_toggle_without_database():
    app = AppTest.from_function(_theme_app).run()
    assert not app.exception
    assert app.main.toggle(key="theme-toggle").label == "Light mode"
