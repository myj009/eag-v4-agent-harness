"""Presentation helpers for the Streamlit app: CSS, header, empty state, timeline."""

import html
import re
from uuid import uuid4

import streamlit as st

EXAMPLE_PROMPTS = (
    ("Stocks", "Find the share price of the FAANG companies and total for 1 share each"),
    ("Weather", "What is the weather in Chicago?"),
    ("Files", "Read my trips/chicago.md and estimate the cost"),
    ("Markets", "Compare NVDA and MSFT market caps"),
)

_ICONS = {"Stocks": ":material/show_chart:", "Weather": ":material/partly_cloudy_day:",
          "Files": ":material/description:", "Markets": ":material/analytics:"}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
:root { --accent:#8b7cf6; --accent-2:#6366f1; --surface:#15151d; --surface-2:#1b1b26;
        --line:#262633; --muted:#8b8ba0; --ok:#34d399; --err:#f87171;
        --bg:#0b0b10; --bg-glow:#1a1733; --text:#e7e7ee; --text-soft:#c9c9d6; --text-dim:#b9b9c9; --strong:#fff;
        --code-bg:#0d0d14; --expander-bg:#12121a; --user-1:#2a2563; --user-2:#3a2f86; --user-line:#4b43a8;
        --accent-soft:#8b7cf622; --chip-fg:#c4bcff; --chip-line:#8b7cf644;
        --on-accent:#fff; --glow-accent:#6366f155; --glow-accent-soft:#6366f144; --ring:#8b7cf633;
        --glow-ok:#34d39988; --glow-err:#f8717188; --pulse-on:#8b7cf688; --pulse-off:#8b7cf600; --shadow-soft:none; }
.stApp, .stApp p, .stApp li, .stApp td, .stApp th, .stApp h1, .stApp h2, .stApp h3, .stApp button,
.stApp textarea, .stApp input { font-family:'Inter',-apple-system,'Segoe UI',sans-serif; }
[data-testid="stSidebarContent"] { overflow-x:hidden; }
footer, [data-testid="stDeployButton"], [data-testid="stToolbar"] .stAppDeployButton,
#MainMenu, [data-testid="stStatusWidget"] { visibility:hidden; height:0; }
header[data-testid="stHeader"] { background:transparent; }
.stApp { background:radial-gradient(1200px 500px at 50% -10%, var(--bg-glow) 0%, var(--bg) 55%); }
.block-container { max-width:860px; padding:2rem 1.25rem 7rem; }
@media (max-width:640px){ .block-container { padding:1rem .75rem 6rem; } }
section.main, [data-testid="stMain"] { overflow-x:hidden; }

/* header */
.st-key-topbar [data-testid="stHorizontalBlock"] { flex-wrap:nowrap; gap:.5rem; }
.st-key-topbar [data-testid="stColumn"]:first-child { flex:1 1 0; min-width:0 !important; }
.st-key-topbar [data-testid="stColumn"]:last-child { flex:0 0 auto; width:auto !important; min-width:max-content !important; }
@media (max-width:480px) { .st-key-topbar .app-tagline { display:none; } }
.st-key-topbar [data-testid="stToggle"] { justify-content:flex-end; }
.st-key-topbar [data-testid="stToggle"] p { font-size:.82rem; color:var(--muted); }
.app-header { display:flex; align-items:center; gap:.75rem; margin:0 0 1.25rem; }
.app-logo { width:36px; height:36px; border-radius:11px; display:grid; place-items:center; color:var(--on-accent);
  font-weight:700; background:linear-gradient(135deg,var(--accent-2),var(--accent)); box-shadow:0 4px 18px var(--glow-accent); }
.app-title { font-size:1.15rem; font-weight:650; line-height:1.15; letter-spacing:-.01em; }
.app-tagline { font-size:.78rem; color:var(--muted); }

/* welcome */
.welcome h2 { font-size:1.6rem; font-weight:650; letter-spacing:-.02em; margin:2rem 0 .35rem; }
.welcome p { color:var(--muted); margin:0 0 1.25rem; max-width:34rem; }
.st-key-examples [data-testid="stButton"] button { height:100%; min-height:5rem; text-align:left;
  justify-content:flex-start; align-items:flex-start; padding:.85rem 1rem; border-radius:14px;
  background:var(--surface); border:1px solid var(--line); transition:all .15s ease; }
.st-key-examples [data-testid="stButton"] button:hover { border-color:var(--accent); background:var(--surface-2);
  transform:translateY(-1px); }
.st-key-examples [data-testid="stButton"] button p { text-align:left; white-space:normal; font-size:.9rem; line-height:1.4; }

/* chat bubbles */
[data-testid="stChatMessage"] { padding:.9rem 1.05rem; border-radius:16px; border:1px solid var(--line);
  background:var(--surface); margin-bottom:.75rem; gap:.75rem; max-width:100%; overflow-wrap:anywhere; }
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
  background:linear-gradient(135deg,var(--user-1) 0%,var(--user-2) 100%); border-color:var(--user-line); margin-left:12%; width:auto; }
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) { margin-right:4%; width:auto; }
@media (max-width:640px){ [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) { margin-left:4%; width:auto; } }
[data-testid="stChatMessage"] p { line-height:1.6; }
[data-testid="stChatMessage"] table { display:block; overflow-x:auto; border-collapse:collapse; font-size:.9rem; }
[data-testid="stChatMessage"] th, [data-testid="stChatMessage"] td { border:1px solid var(--line); padding:.4rem .7rem; }
[data-testid="stChatMessage"] th { background:var(--surface-2); }
[data-testid="stChatMessage"] pre { border-radius:10px; border:1px solid var(--line); background:var(--code-bg); max-width:100%; overflow-x:auto; }
[data-testid="stChatMessage"] code { font-size:.85em; }
[data-testid="stChatInput"] { border-radius:16px; border:1px solid var(--line); }
[data-testid="stChatInput"]:focus-within { border-color:var(--accent); box-shadow:0 0 0 3px var(--ring); }

