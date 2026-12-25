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

Turn budgets default to six model calls and twelve tool executions, including retries. The context sent to Gemini is capped at 400,000 bytes by default (about 100k tokens); older chat turns are dropped first. Configure `AGENT_MAX_MODEL_CALLS`, `AGENT_MAX_TOOL_CALLS`, `AGENT_MODEL_TIMEOUT`, `AGENT_TOOL_TIMEOUT`, and `AGENT_CONTEXT_BYTES` in the server environment or local `.env`. Timeouts are in seconds. Independent calls from one Gemini response can run concurrently, with up to three at a time by default. Set `AGENT_MAX_PARALLEL_TOOLS` from 1 to 4. Gemini receives one follow-up message per Gemini response, with results in the original call order. Interrupted turns keep their saved activity and can be retried by sending the message again.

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

## Examples

Logs are produced by `logs/run_example.py` (same agent, tools and model as the app; API keys are redacted) and rendered by `logs/render_log.py`. Raw data: [`logs/portfolio-example.json`](logs/portfolio-example.json); readable transcript: [`logs/portfolio-example.md`](logs/portfolio-example.md).

### Example 1: portfolio value, largest position, news and a 5% move

Run on 2026-12-25 with `gemini-3.5-flash-lite` in 17.4 s. Prompt:

> Find my portfolio file in the workspace and read it. Get the current price of each holding and work out the total value and the overall gain or loss against cost basis. Then take my single largest position by current value. Search for the most recent news about that company, read the best article, and tell me in two sentences whether the news is likely to help or hurt my position. Finish with how much that one position would change in dollars if the stock moved 5% either way.

**Tools used:** `calculate`, `find_files`, `read_file`, `read_web_page`, `stock_quote`, `web_search` (all six tools).

| Model step | Tool(s) called | Purpose |
|---|---|---|
| 1 | `find_files` | Locate the portfolio file in `workspace/` |
| 2 | `read_file` | Read `portfolio.csv` (tickers, shares, cost basis) |
| 3 | `stock_quote` | Current price for all five holdings in one call (Finnhub) |
| 4 | `calculate` x10 | Position values, totals, gain/loss, and the 5% move |
| 5 | `calculate` x3 | Position values, totals, gain/loss, and the 5% move |
| 6 | `web_search` | Search recent news for the largest position (AAPL) |
| 7 | `read_web_page` | Read the best article from the search results |
| 8 | `calculate` | Position values, totals, gain/loss, and the 5% move |
| 9 | _none_ | Final answer, tools off |

Independent calls were batched into one response (step 3 quotes all five tickers at once, step 4 runs the multiplications in parallel).

**Final answer** (verbatim):

> Here is the breakdown of your portfolio holdings, current values, and overall gain/loss against the cost basis:
>
> ### Portfolio Summary
> * **AAPL:** 25 shares | Cost Basis: $180.00 ($4,500.00 total) | Current Price: $345.67 | Current Value: $8,641.75 | Gain: +$4,141.75
> * **NVDA:** 40 shares | Cost Basis: $95.00 ($3,800.00 total) | Current Price: $141.83 | Current Value: $5,673.20 | Gain: +$1,873.20
> * **MSFT:** 15 shares | Cost Basis: $310.00 ($4,650.00 total) | Current Price: $466.63 | Current Value: $6,999.45 | Gain: +$2,349.45
> * **AMZN:** 20 shares | Cost Basis: $150.00 ($3,000.00 total) | Current Price: $274.21 | Current Value: $5,484.20 | Gain: +$2,484.20
> * **TSLA:** 10 shares | Cost Basis: $220.00 ($2,200.00 total) | Current Price: $393.52 | Current Value: $3,935.20 | Gain: +$1,735.20
>
> * **Total Cost Basis:** $18,150.00
> * **Total Portfolio Value:** $30,733.80
> * **Overall Gain:** +$12,583.80
>
> ---
>
> ### Single Largest Position Analysis
> Your single largest position by current value is **AAPL** ($8,641.75). 
>
> Recent news highlights that Apple is holding resiliently above its 50-day moving average and showing relative strength against broader market pullbacks as it eyes its 52-week resistance peak. Overall, this technical resilience and outperformance against the broader market are **likely to help** your position.
>
> * **5% Price Movement Impact:** If the stock moves 5% either way, the value of your AAPL position would change by **$432.09** (up to $9,073.84 or down to $8,209.66).

