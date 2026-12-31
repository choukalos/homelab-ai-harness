#!/usr/bin/env python3
"""Standalone tests for the annual investment and resolutions brief skills."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
sys.path.insert(0, str(SKILLS))
sys.path.insert(0, str(ROOT))

from annual_brief_common import chat_json, compound_return, md_to_html, run_sql  # noqa: E402
from runner.scheduler import CronExpression  # noqa: E402


def load_skill(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


investment = load_skill("annual_investment_brief_under_test", SKILLS / "annual_investment_brief" / "skill.py")
resolutions = load_skill("new_year_resolutions_brief_under_test", SKILLS / "new_year_resolutions_brief" / "skill.py")


class AnnualBriefTests(unittest.TestCase):
    def test_compound_return_requires_every_full_year(self):
        rows = [
            {"year": 2023, "totalReturn": 0.10, "hasFullData": 1},
            {"year": 2024, "totalReturn": 0.20, "hasFullData": 1},
            {"year": 2025, "totalReturn": 0.30, "hasFullData": 1},
        ]
        self.assertAlmostEqual(compound_return(rows, [2023, 2024, 2025]), 1.1 * 1.2 * 1.3 - 1)
        rows[1]["hasFullData"] = 0
        self.assertIsNone(compound_return(rows, [2023, 2024, 2025]))

    def test_portfolio_performance_weights_returns_and_composite(self):
        holdings = [{"ticker": "AAA", "weight": 0.6}, {"ticker": "BBB", "weight": 0.4}]
        rows = []
        for ticker, price, total in (("AAA", 0.10, 0.12), ("BBB", 0.20, 0.22), ("SPY", 0.09, 0.10), ("DIA", 0.19, 0.20), ("BND", 0.04, 0.05)):
            for year in range(2022, 2027):
                rows.append({"ticker": ticker, "year": year, "priceReturn": price, "totalReturn": total, "hasFullData": 1})
        fundamentals = {
            "AAA": {"dividendYield": 0.01},
            "BBB": {"dividendYield": 0.03},
            "SPY": {"dividendYield": 0.02},
        }
        adjusted_rows = [dict(row) for row in rows]
        annual_rows = [dict(row, totalReturn=0.99) for row in rows]
        performance = investment._build_performance(
            holdings, annual_rows, fundamentals, 2026, adjusted_rows=adjusted_rows
        )
        self.assertAlmostEqual(performance["portfolio"]["price_1y"]["return"], 0.14)
        self.assertAlmostEqual(performance["portfolio"]["total_1y"]["return"], 0.16)
        self.assertAlmostEqual(performance["portfolio"]["total_3y"]["return"], 1.16 ** 3 - 1)
        self.assertAlmostEqual(performance["portfolio"]["total_5y"]["return"], 1.16 ** 5 - 1)
        self.assertAlmostEqual(performance["benchmarks"]["SPY"]["1y"], 0.10)
        self.assertAlmostEqual(performance["composite"]["1y"], 0.125)
        self.assertAlmostEqual(performance["composite"]["3y"], 1.125 ** 3 - 1)
        self.assertAlmostEqual(performance["yield"]["portfolio"], 0.018)
        self.assertAlmostEqual(performance["yield"]["coverage"], 1.0)
        self.assertAlmostEqual(performance["yield"]["spread"], -0.002)

    def test_portfolio_performance_reports_incomplete_coverage_and_missing_yields(self):
        holdings = [{"ticker": "AAA", "weight": 0.8}, {"ticker": "BBB", "weight": 0.2}]
        rows = []
        for year in range(2022, 2027):
            rows.append({"ticker": "AAA", "year": year, "priceReturn": 0.09, "totalReturn": 0.10, "hasFullData": 1})
        rows.append({"ticker": "BBB", "year": 2026, "priceReturn": 0.40, "totalReturn": 0.50, "hasFullData": 1})
        for ticker, total in (("SPY", 0.10), ("DIA", 0.20)):
            for year in range(2022, 2027):
                rows.append({"ticker": ticker, "year": year, "priceReturn": total - 0.01, "totalReturn": total, "hasFullData": 1})
        performance = investment._build_performance(
            holdings,
            rows,
            {"AAA": {"dividendYield": 0.01}, "BBB": {"dividendYield": None}, "SPY": {"dividendYield": 0.02}},
            2026,
        )
        self.assertAlmostEqual(performance["portfolio"]["total_1y"]["return"], 0.18)
        self.assertEqual(performance["portfolio"]["total_1y"]["coverage"], 1.0)
        self.assertAlmostEqual(performance["portfolio"]["total_3y"]["return"], 1.10 ** 3 - 1)
        self.assertAlmostEqual(performance["portfolio"]["total_3y"]["coverage"], 0.8)
        self.assertEqual(performance["portfolio"]["total_3y"]["holdings"], 1)
        self.assertAlmostEqual(performance["yield"]["portfolio"], 0.01)
        self.assertAlmostEqual(performance["yield"]["coverage"], 0.8)
        self.assertIsNone(performance["composite"]["1y"])
        self.assertIsNone(performance["composite"]["3y"])

    def test_tax_scenarios_are_percentage_based(self):
        full = investment._tax_impact(50.0, 1.0)
        self.assertTrue(full["available"])
        self.assertAlmostEqual(full["position_low_pct"], 5.0)
        self.assertAlmostEqual(full["position_mid_pct"], 6.6666666667)
        self.assertAlmostEqual(full["position_high_pct"], 7.9333333333)
        partial = investment._tax_impact(50.0, 0.5)
        self.assertAlmostEqual(partial["position_low_pct"], 2.5)
        self.assertAlmostEqual(partial["position_mid_pct"], 3.3333333333)
        self.assertAlmostEqual(partial["position_high_pct"], 3.9666666667)
        self.assertFalse(investment._tax_impact(-10.0, 1.0)["available"])

    def test_sale_rules_enforce_partial_and_full_sale_thresholds(self):
        holding = {
            "ticker": "TT",
            "name": "Trane",
            "annualized_5y": 0.10,
            "news": [],
            "tax_scenarios": {},
        }
        payload = {
            "winners": [],
            "sell_review": [
                {
                    "ticker": "TT",
                    "action": "sell_partial",
                    "sell_fraction_pct": 50,
                    "expected_forward_return_low_pct": -60,
                    "expected_forward_return_high_pct": -55,
                    "reasons": "severe downside",
                },
                {
                    "ticker": "TT",
                    "action": "sell_all",
                    "expected_forward_return_low_pct": -20,
                    "expected_forward_return_high_pct": 0,
                    "reasons": "moderate underperformance",
                },
                {
                    "ticker": "TT",
                    "action": "sell_all",
                    "expected_forward_return_low_pct": -50,
                    "expected_forward_return_high_pct": -45,
                    "reasons": "boundary case",
                },
            ],
        }
        normalized = investment._normalize_payload(payload, [], [holding])
        self.assertEqual(normalized["sell_review"][0]["action"], "sell_all")
        self.assertEqual(normalized["sell_review"][0]["sell_fraction_pct"], 100)
        self.assertEqual(normalized["sell_review"][1]["action"], "sell_partial")
        self.assertEqual(normalized["sell_review"][1]["sell_fraction_pct"], 50)
        self.assertEqual(normalized["sell_review"][2]["action"], "sell_partial")
        self.assertEqual(normalized["sell_review"][2]["sell_fraction_pct"], 50)

    def test_wide_downside_range_does_not_trigger_full_sale(self):
        holding = {"ticker": "TT", "name": "Trane", "annualized_5y": 0.1, "news": [], "tax_scenarios": {}}
        payload = {"winners": [], "sell_review": [{"ticker": "TT", "action": "sell_all", "expected_forward_return_low_pct": -60, "expected_forward_return_high_pct": 10, "reasons": "wide range"}]}
        normalized = investment._normalize_payload(payload, [], [holding])
        self.assertEqual(normalized["sell_review"][0]["action"], "sell_partial")
        self.assertEqual(normalized["sell_review"][0]["sell_fraction_pct"], 50)

    def test_hold_and_review_do_not_render_zero_fraction_tax_scenarios(self):
        holding = {"tax_scenarios": {"actual": {"available": True, "gain_pct": 50}, "illustrative_50pct_gain": {"available": True}}}
        self.assertIn("No sale", investment._tax_markdown(holding, 0.0))

    def test_investment_public_safety_rejects_identifiers_and_currency(self):
        investment._assert_public_safe("AAPL weight 10%; return +5%", {"name": "Chuck"})
        with self.assertRaises(ValueError):
            investment._assert_public_safe("contact chuck@example.com", {"name": "Chuck"})
        with self.assertRaises(ValueError):
            investment._assert_public_safe("position is worth $50", {"name": "Chuck"})
        with self.assertRaises(ValueError):
            investment._assert_public_safe("Chuck's portfolio", {"name": "Chuck"})
        with self.assertRaises(ValueError):
            investment._assert_public_safe("choukalos portfolio", {"name": "Chuck", "email": "choukalos@yahoo.com"})
        with self.assertRaises(ValueError):
            investment._assert_public_safe("10 shares", {"name": "Chuck"})

    def test_public_identifier_redaction_preserves_unrelated_safe_links(self):
        user = {"name": "Chuck", "email": "choukalos@yahoo.com"}
        report = (
            "Chuck's portfolio\n"
            "- [Safe source](https://example.com/news)\n"
            "- [Private source](https://choukalos.com/private)\n"
            "Contact choukalos@yahoo.com\n"
        )
        cleaned = investment._redact_public_identifiers(report, user)
        self.assertNotIn("Chuck", cleaned)
        self.assertNotIn("choukalos", cleaned.lower())
        self.assertIn("https://example.com/news", cleaned)
        investment._assert_public_safe(cleaned, user)

    def test_sql_errors_are_not_treated_as_empty_datasets(self):
        class ErrorClient:
            def mcp_call(self, *args, **kwargs):
                return {"isError": True, "content": [{"type": "text", "text": "database unavailable"}]}

        with self.assertRaises(RuntimeError):
            run_sql(ErrorClient(), "investorhub", "SELECT 1")

    def test_markdown_renderer_escapes_html_and_keeps_safe_links(self):
        rendered = md_to_html("# Hello\n\n<script>alert(1)</script> [source](https://example.com)")
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)
        self.assertIn('href="https://example.com"', rendered)

    def test_resolution_memory_context_uses_fixed_theme_labels_only(self):
        themes = resolutions._memory_themes("Chuck gave unclear directions; guitar practice and screen time; medical details")
        self.assertIn("guitar and music", themes)
        self.assertIn("communication clarity and missing context", themes)
        self.assertIn("unstructured screen time", themes)
        self.assertTrue(all("Chuck" not in theme and "medical" not in theme for theme in themes))

    def test_resolution_refuses_unconfigured_or_service_users(self):
        with patch.dict(os.environ, {"MEMORY_USER_KEYS": ""}):
            user, error = resolutions._resolve_user({"user": "chuck"}, FakeJob())
            self.assertIsNone(user)
            self.assertIn("unconfigured", error)
        with patch.dict(os.environ, {"MEMORY_USER_KEYS": "chuck=test"}):
            user, error = resolutions._resolve_user({}, FakeJob(user_id="service"))
            self.assertIsNone(user)
            self.assertIn("service", error)

    def test_resolution_privacy_check_allows_sanitized_fallback(self):
        report = resolutions._render_report(
            resolutions._fallback_payload(),
            2027,
            {"available": True, "snippets": [], "profile_bullets": [], "household_available": False},
        )
        self.assertIsNone(resolutions._pii_reason(report), resolutions._pii_reason(report))
        self.assertIsNotNone(resolutions._pii_reason("Email chuck@example.com"))
        self.assertIsNotNone(resolutions._pii_reason("Chuck should try guitar"))
        self.assertIsNotNone(resolutions._pii_reason("Medical details"))
        self.assertIsNone(resolutions._pii_reason("Try guitar and family time"))

    def test_december_31_cron_times(self):
        investment_cron = CronExpression("0 9 31 12 *")
        resolutions_cron = CronExpression("30 9 31 12 *")
        self.assertTrue(investment_cron.matches_datetime(datetime(2026, 12, 31, 9, 0)))
        self.assertTrue(investment_cron.matches_datetime(datetime(2027, 12, 31, 9, 0)))
        self.assertFalse(investment_cron.matches_datetime(datetime(2026, 12, 31, 9, 30)))
        self.assertTrue(resolutions_cron.matches_datetime(datetime(2026, 12, 31, 9, 30)))
        self.assertFalse(investment_cron.matches_datetime(datetime(2026, 12, 30, 9, 0)))

    def test_year_defaults_review_current_year_and_outlook_next_year(self):
        now = datetime(2026, 12, 31, 9, 0)
        self.assertEqual(investment._resolve_years({}, now), (2026, 2027))
        self.assertEqual(investment._resolve_years({}, datetime(2027, 12, 31, 9, 0)), (2027, 2028))
        self.assertEqual(investment._resolve_years({"review_year": 2025}, now), (2025, 2026))

    def test_schedule_entries_are_present_and_enabled(self):
        schedule = json.loads((ROOT / "scheduler" / "schedules.json").read_text())
        entries = {entry["id"]: entry for entry in schedule["schedules"]}
        self.assertEqual(entries["annual-year-end-investment-brief"]["cron"], "0 9 31 12 *")
        self.assertEqual(entries["annual-new-year-resolutions-brief"]["cron"], "30 9 31 12 *")
        self.assertTrue(entries["annual-year-end-investment-brief"]["enabled"])
        self.assertTrue(entries["annual-new-year-resolutions-brief"]["enabled"])


class AnnualBriefCommonTests(unittest.TestCase):
    @staticmethod
    def _response(content, finish_reason="stop"):
        return {"choices": [{"message": {"content": content}, "finish_reason": finish_reason}]}

    def test_chat_json_retries_malformed_response_with_larger_budget(self):
        client = Mock()
        client.chat_completion.side_effect = [
            self._response('{"winners": ['),
            self._response('{"winners": []}'),
        ]
        result = chat_json(client, "test-model", [], max_tokens=100)
        self.assertEqual(result, {"winners": []})
        self.assertEqual(client.chat_completion.call_count, 2)
        retry_kwargs = client.chat_completion.call_args_list[1].kwargs
        self.assertEqual(retry_kwargs["max_tokens"], 200)
        self.assertNotIn("response_format", retry_kwargs)

    def test_chat_json_rejects_response_that_is_still_truncated(self):
        client = Mock()
        client.chat_completion.side_effect = [
            self._response('{"winners": [', "length"),
            self._response('{"winners": [', "length"),
        ]
        with self.assertRaisesRegex(RuntimeError, "truncated after retry"):
            chat_json(client, "test-model", [], max_tokens=100)
        self.assertEqual(client.chat_completion.call_count, 2)


class FakeJob:
    def __init__(self, user_id="chuck"):
        self.user_id = user_id
        self.logs = []

    def add_log(self, message):
        self.logs.append(message)


class FakeInvestmentClient:
    def __init__(self):
        self.tickers = ["AAA", "BBB", "CCC", "TT", "SPY", "DIA", "BND", "XLK"]

    def mcp_call(self, tool_name, arguments, server_id=None, **kwargs):
        if tool_name == "search_news":
            return {"result": [{"title": "Public market news", "url": "https://example.com/news", "snippet": "Public snippet", "source": "test", "date": "2026-01-01"}]}
        if tool_name != "run_query":
            return {}
        sql = arguments["sql"]
        if ".User WHERE email" in sql:
            return {"rows": [{"id": 3, "name": "Chuck"}]}
        if ".Position p" in sql:
            return {"rows": [{"ticker": "TT", "name": "Trane", "sector": "Industrials", "industry": "Machinery", "lastAdjClose": 150, "lastPriceDate": "2025-12-31", "taxType": "TAXABLE_BROKERAGE", "shares": 10, "avg_cost": 100}]}
        if "SymbolDecadeReturn" in sql:
            return {"rows": [{"ticker": ticker, "totalReturn": 0.5, "yearsInPeriod": 5, "hasFullData": 1} for ticker in ["AAA", "BBB", "CCC"]]}
        if "SymbolFundamentals" in sql:
            return {"rows": [{"ticker": ticker, "lastPrice": 100, "marketCap": 2000000000, "analystTargetMeanPrice": 120, "earningsGrowth": 0.2, "avgAnnualTotalReturn": 0.15, "beta": 1.1, "forwardPeRatio": 20, "profitMargin": 0.2, "operatingMargin": 0.25, "dividendYield": 0.01} for ticker in self.tickers]}
        if "SymbolAnnualReturn" in sql:
            rows = []
            for ticker in self.tickers:
                total = {"SPY": 0.10, "DIA": 0.20, "BND": 0.05}.get(ticker, 0.10)
                for year in range(2021, 2026):
                    rows.append({"ticker": ticker, "year": year, "priceReturn": total - 0.01, "totalReturn": total, "hasFullData": 1})
            return {"rows": rows}
        if "SymbolYearReturn" in sql and "review_return" in sql:
            rows = []
            for ticker in ["AAA", "BBB", "CCC"]:
                rows.append({"ticker": ticker, "name": ticker + " Corp", "sector": "Technology", "industry": "Software", "lastAdjClose": 100, "lastPriceDate": "2025-12-31", "marketCap": 2000000000, "analystTargetMeanPrice": 120, "earningsGrowth": 0.2, "avgAnnualTotalReturn": 0.15, "beta": 1.1, "forwardPeRatio": 20, "profitMargin": 0.2, "operatingMargin": 0.25, "dividendYield": 0.01, "review_return": 0.5, "log_3y": 1.0, "log_5y": 1.5, "full_1y": 1, "full_3y": 3, "full_5y": 5})
            return {"rows": rows}
        if "SymbolYearReturn" in sql:
            rows = []
            for ticker in self.tickers:
                total = {"SPY": 0.10, "DIA": 0.20, "BND": 0.05}.get(ticker, 0.10)
                for year in range(2021, 2026):
                    rows.append({"ticker": ticker, "year": year, "totalReturn": total, "hasFullData": 1})
            return {"rows": rows}
        return {"rows": []}

    def chat_completion(self, model, messages, **kwargs):
        payload = {
            "winners": [
                {"ticker": "AAA", "expected_forward_return_low_pct": 5, "expected_forward_return_high_pct": 15, "confidence": "medium", "thesis": "Chuck's persistent technology leader.", "risks": "Valuation risk.", "sources": [{"title": "Public market news", "url": "https://example.com/news"}]},
                {"ticker": "BBB", "expected_forward_return_low_pct": 2, "expected_forward_return_high_pct": 12, "confidence": "medium", "thesis": "Multi-year momentum with fundamental support.", "risks": "Sector rotation risk.", "sources": [{"title": "Public market news", "url": "https://example.com/news"}]},
            ],
            "sell_review": [{"ticker": "TT", "action": "sell_partial", "sell_fraction_pct": 50, "expected_forward_return_low_pct": -10, "expected_forward_return_high_pct": 5, "reasons": "Concentration and sector weakness.", "reallocation": "AAA", "sources": [{"title": "Public market news", "url": "https://example.com/news"}]}],
            "sector_rotation": [{"sector": "Technology", "observation": "Technology leads the benchmark table."}],
            "notes": ["Scenario analysis only."],
        }
        return {"choices": [{"message": {"content": json.dumps(payload)}}]}


class FakeResolutionClient:
    def __init__(self, payload=None):
        self.payload = payload or {
            "new_habits": [
                {"title": "Weekly guitar practice", "why": "A small creative ritual.", "how_to_start": "Schedule 20 minutes.", "first_step": "Pick a song."},
                {"title": "Monthly gaming night", "why": "A social hobby.", "how_to_start": "Choose a simple scenario.", "first_step": "Set a date."},
            ],
            "habits_to_stop": [{"title": "Unstructured screen time", "why_stop": "It can crowd out other activities.", "how_to_stop": "Use a timer.", "pattern_evidence": "General experiment."}],
            "notes": [],
        }

    def chat_completion(self, model, messages, **kwargs):
        return {"choices": [{"message": {"content": json.dumps(self.payload)}}]}


class AnnualBriefEndToEndTests(unittest.TestCase):
    def test_investment_mocked_run_publishes_percentage_only_brief(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            investment.ARTIFACT_DIR = root / "artifacts"
            investment.PUBLIC_ROOT = root / "public"
            investment.LATEST_PATH = investment.PUBLIC_ROOT / "briefs" / "annual_investment_brief.html"
            investment.PUBLIC_BASE = "https://example.com/files"
            result = investment.run({"review_year": 2025, "outlook_year": 2026, "publish": True, "max_holdings": 10}, FakeJob(), FakeInvestmentClient())
            self.assertNotIn("error", result, result)
            self.assertTrue(Path(result["published_path"]).exists())
            self.assertTrue(Path(result["dated_path"]).exists())
            self.assertIn("Sell 50%", result["report"])
            self.assertIn("Current-decade total return", result["report"])
            self.assertIn("Portfolio performance and benchmarks", result["report"])
            self.assertIn("60% SPY / 30% DIA / 10% BND composite", result["report"])
            self.assertIn("+12.5%", result["report"])
            self.assertIn("2.5%, 3.3%, and 4.0%", result["report"])
            self.assertNotIn("Chuck", result["report"])
            self.assertNotIn("$", result["report"])

    def test_resolutions_mocked_run_publishes_and_privacy_failure_does_not_publish(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            resolutions.ARTIFACT_DIR = root / "artifacts"
            resolutions.PUBLIC_ROOT = root / "public"
            resolutions.LATEST_PATH = resolutions.PUBLIC_ROOT / "briefs" / "new_year_resolutions_brief.html"
            resolutions.PUBLIC_BASE = "https://example.com/files"
            memory = {"available": True, "snippets": [{"text": "guitar and music", "source": "chat"}], "profile_bullets": [], "household_available": False, "communication_snippets": []}
            with patch.dict(os.environ, {"MEMORY_USER_KEYS": "chuck=test"}), patch.object(resolutions, "_collect_memory", return_value=memory):
                result = resolutions.run({"user": "chuck", "outlook_year": 2027, "publish": True}, FakeJob(), FakeResolutionClient())
                self.assertNotIn("error", result, result)
                self.assertTrue(Path(result["published_path"]).exists())
                self.assertNotIn("chuck", result["report"].lower())
                # A identifying term in the model output must block publication.
                bad = FakeResolutionClient({"new_habits": [{"title": "Chuck guitar", "why": "x", "how_to_start": "x", "first_step": "x"}], "habits_to_stop": [], "notes": []})
                failed = resolutions.run({"user": "chuck", "outlook_year": 2028, "publish": True}, FakeJob(), bad)
                self.assertIn("error", failed)
                self.assertIsNone(failed["published_path"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
