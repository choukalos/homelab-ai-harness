#!/usr/bin/env bash
# =====================================================================
# security-surface-scan.sh — daily public-surface scan (SEC Phase 11).
#
# Registry-driven black-box probes of the internet-facing surface
# (the Caddy hostnames behind the Cloudflare Tunnel). The registry
# (security/public-surface.yml) is the single source of truth: every
# domain, expected status, and auth context comes from it — adding a
# public site = adding one registry entry (spec 11.6 runbook).
#
# Checks (per registry domain unless noted):
#   probes        registry `probes` — expected status per auth state
#                 (none / chuck-key / wrong-key / expired-jwt). A
#                 negative canary (expected 401/404) answering 2xx is
#                 an AUTH REGRESSION / LEAK -> critical (P0 semantics,
#                 spec 11.2/11.6).
#   tls           protocol floor >= TLSv1.2, cert expiry thresholds
#   headers       conf EXPECT_HEADERS on https://<domain>/ + no
#                 version disclosure in the Server header
#   cve           registry stack/db_stack versions vs conf KNOWN_CVES
#   registry-lint Caddyfile host matchers + (if CF_API_TOKEN available)
#                 CF tunnel ingress hostnames vs registry — unknown on
#                 either side = anomaly (spec 11.0)
#   log-anomaly   11.3: Caddy access-log 401/403 rate per source IP +
#                 payload outliers; invest-hub-server JWT-failure /
#                 5xx / SQL-error signatures vs conf thresholds
#                 (observed-baseline seeded 2026-12-05)
#   integrity     11.4: portal git-sync worktree vs its checked-out
#                 commit — dirty worktree = deployed-content tamper (P0);
#                 deploy-branch drift = git-sync lag (note)
#   posture       11.4: POSTURE_CONTAINERS ReadonlyRootfs + mount modes
#                 vs baseline (both true, 2026-11-24)
#
# Usage:
#   scripts/security-surface-scan.sh                (paths from conf)
#   scripts/security-surface-scan.sh --data-dir D   use D (reports/alerts/
#                                                   metrics under D)
#   scripts/security-surface-scan.sh --no-prune     skip retention pruning
#
# Writes (under the data dir, default /home/chuck/data/security-surface):
#   reports/security-surface-report-YYYY-MM-DD.md   daily report
#   alerts.log                                      anomalies only, appended:
#                                                   ts | severity | check | detail
#   metrics/security_surface.prom                   Prometheus textfile metrics
# Everything else is READ-ONLY (GET/HEAD probes, openssl s_client,
# Caddyfile read, registry read). No mutating requests, no auth bypass
# beyond the spec's negative tests (wrong-key / expired-jwt canaries).
#
# Observation mode (OBSERVATION_MODE=1 in security-surface-scan.conf,
# first 2 weeks): findings are reported but nothing is escalated.
# Flipping to 0 is a config edit, not a code change.
# =====================================================================
set -euo pipefail

# Byte-order collation for sort/comm: locale collation breaks comm's
# "sorted input" assumption. All output here is machine-oriented.
export LC_ALL=C

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF="$SCRIPT_DIR/security-surface-scan.conf"
# Pre-declare the conf arrays so ${#arr[@]} is safe under set -u whether
# or not the conf exists / sets them.
EXPECT_HEADERS=()
KNOWN_CVES=()
NOISE_PATTERNS=()
POSTURE_CONTAINERS=()
LOG_ANOMALY_CHECKS=1
LOG_WINDOW_HOURS=24
LOG_AUTH_FAIL_PER_IP_MAX=50
LOG_PAYLOAD_MAX_BYTES=104857600
LOG_JWT_FAIL_MAX=20
LOG_5XX_MAX=10
LOG_SQL_ERR_MAX=5
INTEGRITY_GIT_DIR="/home/chuck/data/portal/git/.git"
INTEGRITY_WORKTREE="/home/chuck/data/portal/git/current"
CF_MONITOR_TOKEN_FILE="/home/chuck/data/security/cf-monitor-token"
CF_EXPECTED_ORIGINS=("http://caddy:80" "http://caddy:443")
CF_TUNNEL_EXIT_MAX=2
CF_TUNNEL_RECONNECT_MAX=10
CF_RUNNING_VERSION=""
CF_LATEST_VERSION=""
CF_TUNNEL_EXITS=0
CF_TUNNEL_RECONNECT_FAILS=0
CF_CLOUDFLARED_RESTARTS="?"
CF_INGRESS_AUDITED=0
if [[ -f "$CONF" ]]; then
  # shellcheck source=/dev/null
  . "$CONF"
fi

