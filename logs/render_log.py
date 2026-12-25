"""Render logs/<slug>.json (from run_example.py) into logs/<slug>.md. Usage: python logs/render_log.py <slug>"""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
slug = sys.argv[1]
run = json.loads((root / f"{slug}.json").read_text())

def block(value) -> str:
    text = value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False, default=str)
    return "```json\n" + text.replace("```", "'''") + "\n```"

lines = [f"# Run log: {slug}", "",
         f"- Date: {run['date']}", f"- Model: `{run['model']}`", f"- Duration: {run['seconds']} s", "",
         "## User", "", run["prompt"], ""]
step = 0
for event in run["events"]:
    d, kind = event["details"], event["kind"]
    if kind == "model_response":
        step = d.get("step", step)
        calls = d.get("tool_calls") or []
        label = ", ".join(calls) if calls else "final answer (no tool calls)"
        lines += [f"## Model step {step} ({event['duration_ms']} ms): {label}", ""]
    elif kind == "tool_call":
        lines += [f"**Tool call:** `{d['name']}`", "", block(d.get("arguments")), ""]
    elif kind == "tool_result":
        lines += [f"**Tool result:** `{d['name']}` ({event['status']}, {event['duration_ms']} ms)", "", block(d.get("result")), ""]
lines += ["## Final answer", "", run["reply"], ""]
(root / f"{slug}.md").write_text("\n".join(lines))
