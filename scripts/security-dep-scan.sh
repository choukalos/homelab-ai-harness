#!/usr/bin/env bash
# =====================================================================
# security-dep-scan.sh — dependency vulnerability scan (SEC Phase 11.3).
#
# Built 2026-12-06. Weekly cadence (invoked by security-surface-weekly.sh,
# or standalone). Scans the invest-hub repo's npm lockfiles (server +
# client) two ways:
#
#   1. npm audit --json        (registry advisory DB — same data as the
#                               dashboard/npm CI would show)
#   2. OSV.dev querybatch      (every locked name@version; matched vuln
#                               ids resolved for severity) — catches
#                               advisories npm's tree may not surface
#
# Alerting contract (todo 11.3): NEW high/critical = anomaly (alerts.log);
# known high/critical = report note, no alert. FIRST RUN = baseline only
# (captures the current set, no alerts — the 2026-12-06 first run showed
# 21 high + 2 critical pre-existing on server, so alerting on day one
# would be a false-positive storm).
#
# Writes (under the data dir, default /home/chuck/data/security-surface):
#   dep-scan/last.json          (previous-run state; rotated to prev.json)
#   reports/dep-scan-latest.md  (human-readable; embedded by the weekly)
#   alerts.log                  (new high/critical only)
#
# Read-only by design: npm audit never mutates the lockfile (no --fix),
# the repo checkout is not touched, no git writes.
# =====================================================================
set -euo pipefail
export LC_ALL=C

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF="$SCRIPT_DIR/security-surface-scan.conf"
if [[ -f "$CONF" ]]; then
  # shellcheck source=/dev/null
  . "$CONF"
fi

DATA_DIR="${SEC_SURFACE_DATA_DIR:-/home/chuck/data/security-surface}"
DEP_REPO_DIR="${DEP_REPO_DIR:-/home/chuck/workspace/code/invest-hub}"
DEP_TARGETS="${DEP_TARGETS:-server client}"
DEP_ALERT_SEVERITIES="${DEP_ALERT_SEVERITIES:-high critical}"
DEP_NPM_TIMEOUT="${DEP_NPM_TIMEOUT:-300}"
DEP_OSV_TIMEOUT="${DEP_OSV_TIMEOUT:-30}"
DEP_ENABLED="${DEPENDENCY_SCAN:-1}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --data-dir) DATA_DIR="${2:?--data-dir needs a path}"; shift 2 ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done
STATE_DIR="$DATA_DIR/dep-scan"
STATE="$STATE_DIR/last.json"
REPORTS_DIR="$DATA_DIR/reports"
OUT="$REPORTS_DIR/dep-scan-latest.md"
ALERTS_LOG="$DATA_DIR/alerts.log"
NOW_TS="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
WEEK="$(date -u '+%G-W%V')"

WORK="$(mktemp -d /tmp/security-dep-scan.XXXXXX)"
cleanup() { rm -rf "$WORK"; }
trap cleanup EXIT

mkdir -p "$STATE_DIR" "$REPORTS_DIR"

if [[ "$DEP_ENABLED" != 1 ]]; then
  echo "dependency scan disabled (DEPENDENCY_SCAN=$DEP_ENABLED) — nothing to do"
  exit 0
fi
command -v npm >/dev/null 2>&1 || { echo "npm not available — dependency scan skipped"; exit 0; }

# ---- helpers ---------------------------------------------------------------