# Defaults if the conf is absent (or omits them).
SEC_SURFACE_DATA_DIR="${SEC_SURFACE_DATA_DIR:-/home/chuck/data/security-surface}"
SEC_METRICS_SYNC_DIR="${SEC_METRICS_SYNC_DIR:-/home/chuck/data/security/metrics}"
CADDYFILE_PATH="${CADDYFILE_PATH:-/home/chuck/homelab/caddy/Caddyfile}"
ENV_FILE="${ENV_FILE:-/home/chuck/homelab/.env}"
OBSERVATION_MODE="${OBSERVATION_MODE:-1}"
PROBE_TIMEOUT="${PROBE_TIMEOUT:-30}"
PROBE_USER_AGENT="${PROBE_USER_AGENT:-homelab-security-scan/1.0 (read-only)}"
CERT_EXPIRY_ALERT_DAYS="${CERT_EXPIRY_ALERT_DAYS:-14}"
CERT_EXPIRY_WARN_DAYS="${CERT_EXPIRY_WARN_DAYS:-30}"
RETENTION_DAILY_DAYS="${RETENTION_DAILY_DAYS:-90}"
RETENTION_WEEKLY_WEEKS="${RETENTION_WEEKLY_WEEKS:-52}"
DB_SNAPSHOT_RETENTION_WEEKS="${DB_SNAPSHOT_RETENTION_WEEKS:-52}"
if [[ ${#EXPECT_HEADERS[@]} -eq 0 ]]; then
  EXPECT_HEADERS=("Strict-Transport-Security:note" "X-Content-Type-Options:anomaly")
fi
# HSTS max-age floor: below this the policy is treated as disabled/weak
# (max-age=0 observed live 2026-12-06 after the CF edge HSTS toggle went on
# with max-age left at 0). 90 days = 7776000.
HSTS_MIN_MAX_AGE="${HSTS_MIN_MAX_AGE:-7776000}"
if [[ ${#KNOWN_CVES[@]} -eq 0 ]]; then
  KNOWN_CVES=()
fi
if [[ ${#NOISE_PATTERNS[@]} -eq 0 ]]; then
  NOISE_PATTERNS=()
fi

DATA_DIR="$SEC_SURFACE_DATA_DIR"
PRUNE=1
REGISTRY="${REGISTRY:-$SCRIPT_DIR/../security/public-surface.yml}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --data-dir) DATA_DIR="${2:?--data-dir needs a path}"; shift 2 ;;
    --registry) REGISTRY="${2:?--registry needs a path}"; shift 2 ;;
    --no-prune) PRUNE=0; shift ;;
    -h|--help) sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown arg: $1 (see --help)" >&2; exit 2 ;;
  esac
done

REPORTS_DIR="$DATA_DIR/reports"
ALERTS_LOG="$DATA_DIR/alerts.log"
METRICS_DIR="$DATA_DIR/metrics"
METRICS_FILE="$METRICS_DIR/security_surface.prom"
METRICS_SYNC_DIR="${SEC_METRICS_SYNC_DIR:-}"
SNAP_DIR="$DATA_DIR/db-snapshots"
TODAY="$(date -u +%Y-%m-%d)"
NOW_TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
NOW_EPOCH="$(date -u +%s)"
REPORT_FILE="$REPORTS_DIR/security-surface-report-$TODAY.md"

# --- Findings bookkeeping (same pattern as scripts/security-scan.sh) ----
# Each finding: severity<TAB>check<TAB>detail<TAB>evidence-index in
# ANOMALIES/NOTES, evidence in $FINDINGS_DIR/evidence_NN.txt.
FINDINGS_DIR="$(mktemp -d /tmp/security-surface-scan.XXXXXX)"
ANOMALIES="$FINDINGS_DIR/anomalies"
NOTES="$FINDINGS_DIR/notes"
: > "$ANOMALIES"; : > "$NOTES"
EVIDENCE_N=0
SUPPRESSED=0
REGISTRY_OK=0
DOMAINS=()
RESERVED_DOMAINS=()
declare -A PROBE_FAILS=()
LINT_CADDY=""
LINT_REGISTRY=""
LINT_CF=""
INTEGRITY_SHA=""
LOG_N_REQ=0
LOG_N_401=0
LOG_N_403=0
LOG_N_JWT=0
LOG_N_5XX=0
LOG_N_SQL=0
POSTURE_VIOLATIONS=0

cleanup() { rm -rf "$FINDINGS_DIR"; }
trap cleanup EXIT

# add_finding SEVERITY CHECK DETAIL [EVIDENCE]
add_finding() {
  local sev="$1" check="$2" detail="$3"
  local evidence="${4:-}"
  local pat
  for pat in "${NOISE_PATTERNS[@]:-}"; do
    [[ -z "$pat" ]] && continue
    if printf '%s\n%s' "$detail" "$evidence" | grep -qE "$pat"; then
      SUPPRESSED=$((SUPPRESSED + 1))
      return 0
    fi
  done
  EVIDENCE_N=$((EVIDENCE_N + 1))
  local evfile="$FINDINGS_DIR/evidence_$EVIDENCE_N.txt"
  if [[ -n "$evidence" ]]; then
    printf '%s\n' "$evidence" > "$evfile"
  fi
  printf '%s\t%s\t%s\t%s\n' "$sev" "$check" "$detail" "$EVIDENCE_N" >> \
    "$([[ $sev == critical || $sev == anomaly ]] && echo "$ANOMALIES" || echo "$NOTES")"
}

# --- Registry parse (python3 + PyYAML; the registry is YAML) ------------
# Emits TSV lines:
#   DOMAIN <tab> domain
#   RESERVED <tab> domain          (domain marked `reserved: true`)
#   PROBE  <tab> domain <tab> path <tab> expect <tab> with <tab> redirect_to
#   STACK  <tab> domain <tab> component <tab> version   (stack + db_stack)
parse_registry() {
  command -v python3 >/dev/null 2>&1 || {
    echo "python3 not available" > "$FINDINGS_DIR/registry.err"
    return 1
  }
  python3 - "$REGISTRY" > "$FINDINGS_DIR/registry.tsv" 2>"$FINDINGS_DIR/registry.err" <<'PY'
import sys, yaml
with open(sys.argv[1]) as f:
    doc = yaml.safe_load(f) or {}
doms = doc.get("domains") or {}
for name in doms:
    e = doms[name] or {}
    print("DOMAIN\t%s" % name)
    if e.get("reserved"):
        print("RESERVED\t%s" % name)
    for p in (e.get("probes") or []):
        print("PROBE\t%s\t%s\t%s\t%s\t%s" % (
            name, p.get("path"), p.get("expect"),
            p.get("with", "none"), p.get("redirect_to") or ""))
    for m in ("stack", "db_stack"):
        for k, v in ((e.get(m) or {})).items():
            print("STACK\t%s\t%s\t%s" % (name, k, v))
PY
}

# --- Key / env helpers ---------------------------------------------------
# Chuck's LiteLLM key (for `with: chuck-key` probes) comes from the
# environment or ENV_FILE. Never printed in reports/alerts.
load_key() {
  LITELLM_KEY_CHUCK="${LITELLM_KEY_CHUCK:-}"
  if [[ -z "$LITELLM_KEY_CHUCK" && -r "$ENV_FILE" ]]; then
    local line
    line="$(grep -m1 -E '^LITELLM_KEY_CHUCK=' "$ENV_FILE" 2>/dev/null || true)"
    [[ -n "$line" ]] && LITELLM_KEY_CHUCK="${line#LITELLM_KEY_CHUCK=}"
  fi
  HAVE_KEY=0
  if [[ -n "$LITELLM_KEY_CHUCK" ]]; then HAVE_KEY=1; fi
}

# env_val NAME -> value of NAME= in ENV_FILE (empty if absent/unreadable)
env_val() {
  local line
  line="$(grep -m1 -E "^$1=" "$ENV_FILE" 2>/dev/null || true)"
  [[ -n "$line" ]] && printf '%s' "${line#*=}"
  return 0
}

# --- Per-domain probes ----------------------------------------------------
check_probes() {
  local domain="$1"
  local f="$FINDINGS_DIR/rows_$domain"
  : > "$f"
  local path expect with rto url out code loc
  local hdrs=()
  while IFS=$'\t' read -r path expect with rto; do
    [[ -n "$path" ]] || continue
    rto="${rto:-}"
    hdrs=()
    if [[ "$with" == "chuck-key" ]]; then
      if [[ $HAVE_KEY -eq 0 ]]; then
        add_finding note "probe:$domain" "probe skipped (LITELLM_KEY_CHUCK unavailable): $path"
        printf '| %s (with=chuck-key) | %s | SKIPPED | key unavailable |\n' "$path" "$expect" >> "$f"
        continue
      fi
      hdrs+=(-H "X-Api-Key: $LITELLM_KEY_CHUCK")
    elif [[ "$with" == "wrong-key" ]]; then
      hdrs+=(-H "X-Api-Key: wrong-key-canary")
    elif [[ "$with" == "expired-jwt" ]]; then
      hdrs+=(-H "Authorization: Bearer canary.invalid.expired")
    fi
    url="https://$domain$path"
    # Read-only GET; -w captures the status, stderr is folded into $out
    # on failure so the error text becomes the evidence.
    if ! out="$(curl -sS -o /dev/null -w '%{http_code}' --max-time "$PROBE_TIMEOUT" \
        -A "$PROBE_USER_AGENT" ${hdrs[@]+"${hdrs[@]}"} "$url" 2>&1)"; then
      out="${out:-curl exited non-zero}"
    fi
    if [[ ! "$out" =~ ^[0-9]{3}$ ]]; then
      PROBE_FAILS["$domain"]=$(( ${PROBE_FAILS["$domain"]:-0} + 1 ))
      add_finding anomaly "probe:$domain" "probe failed (network/upstream): $path (with=$with) expected=$expect" "$url -> $out"
      printf '| %s (with=%s) | %s | FAIL | %s |\n' "$path" "$with" "$expect" "$out" >> "$f"
      continue
    fi
    code="$out"
    if [[ -n "$rto" ]]; then
      loc="$(curl -sS -o /dev/null -D - --max-time "$PROBE_TIMEOUT" -A "$PROBE_USER_AGENT" \
        ${hdrs[@]+"${hdrs[@]}"} "$url" 2>/dev/null \
        | tr -d '\r' | awk 'tolower($1) == "location:" { print $2; exit }')"
      if [[ "$loc" != *"$rto"* ]]; then
        PROBE_FAILS["$domain"]=$(( ${PROBE_FAILS["$domain"]:-0} + 1 ))
        add_finding anomaly "probe:$domain" "redirect target wrong: $path (with=$with) Location=${loc:-<none>} (expected to contain $rto)" "$url"
        printf '| %s (with=%s) | %s -> %s | FAIL | redirect target |\n' "$path" "$with" "$code" "$rto" >> "$f"
        continue
      fi
    fi
    if [[ ",$expect," == *",$code,"* ]]; then
      printf '| %s (with=%s) | %s | %s | OK |\n' "$path" "$with" "$expect" "$code" >> "$f"
      continue
    fi
    PROBE_FAILS["$domain"]=$(( ${PROBE_FAILS["$domain"]:-0} + 1 ))
    # Negative canary: every expected code is 4xx and the actual is 2xx
    # -> an auth-required route is answering unauthenticated = P0 leak.
    local neg=1 e old_ifs="$IFS"
    IFS=','
    for e in $expect; do [[ "$e" =~ ^4 ]] || neg=0; done
    IFS="$old_ifs"
    if [[ $neg -eq 1 ]] && [[ "$code" =~ ^2 ]]; then
      add_finding critical "probe:$domain" "NEGATIVE CANARY FAILED: $path (with=$with) expected $expect, got $code — the expected 401/404 is not holding (auth regression or route change; P0 per spec 11.2)" "$url"
    else
      add_finding anomaly "probe:$domain" "unexpected status: $path (with=$with) expected $expect, got $code" "$url"
    fi
    printf '| %s (with=%s) | %s | %s | FAIL |\n' "$path" "$with" "$expect" "$code" >> "$f"
  done < <(awk -F'\t' -v d="$domain" '$1 == "PROBE" && $2 == d { print $3 "\t" $4 "\t" $5 "\t" $6 }' "$FINDINGS_DIR/registry.tsv")
  return 0
}

# --- Per-domain TLS -------------------------------------------------------
check_tls() {
  local domain="$1"
  command -v openssl >/dev/null 2>&1 || {
    add_finding note "tls:$domain" "openssl unavailable — TLS check skipped"
    return 0
  }
  local out
  out="$(openssl s_client -connect "$domain:443" -servername "$domain" </dev/null 2>/dev/null || true)"
  if [[ -z "$out" ]]; then
    PROBE_FAILS["$domain"]=$(( ${PROBE_FAILS["$domain"]:-0} + 1 ))
    add_finding anomaly "tls:$domain" "TLS handshake failed on $domain:443" "openssl s_client: no output"
    printf '| %s | FAIL | - | - | handshake failed |\n' "$domain" >> "$FINDINGS_DIR/tls-rows"
    return 0
  fi
  local proto notafter exp_epoch days
  proto="$(printf '%s\n' "$out" | awk '/Protocol/ { for (i = 1; i <= NF; i++) if ($i ~ /^TLSv/) { print $i; exit } }')"
  notafter="$(printf '%s\n' "$out" | grep -m1 'NotAfter' | sed -E 's/.*NotAfter:[[:space:]]*//')"
  exp_epoch=0
  if [[ -n "$notafter" ]]; then
    # "Feb  5 09:47:50 2027 GMT" -> "Feb 5 2027"
    exp_epoch="$(date -u -d "$(printf '%s' "$notafter" | awk '{ print $1, $2, $4 }')" +%s 2>/dev/null || echo 0)"
  fi
  local status="OK" sev=""
  if [[ "$proto" != "TLSv1.2" && "$proto" != "TLSv1.3" && "$proto" != "TLSv1.4" ]]; then
    status="FAIL"; sev="anomaly"
    add_finding anomaly "tls:$domain" "TLS protocol below floor: $proto (floor TLSv1.2)" "openssl s_client: $proto"
  fi
  if [[ $exp_epoch -gt 0 ]]; then
    days=$(( (exp_epoch - NOW_EPOCH) / 86400 ))
    if (( days < CERT_EXPIRY_ALERT_DAYS )); then
      status="FAIL"; sev="anomaly"
      add_finding anomaly "tls:$domain" "cert expires in $days days (< $CERT_EXPIRY_ALERT_DAYS)" "NotAfter: $notafter"
    elif (( days < CERT_EXPIRY_WARN_DAYS )); then
      status="WARN"; sev="note"
      add_finding note "tls:$domain" "cert expires in $days days (< $CERT_EXPIRY_WARN_DAYS)" "NotAfter: $notafter"
    fi
    printf '| %s | %s | %s | %s | %s |\n' "$domain" "${proto:-?}" "$notafter" "$days" "$status" >> "$FINDINGS_DIR/tls-rows"
  else
    status="UNREADABLE"
    add_finding note "tls:$domain" "cert expiry unreadable from s_client output" "NotAfter: ${notafter:-<none>}"
    printf '| %s | %s | UNREADABLE | - | %s |\n' "$domain" "${proto:-?}" "$status" >> "$FINDINGS_DIR/tls-rows"
  fi
  return 0
}

# --- Per-domain security headers ------------------------------------------
check_headers() {
  local domain="$1"
  local hdrtext
  hdrtext="$(curl -sS -o /dev/null -D - --max-time "$PROBE_TIMEOUT" -A "$PROBE_USER_AGENT" "https://$domain/" 2>/dev/null || true)"
  if [[ -z "$hdrtext" ]]; then
    add_finding anomaly "headers:$domain" "no response for the header check on /" "curl: no output"
    return 0
  fi
  local spec name sev
  for spec in "${EXPECT_HEADERS[@]:-}"; do
    [[ -z "$spec" ]] && continue
    name="${spec%%:*}"; sev="${spec##*:}"
    if ! printf '%s\n' "$hdrtext" | grep -qi "^${name}:"; then
      add_finding "$sev" "headers:$domain" "response header $name missing on / (expected per conf)" "checked: $name (absent)"
    elif [[ "$name" == "Strict-Transport-Security" ]]; then
      # Presence is not enough: max-age=0 makes browsers EXPIRE their HSTS
      # policy (observed 2026-12-06 — CF edge HSTS toggle left at max-age=0).
      # Below-floor max-age = HSTS effectively disabled → note at the header's
      # configured severity (default note; CF-edge fix, no code).
      local maxage
      maxage="$(printf '%s\n' "$hdrtext" | grep -i '^Strict-Transport-Security:' \
        | grep -oiE 'max-age=[0-9]+' | head -1 | cut -d= -f2)"
      if [[ -n "$maxage" ]] && (( maxage < HSTS_MIN_MAX_AGE )); then
        add_finding "$sev" "headers:$domain" "HSTS max-age=$maxage below floor ${HSTS_MIN_MAX_AGE}s — browsers expire the policy immediately (max-age=0 = HSTS disabled); fix at CF edge (SSL/TLS → Edge Certificates → max-age)" "checked: $name (present, weak value)"
      fi
    fi
  done
  # No version disclosure in the Server header.
  local server
  server="$(printf '%s\n' "$hdrtext" | tr -d '\r' | awk 'tolower($1) == "server:" { sub(/^[^:]*:[[:space:]]*/, ""); print; exit }')"
  if [[ "$server" =~ [0-9] ]]; then
    add_finding note "headers:$domain" "Server header discloses a version: $server" "Server: $server"
  fi
  return 0
}

# --- CVE cross-check (registry stack vs conf KNOWN_CVES) ------------------
check_cves() {
  local line domain comp ver entry c rest rest2 vreg cve sev match
  while IFS=$'\t' read -r _ domain comp ver; do
    [[ -n "$domain" ]] || continue
    match=0
    for entry in "${KNOWN_CVES[@]:-}"; do
      [[ -z "$entry" ]] && continue
      c="${entry%%|*}"; rest="${entry#*|}"
      vreg="${rest%%|*}"; rest2="${rest#*|}"
      cve="${rest2%%|*}"; sev="${rest2#*|}"
      if [[ "$comp" == "$c" ]] && [[ "$ver" =~ $vreg ]]; then
        match=1
        add_finding "$sev" "cve:$domain" "stack $comp=$ver matches known-CVE $cve" "registry stack: $domain $comp=$ver; conf entry: $entry"
      fi
    done
    if [[ $match -eq 1 ]]; then
      printf '| %s | %s | %s | MATCH |\n' "$domain" "$comp" "$ver" >> "$FINDINGS_DIR/cve-rows"
    else
      printf '| %s | %s | %s | clean |\n' "$domain" "$comp" "$ver" >> "$FINDINGS_DIR/cve-rows"
    fi
  done < <(awk -F'\t' '$1 == "STACK" { print $1 "\t" $2 "\t" $3 "\t" $4 }' "$FINDINGS_DIR/registry.tsv")
  return 0
}

# --- Registry lint (Caddyfile + optional CF ingress vs registry) ----------
check_registry_lint() {
  local caddy_hosts reg_domains
  if [[ -r "$CADDYFILE_PATH" ]]; then
    # Skip comment lines: the Caddyfile carries prose comments (e.g. the
    # "per-host scoping (log_name / logger_names)" note in the :80 block)
    # that the bare 'host <name>' grep otherwise picks up as phantom
    # hostnames (2026-11-30: "scoping" false-positive anomaly).
    caddy_hosts="$(grep -vE '^[[:space:]]*#' "$CADDYFILE_PATH" 2>/dev/null | grep -oE 'host [A-Za-z0-9.-]+' | awk '{ print $2 }' | sort -u)"
  else
    caddy_hosts=""
    add_finding note registry-lint "Caddyfile unreadable ($CADDYFILE_PATH) — Caddyfile side of the lint skipped"
  fi
  reg_domains="$(awk -F'\t' '$1 == "DOMAIN" { print $2 }' "$FINDINGS_DIR/registry.tsv" | sort -u)"
  LINT_CADDY="$caddy_hosts"
  LINT_REGISTRY="$reg_domains"
  local h d
  while IFS= read -r h; do
    [[ -n "$h" ]] || continue
    add_finding anomaly registry-lint "public hostname in Caddyfile not in registry: $h" "Caddyfile host matcher: $h"
  done < <(comm -23 <(printf '%s\n' "$caddy_hosts") <(printf '%s\n' "$reg_domains"))
  while IFS= read -r d; do
    [[ -n "$d" ]] || continue
    add_finding anomaly registry-lint "registry domain not in Caddyfile: $d" "registry: $d"
  done < <(comm -13 <(printf '%s\n' "$caddy_hosts") <(printf '%s\n' "$reg_domains"))

  # CF tunnel ingress side (optional — CF_API_TOKEN env/.env first, then the
  # read-only monitoring token file (2026-12-06: chuck minted
  # /home/chuck/data/security/cf-monitor-token, Tunnel:Read + Zone:Read — the
  # hostname lint only needs Read scope).
  local token="${CF_API_TOKEN:-}"
  if [[ -z "$token" && -r "$ENV_FILE" ]]; then
    local line
    line="$(grep -m1 -E '^CF_API_TOKEN=' "$ENV_FILE" 2>/dev/null || true)"
    [[ -n "$line" ]] && token="${line#CF_API_TOKEN=}"
  fi
  if [[ -z "$token" && -r "$CF_MONITOR_TOKEN_FILE" ]]; then
    token="$(head -n1 "$CF_MONITOR_TOKEN_FILE" 2>/dev/null | tr -d '[:space:]')"
  fi
  if [[ -z "$token" ]]; then
    add_finding note cf-ingress-lint "CF_API_TOKEN not set (env or $ENV_FILE) — CF ingress side of the lint skipped (Caddyfile side checked)"
    return 0
  fi
  local acct tid body
  acct="$(env_val CF_ACCOUNT_ID)"
  tid="$(env_val CF_TUNNEL_ID)"
  if [[ -z "$acct" || -z "$tid" ]]; then
    add_finding note cf-ingress-lint "CF_ACCOUNT_ID/CF_TUNNEL_ID missing in $ENV_FILE — CF ingress side of the lint skipped"
    return 0
  fi
  body="$(curl -sS --max-time "$PROBE_TIMEOUT" -H "Authorization: Bearer $token" \
    "https://api.cloudflare.com/client/v4/accounts/$acct/cfd_tunnel/$tid/configurations" 2>/dev/null || true)"
  if [[ "$body" != *'"success":true'* ]]; then
    add_finding note cf-ingress-lint "CF tunnel configurations fetch failed — ingress side of the lint skipped" "CF API response (abridged): ${body:0:200}"
    return 0
  fi
  # Remote-config tunnels (config_src=cloudflare — this tunnel) omit
  # result.config on the plain cfd_tunnel GET; the /configurations endpoint
  # carries result.config.ingress[] (verified live 2026-12-06). `|| true`
  # guards the pipeline: grep/jq/sed non-zero must not trip set -e (an empty
  # hostname match killed the scan on the first token-enabled run).
  local cf_hosts
  cf_hosts="$(printf '%s' "$body" | jq -r '.result.config.ingress[]?.hostname // empty' 2>/dev/null | sed -E 's#/\*$##' | sort -u || true)"
  if [[ -z "$cf_hosts" ]]; then
    add_finding note cf-ingress-lint "tunnel configurations response carried no ingress hostnames — CF side of the lint skipped" "version: $(printf '%s' "$body" | jq -r '.result.version // "?"' 2>/dev/null || echo '?')"
    return 0
  fi
  LINT_CF="$cf_hosts"
  while IFS= read -r h; do
    [[ -n "$h" ]] || continue
    add_finding critical cf-ingress-lint "unknown public hostname on the CF tunnel (not in registry): $h" "CF tunnel ingress: $h"
  done < <(comm -23 <(printf '%s\n' "$cf_hosts") <(printf '%s\n' "$reg_domains"))
  return 0
}

# --- 11.3 Log anomaly detection (Caddy access + invest-hub-server) --------
# Built 2026-12-05. Read-only: `docker logs` only. Thresholds live in the
# conf (seeded from the 2026-12-05 baseline; tune per the Phase 10
# observe → tune → enforce cadence). A threshold of 0 disables a check.
check_log_anomalies() {
  [[ "$LOG_ANOMALY_CHECKS" == 1 ]] || return 0
  command -v docker >/dev/null 2>&1 || {
    add_finding note log-anomaly "docker unavailable — log anomaly checks skipped"
    return 0
  }
  local window="${LOG_WINDOW_HOURS:-24}"
  if ! docker logs caddy --since "${window}h" > "$FINDINGS_DIR/caddy.log" 2>&1; then
    add_finding note log-anomaly "caddy log fetch failed — Caddy side skipped"
    : > "$FINDINGS_DIR/caddy.log"
  fi
  if ! docker logs invest-hub-server --since "${window}h" > "$FINDINGS_DIR/invest-hub.log" 2>&1; then
    add_finding note log-anomaly "invest-hub-server log fetch failed — invest-hub side skipped"
    : > "$FINDINGS_DIR/invest-hub.log"
  fi
  # Parse both logs (python3 — the registry parse already requires it).
  command -v python3 >/dev/null 2>&1 || {
    add_finding note log-anomaly "python3 unavailable — log anomaly checks skipped"
    return 0
  }
  python3 - "$FINDINGS_DIR/caddy.log" "$FINDINGS_DIR/invest-hub.log" \
    > "$FINDINGS_DIR/log-summary.tsv" 2> "$FINDINGS_DIR/log-parse.err" <<'PY'
import json, re, sys, collections

ansi = re.compile(r'\x1b\[[0-9;]*m')
sql_re = re.compile(r'ER_[A-Z_]+|SequelizeDatabaseError|SQLITE_ERROR|syntax error|SQL error', re.I)
jwt_re = re.compile(r'JWT error|JsonWebTokenError|invalid token|jwt expired|invalid signature', re.I)

auth = collections.Counter()
max_bytes = 0
n_req = n401 = n403 = 0
for line in open(sys.argv[1], errors='replace'):
    line = line.strip()
    if not line.startswith('{'):
        continue
    try:
        j = json.loads(line)
    except ValueError:
        continue
    r = j.get('request') or {}
    st = j.get('status')
    if st is None:
        continue
    n_req += 1
    if st in (401, 403):
        if st == 401:
            n401 += 1
        else:
            n403 += 1
        # Real client IP is Cf-Connecting-Ip: Caddy sits behind the
        # tunnel, so request.client_ip is the internal 172.19.0.x hop.
        hdrs = r.get('headers') or {}
        ip = (hdrs.get('Cf-Connecting-Ip') or [r.get('client_ip') or '?'])[0]
        auth[ip] += 1
    b = j.get('bytes_read') or 0
    if b > max_bytes:
        max_bytes = b

print('CADDY\trequests\t%d' % n_req)
print('CADDY\t401\t%d' % n401)
print('CADDY\t403\t%d' % n403)
print('CADDY\tpayload_max_bytes\t%d' % max_bytes)
for ip, c in auth.most_common(10):
    print('CADDY\tip\t%s\t%d' % (ip, c))

jwt = s5xx = sql = 0
jwt_ex, s5_ex, sql_ex = [], [], []
for line in open(sys.argv[2], errors='replace'):
    l = ansi.sub('', line)
    if jwt_re.search(l):
        jwt += 1
        if len(jwt_ex) < 3:
            jwt_ex.append(l.strip()[:200])
    m = re.search(r'\b(5\d{2})\s+[\d.]+\s+ms\s+-\s+\d+', l)
    if m:
        s5xx += 1
        if len(s5_ex) < 3:
            s5_ex.append(l.strip()[:200])
    if sql_re.search(l):
        sql += 1
        if len(sql_ex) < 3:
            sql_ex.append(l.strip()[:200])

print('INVESTHUB\tjwt_fails\t%d' % jwt)
print('INVESTHUB\t5xx\t%d' % s5xx)
print('INVESTHUB\tsql_errors\t%d' % sql)
for tag, ex in (('jwt', jwt_ex), ('5xx', s5_ex), ('sql', sql_ex)):
    for e in ex:
        print('INVESTHUB\tex\t%s\t%s' % (tag, e))
PY
  if [[ ! -s "$FINDINGS_DIR/log-summary.tsv" ]]; then
    add_finding note log-anomaly "log parse produced no output — skipped" "$(head -3 "$FINDINGS_DIR/log-parse.err" 2>/dev/null || true)"
    return 0
  fi
  local k v n
  while IFS=$'\t' read -r k v n _; do
    case "$k|$v" in
      CADDY\|requests) LOG_N_REQ="$n" ;;
      CADDY\|401) LOG_N_401="$n" ;;
      CADDY\|403) LOG_N_403="$n" ;;
      CADDY\|payload_max_bytes) LOG_PAYLOAD_MAX="$n" ;;
      INVESTHUB\|jwt_fails) LOG_N_JWT="$n" ;;
      INVESTHUB\|5xx) LOG_N_5XX="$n" ;;
      INVESTHUB\|sql_errors) LOG_N_SQL="$n" ;;
    esac
  done < "$FINDINGS_DIR/log-summary.tsv"
  LOG_PAYLOAD_MAX="${LOG_PAYLOAD_MAX:-0}"

  # Thresholds (0 = check disabled). Per-IP auth failures.
  local ip c
  if (( LOG_AUTH_FAIL_PER_IP_MAX > 0 )); then
    while IFS=$'\t' read -r k v ip c; do
      [[ "$k|$v" == "CADDY|ip" ]] || continue
      if (( c > LOG_AUTH_FAIL_PER_IP_MAX )); then
        add_finding anomaly log-anomaly "auth-failure rate: source IP $ip produced $c 401/403 responses in ${window}h (> $LOG_AUTH_FAIL_PER_IP_MAX — brute-force / credential-stuffing signal)" "top offenders: $(awk -F'\t' '$1=="CADDY" && $2=="ip" { printf "%s=%s ", $3, $4 }' "$FINDINGS_DIR/log-summary.tsv")"
      fi
    done < "$FINDINGS_DIR/log-summary.tsv"
  fi
  if (( LOG_PAYLOAD_MAX_BYTES > 0 )) && (( LOG_PAYLOAD_MAX > LOG_PAYLOAD_MAX_BYTES )); then
    add_finding anomaly log-anomaly "payload-size outlier: largest request body in ${window}h was $LOG_PAYLOAD_MAX bytes (> $LOG_PAYLOAD_MAX_BYTES)" "caddy access log bytes_read"
  fi
  if (( LOG_JWT_FAIL_MAX > 0 )) && (( LOG_N_JWT > LOG_JWT_FAIL_MAX )); then
    add_finding anomaly log-anomaly "JWT-failure burst: $LOG_N_JWT JWT errors in invest-hub-server logs in ${window}h (> $LOG_JWT_FAIL_MAX — invalid/expired bursts)" "$(awk -F'\t' '$1=="INVESTHUB" && $2=="ex" && $3=="jwt" { print $4 }' "$FINDINGS_DIR/log-summary.tsv")"
  fi
  if (( LOG_5XX_MAX > 0 )) && (( LOG_N_5XX > LOG_5XX_MAX )); then
    add_finding anomaly log-anomaly "5xx spike: $LOG_N_5XX 5xx responses in invest-hub-server logs in ${window}h (> $LOG_5XX_MAX)" "$(awk -F'\t' '$1=="INVESTHUB" && $2=="ex" && $3=="5xx" { print $4 }' "$FINDINGS_DIR/log-summary.tsv")"
  fi
  if (( LOG_SQL_ERR_MAX > 0 )) && (( LOG_N_SQL > LOG_SQL_ERR_MAX )); then
    add_finding anomaly log-anomaly "SQL-error spike: $LOG_N_SQL SQL-error lines in invest-hub-server logs in ${window}h (> $LOG_SQL_ERR_MAX — SQLi signature; HikariCP noise suppressed via NOISE_PATTERNS)" "$(awk -F'\t' '$1=="INVESTHUB" && $2=="ex" && $3=="sql" { print $4 }' "$FINDINGS_DIR/log-summary.tsv")"
  fi
  return 0
}

