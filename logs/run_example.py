"""Run one prompt through the same agent as app.py and write a full transcript (JSON + Markdown) to logs/.

Usage: .venv/bin/python logs/run_example.py <slug> "<prompt>"
Secrets (API keys, database URL) are redacted from everything written.
"""
import json
import os
import sys
import time
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
os.chdir(REPO)

from agent_app.activity import redact
from agent_app.agent import Agent
from agent_app.calculator import CALCULATOR
from agent_app.config import load_settings
from agent_app.gemini import GeminiModel
from agent_app.stock_quote import quote_tool
from agent_app.store import Message
from agent_app.tools import ToolRegistry
from agent_app.web_page import WEB_PAGE
from agent_app.web_search import search_tool
from agent_app.workspace import Workspace

slug, prompt = sys.argv[1], sys.argv[2]
s = load_settings()
tools = ToolRegistry([*Workspace(REPO / "workspace").tools(), CALCULATOR,
                      search_tool(s.web_search_backend, s.tavily_api_key), WEB_PAGE, quote_tool(s.quote_api_key)])
agent = Agent(GeminiModel(s.api_key, s.model, timeout_seconds=s.model_timeout), tools, s.max_model_calls, s.max_tool_calls,
              model_timeout=s.model_timeout, tool_timeout=s.tool_timeout, context_bytes=s.context_bytes,
              max_parallel_tools=s.max_parallel_tools)
secrets = tuple(x for x in (s.api_key, s.database_url, s.quote_api_key, s.tavily_api_key) if x)

events = []
started = time.time()
def emit(event):
    events.append({"kind": event.kind, "status": event.status, "duration_ms": event.duration_ms,
                   "details": redact(event.details, secrets)})
try:
    reply = agent.run([Message("user", prompt)], emit)
    error = None
except Exception as exc:  # keep the log even when the run fails
    reply, error = "", f"{type(exc).__name__}: {exc}"
record = {"date": date.today().isoformat(), "model": s.model, "prompt": prompt, "seconds": round(time.time() - started, 1),
          "events": events, "reply": redact(reply, secrets), "error": error}
Path(REPO / "logs" / f"{slug}.json").write_text(json.dumps(record, indent=2, ensure_ascii=False, default=str) + "\n")
print(f"{len(events)} events, {record['seconds']}s, error={error}")
