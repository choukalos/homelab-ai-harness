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
counts, and cost-basis amounts before considering publication complete.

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

Pending host cutover; record the actual job IDs, health response, publish results,
and public HTTP statuses here after the steps above.
