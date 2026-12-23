import json
from unittest.mock import MagicMock
from uuid import uuid4

from google.genai import types
import pytest

from agent_app.agent import Agent
from agent_app.calculator import CALCULATOR
from agent_app.store import Message
from agent_app.stock_quote import quote_tool
from agent_app.tools import ToolError, ToolRegistry

KEY = "fh-secret-key"


def _quote(price, previous=100.0, stamp=1_766_000_000):
    return {"c": price, "d": 1, "dp": 0.5, "h": price, "l": price, "o": price, "pc": previous, "t": stamp}


@pytest.fixture
def finnhub(monkeypatch):
    responses, requests = {}, []
    profiles = responses.setdefault("__profiles__", {})

    def connection(host, timeout):
        conn = MagicMock()

        def request(method, target, headers):
            requests.append((host, target, headers))
            path, symbol = target.split("?symbol=")
            if path.endswith("/stock/profile2"):
                status, body = profiles.get(symbol, (200, {}))
            else:
                status, body = responses.get(symbol, (200, _quote(0, 0, 0)))
            conn.getresponse.return_value.status = status
            conn.getresponse.return_value.read.return_value = body if isinstance(body, bytes) else json.dumps(body).encode()

        conn.request.side_effect = request
        return conn

    monkeypatch.setattr("agent_app.stock_quote.HTTPSConnection", connection)
    return responses, requests


def test_quotes_are_normalized_and_key_stays_in_a_header(finnhub):
    responses, requests = finnhub
    responses.update({"AAPL": (200, _quote(250.5)), "META": (200, _quote(700.25, 690))})
    result = quote_tool(KEY).handler(symbols=["aapl", " META ", "AAPL"])
    assert result["quotes"][0] == {
        "symbol": "AAPL", "price": 250.5, "currency": "USD", "as_of": "2025-12-17T19:33:20Z",
        "source": "Finnhub (finnhub.io)", "previous_close": 100.0, "change_pct": 0.5,
    }
    assert "market_cap_usd" not in result["quotes"][0]
    assert [item["symbol"] for item in result["quotes"]] == ["AAPL", "META"]
    assert all(host == "finnhub.io" and KEY not in target and headers == {"X-Finnhub-Token": KEY}
               for host, target, headers in requests)
    assert KEY not in json.dumps(result)


def test_partial_failures_do_not_fail_the_call(finnhub):
    responses, _ = finnhub
    responses.update({"AAPL": (200, _quote(250.5)), "ZZZZ": (200, _quote(0, 0, 0)), "NFLX": (429, b""), "AMZN": (401, b""),
                     "META": (500, b""), "GOOGL": (200, b"not json")})
    rows = {item["symbol"]: item for item in quote_tool(KEY).handler(symbols=["AAPL", "ZZZZ", "NFLX", "AMZN", "META", "GOOGL"])["quotes"]}
    assert "price" in rows["AAPL"]
    assert [rows[name]["error"]["code"] for name in ("ZZZZ", "NFLX", "AMZN", "META", "GOOGL")] == [
        "quote_unavailable", "quote_rate_limited", "quote_not_configured", "quote_unavailable", "quote_unavailable"]


def test_market_cap_is_converted_to_usd(finnhub):
    responses, requests = finnhub
    responses.update({"AAPL": (200, _quote(250.5))})
    responses["__profiles__"]["AAPL"] = (200, {"ticker": "AAPL", "marketCapitalization": 4970151.58})
    row = quote_tool(KEY).handler(symbols=["AAPL"])["quotes"][0]
    assert row["market_cap_usd"] == 4_970_151_580_000 and row["price"] == 250.5
    targets = [target for _, target, _ in requests]
    assert any("/stock/profile2?symbol=AAPL" in t for t in targets) and all(KEY not in t for t in targets)
    assert KEY not in json.dumps(row)


@pytest.mark.parametrize("profile", [
    (500, b""), (403, {"error": "no"}), (200, b"not json"), (200, {"marketCapitalization": 0}),
    (200, {"marketCapitalization": "big"}), (200, {"marketCapitalization": None}), (200, {}), (200, [1]),
    (200, {"marketCapitalization": -5}), (200, {"marketCapitalization": True}),
])
def test_profile_problems_leave_the_price_intact(finnhub, profile):
    responses, _ = finnhub
    responses["AAPL"] = (200, _quote(250.5))
    responses["__profiles__"]["AAPL"] = profile
    row = quote_tool(KEY).handler(symbols=["AAPL"])["quotes"][0]
    assert row["price"] == 250.5 and "market_cap_usd" not in row and "error" not in row