/* sidebar */
[data-testid="stSidebar"] { border-right:1px solid var(--line); }
[data-testid="stSidebar"] .block-container, [data-testid="stSidebarUserContent"] { padding-top:1rem; }
.sidebar-heading { font-size:.7rem; font-weight:600; letter-spacing:.09em; text-transform:uppercase;
  color:var(--muted); margin:1.1rem .25rem .4rem; }
.st-key-new-chat button { width:100%; border:0; color:var(--on-accent); font-weight:600; border-radius:12px;
  background:linear-gradient(135deg,var(--accent-2),var(--accent)); box-shadow:0 4px 14px var(--glow-accent-soft); }
.st-key-new-chat button:hover { filter:brightness(1.1); color:var(--on-accent); }
[data-testid="stSidebar"] [class*="st-key-chat-"] button { justify-content:flex-start; text-align:left;
  min-height:2.1rem; padding:.3rem .65rem; border:0; background:transparent; border-radius:9px; color:var(--text-soft); }
[data-testid="stSidebar"] [class*="st-key-chat-"] button:hover { background:var(--surface-2); color:var(--strong); }
[data-testid="stSidebar"] [class*="st-key-chat-"] button p { text-align:left; white-space:nowrap; overflow:hidden;
  text-overflow:ellipsis; max-width:100%; font-size:.86rem; }
[data-testid="stSidebar"] [class*="st-key-chat-"] button[kind="primary"] { background:var(--accent-soft);
  box-shadow:inset 3px 0 0 var(--accent); color:var(--strong); opacity:1; }
[data-testid="stSidebar"] [class*="st-key-chat-"] { margin-bottom:-.5rem; }

/* activity */
[data-testid="stExpander"] { border:1px solid var(--line); border-radius:14px; background:var(--expander-bg); margin:-.25rem 0 .9rem; }
[data-testid="stExpander"] summary { font-size:.85rem; color:var(--muted); }
.timeline { display:flex; flex-direction:column; gap:.4rem; margin:.25rem 0 .75rem; }
.tl-row { display:flex; align-items:center; gap:.5rem; flex-wrap:wrap; font-size:.82rem; padding:.35rem .55rem;
  border-radius:10px; background:var(--surface); border:1px solid var(--line); }
