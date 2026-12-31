# Annual investment brief — 2027 cutover runbook

## Scope and rollback

This change updates the annual investment brief to review the calendar year in
which it runs and forecast the following year. The production change is limited
to the `skill-runner` image/container; LiteLLM, MCP servers, Caddy, and the rest
of the Docker stack are not changed. The public brief is a file in the existing
`/home/chuck/data/media/public` drop zone, so no Hugo build is required.

Rollback is to restore the previous `skill-runner:local` image/container and the
previous annual-brief skill files from git. Public output remains subject to the
skill's fail-closed privacy check; no trades are executed.

## Pre-deploy checks

Run from `/home/chuck/homelab` on the task branch after the intended files are
committed:

```bash
python3 tests/test_annual_briefs.py
python3 tests/test_skills_yaml.py
python3 -m py_compile skills/annual_investment_brief/skill.py skills/annual_brief_common.py
python3 agents-skills/security-review/tools/pre_push_security_check.py
```

The regression suite covers both year boundaries explicitly: a 2026-12-31 run
uses 2026/2027, and a 2027-12-31 run uses 2027/2028. The schedule is enabled as
`0 9 31 12 *` with timezone `America/Chicago` in `scheduler/schedules.json`.

## Manual host cutover step 1 — targeted rebuild and recreate

Check that no annual-investment job is still running, then rebuild only the
runner image and recreate only its container:

```bash
cd /home/chuck/homelab
docker build -t skill-runner:local skills/runner
docker compose --env-file .env -f compose/compose.skill-runner.yml \
  up -d --force-recreate --remove-orphans skill-runner
curl -fsS http://192.168.4.54:8091/health
```

Do not run `homelab.sh restart`, a whole-stack `down`, or any LiteLLM apply in
this cutover. The bind-mounted skill files and the rebuilt runner core must both
be current; verify the container has the expected source before launching jobs.

## Manual host cutover step 2 — no-publish verification

Launch the skill through the runner with publishing disabled. Use Chuck's key
from `.env` without printing it:

```bash
cd /home/chuck/homelab
set -a; source .env; set +a
curl -fsS -X POST http://192.168.4.54:8091/skills/annual_investment_brief \
  -H "X-API-Key: ${LITELLM_KEY_CHUCK}" \
  -H 'Content-Type: application/json' \
  -d '{"params":{"publish":false},"requester":"chuck","channel":"manual"}'
```

Poll `/api/jobs/<job_id>` until the job reaches `completed` or `failed`. Require
`status=completed`, `artifact_path` under `annual_briefs/`, and no public
`published_path`. Confirm the job log says `review_year=2026, outlook_year=2027`
for the current 2026-12-31 cutover. Do not proceed to public publication if the
job fails or the privacy check does not pass.

## Manual host cutover step 3 — authorized publish and live verification

After the no-publish run passes, launch the same skill with `publish:true`.
Verify both public URLs return HTTP 200 and that the dated page names the 2027
outlook. Check the public HTML for account identifiers, dollar amounts, share
counts, and cost-basis amounts before considering publication complete. The
runner job response does not currently map `published_path`, `dated_path`, or
`published_url`; verify the files and URLs directly rather than treating null
response fields as a publication failure.

## Schedule acceptance check for 2027

The following deterministic check proves the cron and year defaults agree for
the requested future year (run from the repo root with `skills/` on `PYTHONPATH`):

```bash
PYTHONPATH=skills python3 - <<'PY'
from datetime import datetime
from runner.scheduler import CronExpression
from annual_investment_brief.skill import _resolve_years

cron = CronExpression("0 9 31 12 *")
local_run = datetime(2027, 12, 31, 9, 0)
assert cron.matches_datetime(local_run)
assert _resolve_years({}, local_run) == (2027, 2028)
print(local_run.isoformat(), "review=2027 outlook=2028")
PY
```

## Cutover verification record

Verified 2026-12-31 by the pi host session:

- Targeted `skill-runner:local` rebuild and forced recreate completed. `/health`
  returned `{"status":"ok","port":8091,...}` after the startup window. No
  LiteLLM, MCP, Caddy, or whole-stack operation was performed.
- No-publish job `3f7de2ee1397` completed. Its log recorded
  `review_year=2026, outlook_year=2027, publish=False`; the artifact was
  `/home/chuck/data/media/annual_briefs/annual_investment_brief_2027.md` and
  the artifact year/sanitization checks passed.
- Publish job `ff164d928f27` completed. Its log recorded
  `review_year=2026, outlook_year=2027, publish=True`. Both
  `https://choukalos.com/files/briefs/annual_investment_brief.html` and
  `https://choukalos.com/files/briefs/annual_investment_brief_2027.html`
  returned HTTP 200. Live HTML matched the published source after removing
  Cloudflare's injected script; the brief content had no dollar amounts,
  emails, or account-name matches.
