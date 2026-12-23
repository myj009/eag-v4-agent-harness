# PRD · LLM Agent Assignment MVP

Source: [HTML roadmap](AGENT_ROADMAP.html). This spec covers Phase 1.

## Problem Statement

I’m learning to build an agent harness and need an assignment demo that shows how a model can use tools across several steps. I need to chat with the agent, reopen the conversation later, and inspect what happened when an answer depends on a file, a web result, or a calculation. If a step fails, I need to see what the agent managed to verify and what I can try next.

## Solution

Build a local Streamlit app with a Python harness, Gemini Flash, and PostgreSQL hosted in Docker Compose. The harness runs a bounded loop across four tools: find local files, read local files, search the web, and calculate. The browser shows a regular conversation with expandable activity per turn. Chat and activity persist so the assignment reviewer can reopen the demo and inspect how the answer was produced.

## User Stories

1. As a user, I want to send a message in the browser so that I can chat with the agent.
2. As a user, I want to ask follow-up questions so that I can build on earlier replies.
3. As a user, I want to reopen a saved conversation after a reload so that I can continue it.
4. As a user, I want to find files by name or pattern so that I can refer to a file whose exact path I do not know.
5. As a user, I want the agent to read a matching text file so that it can use facts from my workspace.
6. As a user, I want the agent to search public sources so that I can look up information outside my files.
7. As a user, I want links to the web sources used in an answer so that I can verify its claims.
8. As a user, I want the agent to use a calculator for arithmetic so that I can trust a total derived from several inputs.
9. As a user, I want the agent to use one tool’s results in later calls so that I can complete a multi-step task in one turn.
10. As a user, I want progress feedback while the agent works so that I can tell whether a turn is still running.
11. As a reviewer, I want to expand a turn’s activity so that I can see the model request summaries, visible intermediate outputs, tool inputs and results, follow-up calls, and final reply in order.
12. As a reviewer, I want to see Gemini-provided thinking summaries when available so that I can understand the model’s stated approach.
13. As a user, I want bad tool arguments caught before execution so that the agent can recover by correcting the call.
14. As a user, I want clear failure messages and any verified partial results so that I can decide how to continue.
15. As a user, I want turns to stop after a bounded amount of work so that repeated errors or tool requests cannot keep the turn running indefinitely.
16. As a user, I want the agent’s file access limited to the configured workspace so that only the files I make available can be opened.
17. As a user, I want web searches to use only the public terms needed for the task so that my private file data stays out of queries.
18. As the developer, I want the Gemini key held server-side so that it stays out of the browser, stored traces, and version control.
19. As the developer, I want stored chat and activity to survive database container recreation so that I can reproduce the demo.
20. As an assignment reviewer, I want a predictable four-tool demo and evidence of a live smoke check so that I can verify both the loop and provider integration.

## Implementation Decisions

- **App boundary.** Streamlit renders chat, progress, and a collapsed activity panel for each completed or interrupted turn. The Python harness owns model requests, tool execution, and persistence. This MVP is a local, single-user app.
- **Conversation storage.** PostgreSQL runs in Docker Compose with a named volume. Store conversations, ordered messages, turn status, and ordered activity events. Keep a stable conversation reference so a browser refresh can restore the selected chat. Save the user message and start the turn before calling the model. Save the assistant reply and terminal status together so reload shows a consistent result. An interrupted turn retains recorded activity and can be retried explicitly.
- **Gemini integration.** Read `GEMINI_API_KEY` from the backend environment. Local development may load it from a Git-ignored environment file. Configure the Flash model independently of the UI. Use native Gemini function calling with manual dispatch so the harness can validate, log, and bound each action. Preserve Gemini’s structured exchanges and any required continuation metadata when returning results. Final chat replies are ordinary text.
- **Tool contract.** Send registered tool names, descriptions, and JSON parameter schemas to Gemini. Validate the requested tool, required arguments, types, and allowed values before invocation. A valid JSON object can still fail validation. For example, an integer expression is invalid for the calculator. Return a structured error for any individually addressable rejected call so Gemini can correct it within the budget.

| Tool | Inputs | Result and boundary |
| --- | --- | --- |
| `find_files` | Filename or pattern | Bounded list of relative paths in a configured read-only workspace. Omit excluded files and credentials. |
| `read_file` | Workspace-relative path | Bounded text from a supported file. Validate the resolved path, including symlinks, before reading. |
| `web_search` | Public search query | Bounded list of titles, URLs, and snippets. Forward only public query terms needed for the requested lookup. Cite results actually used. |
| `calculate` | Arithmetic expression string | Numeric result or a clear error. Use a bounded arithmetic parser for basic operators, decimals, and parentheses. |

- **Turn control.** Start with configurable defaults of six model calls and five tool executions per turn. Count retries against the corresponding budget and retry a transient failure at most once per call while budget remains. Apply per-call timeouts and bound the context sent to Gemini. Match each tool result to its request, including call identifiers when available. On timeout, exhausted budget, or unrecoverable failure, show the failed step and any verified partial information. Distinguish a timeout from an empty search result.
- **Data and activity.** Treat retrieved file and web content as data. Display user-safe request summaries, visible intermediate output, tool arguments and results, statuses, durations, and optional Gemini thinking summaries. Redact secrets in stored display events and logs. Show evidence from completed steps when a turn fails.
- **Worked demo.** The user asks for lodging plus museum admission from a Chicago trip plan. Gemini finds and reads the plan, then searches for Field Museum adult admission and calculates the total. The fixture supplies two nights at $120 and three admissions at $30. The answer is $330 before taxes and fees and links to the admissions source. The activity shows four tool executions across five model calls. Fixture pricing is sample data.

## Testing Decisions

- Test through the Python turn runner with fixture model and search responses as the main seam. Assert replies, tool calls, stored turn status, and visible activity. Use a temporary workspace for file cases and PostgreSQL for persistence checks.
- Cover a chat-only reply, a follow-up that uses earlier context, the complete four-tool demo, malformed arguments and successful correction, a file outside the allowed workspace, a search timeout, a turn that reaches its cap, and reload restoration. Check that a transient retry consumes budget and that a repeat submission does not create a duplicate turn.
- Use a browser smoke check for Streamlit chat, progress, collapsed activity, and reload. Recreate the database container with its volume present and verify that the conversation is still available.
- Run a live Gemini Flash and web search smoke check before submission. Verify real request and result handling without asserting a fixed price or search ranking. No existing application or test suite was present when this spec was drafted.

## Out of Scope

- Multi-user authentication, public hosting, file writes, file-content search across the workspace, fetching arbitrary URLs, and shell or arbitrary code execution.
- Phase 2 tools and integrations, additional model providers, and long-term memory beyond saved conversations.

## Further Notes

- The exact Gemini Flash model and search provider remain setup decisions. Keep each configurable. Keep the deterministic demo independent of live provider credentials and rankings.
- The starting call caps come from the roadmap. Timeout values and context limits are tunable during implementation.
- Implementation order and acceptance criteria are in [tickets.md](tickets.md).