def test_profile_network_error_leaves_the_price_intact(monkeypatch):
    def connection(host, timeout):
        conn = MagicMock()

        def request(method, target, headers):
            if "profile2" in target:
                raise OSError("boom")
            conn.getresponse.return_value.status = 200
            conn.getresponse.return_value.read.return_value = json.dumps(_quote(10.0)).encode()

        conn.request.side_effect = request
        return conn

    monkeypatch.setattr("agent_app.stock_quote.HTTPSConnection", connection)
    row = quote_tool(KEY).handler(symbols=["AAPL"])["quotes"][0]
    assert row["price"] == 10.0 and "market_cap_usd" not in row


def test_forbidden_symbol_is_not_a_key_problem(finnhub):
    responses, _ = finnhub
    responses["SAP.DE"] = (403, {"error": "You don't have access to this resource."})
    row = quote_tool(KEY).handler(symbols=["SAP.DE"])["quotes"][0]
    assert row["error"]["code"] == "quote_symbol_not_covered" and KEY not in json.dumps(row)


def test_failed_quote_gets_no_market_cap(finnhub):
    responses, _ = finnhub
    responses["ZZZZ"] = (200, _quote(0, 0, 0))
    responses["__profiles__"]["ZZZZ"] = (200, {"marketCapitalization": 5})
    row = quote_tool(KEY).handler(symbols=["ZZZZ"])["quotes"][0]
    assert "market_cap_usd" not in row and row["error"]["code"] == "quote_unavailable"


def test_network_failure_is_a_safe_per_symbol_error(monkeypatch):
    conn = MagicMock()
    conn.request.side_effect = OSError("dns details")
    monkeypatch.setattr("agent_app.stock_quote.HTTPSConnection", lambda host, timeout: conn)
    row = quote_tool(KEY).handler(symbols=["AAPL"])["quotes"][0]
    assert row["error"]["code"] == "quote_unavailable" and "dns details" not in json.dumps(row)


@pytest.mark.parametrize("symbols", [["AAPL; DROP"], ["../etc"], ["aapl x"], [""]])
def test_invalid_symbols_are_rejected(finnhub, symbols):
    with pytest.raises(ToolError) as raised:
        quote_tool(KEY).handler(symbols=symbols)
    assert raised.value.code == "invalid_arguments"
    assert not finnhub[1]


def test_missing_key_is_reported(finnhub):
    with pytest.raises(ToolError) as raised:
        quote_tool("").handler(symbols=["AAPL"])
    assert raised.value.code == "quote_not_configured" and not finnhub[1]


def test_schema_limits_symbol_count():
    registry = ToolRegistry([quote_tool(KEY)])
    registry.validate("stock_quote", {"symbols": ["AAPL"]})
    for bad in ({"symbols": []}, {"symbols": ["A"] * 11}, {"symbols": "AAPL"}):
        with pytest.raises(ToolError):
            registry.validate("stock_quote", bad)


def test_agent_gets_quotes_and_sums_them(finnhub):
    responses, _ = finnhub
    responses.update({"AAPL": (200, _quote(100.0)), "META": (200, _quote(200.0))})
    model = MagicMock()
    model.generate.side_effect = [
        types.Content(role="model", parts=[types.Part.from_function_call(name="stock_quote", args={"symbols": ["AAPL", "META"]})]),
        types.Content(role="model", parts=[types.Part.from_function_call(name="calculate", args={"expression": "100 + 200"})]),
        types.Content(role="model", parts=[types.Part.from_text(text="Total $300 (Finnhub).")]),
    ]
    events = []
    reply = Agent(model, ToolRegistry([quote_tool(KEY), CALCULATOR])).run([Message("user", "Cost of AAPL and META?", uuid4())], events.append)
    assert reply == "Total $300 (Finnhub)."
    results = [e for e in events if e.kind == "tool_result"]
    assert [e.status for e in results] == ["ok", "ok"]
    assert KEY not in json.dumps([e.details for e in events])