<details>
<summary>Full log: conversation, every tool call and its result</summary>

#### User


Find my portfolio file in the workspace and read it. Get the current price of each holding and work out the total value and the overall gain or loss against cost basis. Then take my single largest position by current value. Search for the most recent news about that company, read the best article, and tell me in two sentences whether the news is likely to help or hurt my position. Finish with how much that one position would change in dollars if the stock moved 5% either way.

#### Model step 1 (1361 ms): find_files

**Tool call:** `find_files`

```json
{
  "pattern": "*portfolio*"
}
```

**Tool result:** `find_files` (ok, 0 ms)

```json
{
  "paths": [
    "portfolio.csv"
  ],
  "truncated": false
}
```

#### Model step 2 (1043 ms): read_file

**Tool call:** `read_file`

```json
{
  "path": "portfolio.csv"
}
```

**Tool result:** `read_file` (ok, 0 ms)

```json
{
  "path": "portfolio.csv",
  "content": "ticker,shares,cost_basis_per_share\nAAPL,25,180.00\nNVDA,40,95.00\nMSFT,15,310.00\nAMZN,20,150.00\nTSLA,10,220.00\n"
}
```

#### Model step 3 (1550 ms): stock_quote

**Tool call:** `stock_quote`

```json
{
  "symbols": [
    "AAPL",
    "NVDA",
    "MSFT",
    "AMZN",
    "TSLA"
  ]
}
```

**Tool result:** `stock_quote` (ok, 1122 ms)

```json
{
  "quotes": [
    {
      "symbol": "AAPL",
      "price": 345.67,
      "currency": "USD",
      "as_of": "2026-12-24T21:00:00Z",
      "source": "Finnhub (finnhub.io)",
      "previous_close": 342.43,
      "change_pct": 0.9462,
      "market_cap_usd": 4976254852762
    },
    {
      "symbol": "NVDA",
      "price": 141.83,
      "currency": "USD",
      "as_of": "2026-12-24T21:00:00Z",
      "source": "Finnhub (finnhub.io)",
      "previous_close": 140.81,
      "change_pct": 0.7244,
      "market_cap_usd": 3379439941406
    },
    {
      "symbol": "MSFT",
      "price": 466.63,
      "currency": "USD",
      "as_of": "2026-12-24T21:00:00Z",
      "source": "Finnhub (finnhub.io)",
      "previous_close": 460.21,
      "change_pct": 1.395,
      "market_cap_usd": 3417608831886
    },
    {
      "symbol": "AMZN",
      "price": 274.21,
      "currency": "USD",
      "as_of": "2026-12-24T21:00:00Z",
      "source": "Finnhub (finnhub.io)",
      "previous_close": 273.24,
      "change_pct": 0.355,
      "market_cap_usd": 2954581638270
    },
    {
      "symbol": "TSLA",
      "price": 393.52,
      "currency": "USD",
      "as_of": "2026-12-24T21:00:00Z",
      "source": "Finnhub (finnhub.io)",
      "previous_close": 394.02,
      "change_pct": -0.1269,
      "market_cap_usd": 1557465686051
    }
  ]
}
```

#### Model step 4 (1799 ms): calculate, calculate, calculate, calculate, calculate, calculate, calculate, calculate, calculate, calculate

**Tool call:** `calculate`

```json
{
  "expression": "25 * 345.67"
}
```

**Tool call:** `calculate`

```json
{
  "expression": "40 * 141.83"
}
```

**Tool call:** `calculate`

```json
{
  "expression": "15 * 466.63"
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 8641.75
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 5673.2
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 6999.45
}
```

**Tool call:** `calculate`

```json
{
  "expression": "20 * 274.21"
}
```

