"""Fetch and summarize stock data for a parsed financial question."""

import datetime
import math
import re

import pandas as pd
import yfinance as yf


def fetch_financial_data(parameters):
    ticker = str(parameters.get("ticker") or "").strip().upper()
    metric = parameters.get("metric")
    period = str(parameters.get("period") or "").strip().lower()
    if not re.fullmatch(r"(?:\^[A-Z0-9]{1,10}|[A-Z0-9]{1,12}(?:[.=-][A-Z0-9]{1,8})?)", ticker):
        raise ValueError("Please provide a valid ticker symbol.")
    if metric not in {"price", "performance", "history", "volatility", "market_cap", "beta"}:
        raise ValueError("Please ask for a price, performance, price history, volatility, beta, or market cap.")
    match = re.fullmatch(r"([1-9][0-9]{0,4})(d|w|mo|y)", period)
    if not match:
        raise ValueError("Please state a time period.")
    amount, unit = int(match.group(1)), match.group(2)
    if amount > {"d": 36525, "w": 5200, "mo": 1200, "y": 100}[unit]:
        raise ValueError("Please choose a period of 100 years or less.")

    if metric == "market_cap":
        market_cap = yf.Ticker(ticker).info.get("marketCap")
        stock_info = yf.Ticker(ticker).info
        return {
            "ticker": ticker,
            "metric": metric,
            "market_cap": market_cap,
            "currency": stock_info.get("currency"),
        }
    today = datetime.date.today()
    offset = {"d": "days", "w": "weeks", "mo": "months", "y": "years"}[unit]
    start = (pd.Timestamp(today) - pd.DateOffset(**{offset: amount})).date()
    # Include a few earlier days to find the close nearest the start date.
    stock = yf.Ticker(ticker)
    frame = stock.history(
        start=start - datetime.timedelta(days=10),
        end=today + datetime.timedelta(days=1),
        auto_adjust=False,
        timeout=15,
    )
    if frame.empty or "Close" not in frame:
        raise ValueError(f"No closing prices were found for {ticker}. Check the ticker.")
    if metric == "beta":
        if "Adj Close" not in frame:
            raise ValueError(f"Adjusted closing prices are unavailable for {ticker}.")
        benchmark = yf.Ticker("SPY").history(
            start=start - datetime.timedelta(days=10),
            end=today + datetime.timedelta(days=1),
            auto_adjust=False,
            timeout=15,
        )
        if benchmark.empty or "Adj Close" not in benchmark:
            raise ValueError("SPY benchmark prices are unavailable.")
        def daily_prices(history):
            prices = pd.to_numeric(history["Adj Close"], errors="coerce").copy()
            prices.index = pd.Index(history.index.date)
            return prices[prices.map(lambda value: pd.notna(value) and math.isfinite(value) and value > 0)]
        aligned = pd.concat(
            [daily_prices(frame).rename("stock"), daily_prices(benchmark).rename("market")],
            axis=1, join="inner",
        ).sort_index()
        aligned = aligned[aligned.index >= start]
        returns = aligned.pct_change(fill_method=None).dropna()
        if len(returns) < 2:
            raise ValueError("Not enough matching daily returns to calculate beta. Try a longer period.")
        variance = returns["market"].var()
        if not math.isfinite(variance) or variance <= 0:
            raise ValueError("Benchmark variance is too low to calculate beta.")
        beta = returns["stock"].cov(returns["market"]) / variance
        if not math.isfinite(beta):
            raise ValueError("Beta could not be calculated from the available prices.")
        return {
            "ticker": ticker,
            "metric": "beta",
            "beta": round(float(beta), 3),
            "benchmark": "SPY",
            "requested_period": period,
            "start_date": str(returns.index[0]),
            "latest_date": str(returns.index[-1]),
            "observations": len(returns),
        }
    if metric == "volatility":
        if "Adj Close" not in frame:
            raise ValueError(f"Adjusted closing prices are unavailable for {ticker}.")
        prices = pd.to_numeric(frame["Adj Close"], errors="coerce").sort_index()
        prices = prices[prices.index.date >= start]
        prices = prices.where(prices.map(lambda value: math.isfinite(value) and value > 0))
        returns = prices.pct_change(fill_method=None).dropna()
        returns = returns[returns.map(math.isfinite)]
        if len(returns) < 2:
            raise ValueError("Not enough daily prices to calculate volatility. Try a longer period.")
        return {
            "ticker": ticker,
            "metric": metric,
            "requested_period": period,
            "annualized_volatility_percent": round(float(returns.std() * (252 ** 0.5) * 100), 2),
            "observations": len(returns),
            "start_date": str(prices.dropna().index[0].date()),
            "latest_date": str(prices.dropna().index[-1].date()),
        }
    closes = pd.to_numeric(frame["Close"], errors="coerce").dropna()
    closes = closes[closes.map(math.isfinite)].sort_index()
    if closes.empty:
        raise ValueError(f"No closing prices were found for {ticker}.")

    dates = pd.Index(closes.index.date)
    within = closes[dates >= start]
    if within.empty and metric != "price":
        raise ValueError(f"No prices were found in the requested period for {ticker}.")
    before = closes[dates <= start]
    baseline = before.iloc[-1:] if not before.empty else within.iloc[:1]
    last = closes.iloc[-1:]
    try:
        currency = stock.history_metadata.get("currency")
    except Exception:
        currency = None

    result = {
        "ticker": ticker,
        "metric": metric,
        "requested_period": period,
        "currency": currency,
        "latest_close": round(float(last.iloc[0]), 4),
        "latest_date": str(last.index[0].date()),
    }
    if metric != "price":
        first_price = float(baseline.iloc[0])
        last_price = float(last.iloc[0])
        result.update({
            "start_date": str(baseline.index[0].date()),
            "start_close": round(first_price, 4),
            "change_percent": round((last_price / first_price - 1) * 100, 2) if first_price and baseline.index[0] != last.index[0] else None,
            "low_close": round(float(within.min()), 4),
            "high_close": round(float(within.max()), 4),
        })
    return result


