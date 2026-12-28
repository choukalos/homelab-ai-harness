# AI landscape / local-AI brief — manual Thor cutover

## Scope and execution boundary

This runbook is for **Chuck or a Pi session with explicit Thor host access**.
The kanban executor sandbox has no Docker socket, Thor filesystem, Caddy
access, or authority to change the live scheduler. It ships this runbook and
does not perform any of the steps below. Every host action is a **manual
cutover step N**; QA must record host-level acceptance checks as
`could-not-verify` until those steps are actually executed.

The pipeline uses the existing `/files/` static route. **No Caddy reload, new
public endpoint, Thor reboot, or whole-Docker-stack shutdown is required or
authorized.** Publishing is atomic at the file level. A skill-runner rebuild
is not needed when the existing `../skills:/app/skills:ro` bind mount exposes
the new directory; if verification shows it does not, a targeted
`skill-runner` rebuild/recreate requires Chuck's explicit approval and must be
limited to that service. Do not restart LiteLLM, Caddy, Filebridge, Matrix, or
any other service as part of this cutover. Avoid the 04:00 CT dreamer window
for any explicitly approved runner operation.

The tracked scheduler entry is deliberately `enabled: false`. Enabling it is
the final cutover gate, not part of the executor task. Once enabled, each
scheduled run auto-publishes only after schema, provenance, sanitization,
render, and QA checks pass; there is no separate per-run human approval gate.
Raw captures and runtime snapshot history remain private.

## Pre-cutover record

Before starting, record the current public files (if any), the current
scheduler definition, and the approved harness commit. Keep backups outside
the public drop zone:

```bash
cd /home/chuck/homelab
git rev-parse --show-toplevel
git status --short
backup="/home/chuck/data/media/ai_landscape_local_ai/cutover-backup-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$backup"
# Copy an existing public brief, if present, without following symlinks.
if [ -d /home/chuck/data/media/public/briefs/ai-landscape-local-ai ]; then
  cp -a /home/chuck/data/media/public/briefs/ai-landscape-local-ai "$backup/public-brief"
fi
cp -a scheduler/schedules.json "$backup/schedules.json"
printf 'backup=%s\n' "$backup"
```

## Manual cutover steps

### Manual cutover step 1 — deploy the approved repository revision

Use the project's normal reviewed deploy gate to make the approved `task/54`
revision available at `/home/chuck/homelab` on Thor. Do not merge or push
`main` from the executor or outside that gate. Confirm the expected files are
present and the worktree is clean before continuing:

```bash
cd /home/chuck/homelab
test -f skills/ai_landscape_local_ai/skill.py
test -f skills/ai_landscape_local_ai/skill.yml
test -f agents-skills/ai-landscape-local-ai-brief/SKILL.md
test -f scheduler/schedules.json
test -f docs/operations/ai-landscape-local-ai-cutover.md
git status --short
```

### Manual cutover step 2 — create private and public directories

The runner runs as UID/GID 1000 (`chuck`). Create the private evidence root
and the public drop zone with explicit ownership and modes. Do not make the
private root public or place raw captures below the public root:

```bash
install -d -m 0750 -o chuck -g chuck \
  /home/chuck/data/media/ai_landscape_local_ai \
  /home/chuck/data/media/ai_landscape_local_ai/raw \
  /home/chuck/data/media/ai_landscape_local_ai/snapshots
install -d -m 0755 -o chuck -g chuck \
  /home/chuck/data/media/public/briefs/ai-landscape-local-ai
namei -l /home/chuck/data/media/ai_landscape_local_ai
namei -l /home/chuck/data/media/public/briefs/ai-landscape-local-ai
```

The private root may be group-readable for administration, but it must not be
inside `/home/chuck/data/media/public`. If either path is a symlink or has
unexpected ownership, stop and resolve it manually rather than chmod-ing an
unknown tree.

### Manual cutover step 3 — run deterministic host checks and a private dry-run

On Thor, with the repository's normal Python dependencies available, run:

```bash
cd /home/chuck/homelab
python3 skills/ai_landscape_local_ai/test_skill.py
python3 tests/test_skills_yaml.py
python3 -m compileall -q skills/ai_landscape_local_ai
python3 skills/ai_landscape_local_ai/skill.py \
  --dry-run --fixture current --previous-fixture previous \
  --now 2026-12-28T00:00:00Z \
  --artifact-dir /home/chuck/data/media/ai_landscape_local_ai/dry-run
```

The dry-run must return `status: completed`, `published: false`, and passing
QA checks. It writes only private fixture evidence under the specified
artifact directory. Do not use `--publish` in this step. If PyYAML is
unavailable in the host Python, use the repository's established test
environment rather than installing or changing production dependencies.
External JSON Schema library validation is optional here; the repository's
custom snapshot validator is mandatory and must pass.

### Manual cutover step 4 — verify skill-runner discovery

The existing skill bind mount should make the new manifest visible without a
rebuild. Query the runner using its existing authenticated client (or the
owner's already-authorized runner credential; never print a key):

```bash
curl -fsS --max-time 15 http://192.168.4.54:8091/skills \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print([s["name"] for s in d.get("skills", []) if s.get("name") == "ai_landscape_local_ai"])'
```

Expected output is `['ai_landscape_local_ai']`. If it is absent or the runner
cannot read the new manifest, stop. Only then may Chuck explicitly approve a
targeted rebuild/recreate of `skill-runner`:

```bash
cd /home/chuck/homelab
# Requires Chuck's explicit approval; do not run as part of the executor task.
docker compose -f compose/compose.skill-runner.yml up -d --no-deps --build skill-runner
```

Do not substitute a whole-stack `docker compose up`, reboot Thor, or restart
LiteLLM. Re-run step 4 after any approved targeted operation.

### Manual cutover step 5 — register the Skill Hub wrapper

Register and enable the `agents-skills/ai-landscape-local-ai-brief` wrapper
through the repository's idempotent Skill Hub script on Thor. This is a
metadata registration, not a LiteLLM restart:

```bash
cd /home/chuck/homelab
./scripts/skill-hub-register.sh --list
./scripts/skill-hub-register.sh
./scripts/skill-hub-register.sh --list
curl -fsS --max-time 15 "${LITELLM_BASE_URL:-http://192.168.4.54:4000}/claude-code/marketplace.json" \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); text=json.dumps(d); assert "ai-landscape-local-ai-brief" in text; print("skill-hub-wrapper-present")'
```

The script uses the existing `LITELLM_MASTER_KEY` and `LITELLM_BASE_URL`
environment names; do not paste or commit secret values. If registration is
not desired, leave it for a separately approved owner action and record that
client discovery remains incomplete.

### Manual cutover step 6 — perform the initial private/live verification

First inspect the enabled source registry and watchlist; do not treat an
inaccessible or paywalled source as data. Then run one initial live collection
with publishing enabled only as the explicit cutover verification. The run
must pass all automated QA before it writes either public HTML copy:

```bash
cd /home/chuck/homelab
python3 skills/ai_landscape_local_ai/skill.py \
  --now "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --force \
  --artifact-dir /home/chuck/data/media/ai_landscape_local_ai \
  --public-root /home/chuck/data/media/public --publish
```

A successful result has `status: completed`, `published: true`, valid private
Markdown/HTML/JSON artifacts, and passing QA. If collection is partially
inaccessible, inspect the recorded accessibility flags and unknown fields;
do not fabricate missing prices, scores, dates, or hardware identifiers. If
QA fails, the command must leave `published: false`; stop and use rollback.
This initial publish is the cutover check, not a recurring per-run approval
requirement.

Verify the private artifacts and snapshot history (paths are host paths and
must never appear in public output):

```bash
find /home/chuck/data/media/ai_landscape_local_ai -maxdepth 2 -type f -printf '%p\n' | sort
find /home/chuck/data/media/ai_landscape_local_ai/snapshots -type f -name '*.json' -print -quit \
  | xargs -r python3 -m json.tool >/dev/null
```

### Manual cutover step 7 — verify public URLs

After step 6 reports a successful publish, check both copies from a client
outside Thor:

```bash
curl -fsS --max-time 20 https://choukalos.com/files/briefs/ai-landscape-local-ai/latest.html \
  | grep -E 'AI landscape|Methodology|Sources' | head
curl -fsS --max-time 20 \
  https://choukalos.com/files/briefs/ai-landscape-local-ai/YYYY-MM.html \
  | grep -E 'AI landscape|Methodology|Sources' | head
```

Replace `YYYY-MM` with the reporting month in the successful run result.
Confirm the HTML has accessible tables/chart equivalents and citations. A
404, stale `latest.html`, or a mismatch with the dated file is a failed
cutover; do not reload Caddy to mask it.

### Manual cutover step 8 — enable the scheduler

Only after steps 1–7 pass, use the project's reviewed change flow to change
the tracked entry `monthly-ai-landscape-local-ai-brief` from `enabled: false`
to `enabled: true`. Preserve its exact ID, cron `0 10 1 * *`, timezone
`America/Chicago`, skill `ai_landscape_local_ai`, and
`params: {"publish": true}`. Commit that configuration through the normal
project gate; the scheduler hot-reloads the mounted definition (normally
within 60 seconds). Do not hand-edit a different live state file and do not
restart the stack.

Verify the scheduler API and next run:

```bash
curl -fsS --max-time 15 http://192.168.4.54:8091/api/schedule \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); rows=d.get("schedules", d if isinstance(d,list) else []); print([r for r in rows if r.get("id") == "monthly-ai-landscape-local-ai-brief"])'
```

Expected state is enabled with the exact cron/timezone and a future next-run
time. If hot reload does not observe the edit, wait for the documented reload
interval before considering an explicitly approved targeted runner recreate.

## Rollback

Rollback is deliberately small and does not require a Caddy reload:

1. **Manual cutover rollback step 1:** through the normal reviewed change
   flow, set `monthly-ai-landscape-local-ai-brief` back to `enabled: false`;
   confirm `/api/schedule` shows it disabled. This stops future automatic
   publishing.
2. **Manual cutover rollback step 2:** restore the pre-cutover public brief
   from the backup recorded above, or remove the newly created
   `latest.html` and dated `YYYY-MM.html` files if there was no prior brief.
   Restore atomically where possible; do not delete private raw captures or
   snapshot history unless Chuck separately requests retention cleanup.
3. **Manual cutover rollback step 3:** if the Skill Hub wrapper was added
   solely for this pipeline and Chuck approves removal, use the existing
   plugin deletion endpoint with the owner's credential; otherwise leave the
   metadata registration in place. Do not restart LiteLLM for this rollback.
4. **Manual cutover rollback step 4:** if an explicitly approved targeted
   `skill-runner` rebuild was performed and must be undone, restore the prior
   runner image/revision with the same targeted service-only command after
   fresh approval. Never reboot Thor or shut down the whole stack.

**Rollback note:** disable the schedule and restore or remove the prior public
brief. No Caddy reload is required because publishing uses the existing
`/files/` static route.

## Cutover acceptance checklist

| Check | Owner / evidence |
|---|---|
| Private root, raw captures, snapshots, and public drop zone have correct ownership/modes | Manual cutover step 2 |
| Deterministic tests and fixture dry-run pass; dry-run does not publish | Manual cutover step 3 |
| `ai_landscape_local_ai` appears in runner discovery | Manual cutover step 4 |
| Skill Hub wrapper is registered/enabled, if client discovery is in scope | Manual cutover step 5 |
| Live run writes private Markdown/HTML/JSON and snapshot history; every numeric claim has provenance | Manual cutover step 6 |
| `latest.html` and dated HTML are reachable and match | Manual cutover step 7 |
| Scheduler is enabled only after all checks, with exact cron/timezone/params | Manual cutover step 8 |
| Rollback restores the prior public state without Caddy changes | Rollback steps 1–4 |

Until these host steps are executed, QA labels them **could-not-verify**.
The executor's passing fixture tests and dry-run are evidence for the code,
not evidence of a live Thor deployment.