# npm audit -> TSV: severity<TAB>advisory<TAB>package<TAB>range<TAB>fix
npm_audit_tsv() { # $1 = project dir, $2 = output tsv
  local dir="$1" out="$2"
  local json="$WORK/npm-audit.json"
  # npm audit exits 1 when vulns are found even though it emits valid JSON —
  # validate the JSON instead of trusting the exit code.
  (cd "$dir" && timeout "$DEP_NPM_TIMEOUT" npm audit --json) >"$json" 2>"$WORK/npm-audit.err" || true
  if ! jq -e '.auditReportVersion' "$json" >/dev/null 2>&1; then
    echo "npm audit failed for $dir: $(head -c 200 "$WORK/npm-audit.err")" >&2
    return 1
  fi
  jq -r '
    .vulnerabilities // {} | to_entries[] | .key as $k | .value as $v |
    ($v.via // []) | map(select(type == "object"))[] | . as $via |
    ($via.ghsaId // ($via.url // "" | [scan("GHSA-[A-Za-z0-9-]+")] | first) // ($via.cve // "" | select(. != ""))) as $adv |
    [$v.severity // "?", (if ($adv == null or $adv == "") then "npm-advisory" else $adv end), $k, ($v.range // "?"), (if ($v.fixAvailable == false or $v.fixAvailable == null) then "none" else "available" end)]
    | @tsv
  ' "$json" >"$out" 2>/dev/null || true
  return 0
}

# lockfile -> unique "name@version" pairs (one per line) for OSV
lock_packages() { # $1 = lockfile
  python3 - "$1" <<'EOF'
import json, sys
try:
    lock = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(0)
seen = set()
for k, v in (lock.get("packages") or {}).items():
    if not k or not isinstance(v, dict):
        continue
    name = v.get("name") or k.split("node_modules/")[-1]
    ver = v.get("version")
    if name and ver and not v.get("dev"):
        pair = f"{name}@{ver}"
        if pair not in seen:
            seen.add(pair)
            print(pair)
EOF
}

# OSV querybatch over pairs; emits TSV: severity<TAB>osv-id<TAB>alias<TAB>pkg@ver
osv_scan() { # $1 = pairs file, $2 = output tsv
  local pairs="$1" out="$2"
  : >"$out"
  local chunk_ids chunk_file resp ids id severity aliases
  # chunk in 100s (OSV querybatch limit). rm first: a stale chunk from a
  # previous target (same $WORK prefix) would re-scan the wrong lockfile.
  rm -f "$WORK"/osv-chunk-*
  split -l 100 "$pairs" "$WORK/osv-chunk-"
  for chunk_file in "$WORK"/osv-chunk-*; do
    [[ -s "$chunk_file" ]] || continue
    python3 - "$chunk_file" >"$WORK/osv-query.json" <<'EOF'
import json, sys
queries = []
for line in open(sys.argv[1]):
    line = line.strip()
    if not line or "@" not in line:
        continue
    name, _, ver = line.rpartition("@")
    if not name or not ver:
        continue
    queries.append({"package": {"name": name, "ecosystem": "npm"}, "version": ver})
json.dump({"queries": queries}, sys.stdout)
EOF
    if ! resp="$(curl -sS --max-time "$DEP_OSV_TIMEOUT" -X POST \
        -H 'Content-Type: application/json' \
        --data @"$WORK/osv-query.json" \
        https://api.osv.dev/v1/querybatch 2>/dev/null)"; then
      echo "osv querybatch failed for $chunk_file — continuing" >&2
      continue
    fi
    # map pkg@ver -> vuln ids (python; querybatch results are positional
    # but include EMPTY arrays for clean queries — a flat zip would
    # mis-attribute ids, so parse per-result)
    python3 - "$WORK/osv-query.json" "$resp" >"$WORK/osv-pairs.txt" <<'EOF'
import json, sys
queries = json.load(open(sys.argv[1]))["queries"]
resp = json.loads(sys.argv[2])
for q, r in zip(queries, resp.get("results", [])):
    pkg = q["package"]["name"] + "@" + q["version"]
    for v in r.get("vulns", []):
        print(pkg + "|" + v["id"])
EOF
    # unique vuln ids across all chunks so far -> resolve severity once each
    ids="$(cat "$WORK/osv-pairs.txt" 2>/dev/null | cut -d'|' -f2 | sort -u || true)"
    for id in $ids; do
      [[ -n "$id" ]] || continue
      severity="$STATE_DIR/osv-sev-$id"
      if [[ ! -s "$severity" ]]; then
        curl -sS --max-time "$DEP_OSV_TIMEOUT" "https://api.osv.dev/v1/vulns/$id" \
          2>/dev/null | python3 -c '
import json, sys
try:
    doc = json.load(sys.stdin)
except Exception:
    sys.exit(0)
sev = (doc.get("database_specific") or {}).get("severity") or ""
if not sev:
    for a in doc.get("affected", []):
        sev = (a.get("ecosystem_specific") or {}).get("severity") or sev
        if sev: break
aliases = ",".join(doc.get("aliases") or [])
print((sev or "UNKNOWN").upper() + "\t" + aliases)
' >"$severity.tmp" 2>/dev/null || true
        if [[ -s "$severity.tmp" ]]; then mv "$severity.tmp" "$severity"; else rm -f "$severity.tmp"; echo -e "UNKNOWN\t" >"$severity"; fi
      fi
    done
    # emit TSV rows for matched pairs with resolved severity
    while IFS='|' read -r pkg vid; do
      [[ -n "$pkg" && -n "$vid" ]] || continue
      sevfile="$STATE_DIR/osv-sev-$vid"
      sev="UNKNOWN"; aliases=""
      if [[ -s "$sevfile" ]]; then
        sev="$(cut -f1 "$sevfile" | head -1)"; aliases="$(cut -f2 "$sevfile" | head -1)"
      fi
      printf '%s\t%s\t%s\t%s\n' "$sev" "$vid" "$aliases" "$pkg" >>"$out"
    done <"$WORK/osv-pairs.txt"
  done
  sort -u "$out" -o "$out"
}

# ---- main ------------------------------------------------------------------

NEW_HIGH_CRITICAL=0
KNOWN_HIGH_CRITICAL=0
TOTAL_ROWS=0
TARGET_STATUS=""
REPORT_SECTIONS="$WORK/sections.md"
: >"$REPORT_SECTIONS"

PREV_IDS=""
[[ -f "$STATE" ]] && PREV_IDS="$(jq -r '.ids[]?' "$STATE" 2>/dev/null || true)"
FIRST_RUN=0
[[ -z "$PREV_IDS" ]] && FIRST_RUN=1

CURRENT_IDS="$WORK/current-ids.txt"
: >"$CURRENT_IDS"
ALERT_LINES="$WORK/alerts.txt"
: >"$ALERT_LINES"
# Cross-target dedupe: npm + OSV (and server + client) can all surface the
# same GHSA — one alert per advisory id per run.
ALERTED_KEYS="$WORK/alerted-keys.txt"
: >"$ALERTED_KEYS"

for target in $DEP_TARGETS; do
  dir="$DEP_REPO_DIR/$target"
  lock="$dir/package-lock.json"
  echo
  echo "== $target =="
  if [[ ! -f "$lock" ]]; then
    TARGET_STATUS="$TARGET_STATUS $target:no-lockfile"
    {
      echo "### $target"
      echo
      echo "- skipped: no package-lock.json at $lock"
    } >>"$REPORT_SECTIONS"
    continue
  fi

  # npm audit
  npm_tsv="$WORK/npm-$target.tsv"
  if npm_audit_tsv "$dir" "$npm_tsv"; then
    TARGET_STATUS="$TARGET_STATUS $target:npm-ok"
  else
    TARGET_STATUS="$TARGET_STATUS $target:npm-failed"
    npm_tsv="$WORK/empty.tsv"; : >"$npm_tsv"
  fi

  # OSV
  lockpkgs="$WORK/lockpkgs-$target.txt"
  lock_packages "$lock" >"$lockpkgs"
  osv_tsv="$WORK/osv-$target.tsv"
  osv_scan "$lockpkgs" "$osv_tsv" || true

  n_npm="$(wc -l <"$npm_tsv" | tr -d ' ')"
  n_osv="$(wc -l <"$osv_tsv" | tr -d ' ')"
  TOTAL_ROWS=$((TOTAL_ROWS + n_npm + n_osv))

  # classify: key = advisory-id (dedupe npm/osv overlap by ghsa alias)
  {
    # npm rows: severity, advisory, package, range, fix
    awk -F'\t' '{ printf "%s\t%s\t%s\t%s\n", $1, $2, $3, $5 }' "$npm_tsv"
    # osv rows: severity, osv-id, aliases, pkg@ver (no fix info from OSV)
    awk -F'\t' '{ printf "%s\t%s\t%s(osv:%s)\tn/a\n", $1, $2, $4, ($3 == "" ? "-" : $3) }' "$osv_tsv"
  } >"$WORK/merged-$target.tsv"

  {
    echo "### $target"
    echo
    echo "- npm audit: $n_npm advisory rows | OSV: $n_osv matched vulns (of $(wc -l <"$lockpkgs" | tr -d ' ') locked packages)"
    echo
    echo "| severity | advisory | package | fix |"
    echo "|---|---|---|---|"
    # top 20 by severity (critical, high, moderate, ...)
    sort -t$'\t' -k1,1 "$WORK/merged-$target.tsv" | head -20 | while IFS=$'\t' read -r sev adv pkg fix; do
      echo "| $sev | $adv | $pkg | $fix |"
    done
    echo
    # alerts: new high/critical (dedupe across sources AND targets)
    while IFS=$'\t' read -r sev adv pkg fix; do
      [[ -n "$sev" ]] || continue
      sev_l="$(printf '%s' "$sev" | tr 'A-Z' 'a-z')"
      case " $DEP_ALERT_SEVERITIES " in
        *" $sev_l "*) ;;
        *) continue ;;
      esac
      key="$adv"
      printf '%s\n' "$key" >>"$CURRENT_IDS"
      grep -qxF "$key" "$ALERTED_KEYS" && continue
      printf '%s\n' "$key" >>"$ALERTED_KEYS"
      if [[ $FIRST_RUN -eq 1 ]]; then
        KNOWN_HIGH_CRITICAL=$((KNOWN_HIGH_CRITICAL + 1))
      elif grep -qxF "$key" <<<"$PREV_IDS"; then
        KNOWN_HIGH_CRITICAL=$((KNOWN_HIGH_CRITICAL + 1))
      else
        NEW_HIGH_CRITICAL=$((NEW_HIGH_CRITICAL + 1))
        printf '%s | %s | %s | %s\n' "$NOW_TS" "anomaly" "dep-scan:$target" "NEW $sev vulnerability: $adv ($pkg, fix: ${fix:-unknown})" >>"$ALERT_LINES"
      fi
    done < <(sort -t$'\t' -k1,1 "$WORK/merged-$target.tsv" | grep -iE "^(critical|high)" || true)
  } >>"$REPORT_SECTIONS"
done

# OSV rows also carry ids — add them to the id set for the next baseline
while IFS=$'\t' read -r sev adv rest; do
  [[ -n "$adv" ]] || continue
  sev_l="$(printf '%s' "$sev" | tr 'A-Z' 'a-z')"
  case " $DEP_ALERT_SEVERITIES " in
    *" $sev_l "*) printf '%s\n' "$adv" >>"$CURRENT_IDS" ;;
  esac