# --- 11.4 Deployed-content integrity (portal git-sync worktree) -----------
# The portal serves the blog's built output from the git-sync worktree
# ($INTEGRITY_WORKTREE -> .worktrees/<sha>). Dirty vs its checked-out
# commit = files changed under the public file edge = tamper (P0 per
# spec 11.4). Deploy-branch drift vs origin is normal git-sync lag
# (note), not tamper.
# The daily unit runs as root, while git-sync owns the worktree as chuck.
# Trust only this exact worktree for these read-only commands; do not change
# root's global safe.directory configuration.
portal_git() {
  git -c safe.directory="$INTEGRITY_WORKTREE" -C "$INTEGRITY_WORKTREE" "$@"
}

check_content_integrity() {
  command -v git >/dev/null 2>&1 || {
    add_finding note integrity "git unavailable — content integrity check skipped"
    return 0
  }
  if [[ ! -d "$INTEGRITY_GIT_DIR" ]]; then
    add_finding note integrity "portal git dir not found ($INTEGRITY_GIT_DIR) — integrity check skipped"
    return 0
  fi
  if [[ ! -e "$INTEGRITY_WORKTREE" ]]; then
    add_finding anomaly integrity "portal worktree missing/unreadable: $INTEGRITY_WORKTREE — the public file edge has no deployed content"
    return 0
  fi
  local head_sha dirty remote_sha
  head_sha="$(portal_git rev-parse HEAD 2>/dev/null || true)"
  if [[ -z "$head_sha" ]]; then
    add_finding anomaly integrity "deployed worktree unreadable as a git worktree: $INTEGRITY_WORKTREE" "git rev-parse failed"
    return 0
  fi
  INTEGRITY_SHA="$head_sha"
  dirty="$(portal_git status --porcelain 2>/dev/null | head -20 || true)"
  if [[ -n "$dirty" ]]; then
    add_finding critical integrity "DEPLOYED CONTENT TAMPER: portal worktree differs from its checked-out commit ($head_sha) — files changed under the public file edge (P0 per spec 11.4)" "$dirty"
  fi
  # timeout(1) cannot invoke portal_git (a shell function); repeat the
  # scoped Git options directly for the remote comparison.
  remote_sha="$(GIT_TERMINAL_PROMPT=0 timeout 20 git -c safe.directory="$INTEGRITY_WORKTREE" -C "$INTEGRITY_WORKTREE" ls-remote origin refs/heads/deploy 2>/dev/null | awk '{ print $1 }' || true)"
  if [[ -z "$remote_sha" ]]; then
    add_finding note integrity "deploy-branch remote compare skipped (ls-remote failed or unauthorized)" "git ls-remote origin refs/heads/deploy"
  elif [[ "$remote_sha" != "$head_sha" ]]; then
    add_finding note integrity "deploy branch moved since last sync: deployed=$head_sha remote=$remote_sha (git-sync lag — resolves on next sync)"
  fi
  return 0
}

