#!/usr/bin/env bash
# switch-default-model.sh — switch the harness default model (single knob).
#
# tier2-harness-default-model-consolidation (2026-12-21): the daily model
# is pinned by HARNESS_DEFAULT_MODEL in .env; every production default-model
# surface (skill-runner /api/chat, kanban pipeline, presenton, per-skill
# defaults, memory extraction, mcp vision/mysql) resolves
#   surface-override -> HARNESS_DEFAULT_MODEL -> "matrix-coder"
# This script is the sanctioned switch path:
#
#   1. Validate the new alias is served by the LIVE proxy (GET /v1/models)
#      AND present in the live config's model_list — fail fast (kanban's
#      startup-validation pattern). A proposed-but-unapplied alias is
#      REFUSED: apply the litellm config first (scripts/litellm-config-
#      apply.sh), then switch.
#   2. Back up .env, then surgically rewrite the HARNESS_DEFAULT_MODEL= line.
#   3. Update the skill.yml model_alias lines that still carry the OLD value
#      (top-level manifest field + config-block doc lines) so the /skills
#      catalog and skill docs stay honest.
#   4. Run the drift test (tests/test_default_model_drift.py) — must pass.
#   5. Print the remaining MANUAL steps. This script never recreates or
#      restarts anything (repo rule: recreates are explicit-ask, batched)
#      and never commits.
#
# Usage:
#   scripts/switch-default-model.sh <new-alias>   # switch (validated)
#   scripts/switch-default-model.sh               # show current state
#
# Precondition for the FULL switch: the new alias's litellm entry (with its
# model_info costs + router fallback) is LIVE on the proxy. The batched
# recreate window + key scopes + pi defaultModel are printed at the end —
# they are deliberately manual.

set -euo pipefail

REPO="/home/chuck/homelab"
ENV_FILE="$REPO/.env"
LIVE_CONFIG="$REPO/litellm/config.yml"
DRIFT_TEST="$REPO/tests/test_default_model_drift.py"

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
die() { log "FAIL: $*"; exit 1; }

[ -f "$ENV_FILE" ] || die "$ENV_FILE not found"
set -a; source "$ENV_FILE"; set +a

current="$(grep -E '^HARNESS_DEFAULT_MODEL=' "$ENV_FILE" | head -1 | cut -d= -f2-)"
[ -n "$current" ] || die "HARNESS_DEFAULT_MODEL missing from .env — the single knob (tier2-harness-default-model-consolidation)"

# --- no args: show current state ------------------------------------------
if [ $# -ne 1 ]; then
  log "current default model (knob): $current"
  log "served by the live proxy:"
  curl -fsS -H "Authorization: Bearer ${LITELLM_KEY_INTERNAL}" \
    "http://${THOR_IP:-192.168.4.54}:4000/v1/models" \
    | python3 -c 'import json,sys; print("  " + "  ".join(m["id"] for m in json.load(sys.stdin)["data"]))' \
    || log "  (proxy unreachable from the host — check the network)"
  [ $# -eq 0 ] || die "usage: $0 <new-alias>"
  exit 0
fi

new="$1"
case "$new" in
  *[!a-z0-9-]*|'') die "invalid alias '$new' (lowercase letters, digits, hyphens)" ;;
esac
[ "$new" != "$current" ] || { log "no-op: $new is already the default"; exit 0; }

# --- 1. validate the alias is LIVE (proxy + live config) -------------------
log "validating alias '$new' against the live proxy…"
served="$(curl -fsS -H "Authorization: Bearer ${LITELLM_KEY_INTERNAL}" \
  "http://${THOR_IP:-192.168.4.54}:4000/v1/models" \
  | python3 -c 'import json,sys; print("\n".join(m["id"] for m in json.load(sys.stdin)["data"]))')" \
  || die "proxy unreachable — cannot validate (refusing to switch blind)"
if ! grep -qx "$new" <<<"$served"; then
  die "alias '$new' is NOT served by the live proxy (served: $(tr '\n' ' ' <<<"$served")). If it is staged in litellm/config.proposed.yml, apply it FIRST: scripts/litellm-config-apply.sh — then re-run this script."
fi
grep -qE "^[[:space:]]*- model_name: ${new}[[:space:]]*$" "$LIVE_CONFIG" \
  || die "alias '$new' is served but not in $LIVE_CONFIG model_list — the config and the proxy disagree; investigate before switching"
log "alias '$new' is live (proxy + config agree)"

# --- 2. back up .env + rewrite the knob ------------------------------------
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
cp -p "$ENV_FILE" "$ENV_FILE.bak-switch-$stamp"
log "backed up .env -> .env.bak-switch-$stamp"
sed -i.bak "s/^HARNESS_DEFAULT_MODEL=.*/HARNESS_DEFAULT_MODEL=$new/" "$ENV_FILE" && rm -f "$ENV_FILE.bak"
grep -qE "^HARNESS_DEFAULT_MODEL=$new\$" "$ENV_FILE" || die "knob rewrite failed — restore from .env.bak-switch-$stamp"
log "knob switched: HARNESS_DEFAULT_MODEL $current -> $new"

