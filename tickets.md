# LLM Agent MVP · Implementation tickets

Parent PRD: [LLM Agent Assignment MVP](PRD.md). These are proposed implementation slices for review before coding. Each ticket can start when its listed blockers are complete.

## 01 · Chat with Gemini and reopen a saved conversation

**Blocked by** — None.

**Status** — Done. Verified seven unit tests and a Streamlit chat test against live Gemini and Docker PostgreSQL. A fresh session restored both turns after container recreation.

**What to build** — Open the Streamlit app, exchange messages with Gemini Flash, and continue the same chat after refreshing the browser.

- [x] The app shows a chat-only reply and answers a follow-up using earlier conversation context.
- [x] Reload restores the selected conversation. Recreating the PostgreSQL Docker Compose container with its named volume intact preserves the chat.
- [x] The backend reads the Gemini key from the environment. Missing configuration gives an actionable error and credential values stay out of the UI, logs, database, and Git.
- [x] A browser rerun or repeated submission for the same turn does not duplicate its messages.

## 02 · Calculate in chat and inspect the tool call

**Blocked by** — 01.

**Status** — Done. Verified 17 unit tests, the live Gemini calculator in Streamlit with PostgreSQL trace restoration, and a fixture-driven invalid-argument correction in the same UI flow.

**What to build** — Ask for arithmetic and inspect the model call, calculator arguments and result, follow-up call, and final text in the same conversation.

- [x] Gemini receives the registered calculator declaration with its JSON argument schema and requests it through native function calling. The harness manually dispatches the tool and returns its matching result.
- [x] The calculator evaluates bounded arithmetic with decimals and parentheses. Invalid expressions receive a structured error.
- [x] An unknown tool or arguments with missing fields or incorrect types cause no tool execution. A fixture shows Gemini correcting an invalid calculator call within the turn budget.
- [x] Chat remains visible while activity updates. The per-turn panel is collapsed by default and shows ordered request summaries, visible intermediate output, arguments, results, statuses, durations, and thinking summaries when supplied. Reload restores the activity and its secret redaction.

## 03 · Find and read a workspace file in one turn

**Status** — Done.

**Blocked by** — 02.

**What to build** — Ask a question about a file by partial name and get an answer based on its contents.

- [x] A fixture shows Gemini finding the file, using its returned relative path in a read call, and answering from the text. Both calls appear in the saved activity.
- [x] File discovery and reads stay within the configured read-only workspace. Tests cover a path outside the root, a symlink outside it, and an excluded credential file.
- [x] Oversized or unsupported files and empty matches produce bounded, understandable results or errors.

## 04 · Search the public web and cite the answer

**Blocked by** — 02.

**Status** — Done. Verified 29 unit tests and two isolated Streamlit end-to-end runs with Compose PostgreSQL. Live Gemini and DDGS returned a cited answer. The fixture rejected a private query, distinguished empty results from a provider error, and restored the validated citation and activity after reload.

**What to build** — Ask a question that needs a public lookup and receive an answer with the source used.

- [x] The configured search provider returns a bounded list of titles, URLs, and snippets through the registered tool. A fixture verifies the source used appears as a link in the reply.
- [x] The activity panel distinguishes an empty result from a provider failure. Search output is treated as data.
- [x] The lookup uses public query terms. Coverage with a private value in the conversation verifies it stays out of the outgoing query.

## 05 · Finish cleanly when calls fail or limits are reached

**Blocked by** — 04.

**Status** — Done. Verified 34 unit tests, three Streamlit end-to-end flows with Docker PostgreSQL, and a live Gemini calculator turn.

**What to build** — Give users a clear outcome when the agent cannot complete a turn, including any verified progress.

- [x] The turn stops at the configurable model-call or tool-execution cap. Defaults are six model calls and five tool executions. Context passed into model calls is bounded.
- [x] Model and tool calls time out. A transient failure retries at most once per call within the remaining budget. The activity shows both attempts and the retry counts against the corresponding limit.
- [x] Fixture failures cover a search timeout, a reached turn cap, and a turn interrupted before completion. The UI identifies the failed or interrupted step, shows available verified information, and offers a next action.
- [x] Reload restores the stopped turn and its activity without automatically rerunning the request.