# --- 11.4 Read-only posture (portal containers) ----------------------------
# Baseline 2026-11-24: portal + portal-git-sync both ReadonlyRootfs=true.
# A container vanishing or becoming writable = anomaly (spec 11.4).
check_readonly_posture() {
  command -v docker >/dev/null 2>&1 || {
    add_finding note posture "docker unavailable — read-only posture check skipped"
    return 0
  }
  : > "$FINDINGS_DIR/posture-rows"
  local c state ro mounts
  for c in "${POSTURE_CONTAINERS[@]:-}"; do
    [[ -n "$c" ]] || continue
    state="$(docker inspect -f '{{.State.Running}} {{.HostConfig.ReadonlyRootfs}}' "$c" 2>/dev/null || true)"
    if [[ -z "$state" ]]; then
      POSTURE_VIOLATIONS=$((POSTURE_VIOLATIONS + 1))
      add_finding anomaly posture "container $c missing/uninspectable — read-only posture baseline broken"
      printf '| %s | MISSING | - |\n' "$c" >> "$FINDINGS_DIR/posture-rows"
      continue
    fi
    ro="${state##* }"
    if [[ "$ro" != "true" ]]; then
      POSTURE_VIOLATIONS=$((POSTURE_VIOLATIONS + 1))
      add_finding anomaly posture "container $c ReadonlyRootfs=$ro (baseline: true — a writable path appeared)" "docker inspect: $state"
    fi
    mounts="$(docker inspect -f '{{range .Mounts}}{{.Source}}:{{if .RO}}ro{{else}}rw{{end}} {{end}}' "$c" 2>/dev/null || true)"
    printf '| %s | %s | %s |\n' "$c" "$ro" "$mounts" >> "$FINDINGS_DIR/posture-rows"
  done
  return 0
}

