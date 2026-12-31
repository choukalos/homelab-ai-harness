#!/usr/bin/env python3
"""Annual year-end investment brief.

Reads InvestorHub through mcp_mysql and public news through mcp_search via
LiteLLM, screens multi-year winners, reviews holdings with percentage-based
tax scenarios, and publishes a sanitized HTML brief.  No trade is executed.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

# skill-runner adds /app/skills to sys.path; standalone runs need the parent.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from annual_brief_common import (  # noqa: E402
    annualized_return,
    as_float,
    atomic_write,
    chat_json,
    compound_return,
    pct,
    public_url,
    render_html,
    resolve_litellm_client,
    run_sql,
    search_news,
    search_web,
)

logger = logging.getLogger("skill.annual_investment_brief")

DEFAULT_USER_EMAIL = os.environ.get("ANNUAL_INVESTMENT_USER_EMAIL", "choukalos@yahoo.com")
DATABASE = os.environ.get("INVESTORHUB_DATABASE", "investorhub")
MODEL_ALIAS = (
    os.environ.get("ANNUAL_INVESTMENT_MODEL_ALIAS")
    or os.environ.get("HARNESS_DEFAULT_MODEL")
    or "matrix-main"
)
ARTIFACT_DIR = Path(
    os.environ.get("ANNUAL_INVESTMENT_ARTIFACT_DIR", "/home/chuck/data/media/annual_briefs")
)
PUBLIC_ROOT = Path(
    os.environ.get("ANNUAL_INVESTMENT_PUBLIC_ROOT", "/home/chuck/data/media/public")
)
PUBLIC_BASE = os.environ.get("ANNUAL_INVESTMENT_PUBLIC_BASE", "https://choukalos.com/files")
LATEST_PATH = PUBLIC_ROOT / "briefs" / "annual_investment_brief.html"
MAX_PUBLIC_BYTES = 2_000_000

# ETFs are used as benchmarks, not as a substitute for stock-level analysis.
SECTOR_ETFS = {
    "SPY": "S&P 500 (SPY ETF proxy)",
    "DIA": "Dow Jones Industrial Average (DIA ETF proxy)",
    "BND": "Total bond market (BND ETF proxy)",
    "QQQ": "Nasdaq-100 / growth and technology",
    "IWM": "Small-cap equities",
    "XLK": "Technology",
    "XLF": "Financials",
    "XLE": "Energy",
    "XLV": "Health Care",
    "XLI": "Industrials",
    "XLY": "Consumer Discretionary",
    "XLP": "Consumer Staples",
    "XLC": "Communication Services",
    "XLU": "Utilities",
    "XLRE": "Real Estate",
    "TLT": "Long-term bonds",
    "VXUS": "International equities",
}

# ETF proxies keep the benchmark calculations in the same InvestorHub return
# tables as the holdings.  The composite is rebalanced at each year boundary.
BENCHMARK_TICKERS = ("SPY", "DIA", "BND")
COMPOSITE_WEIGHTS = {"SPY": 0.60, "DIA": 0.30, "BND": 0.10}

SECTOR_KEYWORDS = {
    "Technology": ("technology", "semiconductor", "software", "computer", "electronic"),
    "Financials": ("financial", "bank", "insurance", "capital markets"),
    "Health Care": ("health", "pharmaceutical", "biotech", "medical"),
    "Industrials": ("industrial", "aerospace", "machinery", "transportation"),
    "Energy": ("energy", "oil", "gas", "renewable"),
    "Consumer Discretionary": ("consumer discretionary", "automobile", "retail", "hotel"),
    "Consumer Staples": ("consumer staples", "food", "beverage", "household"),
    "Communication Services": ("communication", "media", "wireless", "telecom"),
    "Utilities": ("utilit", "electric"),
    "Real Estate": ("real estate", "reit"),
}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
CURRENCY_RE = re.compile(r"\$\s?\d[\d,.]*(?:\s?[kKmMbBtT])?")


def _quote(value: Any) -> str:
    return str(value).replace("'", "''")


def _ticker_list(tickers: set[str] | list[str]) -> str:
    return ", ".join(f"'{_quote(ticker)}'" for ticker in sorted(set(tickers)) if ticker)


def _chunks(values: list[str], size: int) -> list[list[str]]:
    return [values[i : i + size] for i in range(0, len(values), size)]


def _lookup_user(client: Any, email: str) -> Optional[dict[str, Any]]:
    # Select only fields needed for lookup/privacy checks; never select password.
    rows = run_sql(
        client,
        DATABASE,
        f"SELECT id, name, email FROM `{DATABASE}`.User WHERE email = '{_quote(email)}' LIMIT 1",
    )
    return rows[0] if rows else None


def _lookup_holding_rows(client: Any, user_id: Any) -> list[dict[str, Any]]:
    """Aggregate positions by ticker and tax type, retaining tax-type detail."""
    query = f"""
        SELECT s.ticker, s.name, s.sector, s.industry,
               s.lastAdjClose, s.lastPriceDate, pf.taxType,
               SUM(p.quantity) AS shares,
               SUM(p.quantity * p.costBasis) / NULLIF(SUM(p.quantity), 0) AS avg_cost
        FROM `{DATABASE}`.Position p
        JOIN `{DATABASE}`.Portfolio pf ON p.portfolioId = pf.id
        JOIN `{DATABASE}`.Symbol s ON p.symbolId = s.id
        WHERE pf.userId = '{_quote(user_id)}'
        GROUP BY s.ticker, s.name, s.sector, s.industry,
                 s.lastAdjClose, s.lastPriceDate, pf.taxType
        ORDER BY s.ticker, pf.taxType
        LIMIT 500
    """
    return run_sql(client, DATABASE, query)


def _screen_candidates(client: Any, review_year: int, limit: int = 90) -> list[dict[str, Any]]:
    """Screen active, liquid large caps with complete 1/3/5-year histories.

    InvestorHub has no exchange/currency column. The ticker suffix blacklist
    and recent-volume gate are therefore a conservative U.S.-listing proxy,
    not a claim of verified exchange metadata.
    """
    first_3 = review_year - 2
    first_5 = review_year - 4
    etf_list = _ticker_list(set(SECTOR_ETFS))
    query = f"""
        SELECT s.ticker, s.name, s.sector, s.industry,
               s.lastAdjClose, s.lastPriceDate, f.marketCap,
               f.analystTargetMeanPrice, f.earningsGrowth,
               f.avgAnnualTotalReturn, f.beta, f.forwardPeRatio,
               f.profitMargin, f.operatingMargin, f.dividendYield,
               SUM(CASE WHEN yr.year = {review_year} AND yr.hasFullData = 1
                        THEN yr.totalReturn ELSE 0 END) AS review_return,
               SUM(CASE WHEN yr.year BETWEEN {first_3} AND {review_year}
                        AND yr.hasFullData = 1 AND yr.totalReturn > -1
                        THEN LOG(1 + yr.totalReturn) ELSE 0 END) AS log_3y,
               SUM(CASE WHEN yr.year BETWEEN {first_5} AND {review_year}
                        AND yr.hasFullData = 1 AND yr.totalReturn > -1
                        THEN LOG(1 + yr.totalReturn) ELSE 0 END) AS log_5y,
               SUM(CASE WHEN yr.year = {review_year} AND yr.hasFullData = 1
                         AND yr.totalReturn IS NOT NULL AND yr.totalReturn > -1
                        THEN 1 ELSE 0 END) AS full_1y,
               SUM(CASE WHEN yr.year BETWEEN {first_3} AND {review_year}
                        AND yr.hasFullData = 1 AND yr.totalReturn IS NOT NULL
                        AND yr.totalReturn > -1 THEN 1 ELSE 0 END) AS full_3y,
               SUM(CASE WHEN yr.year BETWEEN {first_5} AND {review_year}
                        AND yr.hasFullData = 1 AND yr.totalReturn IS NOT NULL
                        AND yr.totalReturn > -1 THEN 1 ELSE 0 END) AS full_5y
        FROM `{DATABASE}`.Symbol s
        JOIN `{DATABASE}`.SymbolYearReturn yr ON yr.symbolId = s.id
        JOIN `{DATABASE}`.SymbolFundamentals f ON f.symbolId = s.id
        WHERE yr.year BETWEEN {first_5} AND {review_year}
          AND f.marketCap >= 1000000000
          AND s.isActive = 1
          AND s.lastPriceDate >= DATE_SUB(CURDATE(), INTERVAL 45 DAY)
          AND s.ticker NOT IN ({etf_list})
          AND UPPER(s.ticker) NOT REGEXP '[.](L|TO|V|AX|SW|MI|SI|HK|SG|JP|DE|FR|AS|BR|CN|NZ|ZA)$'
          AND (
              SELECT AVG(ph.volume)
              FROM `{DATABASE}`.PriceHistory ph
              WHERE ph.symbolId = s.id
                AND ph.date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
          ) >= 100000
        GROUP BY s.id, s.ticker, s.name, s.sector, s.industry,
                 s.lastAdjClose, s.lastPriceDate, f.marketCap,
                 f.analystTargetMeanPrice, f.earningsGrowth,
                 f.avgAnnualTotalReturn, f.beta, f.forwardPeRatio,
                 f.profitMargin, f.operatingMargin, f.dividendYield
        HAVING full_1y = 1 AND full_3y = 3 AND full_5y = 5
        ORDER BY (log_3y + log_5y) DESC, review_return DESC
        LIMIT {int(limit)}
    """
    return run_sql(client, DATABASE, query)


def _annual_returns(
    client: Any, tickers: set[str] | list[str], first_year: int, last_year: int
) -> list[dict[str, Any]]:
    """Fetch annual total-return rows in chunks below the MCP row limit."""
    rows: list[dict[str, Any]] = []
    ticker_list = sorted(set(tickers))
    for chunk in _chunks(ticker_list, 60):
        if not chunk:
            continue
        query = f"""
            SELECT s.ticker, yr.year, yr.totalReturn, yr.hasFullData
            FROM `{DATABASE}`.SymbolYearReturn yr
            JOIN `{DATABASE}`.Symbol s ON yr.symbolId = s.id
            WHERE s.ticker IN ({_ticker_list(chunk)})
              AND yr.year BETWEEN {first_year} AND {last_year}
            ORDER BY s.ticker, yr.year
        """
        rows.extend(run_sql(client, DATABASE, query))
    return rows


def _annual_return_details(
    client: Any, tickers: set[str] | list[str], first_year: int, last_year: int
) -> list[dict[str, Any]]:
    """Fetch the annual price/total-return decomposition used by the portfolio table."""
    rows: list[dict[str, Any]] = []
    for chunk in _chunks(sorted(set(tickers)), 60):
        if not chunk:
            continue
        query = f"""
            SELECT s.ticker, ar.year, ar.priceReturn, ar.totalReturn, ar.hasFullData
            FROM `{DATABASE}`.SymbolAnnualReturn ar
            JOIN `{DATABASE}`.Symbol s ON ar.symbolId = s.id
            WHERE s.ticker IN ({_ticker_list(chunk)})
              AND ar.year BETWEEN {first_year} AND {last_year}
            ORDER BY s.ticker, ar.year
        """
        rows.extend(run_sql(client, DATABASE, query))
    return rows


def _annual_detail_map(rows: list[dict[str, Any]]) -> dict[str, dict[int, dict[str, Any]]]:
    grouped: dict[str, dict[int, dict[str, Any]]] = {}
    for row in rows:
        ticker = str(row.get("ticker", "")).upper()
        year = as_float(row.get("year"))
        if ticker and year is not None:
            grouped.setdefault(ticker, {})[int(year)] = row
    return grouped


def _period_years(review_year: int, period: str) -> list[int]:
    if period == "1y":
        return [review_year]
    if period == "3y":
        return list(range(review_year - 2, review_year + 1))
    if period == "5y":
        return list(range(review_year - 4, review_year + 1))
    raise ValueError(f"Unknown return period: {period}")


def _valid_annual_value(row: Optional[dict[str, Any]], field: str) -> Optional[float]:
    if not row or str(row.get("hasFullData", "0")) not in ("1", "1.0", "true", "True"):
        return None
    value = as_float(row.get(field))
    return value if value is not None and value > -1 else None


def _compound_annual_values(values: list[Optional[float]]) -> Optional[float]:
    if not values or any(value is None or value <= -1 for value in values):
        return None
    result = 1.0
    for value in values:
        result *= 1.0 + float(value)
    return result - 1.0


def _portfolio_period_return(
    holdings: list[dict[str, Any]],
    details: dict[str, dict[int, dict[str, Any]]],
    years: list[int],
    field: str,
) -> dict[str, Any]:
    """Return a current-weight, annually rebalanced holding proxy.

    InvestorHub stores current positions, not historical trades.  Holdings
    without a complete requested history are excluded, and coverage reports
    how much of the current priced portfolio those eligible holdings represent.
    """
    priced: list[tuple[dict[str, Any], float]] = []
    for holding in holdings:
        weight = as_float(holding.get("weight"))
        if weight is not None and weight > 0:
            priced.append((holding, weight))
    total_weight = sum(weight for _, weight in priced)
    if total_weight <= 0:
        return {"return": None, "coverage": None, "holdings": 0, "total_holdings": 0}

    eligible: list[tuple[float, list[Optional[float]]]] = []
    for holding, weight in priced:
        ticker = str(holding.get("ticker", "")).upper()
        rows = [details.get(ticker, {}).get(year) for year in years]
        values = [_valid_annual_value(row, field) for row in rows]
        if all(value is not None for value in values):
            eligible.append((weight, values))

    eligible_weight = sum(weight for weight, _ in eligible)
    if eligible_weight <= 0:
        return {
            "return": None,
            "coverage": 0.0,
            "holdings": 0,
            "total_holdings": len(priced),
        }
    annual_returns: list[float] = []
    for index in range(len(years)):
        annual_returns.append(
            sum(weight * float(values[index]) for weight, values in eligible) / eligible_weight
        )
    return {
        "return": _compound_annual_values(annual_returns),
        "coverage": eligible_weight / total_weight,
        "holdings": len(eligible),
        "total_holdings": len(priced),
    }


def _portfolio_yield(
    holdings: list[dict[str, Any]], fundamentals: dict[str, dict[str, Any]]
) -> dict[str, Optional[float]]:
    """Weight available indicated yields without treating missing yields as zero."""
    priced: list[tuple[dict[str, Any], float]] = []
    for holding in holdings:
        weight = as_float(holding.get("weight"))
        if weight is not None and weight > 0:
            priced.append((holding, weight))
    total_weight = sum(weight for _, weight in priced)
    weighted_yield = 0.0
    covered_weight = 0.0
    for holding, weight in priced:
        ticker = str(holding.get("ticker", "")).upper()
        value = as_float(fundamentals.get(ticker, {}).get("dividendYield"))
        if value is not None and value >= 0:
            weighted_yield += weight * value
            covered_weight += weight
    return {
        "portfolio": weighted_yield / covered_weight if covered_weight > 0 else None,
        "coverage": covered_weight / total_weight if total_weight > 0 else None,
    }


def _build_performance(
    holdings: list[dict[str, Any]],
    annual_detail_rows: list[dict[str, Any]],
    fundamentals: dict[str, dict[str, Any]],
    review_year: int,
    adjusted_rows: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Build portfolio and benchmark metrics from the two InvestorHub series.

    Price return comes from annual unadjusted-close rows. Total return uses
    the adjusted-close SymbolYearReturn series, matching the existing holding
    and sector tables. Tests and callers that only have annual rows use its
    totalReturn as a fallback.
    """
    details = _annual_detail_map(annual_detail_rows)
    adjusted_details = _annual_detail_map(adjusted_rows) if adjusted_rows is not None else details
    portfolio: dict[str, dict[str, Any]] = {}
    for period in ("1y", "3y", "5y"):
        years = _period_years(review_year, period)
        portfolio[f"price_{period}"] = _portfolio_period_return(
            holdings, details, years, "priceReturn"
        )
        portfolio[f"total_{period}"] = _portfolio_period_return(
            holdings, adjusted_details, years, "totalReturn"
        )

    benchmarks: dict[str, dict[str, Optional[float]]] = {}
    for ticker in BENCHMARK_TICKERS:
        benchmarks[ticker] = {}
        for period in ("1y", "3y", "5y"):
            years = _period_years(review_year, period)
            values = [
                _valid_annual_value(adjusted_details.get(ticker, {}).get(year), "totalReturn")
                for year in years
            ]
            benchmarks[ticker][period] = _compound_annual_values(values)

    composite: dict[str, Optional[float]] = {}
    for period in ("1y", "3y", "5y"):
        annual_returns: list[float] = []
        for year in _period_years(review_year, period):
            values = [
                _valid_annual_value(adjusted_details.get(ticker, {}).get(year), "totalReturn")
                for ticker in BENCHMARK_TICKERS
            ]
            if any(value is None for value in values):
                annual_returns = []
                break
            annual_returns.append(
                sum(COMPOSITE_WEIGHTS[ticker] * float(value) for ticker, value in zip(BENCHMARK_TICKERS, values))
            )
        composite[period] = _compound_annual_values(annual_returns)

    yield_info = _portfolio_yield(holdings, fundamentals)
    sp500_yield = as_float(fundamentals.get("SPY", {}).get("dividendYield"))
    if sp500_yield is not None and sp500_yield < 0:
        sp500_yield = None
    portfolio_yield = yield_info.get("portfolio")
    yield_info["sp500"] = sp500_yield
    yield_info["spread"] = (
        portfolio_yield - sp500_yield
        if portfolio_yield is not None and sp500_yield is not None
        else None
    )
    return {
        "portfolio": portfolio,
        "benchmarks": benchmarks,
        "composite": composite,
        "yield": yield_info,
    }


