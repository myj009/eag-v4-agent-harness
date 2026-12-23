# LLM Agent MVP

## Run locally

1. Install Docker with Compose and [uv](https://docs.astral.sh/uv/). Run `uv sync --python 3.12`.
2. Create `.env` from `.env.example` if it does not already exist, then set `GEMINI_API_KEY`. `GEMINI_MODEL` is optional.
3. Start PostgreSQL with `docker compose up -d --wait`.
4. Start the app with `uv run streamlit run app.py --server.address 127.0.0.1` and open the local URL Streamlit prints.

The conversation URL restores the chat after a reload. PostgreSQL keeps it in the Compose named volume across container recreation. If port 55432 is already in use, set both `POSTGRES_PORT` and the port in `DATABASE_URL` in your local environment.

Run unit tests with `uv run python -m pytest`.

File tools use the local `workspace/` directory by default. Add the files you want the agent to read there, or set `WORKSPACE_DIR` to a dedicated folder in your local environment. The tools skip hidden and credential-related files and do not follow symlinks.

`read_file` accepts UTF-8 text (32 KiB max), text-bearing PDF, Word `.docx`, and Excel `.xlsx`. Documents have a 5 MiB input cap and a 12,000-character preview cap, with additional page, row, column, and archive limits. Truncated previews are labeled. PDF reading extracts embedded text, and Excel reading uses saved cell values, including cached formula values when present. For scanned pages, use OCR before importing. To read older `.doc` or `.xls` files, save them in a supported format.

## Web search and page reading

Set `FINNHUB_API_KEY` (free key from finnhub.io) to enable the `stock_quote` tool for US share prices.

Set `TAVILY_API_KEY` (free key from tavily.com) to make Tavily the primary web search provider; without it, or when it fails, search races Yahoo, Bing and Google through DDGS (no key needed).

The DDGS fallback needs no API key. Set `WEB_SEARCH_BACKEND` to choose a supported search backend. The default is `auto`.

The assistant is instructed to search using public topic terms only. The harness blocks common sensitive patterns, including email addresses, credentials, local paths, and explicitly labeled private values from chat or file results. Unlabeled private values may not be recognized, so use a demo workspace and keep sensitive text out of search requests.

The page reader opens a public HTTP or HTTPS URL from the chat or a search result and extracts bounded HTML or plain text. It can read quotes that appear in a page’s text. Sites that require JavaScript or block automated requests may need another public source.

Turn budgets default to six model calls and twelve tool executions, including retries. Configure `AGENT_MAX_MODEL_CALLS`, `AGENT_MAX_TOOL_CALLS`, `AGENT_MODEL_TIMEOUT`, `AGENT_TOOL_TIMEOUT`, and `AGENT_CONTEXT_BYTES` in the server environment or local `.env`. Timeouts are in seconds. Independent calls from one Gemini response can run concurrently, with up to three at a time by default. Set `AGENT_MAX_PARALLEL_TOOLS` from 1 to 4. Gemini receives one follow-up message per Gemini response, with results in the original call order. Interrupted turns keep their saved activity and can be retried by sending the message again.

To include the integration tests, set `TEST_DATABASE_URL` to a dedicated test PostgreSQL database before running the same test command.

## Assignment demo

With the app running, send this prompt in a new chat:

> Find my Chicago trip plan, look up adult admission for the museum it names, and calculate the total with lodging.

Open **Agent activity** to inspect the file match, file read, public lookup, calculation, and reply. Reload the same conversation URL to see the saved activity. The included trip file has fictional lodging details. Live search results and admission prices may vary.

The automated demo uses sample admission of $30 per adult and checks a $330 total before taxes and fees, four tool calls, five model calls, a sample source link, and persistence. Run it against a dedicated local PostgreSQL database:

```sh
POSTGRES_PORT=55437 docker compose -p eag-demo up -d --wait
TEST_DATABASE_URL=postgresql://agent:agent_local@127.0.0.1:55437/agent \
  uv run python -m pytest -q
```

For the live smoke test, add `RUN_LIVE_AGENT_SMOKE=1` to that test command with your existing Gemini key configured. It uses Gemini Flash-Lite and DDGS to find and cite an official NASA link through the app. Stop the demo database afterward with `POSTGRES_PORT=55437 docker compose -p eag-demo stop db`.