# --- 11.1 Cloudflare Tunnel layer ------------------------------------------
# load_cf_token: dedicated monitoring-token file first, then env, then
# .env (same contract as the 11.0 lint CF side / rotate-cf-tunnel.sh).
# Sets CF_TOKEN (empty if none available). Never printed.
load_cf_token() {
  CF_TOKEN="${CF_API_TOKEN:-}"
  if [[ -z "$CF_TOKEN" && -r "$CF_MONITOR_TOKEN_FILE" ]]; then
    CF_TOKEN="$(head -n1 "$CF_MONITOR_TOKEN_FILE" 2>/dev/null | tr -d '[:space:]')"
  fi
  if [[ -z "$CF_TOKEN" && -r "$ENV_FILE" ]]; then
    local line
    line="$(grep -m1 -E '^CF_API_TOKEN=' "$ENV_FILE" 2>/dev/null || true)"
    [[ -n "$line" ]] && CF_TOKEN="${line#CF_API_TOKEN=}"
  fi
  # Explicit return 0: the [[ ]] && assignment above yields 1 when no
  # token exists (the current state), and under set -e that would abort
  # the whole scan. Same guard env_val uses.
  return 0
}

# Tunnel health (local — no CF token needed). Parses cloudflared logs for
# flap + reconnect/origin failures; benign client disconnects are noise.
check_cf_tunnel_health() {
  command -v docker >/dev/null 2>&1 || {
    add_finding note cf-tunnel "docker unavailable — tunnel health check skipped"
    return 0
  }
  local window="${LOG_WINDOW_HOURS:-24}" logs exits reconfails restarts
  logs="$(docker logs cloudflared --since "${window}h" 2>&1 || true)"
  # Flap: cloudflared lost all edge connections and exited.
  exits="$(printf '%s\n' "$logs" | grep -c 'no more connections active and exiting' || true)"
  CF_TUNNEL_EXITS="$exits"
  if (( exits > CF_TUNNEL_EXIT_MAX )); then
    add_finding anomaly cf-tunnel "tunnel flap: cloudflared exited ('no more connections active') $exits times in ${window}h (> $CF_TUNNEL_EXIT_MAX) — flap = DoS or compromise signal" "docker logs cloudflared --since ${window}h"
  fi
  # Reconnect / origin failures, excluding benign client disconnects.
  reconfails="$(printf '%s\n' "$logs" | grep -iE 'reconnect|registration|unable to reach|connection.*reset|refused|no more connections' | grep -civE 'context canceled|failed to serve incoming request' || true)"
  CF_TUNNEL_RECONNECT_FAILS="$reconfails"
  if (( reconfails > CF_TUNNEL_RECONNECT_MAX )); then
    add_finding anomaly cf-tunnel "tunnel reconnect/origin failures: $reconfails in ${window}h (> $CF_TUNNEL_RECONNECT_MAX)" "docker logs cloudflared --since ${window}h"
  fi
  restarts="$(docker inspect -f '{{.RestartCount}}' cloudflared 2>/dev/null || echo '?')"
  CF_CLOUDFLARED_RESTARTS="$restarts"
  return 0
}