def _decade_returns(
    client: Any, tickers: set[str] | list[str], decade: int
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for chunk in _chunks(sorted(set(tickers)), 100):
        if not chunk:
            continue
        query = f"""
            SELECT s.ticker, dr.totalReturn, dr.yearsInPeriod, dr.hasFullData
            FROM `{DATABASE}`.SymbolDecadeReturn dr
            JOIN `{DATABASE}`.Symbol s ON dr.symbolId = s.id
            WHERE s.ticker IN ({_ticker_list(chunk)}) AND dr.decade = {decade}
        """
        rows.extend(run_sql(client, DATABASE, query))
    return rows


def _fundamentals(client: Any, tickers: set[str] | list[str]) -> dict[str, dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    fields = (
        "lastPrice, marketCap, analystTargetMeanPrice, analystTargetLowPrice, "
        "analystTargetHighPrice, analystRating, analystStrongBuy, analystBuy, "
        "analystHold, analystSell, analystStrongSell, earningsGrowth, "
        "avgAnnualTotalReturn, avgReturnPeriodYears, beta, forwardPeRatio, "
        "peRatio, profitMargin, operatingMargin, returnOnEquity, debtToEquity, "
        "fiftyTwoWeekHigh, fiftyTwoWeekLow, pctFrom52WeekHigh, "
        "pctFrom52WeekLow, dividendYield, chowderScore"
    )
    for chunk in _chunks(sorted(set(tickers)), 60):
        if not chunk:
            continue
        query = f"""
            SELECT s.ticker, f.{fields.replace(', ', ', f.')}
            FROM `{DATABASE}`.SymbolFundamentals f
            JOIN `{DATABASE}`.Symbol s ON f.symbolId = s.id
            WHERE s.ticker IN ({_ticker_list(chunk)})
        """
        rows.extend(run_sql(client, DATABASE, query))
    return {str(row.get("ticker", "")).upper(): row for row in rows if row.get("ticker")}


def _latest_price_fallback(client: Any, tickers: set[str]) -> dict[str, float]:
    """Fill missing Symbol.lastAdjClose values from the latest PriceHistory row."""
    prices: dict[str, float] = {}
    for chunk in _chunks(sorted(tickers), 60):
        if not chunk:
            continue
        query = f"""
            SELECT * FROM (
              SELECT s.ticker, ph.adjClose AS price, ph.date,
                     ROW_NUMBER() OVER (PARTITION BY s.ticker ORDER BY ph.date DESC) AS rn
              FROM `{DATABASE}`.PriceHistory ph
              JOIN `{DATABASE}`.Symbol s ON ph.symbolId = s.id
              WHERE s.ticker IN ({_ticker_list(chunk)})
            ) ranked WHERE rn = 1
        """
        for row in run_sql(client, DATABASE, query):
            price = as_float(row.get("price"))
            if price is not None and price > 0:
                prices[str(row.get("ticker", "")).upper()] = price
    return prices


def _return_metrics(
    rows: list[dict[str, Any]], review_year: int
) -> dict[str, dict[str, Optional[float]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        ticker = str(row.get("ticker", "")).upper()
        if ticker:
            grouped.setdefault(ticker, []).append(row)
    metrics: dict[str, dict[str, Optional[float]]] = {}
    for ticker, ticker_rows in grouped.items():
        r1 = compound_return(ticker_rows, [review_year])
        r3 = compound_return(ticker_rows, [review_year - 2, review_year - 1, review_year])
        r5 = compound_return(
            ticker_rows, [review_year - 4, review_year - 3, review_year - 2, review_year - 1, review_year]
        )
        metrics[ticker] = {
            "return_1y": r1,
            "return_3y": r3,
            "return_5y": r5,
            "annualized_3y": annualized_return(r3, 3),
            "annualized_5y": annualized_return(r5, 5),
        }
    return metrics


def _decade_map(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        str(row.get("ticker", "")).upper(): row
        for row in rows
        if row.get("ticker")
    }


def _sector_for(row: dict[str, Any]) -> str:
    sector = str(row.get("sector") or "").strip()
    if sector in SECTOR_KEYWORDS or sector in SECTOR_ETFS.values():
        return sector
    industry = str(row.get("industry") or "").lower()
    for name, keywords in SECTOR_KEYWORDS.items():
        if any(keyword in industry for keyword in keywords):
            return name
    return sector or "Other / diversified"


def _analyst_upside(row: dict[str, Any]) -> Optional[float]:
    target = as_float(row.get("analystTargetMeanPrice"))
    price = as_float(row.get("lastAdjClose")) or as_float(row.get("lastPrice"))
    if target is None or price is None or price <= 0:
        return None
    return target / price - 1.0


def _candidate_from_row(
    row: dict[str, Any],
    metrics: dict[str, Optional[float]],
    decade: dict[str, Any],
) -> dict[str, Any]:
    ticker = str(row.get("ticker", "")).upper()
    r1 = metrics.get("return_1y")
    if r1 is None:
        r1 = as_float(row.get("review_return"))
    r3 = metrics.get("return_3y")
    r5 = metrics.get("return_5y")
    a3 = metrics.get("annualized_3y")
    a5 = metrics.get("annualized_5y")
    decade_return = as_float(decade.get("totalReturn")) if decade else None
    decade_years = int(as_float(decade.get("yearsInPeriod"), 0) or 0) if decade else 0
    decade_annualized = annualized_return(decade_return, decade_years) if decade_years > 0 else None
    # Weighted persistent-performance score. Missing windows are renormalized
    # rather than treated as poor performance.
    components = [
        (0.50, r1, -1.0, 2.0),
        (0.25, a3, -0.5, 0.5),
        (0.10, a5, -0.5, 0.5),
        (0.15, decade_annualized, -0.5, 0.5),
    ]
    available = [(weight, value, low, high) for weight, value, low, high in components if value is not None]
    score = (
        sum(weight * min(max(value, low), high) for weight, value, low, high in available)
        / sum(weight for weight, _, _, _ in available)
        if available else -1.0
    )
    return {
        "ticker": ticker,
        "name": str(row.get("name") or ticker),
        "sector": _sector_for(row),
        "industry": str(row.get("industry") or ""),
        "return_1y": r1,
        "return_3y": r3,
        "return_5y": r5,
        "annualized_3y": a3,
        "annualized_5y": a5,
        "decade_return": decade_return,
        "decade_annualized": decade_annualized,
        "analyst_upside": _analyst_upside(row),
        "earnings_growth": as_float(row.get("earningsGrowth")),
        "historical_annual_return": as_float(row.get("avgAnnualTotalReturn")),
        "beta": as_float(row.get("beta")),
        "forward_pe": as_float(row.get("forwardPeRatio")),
        "profit_margin": as_float(row.get("profitMargin")),
        "operating_margin": as_float(row.get("operatingMargin")),
        "dividend_yield": as_float(row.get("dividendYield")),
        "score": score,
        "news": [],
        # Internal-only values are never copied into the public context/report.
        "_latest_price": as_float(row.get("lastAdjClose")),
        "_market_cap": as_float(row.get("marketCap")),
    }


def _tax_impact(gain_pct: Optional[float], sell_fraction: float = 1.0) -> dict[str, Any]:
    """Return federal LTCG scenario impacts as percentages, never dollars.

    The 15% and 20% federal long-term capital-gain rates are shown separately
    from a 23.8% illustrative rate that also includes the 3.8% NIIT scenario.
    Actual liability depends on lots, income, filing status, state, and other
    factors not present in InvestorHub.
    """
    if gain_pct is None or gain_pct <= 0 or sell_fraction <= 0:
        return {"available": False}
    gain_of_current_value = gain_pct / (100.0 + gain_pct)
    low_rate, mid_rate, high_rate = 0.15, 0.20, 0.238
    return {
        "available": True,
        "gain_pct": gain_pct,
        "sell_fraction_pct": sell_fraction * 100.0,
        "position_low_pct": sell_fraction * gain_of_current_value * low_rate * 100.0,
        "position_mid_pct": sell_fraction * gain_of_current_value * mid_rate * 100.0,
        "position_high_pct": sell_fraction * gain_of_current_value * high_rate * 100.0,
        "sale_low_pct": gain_of_current_value * low_rate * 100.0,
        "sale_mid_pct": gain_of_current_value * mid_rate * 100.0,
        "sale_high_pct": gain_of_current_value * high_rate * 100.0,
    }


def _build_holdings(
    rows: list[dict[str, Any]],
    metrics: dict[str, dict[str, Optional[float]]],
    fundamentals: dict[str, dict[str, Any]],
    prices: dict[str, float],
) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        ticker = str(row.get("ticker", "")).upper()
        if not ticker:
            continue
        entry = grouped.setdefault(
            ticker,
            {
                "ticker": ticker,
                "name": str(row.get("name") or ticker),
                "sector": _sector_for(row),
                "industry": str(row.get("industry") or ""),
                "shares": 0.0,
                "cost": 0.0,
                "value": 0.0,
                "taxable_value": 0.0,
                "taxable_cost": 0.0,
                "tax_types": set(),
                "priced": False,
            },
        )
        shares = as_float(row.get("shares"), 0.0) or 0.0
        avg_cost = as_float(row.get("avg_cost"), 0.0) or 0.0
        price = prices.get(ticker) or as_float(row.get("lastAdjClose"))
        fund = fundamentals.get(ticker, {})
        price = price or as_float(fund.get("lastPrice"))
        entry["shares"] += shares
        entry["cost"] += shares * avg_cost
        entry["tax_types"].add(str(row.get("taxType") or "UNKNOWN"))
        if price is not None and price > 0:
            value = shares * price
            entry["value"] += value
            entry["priced"] = True
            if str(row.get("taxType") or "") == "TAXABLE_BROKERAGE":
                entry["taxable_value"] += value
                entry["taxable_cost"] += shares * avg_cost

    total_value = sum(entry["value"] for entry in grouped.values())
    holdings: list[dict[str, Any]] = []
    for ticker, entry in grouped.items():
        value = entry["value"]
        cost = entry["cost"]
        pnl = (value - cost) / cost if cost > 0 and entry["priced"] else None
        weight = value / total_value if total_value > 0 and entry["priced"] else None
        taxable_gain = None
        if entry["taxable_cost"] > 0 and entry["taxable_value"] > 0:
            taxable_gain = (entry["taxable_value"] - entry["taxable_cost"]) / entry["taxable_cost"] * 100.0
        scenarios = {
            "actual": _tax_impact(taxable_gain, 1.0) if taxable_gain is not None else {"available": False},
            "illustrative_50pct_gain": _tax_impact(50.0, 1.0),
            "tax_advantaged_only": not bool(entry["taxable_value"]),
        }
        holding = {
            "ticker": ticker,
            "name": entry["name"],
            "sector": entry["sector"],
            "industry": entry["industry"],
            "weight": weight,
            "pnl": pnl,
            "tax_types": sorted(entry["tax_types"]),
            "tax_scenarios": scenarios,
            "news": [],
            # Internal-only values used for calculations, not public context.
            "_value": value,
            "_cost": cost,
        }
        holding.update(metrics.get(ticker, {}))
        holdings.append(holding)
    holdings.sort(key=lambda item: item["weight"] if item["weight"] is not None else -1.0, reverse=True)
    return holdings


def _attach_news(
    client: Any,
    candidates: list[dict[str, Any]],
    holdings: list[dict[str, Any]],
    days: int,
    outlook_year: int,
    current_year: int,
) -> list[dict[str, str]]:
    """Attach bounded recent-news sets to candidates and likely sell-review names."""
    by_weight = sorted(
        holdings,
        key=lambda item: item["weight"] if item["weight"] is not None else -1.0,
        reverse=True,
    )[:10]
    by_weak_return = sorted(
        holdings,
        key=lambda item: item.get("return_1y") if item.get("return_1y") is not None else 999.0,
    )[:8]
    selected_holdings: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in by_weight + by_weak_return:
        if item["ticker"] not in seen:
            selected_holdings.append(item)
            seen.add(item["ticker"])
        if len(selected_holdings) >= 18:
            break

    news_by_ticker: dict[str, list[dict[str, str]]] = {}
    tickers = [item["ticker"] for item in candidates] + [item["ticker"] for item in selected_holdings]
    for ticker in dict.fromkeys(tickers):
        news_by_ticker[ticker] = search_news(
            client, f"{ticker} stock news", max_results=4, days=days
        )[:3]
    for item in candidates + selected_holdings:
        item["news"] = news_by_ticker.get(item["ticker"], [])

    sector_news = search_news(
        client,
        f"sector rotation stock market outlook {current_year}",
        max_results=5,
        days=90,
    )
    if not sector_news:
        sector_news = search_web(
            client, f"{outlook_year} sector rotation stock market outlook", max_results=5
        )
    return sector_news[:5]


def _public_candidate(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "ticker": item["ticker"],
        "name": item["name"],
        "sector": item["sector"],
        "industry": item["industry"],
        "return_1y_pct": _pct_number(item.get("return_1y")),
        "return_3y_pct": _pct_number(item.get("return_3y")),
        "return_5y_pct": _pct_number(item.get("return_5y")),
        "annualized_3y_pct": _pct_number(item.get("annualized_3y")),
        "annualized_5y_pct": _pct_number(item.get("annualized_5y")),
        "decade_return_pct": _pct_number(item.get("decade_return")),
        "decade_annualized_pct": _pct_number(item.get("decade_annualized")),
        "analyst_target_upside_pct": _pct_number(item.get("analyst_upside")),
        "earnings_growth_pct": _pct_number(item.get("earnings_growth")),
        "historical_annual_total_return_pct": _pct_number(item.get("historical_annual_return")),
        "beta": item.get("beta"),
        "forward_pe": item.get("forward_pe"),
        "profit_margin_pct": _pct_number(item.get("profit_margin")),
        "operating_margin_pct": _pct_number(item.get("operating_margin")),
        "dividend_yield_pct": _pct_number(item.get("dividend_yield")),
        "news": item.get("news", []),
    }


def _public_holding(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "ticker": item["ticker"],
        "name": item["name"],
        "sector": item["sector"],
        "industry": item["industry"],
        "weight_pct": _pct_number(item.get("weight")),
        "unrealized_pnl_pct": _pct_number(item.get("pnl")),
        "return_1y_pct": _pct_number(item.get("return_1y")),
        "return_3y_pct": _pct_number(item.get("return_3y")),
        "return_5y_pct": _pct_number(item.get("return_5y")),
        "annualized_3y_pct": _pct_number(item.get("annualized_3y")),
        "annualized_5y_pct": _pct_number(item.get("annualized_5y")),
        "tax_scenarios": item.get("tax_scenarios", {}),
        "news": item.get("news", []),
    }


def _pct_number(value: Optional[float]) -> Optional[float]:
    return round(value * 100.0, 2) if value is not None else None


def _sector_context(
    client: Any, review_year: int, current_year: int
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Optional[float]]]]:
    rows = _annual_returns(client, set(SECTOR_ETFS), review_year - 4, review_year)
    metrics = _return_metrics(rows, review_year)
    context: list[dict[str, Any]] = []
    for ticker, name in SECTOR_ETFS.items():
        metric = metrics.get(ticker, {})
        context.append(
            {
                "ticker": ticker,
                "name": name,
                "return_1y_pct": _pct_number(metric.get("return_1y")),
                "annualized_3y_pct": _pct_number(metric.get("annualized_3y")),
                "annualized_5y_pct": _pct_number(metric.get("annualized_5y")),
            }
        )
    return context, metrics


def _clean_text(value: Any) -> str:
    """Remove accidental identifiers/currency from LLM-authored narrative."""
    text = str(value or "")
    text = EMAIL_RE.sub("[redacted]", text)
    text = CURRENCY_RE.sub("[amount omitted]", text)
    return text.strip()


def _sources(value: Any, fallback: list[dict[str, str]] | None = None) -> list[dict[str, str]]:
    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    raw = value if isinstance(value, list) else []
    for item in raw:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url.startswith(("https://", "http://")) or url in seen:
            continue
        title = _clean_text(item.get("title") or url)
        sources.append({"title": title, "url": url})
        seen.add(url)
    for item in fallback or []:
        url = str(item.get("url") or "").strip()
        if not url.startswith(("https://", "http://")) or url in seen:
            continue
        sources.append({"title": _clean_text(item.get("title") or url), "url": url})
        seen.add(url)
    return sources[:4]


def _range_for(item: dict[str, Any], fallback_center: Optional[float] = None) -> Optional[tuple[float, float]]:
    low = as_float(item.get("expected_forward_return_low_pct"))
    high = as_float(item.get("expected_forward_return_high_pct"))
    if low is not None and high is not None and low <= high and low >= -100 and high <= 200:
        return low, high
    if fallback_center is None:
        return None
    low = fallback_center - 20.0
    high = fallback_center + 20.0
    return max(-100.0, low), min(200.0, high)


def _fallback_range(item: dict[str, Any]) -> Optional[tuple[float, float]]:
    analyst = item.get("analyst_upside")
    if analyst is not None:
        center = analyst * 100.0
        low = min(center * 0.5, center)
        high = max(center * 1.25, center)
        if low == high:
            low -= 10.0
            high += 10.0
        return max(-100.0, low), min(200.0, high)
    historical = item.get("annualized_5y")
    if historical is not None:
        center = historical * 100.0
        return max(-100.0, center - 20.0), min(200.0, center + 20.0)
    return None


def _normalize_payload(
    payload: dict[str, Any],
    candidates: list[dict[str, Any]],
    holdings: list[dict[str, Any]],
) -> dict[str, Any]:
    candidate_map = {item["ticker"]: item for item in candidates}
    holding_map = {item["ticker"]: item for item in holdings}
    winners: list[dict[str, Any]] = []
    for raw in payload.get("winners") or []:
        if not isinstance(raw, dict):
            continue
        ticker = str(raw.get("ticker") or "").upper()
        if ticker not in candidate_map or len(winners) >= 3:
            continue
        item = candidate_map[ticker]
        forward = _range_for(raw, _fallback_range(item) and (_fallback_range(item)[0] + _fallback_range(item)[1]) / 2.0)
        if forward is None:
            continue
        winners.append(
            {
                "ticker": ticker,
                "name": item["name"],
                "expected_forward_return_low_pct": forward[0],
                "expected_forward_return_high_pct": forward[1],
                "confidence": _clean_text(raw.get("confidence") or "medium")[:20],
                "thesis": _clean_text(raw.get("thesis") or "Multi-period screen candidate; validate with current fundamentals and news."),
                "risks": _clean_text(raw.get("risks") or "Forward returns are scenarios, not guarantees."),
                "sources": _sources(raw.get("sources"), item.get("news")),
            }
        )

    # A fallback keeps the annual job useful if the model returns incomplete JSON.
    if len(winners) < 2:
        winners = []
        for item in candidates[:3]:
            forward = _fallback_range(item)
            if forward is None:
                continue
            winners.append(
                {
                    "ticker": item["ticker"],
                    "name": item["name"],
                    "expected_forward_return_low_pct": forward[0],
                    "expected_forward_return_high_pct": forward[1],
                    "confidence": "low",
                    "thesis": "Top-ranked by the supplied multi-period screen; this fallback is a research candidate, not a validated forecast.",
                    "risks": "Structured synthesis was incomplete; verify fundamentals, valuation, and recent news before acting.",
                    "sources": _sources(None, item.get("news")),
                }
            )

    sell_review: list[dict[str, Any]] = []
    for raw in payload.get("sell_review") or []:
        if not isinstance(raw, dict) or len(sell_review) >= 3:
            continue
        ticker = str(raw.get("ticker") or "").upper()
        if ticker not in holding_map:
            continue
        item = holding_map[ticker]
        action = str(raw.get("action") or "review").lower()
        if action not in ("sell_all", "sell_partial", "hold", "review"):
            action = "review"
        fraction = 0.0
        if action == "sell_all":
            fraction = 1.0
        elif action == "sell_partial":
            requested = as_float(raw.get("sell_fraction_pct"), 50.0) or 50.0
            fraction = requested / 100.0 if requested in (25.0, 50.0, 75.0) else 0.5
            action = "sell_partial"
        forward = _range_for(raw, _fallback_range(item) and (_fallback_range(item)[0] + _fallback_range(item)[1]) / 2.0)
        if forward is None:
            forward = (-20.0, 20.0)
        # User-specified severe-downside rule: a strictly >50% expected
        # decline across the whole scenario range can justify selling the
        # whole position and accepting the tax scenario. A wide range with
        # only a severe downside tail stays on the partial-sale path.
        if action in ("sell_all", "sell_partial") and forward[1] < -50.0:
            action, fraction = "sell_all", 1.0
        elif action == "sell_all":
            action, fraction = "sell_partial", 0.5
        reallocation = _clean_text(raw.get("reallocation") or "")
        if not reallocation or re.search(r"\bBLAH\b", reallocation, re.I):
            reallocation = "a diversified ETF or another validated winner in this brief"
        sell_review.append(
            {
                "ticker": ticker,
                "name": item["name"],
                "action": action,
                "sell_fraction_pct": fraction * 100.0,
                "expected_forward_return_low_pct": forward[0],
                "expected_forward_return_high_pct": forward[1],
                "reasons": _clean_text(raw.get("reasons") or "Review the supplied return, valuation, sector, and news evidence."),
                "reallocation": reallocation,
                "sources": _sources(raw.get("sources"), item.get("news")),
                "_holding": item,
            }
        )

    sector_rotation = []
    for raw in payload.get("sector_rotation") or []:
        if isinstance(raw, dict):
            sector_rotation.append(
                {
                    "sector": _clean_text(raw.get("sector") or raw.get("ticker") or "Sector"),
                    "observation": _clean_text(raw.get("observation") or raw.get("outlook") or ""),
                }
            )
    raw_notes = payload.get("notes") or []
    if isinstance(raw_notes, str):
        raw_notes = [raw_notes]
    if not isinstance(raw_notes, list):
        raw_notes = []
    notes = [_clean_text(note) for note in raw_notes if isinstance(note, str)][:6]
    return {"winners": winners, "sell_review": sell_review, "sector_rotation": sector_rotation, "notes": notes}


def _fmt_number_pct(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value:+.1f}%"


def _fmt_pp(value: Optional[float]) -> str:
    """Format a decimal return/yield difference as percentage points."""
    return "n/a" if value is None else f"{value * 100:+.1f} pp"


def _metrics_line(item: dict[str, Any]) -> str:
    def annualized(value: Optional[float]) -> str:
        return "n/a" if value is None else f" ({value * 100:+.1f}% annualized)"

    return (
        f"1Y {pct(item.get('return_1y'))}; "
        f"3Y {pct(item.get('return_3y'))}{annualized(item.get('annualized_3y'))}; "
        f"5Y {pct(item.get('return_5y'))}{annualized(item.get('annualized_5y'))}"
    )


def _news_markdown(news: list[dict[str, str]], limit: int = 3) -> list[str]:
    lines: list[str] = []
    for item in news[:limit]:
        url = str(item.get("url") or "")
        if not url.startswith(("https://", "http://")):
            continue
        title = _clean_text(item.get("title") or url)
        source = _clean_text(item.get("source") or "web")
        date = _clean_text(item.get("date") or "")[:10]
        suffix = f" — {source}" + (f" {date}" if date else "")
        lines.append(f"- [{title}]({url}){suffix}")
    return lines


def _tax_markdown(holding: dict[str, Any], fraction: float) -> str:
    if fraction <= 0:
        return "No sale is recommended; no tax impact is calculated."
    scenarios = holding.get("tax_scenarios") or {}
    if scenarios.get("tax_advantaged_only"):
        return "Tax-advantaged portion: no capital-gains tax estimate is applied; any sale is an allocation decision, not a tax-loss or tax-deferral recommendation."
    actual = scenarios.get("actual") or {}
    illustrative = scenarios.get("illustrative_50pct_gain") or {}
    parts: list[str] = []
    if actual.get("available"):
        impact = _tax_impact(actual.get("gain_pct"), fraction)
        parts.append(
            f"Using the recorded cost basis ({actual.get('gain_pct', 0):.1f}% unrealized gain), selling "
            f"{fraction * 100:.0f}% of this position implies federal LTCG scenarios equal to "
            f"{impact['position_low_pct']:.1f}%, {impact['position_mid_pct']:.1f}%, and {impact['position_high_pct']:.1f}% of the position's current value "
            f"at 15%, 20%, and 23.8% (including NIIT), respectively "
            f"({impact['sale_low_pct']:.1f}–{impact['sale_high_pct']:.1f}% of sale proceeds)."
        )
    else:
        parts.append("Recorded cost basis does not support a positive taxable-gain estimate; lot-level tax review is required.")
    if illustrative.get("available"):
        impact = _tax_impact(50.0, fraction)
        parts.append(
            f"At an illustrative +50% unrealized gain, the same sale implies {impact['position_low_pct']:.1f}%, {impact['position_mid_pct']:.1f}%, and {impact['position_high_pct']:.1f}% "
            f"of the position's current value at the same three federal rates."
        )
    parts.append("These are percentage-only scenarios, not tax advice; state tax, NIIT, filing status, holding period, and lot specifics require a tax professional.")
    return " ".join(parts)


def _render_report(
    payload: dict[str, Any],
    candidates: list[dict[str, Any]],
    holdings: list[dict[str, Any]],
    sector_context: list[dict[str, Any]],
    sector_news: list[dict[str, str]],
    review_year: int,
    outlook_year: int,
    performance: Optional[dict[str, Any]] = None,
) -> str:
    candidate_map = {item["ticker"]: item for item in candidates}
    performance = performance or {}
    lines: list[str] = [
        f"# Year-End Investment Brief — {outlook_year} Outlook",
        "",
        f"_Review year: {review_year} · Forward scenario year: {outlook_year} · Generated from InvestorHub and public news._",
        "",
        "> **Research and education only.** Forward return ranges are scenarios, not guarantees. "
        "Tax figures are percentage-based illustrations, not tax advice. No trade is executed by this brief.",
        "",
        "## Executive summary",
        "",
    ]
    if payload["winners"]:
        lines.append(
            "- **Forward-looking research winners:** "
            + ", ".join(item["ticker"] for item in payload["winners"])
            + "."
        )
    else:
        lines.append("- **Forward-looking research winners:** insufficient validated candidates; see methodology notes.")
    if payload["sell_review"]:
        lines.append(
            "- **Holdings flagged for sale/review:** "
            + ", ".join(f"{item['ticker']} ({item['action']})" for item in payload["sell_review"])
            + "."
        )
    else:
        lines.append("- **Holdings flagged for sale/review:** none met the supplied evidence threshold; no forced sell recommendation is made.")

    portfolio_metrics = performance.get("portfolio", {})
    benchmark_metrics = performance.get("benchmarks", {})
    composite_metrics = performance.get("composite", {})
    yield_metrics = performance.get("yield", {})
    lines += [
        "",
        "## Portfolio performance and benchmarks",
        "",
        "_Current-holdings proxy: current portfolio weights applied to annual holding returns with annual rebalancing; this is not a reconstruction of historical trades or cash flows._",
        "",
        f"| Period | Portfolio price return | Portfolio total return | S&P 500 total return (SPY) | Composite total return | Portfolio vs S&P 500 | Portfolio vs composite |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for period, label in (("1y", f"{review_year} (1Y)"), ("3y", "3Y cumulative"), ("5y", "5Y cumulative")):
        price_metric = portfolio_metrics.get(f"price_{period}", {})
        total_metric = portfolio_metrics.get(f"total_{period}", {})
        portfolio_total = total_metric.get("return")
        sp500_total = benchmark_metrics.get("SPY", {}).get(period)
        composite_total = composite_metrics.get(period)
        sp500_difference = (
            portfolio_total - sp500_total
            if portfolio_total is not None and sp500_total is not None
            else None
        )
        composite_difference = (
            portfolio_total - composite_total
            if portfolio_total is not None and composite_total is not None
            else None
        )
        lines.append(
            f"| {label} | {pct(price_metric.get('return'))} | {pct(portfolio_total)} | "
            f"{pct(sp500_total)} | {pct(composite_total)} | {_fmt_pp(sp500_difference)} | "
            f"{_fmt_pp(composite_difference)} |"
        )

    lines += [
        "",
        "### Benchmark total returns",
        "",
        "| Benchmark | 1Y | 3Y cumulative | 5Y cumulative |",
        "|---|---:|---:|---:|",
    ]
    for ticker, label in (
        ("SPY", "SPY — S&P 500 ETF proxy"),
        ("DIA", "DIA — Dow Jones Industrial Average ETF proxy"),
        ("BND", "BND — total bond market ETF proxy"),
    ):
        values = benchmark_metrics.get(ticker, {})
        lines.append(
            f"| {label} | {pct(values.get('1y'))} | {pct(values.get('3y'))} | {pct(values.get('5y'))} |"
        )
    lines.append(
        f"| 60% SPY / 30% DIA / 10% BND composite | {pct(composite_metrics.get('1y'))} | "
        f"{pct(composite_metrics.get('3y'))} | {pct(composite_metrics.get('5y'))} |"
    )
    coverage_text = ", ".join(
        f"{period.upper()} price {pct(portfolio_metrics.get(f'price_{period}', {}).get('coverage'), signed=False)} / "
        f"total {pct(portfolio_metrics.get(f'total_{period}', {}).get('coverage'), signed=False)}"
        for period in ("1y", "3y", "5y")
    )
    lines += [
        "",
        f"- **Current indicated yield:** portfolio {pct(yield_metrics.get('portfolio'), signed=False)} versus S&P 500 (SPY) {pct(yield_metrics.get('sp500'), signed=False)} ({_fmt_pp(yield_metrics.get('spread'))}); available-yield coverage {pct(yield_metrics.get('coverage'), signed=False)}.",
        f"- **Return proxy coverage (price / total):** {coverage_text}. Holdings without complete history for a period are excluded, not assigned zero returns.",
        "- **Composite method:** 60% SPY, 30% DIA, and 10% BND, rebalanced at each year boundary; component and composite returns are total returns.",
        "",
        "## Sector rotation and benchmark trends", "",
    ]
    lines += [
        f"| Benchmark / sector ETF | {review_year} total return | 3Y annualized | 5Y annualized |",
        "|---|---:|---:|---:|",
    ]
    for item in sector_context:
        lines.append(
            f"| {item['ticker']} — {item['name']} | {_fmt_number_pct(item['return_1y_pct'])} | "
            f"{_fmt_number_pct(item['annualized_3y_pct'])} | {_fmt_number_pct(item['annualized_5y_pct'])} |"
        )
    if payload["sector_rotation"]:
        lines += ["", "### Rotation observations", ""]
        for item in payload["sector_rotation"]:
            if item["observation"]:
                lines.append(f"- **{item['sector']}:** {item['observation']}")
    lines += ["", "### Recent sector news", ""]
    lines += _news_markdown(sector_news, limit=5) or ["- No recent sector articles were available; the ETF table is the primary evidence."]

    lines += ["", "## Forward-looking winners", ""]
    if not payload["winners"]:
        lines.append("No winners are asserted because the data or synthesis did not support at least two validated candidates.")
    for item in payload["winners"]:
        source_item = candidate_map.get(item["ticker"], {})
        lines += [
            f"### {item['ticker']} — {item['name']}",
            "",
            f"- **Return trend:** {_metrics_line(source_item)}",
        ]
        if source_item.get("decade_return") is not None:
            decade_start = (review_year // 10) * 10
            decade_annualized = source_item.get("decade_annualized")
            annualized_text = f" ({pct(decade_annualized)} annualized)" if decade_annualized is not None else ""
            lines.append(
                f"- **Current-decade total return ({decade_start}–{review_year}):** {pct(source_item['decade_return'])}{annualized_text}"
            )
        lines += [
            f"- **Expected {outlook_year} return scenario:** {_fmt_number_pct(item['expected_forward_return_low_pct'])} to {_fmt_number_pct(item['expected_forward_return_high_pct'])} "
            f"(confidence: {item['confidence']}).",
            f"- **Thesis:** {item['thesis']}",
            f"- **Key risks:** {item['risks']}",
        ]
        news_lines = _news_markdown(source_item.get("news", []), limit=3)
        if news_lines:
            lines += ["- **Recent news:**"] + news_lines
        lines.append("")

    lines += ["## Holdings to sell or review", ""]
    if not payload["sell_review"]:
        lines.append("No holding received a sell/partial-sale recommendation. Continue monitoring the holdings snapshot below.")
    for item in payload["sell_review"]:
        holding = item["_holding"]
        action_text = {
            "sell_all": "Sell 100% of the position; the severe-downside scenario makes the full-sale rule applicable.",
            "sell_partial": f"Sell {item['sell_fraction_pct']:.0f}% of the position to reduce concentration while limiting the tax scenario impact.",
            "hold": "Hold for now; no sale is recommended by this brief.",
            "review": "Review before acting; the evidence is not sufficient for a firm sale recommendation.",
        }[item["action"]]
        lines += [
            f"### {item['ticker']} — {item['name']}",
            "",
            f"- **Portfolio weight / unrealized P&L:** {pct(holding.get('weight'))} of portfolio; {pct(holding.get('pnl'))} versus recorded cost basis.",
            f"- **Return trend:** {_metrics_line(holding)}",
            f"- **Action:** {action_text}",
            f"- **Expected {outlook_year} return scenario:** {_fmt_number_pct(item['expected_forward_return_low_pct'])} to {_fmt_number_pct(item['expected_forward_return_high_pct'])}.",
            f"- **Why:** {item['reasons']}",
            f"- **Potential reallocation:** {item['reallocation']}.",
            f"- **Tax scenario:** {_tax_markdown(holding, item['sell_fraction_pct'] / 100.0)}",
        ]
        news_lines = _news_markdown(holding.get("news", []), limit=3)
        if news_lines:
            lines += ["- **Recent news:**"] + news_lines
        lines.append("")

    lines += ["## Holdings snapshot (percentages only)", ""]
    lines += [
        "| Ticker | Portfolio weight | Unrealized P&L | 1Y | 3Y | 5Y |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for holding in holdings:
        lines.append(
            f"| {holding['ticker']} | {pct(holding.get('weight'), signed=False)} | {pct(holding.get('pnl'))} | "
            f"{pct(holding.get('return_1y'))} | {pct(holding.get('return_3y'))} | {pct(holding.get('return_5y'))} |"
        )
    lines += [
        "",
        "## Methodology and limitations",
        "",
        f"- Candidate screen: active large-cap symbols with complete {review_year - 4}–{review_year} annual total-return histories, recent price/volume, ETF exclusions, and U.S.-style ticker filtering; InvestorHub has no exchange metadata, so listing identity is a conservative heuristic rather than verified exchange data.",
        "- Price returns use InvestorHub's annual unadjusted-close rows; total returns use its adjusted-close SymbolYearReturn series, consistent with the holding and sector tables. Missing or partial histories are shown as n/a rather than filled with estimates.",
        "- Portfolio performance is a current-weight, annually rebalanced proxy because InvestorHub has current positions but no historical trade/cash-flow ledger; it is not actual historical portfolio performance. Coverage is shown for every period.",
        "- Benchmark comparisons use SPY, DIA, and BND ETF total-return proxies. The composite is 60% SPY, 30% DIA, and 10% BND, rebalanced annually. Yield uses available current indicated-yield data; missing yields are not treated as zero.",
        "- Sector rotation is evaluated with the ETF benchmarks above and recent public news; correlation is not proof of causation.",
        "- Forward ranges are scenario estimates informed by the supplied returns, fundamentals, analyst targets where available, and news. They are not guaranteed outcomes.",
        "- Tax scenarios use only percentages and illustrative federal LTCG rates of 15%, 20%, and a 23.8% NIIT-inclusive case. InvestorHub lacks lot-level acquisition dates, so short-term/long-term character, state tax, and actual liability cannot be determined.",
        "- Dollar values, share counts, cost-basis amounts, account names, and account identifiers are intentionally omitted from this public page.",
        "",
        "## Sources",
        "",
    ]
    source_items: list[dict[str, str]] = []
    for item in payload["winners"] + payload["sell_review"]:
        source_items.extend(item.get("sources", []))
    source_items.extend(sector_news)
    seen: set[str] = set()
    for item in source_items:
        url = str(item.get("url") or "")
        if not url.startswith(("https://", "http://")) or url in seen:
            continue
        seen.add(url)
        lines.append(f"- [{_clean_text(item.get('title') or url)}]({url})")
    if not seen:
        lines.append("- No external source links were available; see the InvestorHub-derived tables above.")
    return "\n".join(lines).strip() + "\n"


def _account_identifiers(user: dict[str, Any]) -> list[str]:
    name = str(user.get("name") or "").strip()
    email = str(user.get("email") or "").strip()
    identifiers = [name, email.split("@", 1)[0]]
    if name:
        identifiers.extend(re.split(r"[^A-Za-z0-9_-]+", name))
    return [part for part in dict.fromkeys(identifiers) if len(part) > 2]


def _redact_public_identifiers(report: str, user: dict[str, Any]) -> str:
    """Remove account identifiers without damaging unrelated safe links."""
    identifiers = _account_identifiers(user)
    cleaned_lines: list[str] = []
    for line in report.splitlines(keepends=True):
        # A source line with an identifying title or URL is not useful public
        # evidence; drop it rather than leaving a broken or private link.
        if line.lstrip().startswith("- [") and any(
            re.search(rf"\b{re.escape(identifier)}\b", line, re.I)
            for identifier in identifiers
        ):
            continue
        line = EMAIL_RE.sub("[redacted]", line)
        for identifier in identifiers:
            line = re.sub(
                rf"\b{re.escape(identifier)}\b", "[redacted]", line, flags=re.I
            )
        cleaned_lines.append(line)
    return "".join(cleaned_lines)


def _assert_public_safe(report: str, user: dict[str, Any]) -> None:
    """Fail closed before publishing if an identifier or amount slipped through."""
    if EMAIL_RE.search(report):
        raise ValueError("public investment brief contains an email address")
    if CURRENCY_RE.search(report) or re.search(r"\b\d[\d,.]*\s*(?:USD|dollars)\b", report, re.I):
        raise ValueError("public investment brief contains a currency amount")
    if re.search(r"\b\d+(?:\.\d+)?\s+(?:shares|units)\b", report, re.I) or re.search(
        r"\b(?:shares|units)\s*[:=]\s*\d+", report, re.I
    ):
        raise ValueError("public investment brief contains a share/unit count")
    for identifier in _account_identifiers(user):
        if re.search(rf"\b{re.escape(identifier)}\b", report, re.I):
            raise ValueError("public investment brief contains an account holder identifier")
    lowered = report.lower()
    for forbidden in ("password", "portfolioid", "costbasis", "userid", "accountid"):
        if forbidden in lowered:
            raise ValueError(f"public investment brief contains forbidden field: {forbidden}")


def _int_param(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(parsed, maximum))


def _resolve_years(params: dict[str, Any], local_now: datetime) -> tuple[int, int]:
    """Review the current calendar year and forecast the following year."""
    review_year = _int_param(params.get("review_year"), local_now.year, 2000, 2100)
    outlook_year = _int_param(params.get("outlook_year"), review_year + 1, 2000, 2100)
    return review_year, outlook_year


def _bool_param(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ("0", "false", "no", "off")


def run(params: dict[str, Any], job: Any, litellm_client: Any = None) -> dict[str, Any]:
    """Run the annual investment analysis and optionally publish sanitized HTML."""
    client = resolve_litellm_client(litellm_client)
    email = str(params.get("user_email") or DEFAULT_USER_EMAIL).strip()
    publish = _bool_param(params.get("publish"), True)
    max_holdings = _int_param(params.get("max_holdings"), 100, 1, 200)
    news_days = _int_param(params.get("news_days"), 45, 7, 180)
    local_now = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Chicago"))
    review_year, outlook_year = _resolve_years(params, local_now)
    decade = (review_year // 10) * 10

    try:
        if hasattr(job, "add_log"):
            job.add_log(f"Annual investment brief: review_year={review_year}, outlook_year={outlook_year}, publish={publish}")
        user = _lookup_user(client, email)
        if not user:
            return {"error": "InvestorHub user not found", "summary": "InvestorHub user not found"}
        user_id = user.get("id")
        holding_rows = _lookup_holding_rows(client, user_id)

        screen_rows = _screen_candidates(client, review_year)
        screen_tickers = [str(row.get("ticker", "")).upper() for row in screen_rows if row.get("ticker")]
        annual_rows = _annual_returns(client, screen_tickers, review_year - 4, review_year)
        metrics = _return_metrics(annual_rows, review_year)
        decade_rows = _decade_returns(client, screen_tickers, decade)
        decade_map = _decade_map(decade_rows)
        candidates = [
            _candidate_from_row(row, metrics.get(str(row.get("ticker", "")).upper(), {}), decade_map.get(str(row.get("ticker", "")).upper(), {}))
            for row in screen_rows
            if row.get("ticker")
        ]
        candidates = [item for item in candidates if item["return_1y"] is not None]
        candidates.sort(key=lambda item: item["score"], reverse=True)
        # Keep both the composite leaders and the strongest single-year names.
        selected: list[dict[str, Any]] = candidates[:10]
        selected_ids = {item["ticker"] for item in selected}
        for item in sorted(candidates, key=lambda entry: entry["return_1y"] or -999.0, reverse=True):
            if item["ticker"] not in selected_ids and len(selected) < 12:
                selected.append(item)
                selected_ids.add(item["ticker"])
        candidates = selected[:12]

        holding_tickers = {str(row.get("ticker", "")).upper() for row in holding_rows if row.get("ticker")}
        detail_tickers = holding_tickers | set(SECTOR_ETFS) | set(BENCHMARK_TICKERS) | {item["ticker"] for item in candidates}
        detail_annual_rows = _annual_returns(client, detail_tickers, review_year - 4, review_year)
        annual_detail_rows = _annual_return_details(
            client, holding_tickers | set(BENCHMARK_TICKERS), review_year - 4, review_year
        )
        all_metrics = _return_metrics(detail_annual_rows, review_year)
        fundamentals = _fundamentals(client, detail_tickers)
        prices: dict[str, float] = {}
        for row in holding_rows + screen_rows:
            ticker = str(row.get("ticker", "")).upper()
            price = as_float(row.get("lastAdjClose"))
            if ticker and price is not None and price > 0:
                prices[ticker] = price
        missing_prices = {
            ticker
            for ticker in detail_tickers
            if ticker not in prices and as_float(fundamentals.get(ticker, {}).get("lastPrice")) is None
        }
        prices.update(_latest_price_fallback(client, missing_prices))
        all_holdings = _build_holdings(holding_rows, all_metrics, fundamentals, prices)
        holdings = all_holdings[:max_holdings]
        performance = _build_performance(
            all_holdings, annual_detail_rows, fundamentals, review_year,
            adjusted_rows=detail_annual_rows,
        )
        sector_context, sector_metrics = _sector_context(client, review_year, local_now.year)
        sector_news = _attach_news(
            client, candidates, holdings, news_days, outlook_year, local_now.year
        )

        context = {
            "review_year": review_year,
            "outlook_year": outlook_year,
            "methodology": "Large-cap full-history screen; 1Y/3Y/5Y total returns; current-decade context; current-weight portfolio and 60/30/10 benchmark proxy; ETF sector rotation; recent public news.",
            "tax_assumptions": "Percentage-only federal LTCG scenarios: 15%, 20%, and 23.8% NIIT-inclusive. No lot-level holding-period or state-tax data is available.",
            "sector_benchmarks": sector_context,
            "portfolio_performance": performance,
            "candidates": [_public_candidate(item) for item in candidates],
            "holdings": [_public_holding(item) for item in holdings],
            "sector_news": sector_news,
        }
        system_prompt = f"""You are an analytical year-end investment brief writer. Use only the supplied data and linked public news.
Review what happened in {review_year}; use that evidence to identify potential buys and sells for the {outlook_year} forward scenario.
Return ONLY a JSON object with this shape:
{{
  "winners": [{{"ticker":"...", "expected_forward_return_low_pct":0, "expected_forward_return_high_pct":0, "confidence":"low|medium|high", "thesis":"...", "risks":"...", "sources":[{{"title":"...","url":"https://..."}}]}}],
  "sell_review": [{{"ticker":"...", "action":"sell_all|sell_partial|hold|review", "sell_fraction_pct":0, "expected_forward_return_low_pct":0, "expected_forward_return_high_pct":0, "reasons":"...", "reallocation":"...", "sources":[{{"title":"...","url":"https://..."}}]}}],
  "sector_rotation": [{{"sector":"...", "observation":"..."}}],
  "notes": ["..."]
}}
Rules:
- Choose 2 potential buy/research winners from candidates for {outlook_year}, emphasizing persistent multi-year evidence and {review_year} performance rather than one-year momentum alone.
- Return at most 3 sell_review items and 3 sector_rotation items. Keep each thesis, risks, reasons, reallocation, and observation to at most 2 sentences; include at most 2 sources per item and at most 2 notes.
- Give each winner a numeric forward return range in percent for {outlook_year}; low must be <= high. Include risks and clickable public sources.
- Review holdings for potential sells, holds, or further review for {outlook_year} using sell_all, sell_partial (25%, 50%, or 75%), hold, or review. Do not invent a sell candidate if evidence is weak.
- Use sell_all only when the entire expected forward range implies a decline greater than 50%; otherwise use a partial sale or review. For a partial sale, 50% is appropriate when concentration and expected underperformance justify it.
- For every winner and sell/review item, the renderer will add the exact 1Y/3Y/5Y returns and tax scenarios. Do not repeat dollar values, share counts, account names, account types, emails, or cost-basis amounts.
- For partial sales, name a real reallocation from the winner list or say 'a diversified ETF'; never use a placeholder such as BLAH.
- Discuss past-year and possible forward sector rotation using the ETF benchmarks and sector news. Distinguish evidence from speculation.
- Treat portfolio_performance as a current-weight proxy, not actual historical portfolio performance; use the deterministic report table for exact values and never invent missing data.
- Do not claim precise tax liability. The renderer supplies percentage-only tax scenarios.
- If evidence is insufficient, return an empty sell_review list and explain in notes.
"""
        payload = chat_json(
            client,
            MODEL_ALIAS,
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
            ],
            max_tokens=12000,
            temperature=0.2,
        )
        normalized = _normalize_payload(payload, candidates, holdings)
        report = _render_report(
            normalized, candidates, holdings, sector_context, sector_news, review_year, outlook_year,
            performance=performance,
        )
        report = _redact_public_identifiers(report, user)
        _assert_public_safe(report, user)

        artifact_path = ARTIFACT_DIR / f"annual_investment_brief_{outlook_year}.md"
        atomic_write(artifact_path, report, mode=0o600)
        published_path: Optional[str] = None
        published_url: Optional[str] = None
        dated_path: Optional[str] = None
        if publish:
            html_page = render_html(
                f"Year-End Investment Brief — {outlook_year} Outlook",
                report,
                "Percentage-only portfolio weights and tax scenarios; personal identifiers and dollar amounts omitted.",
            )
            _assert_public_safe(html_page, user)
            if len(html_page.encode("utf-8")) > MAX_PUBLIC_BYTES:
                raise ValueError("rendered public brief exceeds size cap")
            dated = PUBLIC_ROOT / "briefs" / f"annual_investment_brief_{outlook_year}.html"
            atomic_write(LATEST_PATH, html_page)
            atomic_write(dated, html_page)
            published_path = str(LATEST_PATH)
            dated_path = str(dated)
            published_url = public_url(LATEST_PATH, PUBLIC_ROOT, PUBLIC_BASE)

        return {
            "summary": f"Annual investment brief generated for {outlook_year}: {len(normalized['winners'])} winners, {len(normalized['sell_review'])} holdings flagged, {len(all_holdings)} holdings reviewed.",
            "report": report,
            "artifact_path": str(artifact_path),
            "published_path": published_path,
            "dated_path": dated_path,
            "published_url": published_url,
            "winners": [item["ticker"] for item in normalized["winners"]],
            "sell_review": [item["ticker"] for item in normalized["sell_review"]],
            "holdings_count": len(all_holdings),
            "displayed_holdings_count": len(holdings),
            "candidate_count": len(candidates),
            "privacy_checked": True,
        }
    except Exception as exc:  # noqa: BLE001 - job boundary must return a dict
        logger.exception("Annual investment brief failed")
        if hasattr(job, "add_log"):
            job.add_log(f"Annual investment brief failed: {exc}")
        return {
            "error": str(exc),
            "summary": f"Annual investment brief failed: {exc}",
            "published_path": None,
            "published_url": None,
            "privacy_checked": False,
        }


if __name__ == "__main__":
    # Standalone smoke invocation; use the runner for scheduled jobs.
    result = run({}, type("Job", (), {"add_log": lambda self, message: print(message)})())
    print(json.dumps(result, indent=2, default=str))