- The scheduler API after deploy showed the job enabled with cron
  `0 9 31 12 *`, timezone `America/Chicago`, and
  `next_run_at=2027-12-31T09:00:00-06:00`. The deterministic check confirmed
  `_resolve_years({}, datetime(2027, 12, 31, 9, 0)) == (2027, 2028)`.
- Post-deploy watch: 10 one-minute health checks all returned `status=ok`;
  the new-log error scan was clean.

## Portfolio and benchmark extension — 2026-12-31

### Calculation contract

The brief now includes review-year portfolio price and total returns, 3Y/5Y
cumulative total returns, SPY 1Y/3Y/5Y total-return comparisons, a current
indicated-yield comparison, and a 60% SPY / 30% DIA / 10% BND composite.
Benchmark component returns and the composite are shown separately from the
portfolio comparison table.

InvestorHub contains current positions but no historical transaction or
holdings ledger. Portfolio figures are therefore a **current-weight, annually
rebalanced proxy**, not actual historical portfolio performance. A holding
without complete annual rows for a requested period is excluded rather than
assigned a zero return; the report shows the covered share of current priced
portfolio value. Yield is weighted over available current indicated-yield data,
with coverage shown and missing yields never silently treated as zero.

SPY, DIA, and BND are explicit ETF proxies for the S&P 500, Dow, and total bond
market. The composite is rebalanced at each year boundary and requires all
three component returns for every year; otherwise the affected composite value
is `n/a`.

### Invest Hub data population

The authorized manual Invest Hub scan ran `npm run scrape:indexes` in the
`invest-hub-server` container. It refreshed the S&P 500, Nasdaq-100, Dow, and
FTSE constituent CSVs. Targeted backfills then added DIA, the XL sector ETFs,
and TLT using Invest Hub's Prisma/Yahoo history and annual-return services.
SPY and BND already had history; BND is the total-bond-market proxy. No
full-active-symbol update, LiteLLM restart, or wider stack recreate was run.

### Verification commands

Run from the repository root:

```bash
python3 tests/test_annual_briefs.py
python3 tests/test_skills_yaml.py
python3 -m py_compile skills/annual_investment_brief/skill.py skills/annual_brief_common.py
python3 agents-skills/security-review/tools/pre_push_security_check.py
```

Deploy only `skill-runner`, run a no-publish verification, inspect the report's
portfolio/benchmark tables and coverage, then publish and verify both public
URLs and sanitization. Append the actual job IDs and results here after the
cutover; do not rewrite the earlier cutover record.

### Extension cutover verification record — 2026-12-31

- Resumed the interrupted extension from the prior pi transcript. The targeted
  Invest Hub benchmark backfill finished with `status=0` and `0 failure(s)`;
  DIA, the XL sector ETFs, and TLT have stored price and annual-return data.
  No full-active-symbol update or wider stack recreate was run.
- Rebuilt and recreated only `skill-runner` with `skill-runner:local` (container
  started `2026-12-31T18:35:34Z`). No LiteLLM, MCP, Caddy, or whole-stack
  operation was performed.
- No-publish jobs `734a7d3e28bb` and final verification job `262e8a908e50`
  completed. Publish job `83dd2f8ab204` completed with the 2026 review / 2027
  outlook artifact at
  `/home/chuck/data/media/annual_briefs/annual_investment_brief_2027.md`.
- The artifact and published HTML were checked for portfolio price and total
  returns, 1Y/3Y/5Y SPY comparisons, the 60% SPY / 30% DIA / 10% BND composite,
  yield, and coverage. The published run reported 100% 1Y return-proxy
  coverage, 99.2% 3Y/5Y coverage, and 92.9% available-yield coverage. Checks
  found no dollar amounts, email addresses, owner name, share counts, or
  cost-basis amounts.
- Both `https://choukalos.com/files/briefs/annual_investment_brief.html` and
  `https://choukalos.com/files/briefs/annual_investment_brief_2027.html`
  returned HTTP 200.
- `python3 tests/test_annual_briefs.py`: 21 tests passed.
  `python3 tests/test_skills_yaml.py`: 7 tests passed. Python compilation and
  `git diff --check` passed. The working-tree pre-push security scanner
  returned `status=ok` with no findings; the secret-leak rule guard was clean.
- The scheduler API shows the annual job enabled with cron `0 9 31 12 *`,
  timezone `America/Chicago`, and `next_run_at=2027-12-31T09:00:00-06:00`.
  The deterministic check printed `2027-12-31T09:00:00 review=2027 outlook=2028`.
- Post-deploy watch: 10 one-minute health checks all returned `status=ok`.
  The runner log scan showed all three extension jobs completed successfully,
  with no `ERROR` or `Traceback` lines. Container privacy assertions passed for
  the artifact and both HTML files; latest and dated HTML are byte-identical,
  and 11 deterministic report rows/lines matched between Markdown and HTML.
