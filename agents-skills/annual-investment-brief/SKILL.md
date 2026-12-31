---
name: annual-investment-brief
description: Annual year-end investment brief — screens InvestorHub large-cap stocks using 1Y/3Y/5Y and decade total returns, compares sector ETFs and recent news, reviews holdings with percentage-only tax scenarios, and publishes a sanitized public HTML outlook.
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

Public output uses portfolio weights and percentages, not dollar values, share
counts, account identifiers, or cost-basis amounts. Forward returns and tax
impacts are scenarios, not guarantees or tax advice. No trades are executed.