**Tool call:** `calculate`

```json
{
  "expression": "10 * 393.52"
}
```

**Tool call:** `calculate`

```json
{
  "expression": "25 * 180.00"
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 5484.2
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 3935.2
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 4500
}
```

**Tool call:** `calculate`

```json
{
  "expression": "40 * 95.00"
}
```

**Tool call:** `calculate`

```json
{
  "expression": "15 * 310.00"
}
```

**Tool call:** `calculate`

```json
{
  "expression": "20 * 150.00"
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 3800
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 4650
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 3000
}
```

**Tool call:** `calculate`

```json
{
  "expression": "10 * 220.00"
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 2200
}
```

#### Model step 5 (1746 ms): calculate, calculate, calculate

**Tool call:** `calculate`

```json
{
  "expression": "8641.75 + 5673.2 + 6999.45 + 5484.2 + 3935.2"
}
```

**Tool call:** `calculate`

```json
{
  "expression": "4500 + 3800 + 4650 + 3000 + 2200"
}
```

**Tool call:** `calculate`

```json
{
  "expression": "30733.8 - 18150"
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 30733.8
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 18150
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 12583.8
}
```

#### Model step 6 (866 ms): web_search

**Tool call:** `web_search`

```json
{
  "query": "AAPL stock news December 2026"
}
```

**Tool result:** `web_search` (ok, 1178 ms)

```json
{
  "results": [
    {
      "title": "AAPL Unusual Options Activity: $24.8 Million | Share Predictions",
      "url": "https://sharepredictions.com/blog/aapl-unusual-options-activity-december-2026",
      "snippet": "# What does AAPL stock news show about the $350.95 close and the -0.1% change?\nThe stock data show that AAPL closed at $350.95 on Wednesday, December 2, 2026, with a change from the previous close of -0.1%. The previous close was $351.19, the opening price was $352.07, and the reported day range was $349.46 to $352.31. Reported volume was 30,797,279."
    },
    {
      "title": "Apple (AAPL) Stock Price, News & Analysis",
      "url": "https://stocktitan.net/overview/AAPL",
      "snippet": "AAPL Stock Logo\n\n# Apple (AAPL) Stock Price, News & Analysis\n\n$326.57\n\n-$1.11 (-0.34%)\n\nFull chart\n\n$328.45\n\n+1.88 (+0.58%)\n\n$327.68Open\n\n$326.58Range\n\n$323.20 to $328.50Volume\n\n55,218,8081.32× prior 20-day average\n\n$243.42\n\n$360.83\n\n### Performance & calculators\n\nApple (AAPL) closed at $326.57 on December 16, 2026. Over the past 12 months, the price has gained 18.9%. [...] Apple Inc. designs and sells iPhone smartphones, Mac computers, iPad tablets and wearables, and offers services such as the"
    },
    {
      "title": "Nasdaq AAPL rises 1.04% to $349.46 as $358.54 resistance looms",
      "url": "https://journalarta.com/en/2026/12/08/apple-inc-could-test-358-54-peak-while-holding-above-344-87",
      "snippet": "# Apple Inc. could test $358.54 peak while holding above $344.87\nApple Inc. (AAPL) closed at $349.46 on Monday, December 7, 2026, gaining 1.04% against a 1.02% drop in the S&P 500 as traders weigh chart resilience near its 52-week high against early iPhone Duo foldable repair bottlenecks.\n\nApple Inc. could test $358.54 peak while holding above $344.87 [...] Apple Inc. (AAPL) remains positioned to challenge its 52-week peak near $358.54 as long as buyers defend its 50-day moving average at $344.8"
    },
    {
      "title": "What will Apple (AAPL) hit in December 2026? Trading Odds & Predictions (Nov. 25, 2026) | Polymarket",
      "url": "https://polymarket.com/event/what-price-will-aapl-hit-in-december-2026/will-aapl-dip-to-328-in-december-2026",
      "snippet": "Apple shares closed December 23, 2026, at $342.43 after rising roughly 26 percent year-to-date, supported by record fiscal 2026 revenue of $478.83 billion (up 15.1 percent) and diluted EPS of $8.98. The September quarter delivered $114.5 billion in revenue and $2.10 EPS, with iPhone sales up 17 percent and services at an all-time high. [...] \n# What will Apple (AAPL) hit in December 2026?\n4%\n\n↓ $280\n\n1%\n\nMarket Opened: Nov 25, 2026, 12:00 AM ET\n\nResolution Source\n\nResolver\n\n0x65070be91...\n\nResol"
    },
    {
      "title": "Apple Stock (AAPL) Falls 3.1% as Inflation Data Hits Stocks (Dec 10) | Gotrade",
      "url": "https://www.heygotrade.com/en/news/apple-aapl-stock-news-december-11-2026",
      "snippet": "Gotrade News - In the latest Apple stock news, Apple (AAPL) closed at $341.43 on Thursday, December 10, 2026, down $10.84 or 3.08% in the US session. Apple stock fell with the broader market after November inflation data, released a day after the Federal Reserve raised interest rates, and fresh worries about AI spending drove a broad sell-off, financial media reported."
    }
  ]
}
```