def financial_data_sentence(data):
    """Provide a factual response even if the language model is unavailable."""
    if data["metric"] == "beta":
        return (
            f"{data['ticker']} had an estimated beta of {data['beta']:.3f} relative to "
            f"{data['benchmark']} from {data['start_date']} to {data['latest_date']}, "
            "calculated from daily adjusted returns."
        )
    if data["metric"] == "market_cap":
        amount = data["market_cap"]
        currency = f" {data['currency']}" if data.get("currency") else ""
        for scale, label in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
            if amount >= scale:
                return f"{data['ticker']} has a market capitalization of {amount / scale:,.2f} {label}{currency}."
        return f"{data['ticker']} has a market capitalization of {amount:,.0f}{currency}."
    if data["metric"] == "volatility":
        return (
            f"{data['ticker']} had an estimated annualized historical volatility of "
            f"{data['annualized_volatility_percent']:.2f}% from {data['start_date']} "
            f"to {data['latest_date']}."
        )
    currency = f" {data['currency']}" if data.get("currency") else ""
    latest = f"{data['latest_close']:.2f}{currency}"
    if data["metric"] == "price":
        return f"{data['ticker']} last closed at {latest} on {data['latest_date']}."
    change = data.get("change_percent")
    if change is None:
        return f"{data['ticker']} last closed at {latest} on {data['latest_date']}; there are not enough distinct closes to calculate a change."
    direction = "rose" if change > 0 else "fell" if change < 0 else "was unchanged"
    change_text = f" by {abs(change):.2f}%" if change else ""
    return (f"{data['ticker']} {direction}{change_text} from {data['start_close']:.2f}{currency} "
            f"on {data['start_date']} to {latest} on {data['latest_date']}.")
