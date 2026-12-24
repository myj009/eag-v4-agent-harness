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
        --line:#262633; --muted:#8b8ba0; --ok:#34d399; --err:#f87171; }
.stApp, .stApp p, .stApp li, .stApp td, .stApp th, .stApp h1, .stApp h2, .stApp h3, .stApp button,
.stApp textarea, .stApp input { font-family:'Inter',-apple-system,'Segoe UI',sans-serif; }
[data-testid="stSidebarContent"] { overflow-x:hidden; }
footer, [data-testid="stDeployButton"], [data-testid="stToolbar"] .stAppDeployButton,
#MainMenu, [data-testid="stStatusWidget"] { visibility:hidden; height:0; }
header[data-testid="stHeader"] { background:transparent; }
.stApp { background:radial-gradient(1200px 500px at 50% -10%, #1a1733 0%, #0b0b10 55%); }
.block-container { max-width:860px; padding:2rem 1.25rem 7rem; }
@media (max-width:640px){ .block-container { padding:1rem .75rem 6rem; } }
section.main, [data-testid="stMain"] { overflow-x:hidden; }

/* header */
.app-header { display:flex; align-items:center; gap:.75rem; margin:0 0 1.25rem; }
.app-logo { width:36px; height:36px; border-radius:11px; display:grid; place-items:center; color:#fff;
  font-weight:700; background:linear-gradient(135deg,var(--accent-2),var(--accent)); box-shadow:0 4px 18px #6366f155; }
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
  background:linear-gradient(135deg,#2a2563 0%,#3a2f86 100%); border-color:#4b43a8; margin-left:12%; width:auto; }
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) { margin-right:4%; width:auto; }
@media (max-width:640px){ [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) { margin-left:4%; width:auto; } }
[data-testid="stChatMessage"] p { line-height:1.6; }
[data-testid="stChatMessage"] table { display:block; overflow-x:auto; border-collapse:collapse; font-size:.9rem; }
[data-testid="stChatMessage"] th, [data-testid="stChatMessage"] td { border:1px solid var(--line); padding:.4rem .7rem; }
[data-testid="stChatMessage"] th { background:var(--surface-2); }
[data-testid="stChatMessage"] pre { border-radius:10px; border:1px solid var(--line); background:#0d0d14; max-width:100%; overflow-x:auto; }
[data-testid="stChatMessage"] code { font-size:.85em; }
[data-testid="stChatInput"] { border-radius:16px; border:1px solid var(--line); }
[data-testid="stChatInput"]:focus-within { border-color:var(--accent); box-shadow:0 0 0 3px #8b7cf633; }

/* sidebar */
[data-testid="stSidebar"] { border-right:1px solid var(--line); }
[data-testid="stSidebar"] .block-container, [data-testid="stSidebarUserContent"] { padding-top:1rem; }
.sidebar-heading { font-size:.7rem; font-weight:600; letter-spacing:.09em; text-transform:uppercase;
  color:var(--muted); margin:1.1rem .25rem .4rem; }
.st-key-new-chat button { width:100%; border:0; color:#fff; font-weight:600; border-radius:12px;
  background:linear-gradient(135deg,var(--accent-2),var(--accent)); box-shadow:0 4px 14px #6366f144; }
.st-key-new-chat button:hover { filter:brightness(1.1); color:#fff; }
[data-testid="stSidebar"] [class*="st-key-chat-"] button { justify-content:flex-start; text-align:left;
  min-height:2.1rem; padding:.3rem .65rem; border:0; background:transparent; border-radius:9px; color:#c9c9d6; }
[data-testid="stSidebar"] [class*="st-key-chat-"] button:hover { background:var(--surface-2); color:#fff; }
[data-testid="stSidebar"] [class*="st-key-chat-"] button p { text-align:left; white-space:nowrap; overflow:hidden;
  text-overflow:ellipsis; max-width:100%; font-size:.86rem; }
[data-testid="stSidebar"] [class*="st-key-chat-"] button[kind="primary"] { background:#8b7cf622;
  box-shadow:inset 3px 0 0 var(--accent); color:#fff; opacity:1; }
[data-testid="stSidebar"] [class*="st-key-chat-"] { margin-bottom:-.5rem; }

/* activity */
[data-testid="stExpander"] { border:1px solid var(--line); border-radius:14px; background:#12121a; margin:-.25rem 0 .9rem; }
[data-testid="stExpander"] summary { font-size:.85rem; color:var(--muted); }
.timeline { display:flex; flex-direction:column; gap:.4rem; margin:.25rem 0 .75rem; }
.tl-row { display:flex; align-items:center; gap:.5rem; flex-wrap:wrap; font-size:.82rem; padding:.35rem .55rem;
  border-radius:10px; background:var(--surface); border:1px solid var(--line); }
.tl-dot { width:8px; height:8px; border-radius:50%; background:var(--muted); flex:none; }
.tl-ok .tl-dot { background:var(--ok); box-shadow:0 0 6px #34d39988; }
.tl-error .tl-dot { background:var(--err); box-shadow:0 0 6px #f8717188; }
.tl-chip { font-weight:600; font-size:.75rem; padding:.1rem .5rem; border-radius:999px; background:#8b7cf622;
  color:#c4bcff; border:1px solid #8b7cf644; white-space:nowrap; }
.tl-detail { color:#b9b9c9; flex:1 1 12rem; min-width:0; overflow-wrap:anywhere; }
.tl-time { margin-left:auto; color:var(--muted); font-variant-numeric:tabular-nums; font-size:.75rem; white-space:nowrap; }

/* status + notices */
.live-status { display:flex; align-items:center; gap:.6rem; padding:.6rem .9rem; border-radius:12px;
  background:var(--surface); border:1px solid var(--line); color:#c9c9d6; font-size:.88rem; margin:.25rem 0 .75rem; }
.live-dot { width:9px; height:9px; border-radius:50%; background:var(--accent); animation:pulse 1.2s ease-in-out infinite; flex:none; }
@keyframes pulse { 0%,100% { box-shadow:0 0 0 0 #8b7cf688; opacity:1 } 50% { box-shadow:0 0 0 7px #8b7cf600; opacity:.55 } }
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


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def render_header() -> None:
    st.markdown(
        '<div class="app-header"><div class="app-logo">✦</div><div>'
        '<div class="app-title">LLM Agent</div>'
        '<div class="app-tagline">Search, read, calculate - with every step visible</div>'
        "</div></div>",
        unsafe_allow_html=True,
    )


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