#### Model step 7 (1532 ms): read_web_page

**Tool call:** `read_web_page`

```json
{
  "url": "https://journalarta.com/en/2026/12/08/apple-inc-could-test-358-54-peak-while-holding-above-344-87"
}
```

**Tool result:** `read_web_page` (ok, 2222 ms)

```json
{
  "url": "https://journalarta.com/en/2026/12/08/apple-inc-could-test-358-54-peak-while-holding-above-344-87/",
  "title": "Nasdaq AAPL rises 1.04% to $349.46 as $358.54 resistance looms",
  "content": "Apple Inc. (AAPL) closed up 1.04% at $349.46 on December 7, outperforming the S&P 500 while holding above its $344.87 50-day average near $358.54 resistance.\nAdvertisement\nMarkets·Stocks\nApple Inc. could test $358.54 peak while holding above $344.87\nApple Inc. (AAPL) closed at $349.46 on Monday, December 7, 2026, gaining 1.04% against a 1.02% drop in the S&P 500 as traders weigh chart resilience near its 52-week high against early iPhone Duo foldable repair bottlenecks.\nBy JournalArta Markets Desk\nDec 7, 2026, 6:51 PM ET· 3 min read\nFollow us on Google\nApple Inc. could test $358.54 peak while holding above $344.87\nApple Inc. (AAPL) remains positioned to challenge its 52-week peak near $358.54 as long as buyers defend its 50-day moving average at $344.87, though below-average trading volume tempers short-term conviction. On Monday, December 7, 2026, the shares closed at $349.46, up $3.59 or 1.04% from the prior close of $345.87, before edging down $0.66 (-0.19%) to $348.80 in after-hours trading as of 6:45 PM ET.\nAdvertisement\nMonday's advance was Apple's largest single-day percentage gain since November 24, 2026, diverging sharply from a 1.02% pullback in the S&P 500 to 7,222.54. The session unfolded alongside growing scrutiny of the iPhone Duo foldable, where early display cracking and constrained replacement parts have emerged roughly six weeks after launch.\nDaily price of AAPL over three months through 7 December 2026 4:00 PM ET; last 349.46 USD (+1.04% on the day).\nRelative strength against a softer S&P 500\nApple outperformed the S&P 500 by 2.06 percentage points on Monday, reinforcing a multi-week pattern of relative stability.\nAdvertisement\nRelated analysis:Nvidia Gains 0.72% as Reported $250 Billion SpaceX Spending Lifts Demand Hopes\nLooking further out, the stock is up 10.51% over three months and 15.89% over six months. Monday's close leaves AAPL 2.53% below its 52-week high of $358.54 recorded on November 27, 2026, and 41.69% above its 52-week low of $246.63 set on March 30, 2026, keeping the shares well outside correction territory.\nTrading activity was muted, with 29,904,146 shares changing hands compared with a 20-day average of 41,725,372 shares. Across the wider US market on December 7, the VIX stood at 23.26 and 38.1% of S&P 500 constituents traded below their 50-day moving averages, signaling caution rather than broad panic even as the index closed 4.34% below its own 50-day average of 7,550.57.\nAdvertisement\nKey chart levels and conditional scenarios\nTechnically, AAPL sits 1.33% above its 50-day moving average at $344.87 and 0.59% below its 20-day moving average, while a 14-day RSI reading of 51.2 points to neutral momentum rather than stretched conditions. Price action remains contained inside a defined 20-day band between support at $342.56 and resistance at $358.54, which also marks the 52-week peak.\nFurther reading:Ethereum Gains 2.94%; Bitmine’s 5% Stake Raises the Stakes for BMNR\nMetric\nLevel / Reading\nContext\nClosing Price (Dec 7, 2026)\n$349.46\n+$3.59 (+1.04%) vs prior close $345.87\n20-Day Resistance / 52-Week High\n$358.54\nSet Nov 27, 2026 (-2.53% from peak)\n50-Day Moving Average\n$344.87\nPrice sits +1.33% above average\n20-Day Support\n$342.56\nPrice sits +2.01% above support\n52-Week Low\n$246.63\nSet Mar 30, 2026 (+41.69% above low)\nSession Volume vs 20-Day Avg\n29,904,146\n20-day average: 41,725,372 shares\n14-Day RSI\n51.2\nBalanced short-term momentum\nS&P 500 Relative Move (1D / 1M)\n+2.06 pp / +4.16 pp\nAAPL +1.04% vs S&P 500 -1.02% on Dec 7\nIn a constructive scenario, while AAPL holds above its 50-day average at $344.87, a retest of 20-day resistance at $358.54 remains possible. A sustained close above $358.54 would confirm renewed upside traction beyond the November 27 peak, whereas a break below $344.87 would weaken that setup and a drop beneath $342.56 would invalidate it.\nAdvertisement\nIn a downside scenario, if light volume persists and broader index softness weighs on large-cap technology, a close belo",
  "truncated": true
}
```