# --- 3. update skill.yml model_alias lines still on the old value ----------
python3 - "$current" "$new" <<'EOF'
import pathlib, re, sys
old, new = sys.argv[1], sys.argv[2]
# Top-level manifest field AND config-block doc lines (any indent, optional
# trailing comment). Only lines whose value is exactly the OLD default.
pat = re.compile(r'(?m)^(?P<indent>[ \t]*)model_alias:[ \t]*' + re.escape(old) + r'(?P<tail>[ \t]+#.*)?[ \t]*$')
changed = 0
for p in sorted(pathlib.Path("skills").glob("*/skill.yml")):
    s = p.read_text()
    s2, n = pat.subn(lambda m: f'{m.group("indent")}model_alias: {new}{m.group("tail") or ""}', s)
    if n:
        p.write_text(s2)
        changed += n
        print(f"  {p}: {n} line(s) {old} -> {new}")
print(f"skill.yml: {changed} line(s) updated")
EOF

# --- 4. drift test must pass ------------------------------------------------
log "running the drift test…"
python3 "$DRIFT_TEST" || die "drift test FAILED after the switch — inspect the report above; the knob is rewritten but a pin fell out of the chain (restore .env from .env.bak-switch-$stamp and fix the pin)"
log "drift test clean — every pin resolves through the knob"

# --- 4b. live completion test — the NEW main path must work NOW -------------
# The litellm apply verified proxy plumbing, but the new model's upstream
# path (serving key auth, upstream model id) is only proven by a real
# completion through the proxy. Fail loudly BEFORE the manual steps — a
# broken main path discovered mid-recreate-window is the worst moment.
log "live completion test on '$new' (proxy -> upstream)…"
curl -fsS -X POST -H "Authorization: Bearer ${LITELLM_KEY_INTERNAL}" \
  -H "Content-Type: application/json" \
  -d "{\"model\": \"$new\", \"max_tokens\": 5, \"messages\": [{\"role\": \"user\", \"content\": \"ping\"}]}" \
  "http://${THOR_IP:-192.168.4.54}:4000/chat/completions" \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); c=d["choices"][0]["message"]["content"] or "(empty)"; print("  ok: completion 200 —", c[:40].replace(chr(10)," "))' \
  || die "live completion on '$new' FAILED — the upstream path is broken (serving key? upstream model id? check the proxy logs). The knob is already switched: restore .env from .env.bak-switch-$stamp if you want to back out."
log "live completion ok — '$new' is serving through the proxy"

# --- 5. remaining MANUAL steps (deliberately not automated) -----------------
cat <<MANUAL

============================================================
 SWITCH COMPLETE (repo side). Remaining manual steps:
============================================================
 1. Batched recreate window (EXPLICIT ASK; idle window; avoid the
    04:00 CT dreamer window; the litellm apply severs active proxy
    sessions if the alias was added in this window):
      - skill-runner: rebuild + recreate (main.py + memory/ defaults are
        baked into skill-runner:local)
      - mcp_knowledge, mcp_vision, mcp_mysql, mcp_kanban: recreate
        (compose env changes; no image rebuild needed)
      - presenton: recreate (CUSTOM_MODEL env change)
      - litellm: ONLY if the alias entry was added in this window
        (scripts/litellm-config-apply.sh — snapshot + pre-validate +
        atomic swap + force-recreate)
 2. Key scopes (LiteLLM DB, not in the repo):
      - memory service key (currently scoped [matrix-coder,
        homelab-embedding-v1]) — widen if memory extraction moves to the
        new model (homelab.sh key / POST /key/update)
      - any per-key model allowlists that scope the old model only
 3. .env pins + scopes (repo, gitignored — edit, then re-run the drift
    test):
      - GOLDEN_EVAL_MODEL=$new — the eval pin moves with the default; the
        old model may be deprecated, and golden.py's literal default is
        last-resort only (EVAL_PROTOCOL: before/after, model fixed)
      - HOMELAB_QWEN_VLLM_MODELS — if the new upstream rejects
        reasoning_effort values (the 2026-12-05 Qwen-vLLM incident class):
        the new alias(es) go in the scope (2026-12-21: pre-set to
        matrix-main,matrix-main-fast for the Basalt switch)
 4. Creative-regression challenge set (frozen measurement baseline —
    PART OF EVERY default-model switch, not an afterthought):
      the critic challenges pinned to the OLD default model (currently
      matrix-coder) point at a deprecated alias after the switch:
      agents-skills/creative-regression/references/challenges.json —
      critic "model" lines -> $new, version v1->v2, note updated — plus
      the SKILL.md stack references. The baseline diff is EXPECTED to
      shift (new model) — that's the point of the bump; run the set once
      after the window to land the new baseline.
 5. pi client (this host, out of repo):
      ~/.pi/agent/settings.json  ->  "defaultModel": "$new"
      (models-store.json auto-discovers the new alias from the proxy)
 6. Docs:
      - docs/thor_model_alias_registry.md: new alias row + default-model
        section
      - README_SIRI.md default-model lines
      - litellm/model-cost-archive.md: the old model's entry (deprecated
        or retired — the durable cost record; costs frozen at retirement)
 7. Commit the repo changes (skill.py/compose/.env are local; skill.yml +
   this script's edits are git-tracked) — do NOT commit unless asked.
 8. Verify live after the window: /api/chat default = $new; a skill job
    log shows "Model alias: $new"; kanban sessions run on $new; a
    creative-regression run on the bumped set lands the new baseline.
============================================================
MANUAL
log "done. $current -> $new (repo side); manual steps above."
