---
name: annual-investment-brief
description: Annual year-end investment brief — screens InvestorHub large-cap stocks, calculates current-weight portfolio and SPY/DIA/BND benchmark returns, compares sector ETFs and recent news, reviews holdings with percentage-only tax scenarios, and publishes a sanitized public HTML outlook.
---

# Annual Investment Brief

Use this wrapper to run the skill-runner job `annual_investment_brief` for the
year-end market and holdings review. Call `mcp_skills.run_skill` with
`name: annual_investment_brief`; optional params are `user_email`, `publish`,
`max_holdings`, `news_days`, `review_year`, and `outlook_year`.

The scheduled job runs at 09:00 CT on December 31. By default it reviews the
current calendar year and produces a forecast for the following year. For
example, the 2026-12-31 run reviews 2026 and forecasts 2027; the 2027-12-31
run reviews 2027 and forecasts 2028. `publish: true` auto-publishes the latest
and dated pages under `/files/briefs/`.

The report includes review-year portfolio price and total returns, 3Y/5Y total
returns, S&P 500 and 60% SPY / 30% DIA / 10% BND composite comparisons, and a
current indicated-yield comparison. Portfolio performance is a current-weight,
annually rebalanced proxy because InvestorHub has current positions but no
historical trade/cash-flow ledger. Incomplete holding histories are excluded
with coverage shown; missing yields are not treated as zero. SPY, DIA, and BND
are explicitly labeled ETF proxies.

Public output uses portfolio weights and percentages, not dollar values, share
counts, account identifiers, or cost-basis amounts. Forward returns and tax
impacts are scenarios, not guarantees or tax advice. No trades are executed.