## 06 · Verify the four-tool assignment demo

**Status** — Done.

**Blocked by** — 03 and 05.

**What to build** — Run the Chicago trip demo from the browser and verify the full assignment experience.

- [x] The fixture run finds the trip file, reads it, searches for public admission information, and calculates $330 before taxes and fees. The outgoing query uses only public terms needed for the lookup.
- [x] The answer distinguishes the lodging and admission amounts, links to the sample admissions source, and clearly identifies the fixture figures as sample data.
- [x] The saved activity shows four tool calls and five model calls in order, with each result feeding the next request. Refreshing the browser restores the answer and its trace.
- [x] A live smoke check verifies Gemini Flash and the configured web search provider. Capture the run steps and observed outcome for submission.

**Verification** — 39 tests passed with the dedicated Compose database and the opt-in live smoke enabled. The fixture restored the complete four-tool trace in a fresh Streamlit session. Live Gemini Flash-Lite used DDGS and cited a returned official NASA source.

## 07 · Open public web pages from chat

**Blocked by** — None.

**Status** — Done.

**What to build** — Let the agent open a public URL from a search result or the user, extract readable content, and cite the page it used.

- [x] The registered `read_web_page` tool returns the final URL, title when available, and bounded page text. The saved activity shows the URL, outcome, and full stored result.
- [x] The fetcher validates destinations and redirects, uses bounded network and response sizes, and keeps fetched content separate from model instructions. Unsupported, blocked, empty, and timed-out pages receive distinct errors.
- [x] The agent has enough configurable tool budget to search, read sources, and calculate in one turn. A fixture demonstrates reading five sourced quotes with currency and as-of information before calculating the total. Missing values stay visible.
- [x] The ticket owner verifies the fixture end to end through Streamlit and PostgreSQL, and checks live public-page retrieval when available. Live sites may restrict automated reads or require JavaScript.

**Verification** — The combined Streamlit and isolated PostgreSQL suite passed 57 tests with one optional live-provider test skipped. A fixture used five searches, five page reads, and the calculator, then restored the total and activity in a fresh Streamlit session. A separate live check read NASA and used Gemini through Streamlit to open and cite the Apple quote page.

## 08 · Read PDF, Word, and Excel files from the workspace

**Blocked by** — None.

**Status** — Done. Verified in Streamlit against an isolated Docker PostgreSQL database. All three formats returned the expected content, and a fresh browser session restored the reply and complete activity. The suite passed 47 tests with one optional live-provider smoke test skipped.

**What to build** — Extend the existing `read_file` tool to extract text from PDFs, paragraphs and tables from Word `.docx`, and worksheet data from Excel `.xlsx`.

- [x] The existing text formats and workspace path restrictions still work. The new formats use bounded extraction and label pages or sheets where useful.
- [x] Empty, scanned, encrypted, malformed, or oversized inputs produce clear results or errors. Legacy `.doc` and `.xls`, OCR, and formula recalculation are outside this ticket.
- [x] The ticket owner verified sample PDF, Word, and Excel reads end to end through Streamlit and PostgreSQL, along with relevant unit tests and a reload check.

## 09 · Run independent tool calls concurrently

**Status** — Done. Verified through Streamlit and isolated Docker PostgreSQL. The five-quote fixture synchronized three overlapping searches, then checked the ordered search and page results, the calculator result, and restored activity after reload. The combined suite passed 63 tests, with the optional live provider test skipped.

**What to build** — Execute independent calls from the same Gemini response concurrently and return a single ordered follow-up.

- [x] Allow up to three concurrent calls by default and expose a setting from one to four.
- [x] Preserve Gemini call ordering, call IDs, and original response content. Keep dependent reads and authorization checks in sequence.
- [x] Apply the existing tool limit to first attempts and retries. Save activity and partial results even when the budget is exhausted.
- [x] Verify overlap and response ordering with synchronized tests and the Streamlit quote workflow.