#### Model step 8 (925 ms): calculate

**Tool call:** `calculate`

```json
{
  "expression": "8641.75 * 0.05"
}
```

**Tool result:** `calculate` (ok, 0 ms)

```json
{
  "value": 432.0875
}
```

#### Model step 9 (2036 ms): final answer (no tool calls)

#### Final answer

Here is the breakdown of your portfolio holdings, current values, and overall gain/loss against the cost basis:

### Portfolio Summary
* **AAPL:** 25 shares | Cost Basis: $180.00 ($4,500.00 total) | Current Price: $345.67 | Current Value: $8,641.75 | Gain: +$4,141.75
* **NVDA:** 40 shares | Cost Basis: $95.00 ($3,800.00 total) | Current Price: $141.83 | Current Value: $5,673.20 | Gain: +$1,873.20
* **MSFT:** 15 shares | Cost Basis: $310.00 ($4,650.00 total) | Current Price: $466.63 | Current Value: $6,999.45 | Gain: +$2,349.45
* **AMZN:** 20 shares | Cost Basis: $150.00 ($3,000.00 total) | Current Price: $274.21 | Current Value: $5,484.20 | Gain: +$2,484.20
* **TSLA:** 10 shares | Cost Basis: $220.00 ($2,200.00 total) | Current Price: $393.52 | Current Value: $3,935.20 | Gain: +$1,735.20

* **Total Cost Basis:** $18,150.00
* **Total Portfolio Value:** $30,733.80
* **Overall Gain:** +$12,583.80

---

### Single Largest Position Analysis
Your single largest position by current value is **AAPL** ($8,641.75). 

Recent news highlights that Apple is holding resiliently above its 50-day moving average and showing relative strength against broader market pullbacks as it eyes its 52-week resistance peak. Overall, this technical resilience and outperformance against the broader market are **likely to help** your position.

* **5% Price Movement Impact:** If the stock moves 5% either way, the value of your AAPL position would change by **$432.09** (up to $9,073.84 or down to $8,209.66).

</details>