# cloudflared version vs latest release (feeds the 11.5 CVE cross-check).
# Local version needs no token; the latest-release lookup is best-effort.
check_cloudflared_version() {
  command -v docker >/dev/null 2>&1 || {
    add_finding note cf-version "docker unavailable — cloudflared version check skipped"
    return 0
  }
  local ver
  ver="$(docker exec cloudflared cloudflared --version 2>/dev/null | grep -oE '[0-9]{4}\.[0-9]+\.[0-9]+' | head -1 || true)"
  if [[ -z "$ver" ]]; then
    add_finding note cf-version "cloudflared version unreadable (docker exec failed)"
    return 0
  fi
  CF_RUNNING_VERSION="$ver"
  local latest
  latest="$(curl -sS --max-time "$PROBE_TIMEOUT" https://api.github.com/repos/cloudflare/cloudflared/releases/latest 2>/dev/null | grep -oE '"tag_name": *"[^"]+"' | sed -E 's/.*"([^"]+)"$/\1/' || true)"
  latest="${latest#v}"
  CF_LATEST_VERSION="$latest"
  if [[ -z "$latest" ]]; then
    add_finding note cf-version "cloudflared $ver running; latest-release compare skipped (GitHub API unreachable)"
    return 0
  fi
  if [[ "$ver" != "$latest" ]]; then
    add_finding note cf-version "cloudflared drift: running $ver, latest $latest — update at the weekly cadence (image is the mutable :latest tag; feeds 11.5)" "running=$ver latest=$latest"
  fi
  return 0
}