done < <(cat "$WORK"/merged-*.tsv 2>/dev/null | grep -iE "^(critical|high)" || true)
sort -u "$CURRENT_IDS" -o "$CURRENT_IDS"

# alerts.log append (new high/critical only)
if [[ -s "$ALERT_LINES" ]]; then
  cat "$ALERT_LINES" >>"$ALERTS_LOG"
fi

# verdict
if [[ $NEW_HIGH_CRITICAL -gt 0 ]]; then
  verdict="$NEW_HIGH_CRITICAL new high/critical"
elif [[ $FIRST_RUN -eq 1 ]]; then
  verdict="baseline captured ($KNOWN_HIGH_CRITICAL high/critical pre-existing)"
elif [[ $KNOWN_HIGH_CRITICAL -gt 0 ]]; then
  verdict="$KNOWN_HIGH_CRITICAL known high/critical (no new)"
else
  verdict="clean"
fi

# state rotation: last -> prev, current -> last
if [[ -f "$STATE" ]]; then cp "$STATE" "$STATE_DIR/prev.json"; fi
jq -n --arg ts "$NOW_TS" --arg week "$WEEK" --arg verdict "$verdict" \
  --slurpfile ids <(jq -R . "$CURRENT_IDS" | jq -s .) \
  '{generated: $ts, week: $week, verdict: $verdict, ids: ($ids[0] // [] | map(select(. != "")))}' \
  >"$STATE"

# report
{
  echo "# Dependency scan — $WEEK"
  echo
  echo "- generated: $NOW_TS"
  echo "- repo: $DEP_REPO_DIR"
  echo "- sources: npm audit + OSV.dev querybatch"
  echo "- verdict: $verdict"
  if [[ $FIRST_RUN -eq 1 ]]; then
    echo "- first run: baseline captured; only NEW high/critical alert from the next run on"
  fi
  echo
  cat "$REPORT_SECTIONS"
} >"$OUT"

echo "dependency scan complete: verdict=$verdict"
echo "  report: $OUT"
echo "  state:  $STATE"
[[ $NEW_HIGH_CRITICAL -gt 0 ]] && echo "  ALERTS: $NEW_HIGH_CRITICAL new high/critical appended to $ALERTS_LOG"
exit 0