.tl-dot { width:8px; height:8px; border-radius:50%; background:var(--muted); flex:none; }
.tl-ok .tl-dot { background:var(--ok); box-shadow:0 0 6px var(--glow-ok); }
.tl-error .tl-dot { background:var(--err); box-shadow:0 0 6px var(--glow-err); }
.tl-chip { font-weight:600; font-size:.75rem; padding:.1rem .5rem; border-radius:999px; background:var(--accent-soft);
  color:var(--chip-fg); border:1px solid var(--chip-line); white-space:nowrap; }
.tl-detail { color:var(--text-dim); flex:1 1 12rem; min-width:0; overflow-wrap:anywhere; }
.tl-time { margin-left:auto; color:var(--muted); font-variant-numeric:tabular-nums; font-size:.75rem; white-space:nowrap; }

/* status + notices */
.live-status { display:flex; align-items:center; gap:.6rem; padding:.6rem .9rem; border-radius:12px;
  background:var(--surface); border:1px solid var(--line); color:var(--text-soft); font-size:.88rem; margin:.25rem 0 .75rem; }
.live-dot { width:9px; height:9px; border-radius:50%; background:var(--accent); animation:pulse 1.2s ease-in-out infinite; flex:none; }
@keyframes pulse { 0%,100% { box-shadow:0 0 0 0 var(--pulse-on); opacity:1 } 50% { box-shadow:0 0 0 7px var(--pulse-off); opacity:.55 } }
[data-testid="stAlert"] { border-radius:12px; border:1px solid var(--line); }

/* chat deletion */
[data-testid="stSidebar"] [class*="st-key-delete-"] button { min-height:1.8rem; width:100%; padding:0; border:0;
  background:transparent; color:var(--muted); border-radius:8px; opacity:.55; }
