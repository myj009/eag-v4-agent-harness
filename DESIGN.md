# Design principles

Every UI change follows these rules. Colours, spacing and components live in `agent_app/ui.py`;
the Streamlit base theme is in `.streamlit/config.toml`.

## 1. Two themes, one set of rules
- Dark is the default. Light is opt-in through `?theme=light` (the query param is the source of truth).
- Every colour goes through a CSS variable defined in `:root` (dark) and overridden in `LIGHT_CSS`.
  New rules use `var(--token)`, never a raw hex, glows and shadows included; add a token if none fits. `tests/test_ui.py` fails on any hex outside the `:root` blocks.
- Any new component must look right in **both** themes. Check both before committing.
- Text/background pairs keep a contrast ratio of at least 4.5:1 (WCAG AA). `tests/test_ui.py` checks the key pairs;
  add new pairs there.

## 2. Tokens
| Token | Use |
|---|---|
| `--bg`, `--bg-glow` | page background and its soft top glow |
| `--surface`, `--surface-2` | cards, bubbles, inputs / hover and secondary fills |
| `--line` | all 1px borders |
| `--text`, `--text-soft`, `--text-dim`, `--strong` | body, secondary, tertiary, emphasis text |
| `--muted` | captions, labels, timestamps |
| `--accent`, `--accent-2`, `--accent-soft` | violet brand colour, gradient partner, tinted fills |
| `--ok`, `--err` | success and error/destructive |
| `--on-accent` | text/icons on accent gradients (logo, primary button) |
| `--glow-accent`, `--glow-accent-soft`, `--glow-ok`, `--glow-err`, `--ring`, `--pulse-on`, `--pulse-off` | glows, focus ring, live-dot pulse |
| `--shadow-soft` | card shadow (light theme only) |
| `--json-string`, `--err-bg`, `--err-line`, `--warn-bg`, `--warn-line` | light-theme JSON and alert colours |

## 3. Shape, spacing, type
- Radii: 16px bubbles and inputs, 14px cards and expanders, 12px buttons and status rows, 9-10px small rows, pills 999px.
- Borders are 1px `var(--line)`. Elevation is subtle: a soft shadow only on the primary action and the logo.
- Font is Inter with system fallbacks. Titles are semibold, captions .75-.85rem in `--muted`.
- Keep layouts compact: sidebar rows ~2.1rem high, no decorative chrome.

## 4. Components
- **Top bar:** brand on the left, the labelled "Light mode" switch on the right. It must render even if the database is down
  and must not wrap on a 375px screen.
- **Chat bubbles:** `stChatMessage`, bordered surface cards, `width:auto`, text wraps (`overflow-wrap:anywhere`).
- **Agent activity:** collapsed expander with a timeline of rows (dot, chip, detail, time); errors use `--err`.
- **Sidebar:** primary "New chat" gradient button, "Recent chats" list, the open chat highlighted with the accent bar.
- **Primary action** uses the accent gradient. Secondary actions are transparent and tint on hover.

## 5. Behaviour
- Destructive actions (e.g. deleting a chat) are muted until hovered, use `--err`, and always ask for an inline confirm.
- Switching theme, chat or starting a new chat preserves the other query params (`theme`, `conversation`).
- Show progress for anything slow (live status row); never leave the user with a blank screen.
- Errors are plain language, with a next step, and never expose keys or raw secrets.

## 6. Responsive
- Must work at 375px wide: no horizontal scroll, bubbles and timeline rows wrap, top bar stays on one line.

## 7. Checklist for any UI change
1. Uses variables only; both themes updated.
2. Contrast pairs added to the test if new colours appear.
3. Looked at in the browser in dark, light, and at 375px.
4. Destructive or irreversible actions have a confirm.
5. `.venv/bin/python -m pytest -q` passes.
