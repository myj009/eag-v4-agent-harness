from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPException, HTTPSConnection
import json
import re
import socket
from urllib.parse import quote

from pydantic import Field

from .tools import Tool, ToolArguments, ToolError


HOST = "finnhub.io"
TIMEOUT = 8
MAX_BYTES = 64 * 1024
SYMBOL = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")
SOURCE = "Finnhub (finnhub.io)"


class QuoteArguments(ToolArguments):
    symbols: list[str] = Field(
        min_length=1, max_length=10,
        description="US stock ticker symbols, for example [\"AAPL\", \"META\"]. Send all symbols in one call.",
    )


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _get(path: str, symbol: str, api_key: str) -> tuple[int, bytes]:
    connection = HTTPSConnection(HOST, timeout=TIMEOUT)
    try:
        # The key travels in a header so it never appears in a URL.
        connection.request("GET", f"/api/v1/{path}?symbol={quote(symbol)}", headers={"X-Finnhub-Token": api_key})
        response = connection.getresponse()
        return response.status, response.read(MAX_BYTES + 1)
    finally:
        connection.close()


def _market_cap(symbol: str, api_key: str) -> int | None:
    """Best-effort market cap in USD; any problem simply yields None."""
    try:
        status, body = _get("stock/profile2", symbol, api_key)
        if status != 200 or len(body) > MAX_BYTES:
            return None
        data = json.loads(body)
        millions = _number(data.get("marketCapitalization")) if isinstance(data, dict) else None
        if not millions or millions <= 0 or millions != millions or millions == float("inf"):
            return None
        return round(millions * 1_000_000)
    except Exception:
        return None


def _fetch(symbol: str, api_key: str) -> dict:
    try:
        status, body = _get("quote", symbol, api_key)
    except (OSError, HTTPException, socket.timeout):
        return {"symbol": symbol, "error": {"code": "quote_unavailable", "message": "The quote provider could not be reached."}}
    if status == 401:
        return {"symbol": symbol, "error": {"code": "quote_not_configured", "message": "The quote provider rejected the API key."}}
    if status == 403:
        return {"symbol": symbol, "error": {"code": "quote_symbol_not_covered", "message": "This symbol is not covered by the free quote plan "
                "(non-US and crypto symbols are unavailable). Use another source or report it as unavailable."}}
    if status == 429:
        return {"symbol": symbol, "error": {"code": "quote_rate_limited", "message": "The quote provider rate limit was reached. Try again shortly."}}
    if status != 200 or len(body) > MAX_BYTES:
        return {"symbol": symbol, "error": {"code": "quote_unavailable", "message": "The quote provider could not complete the request."}}
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    price = _number(data.get("c")) if isinstance(data, dict) else None
    stamp = _number(data.get("t")) if isinstance(data, dict) else None
    # Finnhub answers unknown symbols with all-zero fields.
    if not price or not stamp:
        return {"symbol": symbol, "error": {"code": "quote_unavailable", "message": "No quote was found for this symbol."}}
    try:
        as_of = datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, ValueError):
        return {"symbol": symbol, "error": {"code": "quote_unavailable", "message": "The quote had an invalid timestamp."}}
    quote_data = {"symbol": symbol, "price": price, "currency": "USD", "as_of": as_of, "source": SOURCE}
    if (previous := _number(data.get("pc"))) is not None:
        quote_data["previous_close"] = previous
    if (change := _number(data.get("dp"))) is not None:
        quote_data["change_pct"] = change
    return quote_data


def quote_tool(api_key: str) -> Tool:
    def get_quotes(symbols: list[str]) -> dict:
        cleaned = list(dict.fromkeys(item.strip().upper() for item in symbols))
        if not all(SYMBOL.fullmatch(item) for item in cleaned):
            raise ToolError("invalid_arguments", "Use US ticker symbols such as AAPL or BRK.B.")
        if not api_key:
            raise ToolError("quote_not_configured", "Stock quotes are not configured. Set FINNHUB_API_KEY and reload.")
        with ThreadPoolExecutor(max_workers=5, thread_name_prefix="quote") as pool:
            jobs = [(pool.submit(_fetch, symbol, api_key), pool.submit(_market_cap, symbol, api_key)) for symbol in cleaned]
            rows = []
            for row_job, cap_job in jobs:
                row, cap = row_job.result(), cap_job.result()
                if "error" not in row and cap:
                    row["market_cap_usd"] = cap
                rows.append(row)
        return {"quotes": rows}

    return Tool(
        name="stock_quote",
        description="Get the latest share prices for US ticker symbols in one call. Returns price, currency, "
        "as-of time (UTC), market capitalization in USD (market_cap_usd) and source per symbol, or a per-symbol error. "
        "US ticker symbols only (non-US and crypto are not covered). Use this instead of web search for share prices and market capitalization. "
        "FAANG tickers: META, AAPL, AMZN, NFLX, GOOGL.",
        arguments=QuoteArguments,
        handler=get_quotes,
    )