# Ingress service/origin audit (CF API — needs a token). The 11.0 lint
# already diffs ingress HOSTNAMES vs the registry; this adds the part the
# lint does not cover: the ingress SERVICE origins. An origin outside
# CF_EXPECTED_ORIGINS = a new public path = P0 (closes the §9.4 caveat).
check_cf_ingress_audit() {
  load_cf_token
  if [[ -z "$CF_TOKEN" ]]; then
    add_finding note cf-ingress "no CF token (env / .env / $CF_MONITOR_TOKEN_FILE) — ingress origin audit skipped (hostname diff still runs in the 11.0 lint when a token is present)"
    return 0
  fi
  local acct tid
  acct="$(env_val CF_ACCOUNT_ID)"
  tid="$(env_val CF_TUNNEL_ID)"
  if [[ -z "$acct" || -z "$tid" ]]; then
    add_finding note cf-ingress "CF_ACCOUNT_ID/CF_TUNNEL_ID missing in $ENV_FILE — ingress origin audit skipped"
    return 0
  fi
  local body
  # /configurations endpoint: remote-config tunnels (this one) omit
  # result.config on the plain cfd_tunnel GET (verified 2026-12-06 — the old
  # endpoint parsed an empty ingress and silently "ran" over zero rules).
  body="$(curl -sS --max-time "$PROBE_TIMEOUT" -H "Authorization: Bearer $CF_TOKEN" \
    "https://api.cloudflare.com/client/v4/accounts/$acct/cfd_tunnel/$tid/configurations" 2>/dev/null || true)"
  if [[ "$body" != *'"success":true'* ]]; then
    add_finding note cf-ingress "CF tunnel fetch failed — ingress origin audit skipped" "CF API response (abridged): ${body:0:200}"
    return 0
  fi
  # Empty ingress = parse problem or remote misconfig; an audit over zero
  # rules proves nothing — flag it instead of reporting a hollow pass.
  local n_ingress
  n_ingress="$(printf '%s' "$body" | jq -r '.result.config.ingress | length' 2>/dev/null || echo 0)"
  if [[ "$n_ingress" == "0" || "$n_ingress" == "null" || -z "$n_ingress" ]]; then
    add_finding note cf-ingress "tunnel configurations response carried no ingress rules — origin audit skipped (hollow-pass guard)" "version: $(printf '%s' "$body" | jq -r '.result.version // "?"' 2>/dev/null || echo '?')"
    return 0
  fi
  # An empty expected-origin set can't be diffed against — skipping is
  # honest, flagging everything would be a false-positive storm.
  if [[ ${#CF_EXPECTED_ORIGINS[@]} -eq 0 ]]; then
    add_finding note cf-ingress "CF_EXPECTED_ORIGINS is empty — ingress origin audit skipped (configure the allowed origins in the conf)"
    return 0
  fi
  CF_INGRESS_AUDITED=1
  # Ingress is a JSON array of {hostname, path, service, ...}. Pull each
  # service origin and diff vs the expected set. python3 for robust parse.
  local bad_origins
  bad_origins="$(printf '%s' "$body" | python3 -c '
import sys, json
try:
    doc = json.load(sys.stdin)
except Exception:
    sys.exit(0)
ing = (doc.get("result") or {}).get("config") or {}
ing = ing.get("ingress") or []
expected = set(sys.argv[1].split(",")) if len(sys.argv) > 1 and sys.argv[1] else set()
for rule in ing:
    svc = rule.get("service") or ""
    if not svc:
        continue  # hostname-only rule (no service) — nothing to diff
    if not svc.startswith(("http://", "https://")):
        continue  # terminal action (e.g. the http_status:404 catch-all), not a proxy origin
    if svc not in expected:
        print("%s\t%s" % (rule.get("hostname") or "?", svc))
' "$(IFS=,; echo "${CF_EXPECTED_ORIGINS[*]:-}")" || true)"
  if [[ -n "$bad_origins" ]]; then
    while IFS=$'\t' read -r host svc; do
      [[ -n "$svc" ]] || continue
      add_finding critical cf-ingress "unknown ingress origin on the CF tunnel: $svc (host $host) — not in CF_EXPECTED_ORIGINS = a new public path bypassing the reviewed edge (P0 per §9.4)" "CF tunnel ingress rule: hostname=$host service=$svc"
    done <<< "$bad_origins"
  fi
  return 0
}

# --- D8 external-probe ingestion (GitHub Actions, SEC Phase 11 §11.2) ------
# Built 2026-12-06. The homelab_probe repo runs the keyless off-LAN probes
# every 6h and uploads probe-results.json as a workflow artifact (nothing
# is committed to the repo — zero-secrets rule). This check pulls the
# latest run's artifact through the GitHub API (token from .env: GITHUB_TOKEN,
# then GITHUB_ACCESS_TOKEN) and folds the results into the daily report:
#   - any failing check      -> anomaly (NEW-prefix when it passed last run)
#   - run older than stale   -> note (GitHub cron stalled)
#   - fail -> pass recovery  -> note
#   - first run              -> baseline note
#   - checks missing vs prev -> note (probe.sh shrank)
# Best-effort: API/parse failures are notes, never a crash. Snapshot:
# $DATA_DIR/probe-last.json. First live run 2026-12-06: 28/28 pass.
check_d8_probes() {
  [[ "${PROBE_INGEST:-1}" == 1 ]] || return 0
  local token="" v
  for v in GITHUB_TOKEN GITHUB_ACCESS_TOKEN; do
    token="$(env_val "$v" 2>/dev/null || true)"
    [[ -n "$token" ]] && break
  done
  if [[ -z "$token" ]]; then
    add_finding note d8-probes "no GitHub token (GITHUB_TOKEN / GITHUB_ACCESS_TOKEN in $ENV_FILE) — external probe ingestion skipped"
    return 0
  fi
  local repo="${GITHUB_PROBE_REPO:-choukalos/homelab_probe}"
  local runs_json run_id created conclusion age_s
  runs_json="$(curl -sS --max-time "$PROBE_TIMEOUT" -H "Authorization: Bearer $token" \
    "https://api.github.com/repos/$repo/actions/runs?per_page=1" 2>/dev/null || true)"
  run_id="$(printf '%s' "$runs_json" | jq -r '.workflow_runs[0].id // empty' 2>/dev/null || true)"
  if [[ -z "$run_id" ]]; then
    add_finding note d8-probes "could not list workflow runs for $repo — external probe ingestion skipped" "abridged: ${runs_json:0:150}"
    return 0
  fi
  created="$(printf '%s' "$runs_json" | jq -r '.workflow_runs[0].created_at // ""' 2>/dev/null || true)"
  conclusion="$(printf '%s' "$runs_json" | jq -r '.workflow_runs[0].conclusion // empty' 2>/dev/null || true)"
  local stale_hours="${PROBE_INGEST_STALE_HOURS:-13}"
  age_s=$(( $(date -u +%s) - $(date -u -d "$created" +%s 2>/dev/null || echo 0) ))
  if (( age_s > stale_hours * 3600 )); then
    add_finding note d8-probes "latest probe run is $((age_s / 3600))h old (>${stale_hours}h) — GitHub cron appears stalled (last: $created, conclusion: ${conclusion:-none})"
  fi
  local arts aid
  arts="$(curl -sS --max-time "$PROBE_TIMEOUT" -H "Authorization: Bearer $token" \
    "https://api.github.com/repos/$repo/actions/runs/$run_id/artifacts" 2>/dev/null || true)"
  aid="$(printf '%s' "$arts" | jq -r '.artifacts[0].id // empty' 2>/dev/null || true)"
  if [[ -z "$aid" ]]; then
    add_finding note d8-probes "no artifact on latest run $run_id — ingestion skipped"
    return 0
  fi
  if ! curl -sSL --max-time "$PROBE_TIMEOUT" -H "Authorization: Bearer $token" \
      "https://api.github.com/repos/$repo/actions/artifacts/$aid/zip" \
      -o "$FINDINGS_DIR/probe.zip" 2>/dev/null; then
    add_finding note d8-probes "artifact download failed (run $run_id) — ingestion skipped"
    return 0
  fi
  local out
  out="$(python3 - "$FINDINGS_DIR/probe.zip" "$DATA_DIR/probe-last.json" "$run_id" <<'PYEOF' 2>/dev/null || true
import json, os, sys, zipfile

zpath, snap_path, run_id = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    with zipfile.ZipFile(zpath) as z:
        cur = json.loads(z.read("probe-results.json"))
        if not isinstance(cur, dict) or not isinstance(cur.get("checks"), list):
            raise ValueError("probe-results.json must contain an object with a checks list")
except Exception as e:
    print("note\td8-probes\tartifact parse failed: %s" % e)
    sys.exit(0)

checks = cur.get("checks") or []
by_name = {c.get("check"): c for c in checks if isinstance(c, dict)}
fails = [c for c in checks if isinstance(c, dict) and c.get("status") != "pass"]

first = not os.path.exists(snap_path)
prev = {}
if not first:
    try:
        prev = {c.get("check"): c for c in (json.load(open(snap_path)).get("checks") or []) if isinstance(c, dict)}
    except Exception:
        prev, first = {}, True

run_ts = cur.get("run") or run_id
for c in fails:
    was = (prev.get(c.get("check")) or {}).get("status")
    tag = "NEW " if (first or was == "pass") else ""
    print("anomaly\td8-probes\t%sexternal probe FAILED: %s (expected %s, got %s)" % (tag, c.get("check"), c.get("expected"), c.get("actual")))
if not first:
    for name, c in by_name.items():
        p = prev.get(name)
        if p and p.get("status") != "pass" and c.get("status") == "pass":
            print("note\td8-probes\texternal probe recovered: %s (was %s, now %s)" % (name, p.get("actual"), c.get("actual")))
    missing = sorted(set(prev) - set(by_name))
    if missing:
        print("note\td8-probes\tprobe checks missing from latest run: %s" % ", ".join(missing))
if first:
    print("note\td8-probes\tD8 probe baseline captured: %s/%s checks pass (run %s)" % (cur.get("pass"), (cur.get("pass") or 0) + (cur.get("fail") or 0), run_ts))

os.makedirs(os.path.dirname(snap_path) or ".", exist_ok=True)
with open(snap_path, "w") as f:
    json.dump(cur, f, indent=1)
# A repeat all-pass run has no failure/recovery/missing-check lines to print.
# Emit an acknowledgement so the shell does not mistake empty stdout for a
# parser failure. The shell consumes this status line without adding a note.
passed = sum(1 for c in checks if isinstance(c, dict) and c.get("status") == "pass")
print("status\td8-probes\tingested %d/%d passing checks (run %s)" % (passed, len(checks), run_ts))
PYEOF
)"
  if [[ -z "$out" ]]; then
    add_finding note d8-probes "probe artifact parse produced no output (zip/python failure?) — ingestion skipped" "run $run_id"
    return 0
  fi
  local sev2 name2 detail2
  while IFS=$'\t' read -r sev2 name2 detail2; do
    [[ -n "$sev2" ]] || continue
    [[ "$sev2" == "status" ]] && continue
    add_finding "$sev2" "$name2" "$detail2"
  done <<<"$out"
  return 0
}

# --- Report rendering ------------------------------------------------------
render_findings() {
  local file="$1"
  local sev check detail evn
  while IFS=$'\t' read -r sev check detail evn; do
    [[ -n "$sev" ]] || continue
    printf '### [%s] %s: %s\n\n' "$sev" "$check" "$detail"
    if [[ -n "$evn" && -f "$FINDINGS_DIR/evidence_$evn.txt" ]]; then
      printf '```\n%s\n```\n\n' "$(cat "$FINDINGS_DIR/evidence_$evn.txt")"
    else
      printf '\n'
    fi
  done < "$file"
}

main() {
  mkdir -p -m 755 "$REPORTS_DIR" "$METRICS_DIR" "$SNAP_DIR"
  : > "$FINDINGS_DIR/tls-rows"; : > "$FINDINGS_DIR/cve-rows"

  if ! parse_registry; then
    REGISTRY_OK=0
    add_finding critical registry "registry unreadable: $REGISTRY — probe/TLS/CVE/lint checks skipped" "$(cat "$FINDINGS_DIR/registry.err" 2>/dev/null || true)"
  else
    REGISTRY_OK=1
    mapfile -t DOMAINS < <(awk -F'\t' '$1 == "DOMAIN" { print $2 }' "$FINDINGS_DIR/registry.tsv" | sort -u)
  fi

  load_key
  local d
  if [[ $REGISTRY_OK -eq 1 ]]; then
    mapfile -t RESERVED_DOMAINS < <(awk -F'\t' '$1 == "RESERVED" { print $2 }' "$FINDINGS_DIR/registry.tsv" | sort -u)
    for d in "${DOMAINS[@]:-}"; do
      [[ -z "$d" ]] && continue
      check_probes "$d"
      check_tls "$d"
      # Reserved domains have no backend on purpose (502 expected): the
      # header check would only flag the CF error page — skip it.
      if ! printf '%s\n' "${RESERVED_DOMAINS[@]:-}" | grep -qxF "$d"; then
        check_headers "$d"
      fi
    done
    check_cves
  fi
  check_registry_lint
  check_log_anomalies
  check_content_integrity
  check_readonly_posture
  check_cf_tunnel_health
  check_cloudflared_version
  check_cf_ingress_audit
  check_d8_probes

  local n_anom n_note
  n_anom="$(wc -l < "$ANOMALIES")"
  n_note="$(wc -l < "$NOTES")"
  local verdict
  if [[ $n_anom -eq 0 && $n_note -eq 0 ]]; then
    verdict="CLEAN"
  elif [[ $n_note -eq 0 ]]; then
    verdict="$n_anom anomalies"
  elif [[ $n_anom -eq 0 ]]; then
    verdict="$n_note notes"
  else
    verdict="$n_anom anomalies, $n_note notes"
  fi

  # --- alerts.log (anomalies only, appended) ---
  local sev check detail evn
  while IFS=$'\t' read -r sev check detail evn; do
    [[ -n "$sev" ]] || continue
    printf '%s | %s | %s | %s\n' "$NOW_TS" "$sev" "$check" "$detail" >> "$ALERTS_LOG"
  done < "$ANOMALIES"

  # --- daily report ---
  {
    echo "# Public Surface Scan — $TODAY"
    echo
    echo "- host: $(hostname)"
    echo "- generated: $NOW_TS"
    echo "- registry: $REGISTRY"
    if [[ $REGISTRY_OK -eq 1 ]]; then
      echo "- domains: ${#DOMAINS[@]} (${DOMAINS[*]})"
    else
      echo "- domains: UNREADABLE (see registry finding)"
    fi
    echo "- mode: $([[ $OBSERVATION_MODE == 1 ]] && echo "observation (report only, nothing escalated)" || echo "active")"
    echo "- vantage: host (thor) via public DNS — full public chain (CF edge → tunnel → Caddy) except external resolver; D8 off-LAN vantage is a separate follow-up"
    echo "- verdict: $verdict"
    echo
    echo "verdict: $verdict"
    echo
    echo "## Anomalies ($n_anom)"
    echo
    if [[ $n_anom -eq 0 ]]; then
      echo "(none)"
      echo
    else
      render_findings "$ANOMALIES"
    fi
    echo "## Notes ($n_note)"
    echo
    if [[ $n_note -eq 0 ]]; then
      echo "(none)"
      echo
    else
      render_findings "$NOTES"
    fi
    echo "## Per-domain probes"
    echo
    if [[ $REGISTRY_OK -eq 1 ]]; then
      for d in "${DOMAINS[@]:-}"; do
        [[ -z "$d" ]] && continue
        echo "### $d"
        echo
        echo "| probe | expected | got | status |"
        echo "|---|---|---|---|"
        cat "$FINDINGS_DIR/rows_$d"
        echo
      done
    else
      echo "(skipped — registry unreadable)"
      echo
    fi
    echo "## TLS"
    echo
    echo "| domain | protocol | cert expires | days left | status |"
    echo "|---|---|---|---|---|"
    if [[ $REGISTRY_OK -eq 1 ]]; then
      cat "$FINDINGS_DIR/tls-rows"
    else
      echo "| (skipped) | | | | |"
    fi
    echo
    echo "## CVE cross-check (registry stack vs conf KNOWN_CVES)"
    echo
    echo "| domain | component | version | known-CVE match |"
    echo "|---|---|---|---|"
    if [[ $REGISTRY_OK -eq 1 ]]; then
      cat "$FINDINGS_DIR/cve-rows"
    else
      echo "| (skipped) | | | |"
    fi
    echo
    echo "## Registry lint"
    echo
    echo "- Caddyfile hosts ($(printf '%s\n' "$LINT_CADDY" | grep -c . || true)): $(printf '%s' "$LINT_CADDY" | tr '\n' ' ')"
    echo "- registry domains ($(printf '%s\n' "$LINT_REGISTRY" | grep -c . || true)): $(printf '%s' "$LINT_REGISTRY" | tr '\n' ' ')"
    if [[ -n "$LINT_CF" ]]; then
      echo "- CF tunnel ingress ($(printf '%s\n' "$LINT_CF" | grep -c . || true)): $(printf '%s' "$LINT_CF" | tr '\n' ' ')"
    else
      echo "- CF tunnel ingress: not checked (see findings)"
    fi
    echo
    echo "## Log anomalies (11.3 — ${LOG_WINDOW_HOURS:-24}h window, thresholds from conf)"
    echo
    if [[ "$LOG_ANOMALY_CHECKS" == 1 ]]; then
      echo "| source | signal | count | threshold |"
      echo "|---|---|---|---|"
      echo "| caddy | requests | $LOG_N_REQ | - |"
      echo "| caddy | 401 | $LOG_N_401 | per-IP > $LOG_AUTH_FAIL_PER_IP_MAX |"
      echo "| caddy | 403 | $LOG_N_403 | (with 401, per-IP) |"
      echo "| caddy | max request body | $LOG_PAYLOAD_MAX bytes | > $LOG_PAYLOAD_MAX_BYTES |"
      echo "| invest-hub-server | JWT failures | $LOG_N_JWT | > $LOG_JWT_FAIL_MAX |"
      echo "| invest-hub-server | 5xx responses | $LOG_N_5XX | > $LOG_5XX_MAX |"
      echo "| invest-hub-server | SQL errors | $LOG_N_SQL | > $LOG_SQL_ERR_MAX |"
    else
      echo "(disabled — LOG_ANOMALY_CHECKS=0)"
    fi
    echo
    echo "## Deployed-content integrity (11.4)"
    echo
    if [[ -n "$INTEGRITY_SHA" ]]; then
      echo "- deployed commit: $INTEGRITY_SHA (git-sync worktree: $INTEGRITY_WORKTREE)"
      echo "- worktree vs commit: see findings (dirty = tamper, P0)"
    else
      echo "- skipped (see findings)"
    fi
    echo
    echo "## Read-only posture (11.4 — baseline 2026-11-24: both true)"
    echo
    echo "| container | ReadonlyRootfs | mounts (source:mode) |"
    echo "|---|---|---|"
    cat "$FINDINGS_DIR/posture-rows" 2>/dev/null || echo "| (skipped) | | |"
    echo
    echo "## Cloudflare Tunnel layer (11.1)"
    echo
    echo "- cloudflared version: ${CF_RUNNING_VERSION:-unreadable}${CF_LATEST_VERSION:+ (latest: $CF_LATEST_VERSION)}"
    echo "- tunnel health (${LOG_WINDOW_HOURS:-24}h): exits='no more connections' x$CF_TUNNEL_EXITS (max $CF_TUNNEL_EXIT_MAX), reconnect/origin fails x$CF_TUNNEL_RECONNECT_FAILS (max $CF_TUNNEL_RECONNECT_MAX), container restarts: ${CF_CLOUDFLARED_RESTARTS:-?}"
    if [[ "$CF_INGRESS_AUDITED" == 1 ]]; then
      echo "- ingress origin audit: ran (origins diffed vs CF_EXPECTED_ORIGINS — see findings for any P0)"
    else
      echo "- ingress origin audit: skipped (no CF token — see findings)"
    fi
    echo
    if [[ $SUPPRESSED -gt 0 ]]; then
      echo "_suppressed by NOISE_PATTERNS: $SUPPRESSED_"
      echo
    fi
  } > "$REPORT_FILE"

  # --- Prometheus textfile metrics ---
  {
    echo "# HELP security_probe_failures_total Failed registry probes per domain (latest scan)."
    echo "# TYPE security_probe_failures_total gauge"
    for d in "${DOMAINS[@]:-}"; do
      [[ -z "$d" ]] && continue
      echo "security_probe_failures_total{domain=\"$d\"} ${PROBE_FAILS[$d]:-0}"
    done
    echo "# HELP security_surface_anomalies_total Anomalies found by the latest public-surface scan."
    echo "# TYPE security_surface_anomalies_total gauge"
    echo "security_surface_anomalies_total $n_anom"
    echo "# HELP security_surface_notes_total Notes found by the latest public-surface scan."
    echo "# TYPE security_surface_notes_total gauge"
    echo "security_surface_notes_total $n_note"
    echo "# HELP security_surface_last_run_timestamp_seconds Unix timestamp of the last public-surface scan."
    echo "# TYPE security_surface_last_run_timestamp_seconds gauge"
    echo "security_surface_last_run_timestamp_seconds $NOW_EPOCH"
    echo "# HELP security_log_signals_total Log-signal counts from the latest scan (${LOG_WINDOW_HOURS:-24}h window)."
    echo "# TYPE security_log_signals_total gauge"
    echo "security_log_signals_total{source=\"caddy\",signal=\"401\"} $LOG_N_401"
    echo "security_log_signals_total{source=\"caddy\",signal=\"403\"} $LOG_N_403"
    echo "security_log_signals_total{source=\"invest-hub-server\",signal=\"jwt_fail\"} $LOG_N_JWT"
    echo "security_log_signals_total{source=\"invest-hub-server\",signal=\"5xx\"} $LOG_N_5XX"
    echo "security_log_signals_total{source=\"invest-hub-server\",signal=\"sql_error\"} $LOG_N_SQL"
    echo "# HELP security_posture_violations_total Read-only posture violations in the latest scan."
    echo "# TYPE security_posture_violations_total gauge"
    echo "security_posture_violations_total $POSTURE_VIOLATIONS"
    echo "# HELP security_tunnel_signals_total Cloudflare tunnel health signals from the latest scan."
    echo "# TYPE security_tunnel_signals_total gauge"
    echo "security_tunnel_signals_total{signal=\"flap_exits\"} $CF_TUNNEL_EXITS"
    echo "security_tunnel_signals_total{signal=\"reconnect_fails\"} $CF_TUNNEL_RECONNECT_FAILS"
  } > "$METRICS_FILE"

  # node_exporter's textfile collector does NOT follow symlinks — keep a
  # real copy in the Phase 10 collector dir so the surface metrics are
  # scrape-ready (best-effort: a failed sync must not fail the scan).
  if [[ -n "$METRICS_SYNC_DIR" && -d "$METRICS_SYNC_DIR" ]]; then
    cp -f "$METRICS_FILE" "$METRICS_SYNC_DIR/$(basename "$METRICS_FILE")" 2>/dev/null || true
  fi

  # --- retention (90d daily / 52w weekly; snapshots keep the newest) ---
  if [[ $PRUNE -eq 1 ]]; then
    find "$REPORTS_DIR" -name 'security-surface-report-*.md' -mtime +"$RETENTION_DAILY_DAYS" -delete 2>/dev/null || true
    find "$REPORTS_DIR" -name 'security-surface-weekly-*.md' -mtime +"$((RETENTION_WEEKLY_WEEKS * 7))" -delete 2>/dev/null || true
    local -a old_snaps=()
    mapfile -t old_snaps < <(find "$SNAP_DIR" -name 'investorhub-*.txt' -mtime +"$((DB_SNAPSHOT_RETENTION_WEEKS * 7))" 2>/dev/null | sort || true)
    local newest s
    newest="$(ls -1t "$SNAP_DIR" 2>/dev/null | head -n 1 || true)"
    for s in "${old_snaps[@]:-}"; do
      [[ -z "$s" ]] && continue
      [[ "$s" == "$SNAP_DIR/$newest" ]] && continue
      rm -f "$s"
    done
  fi

  echo "surface scan complete: verdict=$verdict"
  echo "  report:  $REPORT_FILE"
  echo "  alerts:  $ALERTS_LOG (+$n_anom)"
  echo "  metrics: $METRICS_FILE"
}

main