[data-testid="stSidebar"] [class*="st-key-delete-"] button:hover { opacity:1; color:var(--err); background:var(--surface-2); }
[data-testid="stSidebar"] [class*="st-key-delete-"] button p { font-size:.8rem; }
[data-testid="stSidebar"] [data-testid="stHorizontalBlock"] { gap:.2rem; margin-bottom:-.5rem; }
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] { overflow-wrap:anywhere; color:var(--muted); }
</style>
"""

_DURATION = re.compile(r"^\d+(?:\.\d+)? ?(?:ms|s)$")
_OK = {"OK"}
_BAD = {"error", "failed", "failure", "timeout", "timed out", "cancelled", "canceled", "denied"}


LIGHT_CSS = """
<style>
:root { --accent:#6d5ce8; --accent-2:#6366f1; --surface:#ffffff; --surface-2:#efeefa; --line:#d9d8e6;
        --muted:#5b5b72; --ok:#059669; --err:#dc2626;
        --bg:#f6f6fb; --bg-glow:#e9e6ff; --text:#1a1a24; --text-soft:#33334a; --text-dim:#45455c; --strong:#14141c;
        --code-bg:#f1f0f9; --expander-bg:#fbfbfe; --user-1:#e6e2ff; --user-2:#dcd7ff; --user-line:#b9b0f5;
        --accent-soft:#6d5ce81f; --chip-fg:#4a3fc2; --chip-line:#6d5ce855;
        --shadow-soft:0 1px 2px #1a1a2410; --json-string:#047857;
        --err-bg:#fdecec; --err-line:#f3b4b4; --warn-bg:#fff6e0; --warn-line:#f0d58a; }
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] { color:var(--text); }
.stApp :is(p, li, h1, h2, h3, h4, h5, h6, label, summary, td, th, caption, [data-testid="stCaptionContainer"]) { color:var(--text); }
.stApp .app-tagline, .stApp .sidebar-heading, .stApp .welcome p, .stApp [data-testid="stCaptionContainer"],
.stApp [data-testid="stExpander"] summary, .stApp .tl-time { color:var(--muted); }
.stApp .app-logo { color:var(--on-accent); }
.stApp .tl-chip { color:var(--chip-fg); }
.stApp .tl-detail { color:var(--text-dim); }
.stApp .live-status, .stApp .live-status span { color:var(--text-soft); }
header[data-testid="stHeader"] { background:transparent; color:var(--text); }
header[data-testid="stHeader"] :is(button, svg, span) { color:var(--text); fill:currentColor; }
[data-testid="stSidebar"], [data-testid="stSidebarContent"] { background:var(--surface); color:var(--text); }
[data-testid="stSidebar"] :is(p, span, label) { color:var(--text); }
[data-testid="stSidebar"] .sidebar-heading { color:var(--muted); }
[data-testid="stSidebar"] button svg { color:currentColor; }
[data-testid="stBottom"], [data-testid="stBottom"] > div, [data-testid="stBottomBlockContainer"] { background:transparent; }
[data-testid="stChatInput"], [data-testid="stChatInput"] > div { background:var(--surface); border-color:var(--line); }
[data-testid="stChatInput"] textarea { background:transparent; color:var(--text); -webkit-text-fill-color:var(--text); caret-color:var(--text); }
[data-testid="stChatInput"] textarea::placeholder { color:var(--muted); -webkit-text-fill-color:var(--muted); opacity:1; }
[data-testid="stChatInput"] button { color:var(--accent); }
[data-testid="stChatInput"] button:disabled { color:var(--muted); }
[data-testid="stChatMessage"] { background:var(--surface); box-shadow:var(--shadow-soft); }
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) { box-shadow:none; }
[data-testid="stChatMessage"] :is(p, li, h1, h2, h3, h4, td, th, strong, em, a) { color:var(--text); }
[data-testid="stChatMessage"] a { color:var(--chip-fg); }
[data-testid="stChatMessage"] pre, [data-testid="stCode"], [data-testid="stCode"] pre, [data-testid="stJson"],
.stJson, [data-testid="stJson"] > div { background:var(--code-bg) !important; color:var(--text); }
[data-testid="stCode"] code, [data-testid="stChatMessage"] pre code { color:var(--text); }
[data-testid="stChatMessage"] :not(pre) > code { background:var(--code-bg); color:var(--chip-fg); }
[data-testid="stJson"] * { color:var(--text); }
[data-testid="stJson"] .string-value { color:var(--json-string) !important; }
[data-testid="stJson"] .object-key, [data-testid="stJson"] .object-key * { color:var(--chip-fg) !important; }
[data-testid="stExpander"] { background:var(--expander-bg); border-color:var(--line); }
[data-testid="stExpander"] details, [data-testid="stExpander"] summary { background:transparent; }
[data-testid="stExpander"] summary:hover { color:var(--text); }
.stApp [data-testid="stBaseButton-secondary"], .stApp button[kind="secondary"] { background:var(--surface); color:var(--text); border:1px solid var(--line); }
.stApp [data-testid="stBaseButton-secondary"]:hover, .stApp button[kind="secondary"]:hover { border-color:var(--accent); color:var(--text); background:var(--surface-2); }
.stApp [data-testid="stBaseButton-secondary"] p, .stApp button[kind="secondary"] p { color:inherit; }
[data-testid="stSidebar"] [class*="st-key-chat-"] button { background:transparent; border:0; color:var(--text-soft); }
[data-testid="stSidebar"] [class*="st-key-chat-"] button:hover { background:var(--surface-2); color:var(--strong); }
[data-testid="stSidebar"] [class*="st-key-chat-"] button[kind="primary"] { background:var(--accent-soft); color:var(--strong); }
[data-testid="stSidebar"] [class*="st-key-chat-"] button p { color:inherit; }
.st-key-new-chat button, .st-key-new-chat button p { color:var(--on-accent); }
[data-testid="stAlert"] { border:1px solid var(--line); }
[data-testid="stAlert"] :is(p, div, span, svg) { color:var(--text); }
[data-testid="stAlert"]:has([data-testid="stAlertContentError"]), [data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) { background:var(--err-bg); border-color:var(--err-line); }
[data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]), [data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) { background:var(--warn-bg); border-color:var(--warn-line); }
[data-testid="stToggle"] label p { color:var(--text); }
</style>
"""


def theme_from_param(value) -> str:
    """Query-param value -> theme name; anything but 'light' is dark."""
    return "light" if value == "light" else "dark"


def current_theme() -> str:
    return theme_from_param(st.query_params.get("theme"))


def css_for(theme: str = "dark") -> str:
    return CSS + LIGHT_CSS if theme_from_param(theme) == "light" else CSS


def inject_css(theme: str = "dark") -> None:
    st.markdown(css_for(theme), unsafe_allow_html=True)


THEME_TOGGLE_KEY = "theme-toggle"


def _on_theme_toggle() -> None:
    if st.session_state.get(THEME_TOGGLE_KEY):
        st.query_params["theme"] = "light"
    elif "theme" in st.query_params:
        del st.query_params["theme"]


def render_theme_toggle(theme: str) -> None:
    """Labelled switch in the top bar; the query param is the source of truth so it survives reloads."""
    st.session_state[THEME_TOGGLE_KEY] = theme == "light"
    st.toggle("Light mode", key=THEME_TOGGLE_KEY, on_change=_on_theme_toggle)


def render_header(theme: str = "dark") -> None:
    """Top bar: brand on the left, theme switch on the right. Rendered even if the database is down."""
    with st.container(key="topbar"):
        brand, switch = st.columns([0.75, 0.25], vertical_alignment="center")
        brand.markdown(
            '<div class="app-header"><div class="app-logo">✦</div><div>'
            '<div class="app-title">LLM Agent</div>'
            '<div class="app-tagline">Search, read, calculate - with every step visible</div>'
            "</div></div>",
            unsafe_allow_html=True,
        )
        with switch:
            render_theme_toggle(theme)


def sidebar_heading(text: str) -> None:
    st.sidebar.markdown(f'<div class="sidebar-heading">{html.escape(text)}</div>', unsafe_allow_html=True)


def render_welcome() -> None:
    """Empty-state intro with clickable example prompts. Returns after queuing a click."""
    st.markdown(
        '<div class="welcome"><h2>What can I help with?</h2>'
        "<p>I can search the web, read pages and your workspace files, look up stock quotes, "
        "and do the math. Pick an example or type your own message.</p></div>",
        unsafe_allow_html=True,
    )
    with st.container(key="examples"):
        columns = st.columns(2)
        for index, (label, prompt) in enumerate(EXAMPLE_PROMPTS):
            icon = _ICONS.get(label)
            if columns[index % 2].button(prompt, key=f"example-{index}", icon=icon, help=label, use_container_width=True):
                st.session_state["pending_message"] = (uuid4(), prompt)
                st.rerun()


def parse_summary(summary: str) -> dict:
    """Split an activity summary into name/detail/status/duration, tolerating odd input."""
    parts = [part.strip() for part in str(summary).split(" · ") if part.strip()]
    if not parts:
        return {"name": "", "detail": "", "status": "", "duration": ""}
    name, rest = parts[0], parts[1:]
    duration = rest.pop() if rest and _DURATION.match(rest[-1]) else ""
    status = ""
    if rest and rest[-1] in _OK:
        status = "ok"
        rest.pop()
    elif rest and rest[-1].lower() in _BAD:
        status = "error"
        rest.pop()
    return {"name": name, "detail": " · ".join(rest), "status": status, "duration": duration}


def timeline_html(summaries: list[str]) -> str:
    rows = []
    for summary in summaries:
        item = parse_summary(summary)
        state = f" tl-{item['status']}" if item["status"] else ""
        time = f'<span class="tl-time">{html.escape(item["duration"])}</span>' if item["duration"] else ""
        detail = f'<span class="tl-detail">{html.escape(item["detail"])}</span>' if item["detail"] else '<span class="tl-detail"></span>'
        rows.append(
            f'<div class="tl-row{state}" data-summary="{html.escape(summary, quote=True)}">'
            f'<span class="tl-dot"></span><span class="tl-chip">{html.escape(item["name"])}</span>{detail}{time}</div>'
        )
    return f'<div class="timeline">{"".join(rows)}</div>'


def live_status_html(label: str) -> str:
    return f'<div class="live-status"><span class="live-dot"></span><span>{html.escape(label)}</span></div>'


def render_live_status(slot, label: str) -> None:
    slot.markdown(live_status_html(label), unsafe_allow_html=True)


def timeline_rows(markdown: str) -> list[str]:
    """Recover the original summary strings from timeline_html output (used by tests)."""
    return [html.unescape(value) for value in re.findall(r'data-summary="([^"]*)"', markdown)]
