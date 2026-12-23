# LLM Agent MVP

## Run locally

1. Install Docker with Compose and [uv](https://docs.astral.sh/uv/). Run `uv sync --python 3.12`.
2. Create `.env` from `.env.example` if it does not already exist, then set `GEMINI_API_KEY`. `GEMINI_MODEL` is optional.
3. Start PostgreSQL with `docker compose up -d --wait`.
4. Start the app with `uv run streamlit run app.py --server.address 127.0.0.1` and open the local URL Streamlit prints.

The conversation URL restores the chat after a reload. PostgreSQL keeps it in the Compose named volume across container recreation. If port 55432 is already in use, set both `POSTGRES_PORT` and the port in `DATABASE_URL` in your local environment.

Run unit tests with `uv run python -m pytest`.

File tools use the local `workspace/` directory by default. Create it and add the text files you want the agent to read, or set `WORKSPACE_DIR` to a dedicated folder in your local environment. The tools skip hidden and credential-related files and do not follow symlinks.

## Web search

The web search tool uses DDGS without a separate API key. Set `WEB_SEARCH_BACKEND` to choose a supported search backend. The default is `auto`.

The assistant is instructed to search using public topic terms only. The harness blocks common sensitive patterns, including email addresses, credentials, local paths, and explicitly labeled private values from chat or file results. Unlabeled private values may not be recognized, so use a demo workspace and keep sensitive text out of search requests.
