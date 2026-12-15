#!/usr/bin/env bash
# =====================================================================
# security-scan.sh — daily baseline-diff security scan (SEC Phase 10).
#
# Diffs live host state against the baseline written by
# scripts/security-baseline.sh and reports deviations. Drift IS the
# signal: a new listener, a new UID>=1000 user, a new crontab, a new
# container, a mail binary appearing, outbound SMTP — each is a finding.
#
# Usage:
#   scripts/security-scan.sh                full scan (paths from conf)
#   scripts/security-scan.sh --data-dir D   use D (baseline at D/baseline.txt,
#                                           reports/alerts/metrics under D)
#   scripts/security-scan.sh --baseline F   use baseline file F
#   scripts/security-scan.sh --no-prune     skip retention pruning (testing)
#
# Writes (under the data dir, default /home/chuck/data/security):
#   reports/security-report-YYYY-MM-DD.md   daily report (overwrites today's)
#   alerts.log                              one line per ANOMALY, appended:
#                                           ts | severity | check | detail
#   metrics/security_scan.prom              Prometheus textfile metrics
# Everything else is read-only. Best run as root (auth.log, cron spool,
# full ss process info); a non-root run marks unreadable sources
# UNREADABLE and skips them — honest, never silent.
#
# Observation mode (OBSERVATION_MODE=1 in security-scan.conf, first 2
# weeks): findings are reported but nothing is escalated. Flipping to 0
# is a config edit, not a code change.
#
# Guest-surface assertions (guest-access plan rev 2 item 13 / H4, 2026-12-10):
# check_guest_surface() adds four static regression groups — guest-allowlist,
# guest-vision, guest-memory-acl, guest-budget — so future changes can't
# silently widen guest access. See the function for the per-group contract.
#
# Repo-hygiene assertion (proposal 2026-12-13-repo-tmp-artifact-guard;
# false-positive follow-up 2026-12-15): check_repo_hygiene() is the ONLY
# group that changes the exit code — the scan exits 1 when scratch
# artifacts are present under the repo root: tmp/ directories, *.bak*
# files, untracked handoff/plan/verification markdown OUTSIDE docs/,
# transcript files. Scratch/handoff artifacts belong in
# /home/chuck/workspace, never under the checked-in tree. REPO_HYGIENE_
# EXCLUDES (conf) lists grep -E patterns of repo-relative paths to skip
# (default: ^litellm/backups/ — the sanctioned config-apply rollback
# backups). REPO_HYGIENE_TOOL_OUTPUT (conf) lists tool-output paths that
# are durable by design, not scratch (default: ^tmp/pi-long-task/ — the
# Pi Long Task tool's durable output directory); a tmp/ directory whose
# entire content is tool output is not flagged. REPO_HYGIENE_REPO
# overrides the scanned root for fixture tests.
# =====================================================================
set -euo pipefail

# Byte-order collation for sort/comm/grep: locale collation breaks comm's
# "sorted input" assumption and makes diff results locale-dependent.
# All output here is machine-oriented (reports, logs, metrics).
export LC_ALL=C

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF="$SCRIPT_DIR/security-scan.conf"
# Pre-declare the conf arrays so ${#arr[@]} is safe under set -u whether or
# not the conf exists / sets them.
KNOWN_IPS=()
SMTP_PORTS=()
MAIL_TOOLS=()
CDN_CIDRS=()
NOISE_PATTERNS=()
REPO_HYGIENE_EXCLUDES=()
REPO_HYGIENE_TOOL_OUTPUT=()
if [[ -f "$CONF" ]]; then
  # shellcheck source=/dev/null
  . "$CONF"
fi

SEC_DATA_DIR="${SEC_DATA_DIR:-/home/chuck/data/security}"
DATA_DIR="$SEC_DATA_DIR"
BASELINE_FILE=""
PRUNE=1
OBSERVATION_MODE="${OBSERVATION_MODE:-1}"
BASELINE_STALE_DAYS="${BASELINE_STALE_DAYS:-30}"
# Defaults if the conf is absent (or omits them).
if [[ ${#KNOWN_IPS[@]} -eq 0 ]]; then
  KNOWN_IPS=(10.8.0.2 192.168.4.0/22)  # home LAN: single /22 segment (D4 resolved 2026-11-28)
fi
if [[ ${#SMTP_PORTS[@]} -eq 0 ]]; then
  SMTP_PORTS=(25 465 587)
fi
if [[ ${#MAIL_TOOLS[@]} -eq 0 ]]; then
  MAIL_TOOLS=(sendmail msmtp ssmtp mail mutt swaks postfix)
fi
if [[ ${#CDN_CIDRS[@]} -eq 0 ]]; then
  CDN_CIDRS=()
fi
if [[ ${#NOISE_PATTERNS[@]} -eq 0 ]]; then
  NOISE_PATTERNS=()
fi
RETENTION_DAILY_DAYS="${RETENTION_DAILY_DAYS:-90}"
RETENTION_WEEKLY_WEEKS="${RETENTION_WEEKLY_WEEKS:-52}"
GUEST_SCAN_ENABLED="${GUEST_SCAN_ENABLED:-1}"
REPO_HYGIENE_ENABLED="${REPO_HYGIENE_ENABLED:-1}"
# Fixture-test override: scan a different root instead of the repo (same
# idea as the GUEST_SCAN_* overrides; documented in security-scan.conf).
REPO_HYGIENE_REPO="${REPO_HYGIENE_REPO:-}"
REPO_HYGIENE_FAILED=0
if [[ ${#REPO_HYGIENE_EXCLUDES[@]} -eq 0 ]]; then
  # Sanctioned exception: scripts/litellm-config-apply.sh writes rollback
  # backups to litellm/backups/ (gitignored by design). Without this they
  # would be flagged as *.bak* scratch on every scan. Adjust in the conf.
  REPO_HYGIENE_EXCLUDES=('^litellm/backups/')
fi
if [[ ${#REPO_HYGIENE_TOOL_OUTPUT[@]} -eq 0 ]]; then
  # Tool output, not scratch: the Pi Long Task tool's durable output
  # directory (tmp/pi-long-task/<run-id>/TODO.md + TASK_RESULT.md). False-
  # positive follow-up to proposal 2026-12-13-repo-tmp-artifact-guard.
  REPO_HYGIENE_TOOL_OUTPUT=('^tmp/pi-long-task/')
fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --data-dir) DATA_DIR="${2:?--data-dir needs a path}"; shift 2 ;;
    --baseline) BASELINE_FILE="${2:?--baseline needs a path}"; shift 2 ;;
    --no-prune) PRUNE=0; shift ;;
    -h|--help) sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown arg: $1 (see --help)" >&2; exit 2 ;;
  esac
done
[[ -n "$BASELINE_FILE" ]] || BASELINE_FILE="$DATA_DIR/baseline.txt"

REPORTS_DIR="$DATA_DIR/reports"
ALERTS_LOG="$DATA_DIR/alerts.log"
METRICS_DIR="$DATA_DIR/metrics"
METRICS_FILE="$METRICS_DIR/security_scan.prom"
TODAY="$(date -u +%Y-%m-%d)"
NOW_TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
NOW_EPOCH="$(date -u +%s)"
REPORT_FILE="$REPORTS_DIR/security-report-$TODAY.md"

# --- Findings bookkeeping ---------------------------------------------
# Each finding: severity<TAB>check<TAB>detail in ANOMALIES/NOTES,
# evidence in $FINDINGS_DIR/evidence_NN.txt (referenced by index).
FINDINGS_DIR="$(mktemp -d /tmp/security-scan.XXXXXX)"
ANOMALIES="$FINDINGS_DIR/anomalies"
NOTES="$FINDINGS_DIR/notes"
: > "$ANOMALIES"; : > "$NOTES"
EVIDENCE_N=0
SUPPRESSED=0

cleanup() { rm -rf "$FINDINGS_DIR"; }
trap cleanup EXIT

# add_finding SEVERITY CHECK DETAIL [EVIDENCE...]
add_finding() {
  local sev="$1" check="$2" detail="$3"; shift 3
  local evidence="${*:-}"
  # Noise suppression (post-observation tuning is a conf edit).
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

# --- IP helpers ---------------------------------------------------------
ip2int() { local IFS=. ; local -a o=($1); echo $(( (o[0] << 24) + (o[1] << 16) + (o[2] << 8) + o[3] )); }

in_cidr() { # $1=ip $2=cidr-or-ip
  local ip="$1" cidr="$2"
  if [[ "$cidr" == */* ]]; then
    local net="${cidr%/*}" mask="${cidr#*/}" shift
    shift=$((32 - mask))
    (( ( $(ip2int "$ip") >> shift ) == ( $(ip2int "$net") >> shift ) ))
  else
    [[ "$ip" == "$cidr" ]]
  fi
}

ip_known() { local ip="$1" k; for k in "${KNOWN_IPS[@]}"; do in_cidr "$ip" "$k" && return 0; done; return 1; }

ip_internal() { # loopback / RFC1918 / link-local / ULA — not "external"
  local ip="$1"
  [[ "$ip" == 127.* || "$ip" == 10.* || "$ip" == 169.254.* || "$ip" == 192.168.* ]] && return 0
  if [[ "$ip" == 172.* ]]; then
    # 172.16.0.0/12: the SECOND octet is 16..31
    local rest
    rest="${ip#*.}"
    local o2
    o2="${rest%%.*}"
    if (( o2 >= 16 && o2 <= 31 )); then return 0; fi
  fi
  # IPv6 loopback / link-local / ULA
  [[ "$ip" == "::1" || "$ip" == fe80* || "$ip" == fc* || "$ip" == fd* ]] && return 0
  return 1
}

ip_cdn() { local ip="$1" c; for c in "${CDN_CIDRS[@]:-}"; do [[ -z "$c" ]] && continue; in_cidr "$ip" "$c" && return 0; done; return 1; }

# --- Baseline section reader -------------------------------------------
# baseline_section NAME -> prints the lines of the "== NAME ==" section
baseline_section() {
  awk -v sec="$1" '$0 == "== " sec " ==" { f=1; next } /^== / { f=0 } f' "$BASELINE_FILE"
}

# --- Live-state helpers (same normalization as the baseline script) -----
live_listeners() {
  ss -tln 2>/dev/null | awk 'NR > 1 { print $1, $4 }' || true
}

live_users() {
  getent passwd | awk -F: '$3 >= 1000 && $1 != "nobody" { print $1 }'
}

live_containers() {
  docker ps -a --format '{{.Names}}\t{{.Image}}' 2>/dev/null | sort || true
}

live_timers() {
  systemctl list-timers --all --no-pager --no-legend --plain 2>/dev/null \
    | awk 'NF >= 5 { print $(NF - 1) }' | sort -u || true
}

cron_file() {
  if [[ -r "$1" ]]; then
    echo "FILE $1 $(sha256sum "$1" | awk '{print $1}')"
  elif [[ -e "$1" ]]; then
    echo "UNREADABLE $1"
  else
    echo "MISSING $1"
  fi
}

cron_dir() {
  local f n=0
  if [[ ! -d "$1" ]]; then echo "MISSING $1"; return 0; fi
  if [[ ! -r "$1" ]]; then echo "UNREADABLE $1"; return 0; fi
  for f in "$1"/*; do
    [[ -e "$f" ]] || continue
    n=1
    cron_file "$f"
  done
  [[ $n -eq 0 ]] && echo "EMPTY $1"
  return 0
}

live_cron() {
  cron_file /etc/crontab
  cron_dir /etc/cron.d
  cron_dir /var/spool/cron/crontabs
}

# --- Checks --------------------------------------------------------------

check_authlog() {
  local auth_log="/var/log/auth.log"
  local cutoff
  cutoff="$(date -u -d '24 hours ago' +%Y-%m-%dT%H:%M:%S)"
  if [[ ! -r "$auth_log" ]]; then
    add_finding note authlog "auth.log unreadable (run as root for the auth check)"
    return 0
  fi
  # ISO timestamps sort lexicographically — a 24h window is a prefix compare.
  local lines
  lines="$(grep -E 'Failed password|Invalid user' "$auth_log" 2>/dev/null \
    | awk -v c="$cutoff" '{ ts = substr($0, 1, 19); if (ts >= c) print }' || true)"
  local total=0 unknown=0
  local -A known_counts=()
  local ip
  if [[ -n "$lines" ]]; then
    total="$(printf '%s\n' "$lines" | wc -l)"
    while IFS= read -r line; do
      ip="$(printf '%s' "$line" | awk '{ for (i = 1; i <= NF; i++) if ($i == "from") print $(i + 1) }')"
      if ip_known "${ip:-}"; then
        known_counts["${ip:-unknown}"]=$(( ${known_counts["${ip:-unknown}"]:-0} + 1 ))
      else
        unknown=$((unknown + 1))
        add_finding anomaly authlog "failed/invalid login from UNKNOWN ip ${ip:-?} (last 24h)" "$line"
      fi
    done < <(printf '%s\n' "$lines")
  fi
  AUTH_TOTAL="$total"
  AUTH_UNKNOWN="$unknown"
  AUTH_KNOWN_LINE=""
  local k
  for k in "${!known_counts[@]}"; do
    AUTH_KNOWN_LINE+="$k=${known_counts[$k]} "
  done
  return 0
}

check_port_diff() {
  (( HAS_BASELINE )) || return 0
  local base live
  base="$(baseline_section LISTENERS | awk '$1 == "LISTEN" { print $2 }' | sort -u)"
  if [[ -z "$base" ]]; then
    add_finding note port-diff "baseline has no LISTENERS data (ss UNAVAILABLE at capture) — port diff skipped"
    return 0
  fi
  live="$(live_listeners | awk '{ print $2 }' | sort -u)"
  local item
  while IFS= read -r item; do
    [[ -n "$item" ]] || continue
    add_finding anomaly port-diff "new listener $item (not in baseline)" "live ss -tln: $item"
  done < <(comm -13 <(printf '%s\n' "$base") <(printf '%s\n' "$live"))
  while IFS= read -r item; do
    [[ -n "$item" ]] || continue
    add_finding anomaly port-diff "removed listener $item (in baseline, gone from live)" "baseline: $item"
  done < <(comm -23 <(printf '%s\n' "$base") <(printf '%s\n' "$live"))
  return 0
}

check_outbound() {
  local out
  if ! out="$(ss -tn state established 2>/dev/null)"; then
    add_finding note outbound "ss -tn unavailable — outbound check skipped"
    return 0
  fi
  local peer port
  # SMTP outbound = immediate anomaly (this host must never send mail).
  local smtp_lines=""
  while IFS= read -r peer; do
    [[ -n "$peer" ]] || continue
    port="${peer##*:}"
    local p
    for p in "${SMTP_PORTS[@]}"; do
      if [[ "$port" == "$p" ]]; then
        smtp_lines+="$peer
"
      fi
    done
  done < <(printf '%s\n' "$out" | awk 'NR > 1 { print $4 }')
  if [[ -n "$smtp_lines" ]]; then
    add_finding critical outbound-smtp "ESTAB connections on SMTP port(s) ${SMTP_PORTS[*]} — this host must never send mail" "$smtp_lines"
  fi
  # External (public) peers not in the CDN/CF allowlist -> note.
  local -A ext=()
  while IFS= read -r peer; do
    local host="${peer%:*}"
    [[ -n "$host" ]] || continue
    [[ "$host" == \[* ]] && host="${host:1:${#host}-2}"
    ip_internal "$host" && continue
    ip_cdn "$host" && continue
    ext["$host"]=$(( ${ext["$host"]:-0} + 1 ))
  done < <(printf '%s\n' "$out" | awk 'NR > 1 { print $4 }')
  local h
  for h in $(printf '%s\n' "${!ext[@]}" | sort); do
    add_finding note outbound "external peer $h (${ext[$h]} established conn(s)) — not LAN/CDN"
  done
  return 0
}

check_account_cron_timer_drift() {
  (( HAS_BASELINE )) || return 0
  local base_users base_cron base_timers
  base_users="$(baseline_section USERS | cut -d: -f1 | sort -u)"
  local lu lc lt u
  lu="$(live_users | sort -u)"
  while IFS= read -r u; do
    [[ -n "$u" ]] || continue
    add_finding anomaly account-drift "new UID>=1000 user: $u (not in baseline)" "getent passwd: $u"
  done < <(comm -13 <(printf '%s\n' "$base_users") <(printf '%s\n' "$lu"))

  base_cron="$(baseline_section CRON | sort)"
  lc="$(live_cron | sort)"
  local line spool_live spool_base
  # Privilege guard: a non-root scan sees the cron spool as UNREADABLE while
  # a root-captured baseline has real entries — diffing them produces
  # spurious drift. Be honest: note it and skip the cron diff.
  spool_live="$(printf '%s\n' "$lc" | grep -c '^UNREADABLE /var/spool/cron/crontabs$' || true)"
  spool_base="$(printf '%s\n' "$base_cron" | grep -c '^UNREADABLE /var/spool/cron/crontabs$' || true)"
  if (( spool_live == 1 && spool_base == 0 )); then
    add_finding note cron-drift "cron spool unreadable (non-root scan) vs root baseline — cron diff skipped; re-run as root for the full check"
  else
    while IFS= read -r line; do
      [[ -n "$line" ]] || continue
      add_finding anomaly cron-drift "cron state changed: $line" "live cron state vs baseline"
    done < <(comm -13 <(printf '%s\n' "$base_cron") <(printf '%s\n' "$lc"))
    while IFS= read -r line; do
      [[ -n "$line" ]] || continue
      add_finding note cron-drift "cron entry gone from live: $line"
    done < <(comm -23 <(printf '%s\n' "$base_cron") <(printf '%s\n' "$lc"))
  fi

  base_timers="$(baseline_section TIMERS | sort -u)"
  lt="$(live_timers)"
  local t
  while IFS= read -r t; do
    [[ -n "$t" ]] || continue
    add_finding anomaly timer-drift "new systemd timer: $t (not in baseline)" "systemctl list-timers: $t"
  done < <(comm -13 <(printf '%s\n' "$base_timers") <(printf '%s\n' "$lt"))
  return 0
}

check_container_drift() {
  (( HAS_BASELINE )) || return 0
  local base live name
  base="$(baseline_section CONTAINERS | sort)"
  live="$(live_containers)"
  while IFS= read -r line; do
    [[ -n "$line" ]] || continue
    name="$(printf '%s' "$line" | cut -f1)"
    add_finding anomaly container-drift "new/renamed container: $name (not in baseline)" "docker ps -a: $line"
  done < <(comm -13 <(printf '%s\n' "$base") <(printf '%s\n' "$live") | cut -f1)
  while IFS= read -r name; do
    [[ -n "$name" ]] || continue
    add_finding anomaly container-drift "container gone: $name (in baseline, not in docker ps -a)"
  done < <(comm -23 <(printf '%s\n' "$base") <(printf '%s\n' "$live") | cut -f1)
  # Same name, different image -> note (rebuilds do this; typosquats don't).
  local bimg limg
  while IFS=$'\t' read -r name bimg; do
    [[ -n "$name" ]] || continue
    limg="$(printf '%s\n' "$live" | awk -F'\t' -v n="$name" '$1 == n { print $2 }')"
    if [[ -n "$limg" && "$limg" != "$bimg" ]]; then
      add_finding note container-drift "image changed for container $name: $bimg -> $limg"
    fi
  done < <(printf '%s\n' "$base" | awk -F'\t' '{ print $1 "\t" $2 }')
  return 0
}

check_mail_tools() {
  local t p
  for t in "${MAIL_TOOLS[@]}"; do
    if p="$(command -v "$t" 2>/dev/null)"; then
      add_finding critical mail-tool "mail tool present: $t at $p (this host should never send mail)" "command -v $t -> $p"
    fi
  done
  return 0
}

check_sensitive_files() {
  local changed
  changed="$(find /etc /usr/bin /usr/local/bin -type f -mmin -1440 2>/dev/null | head -50 || true)"
  if [[ -n "$changed" ]]; then
    local n
    n="$(printf '%s\n' "$changed" | wc -l)"
    add_finding note sensitive-files "$n file(s) under /etc,/usr/bin,/usr/local/bin modified in the last 24h" "$changed"
    if [[ -r /var/log/dpkg.log ]] && grep -q "$(date -u -d '24 hours ago' +%Y-%m-%d)" /var/log/dpkg.log 2>/dev/null; then
      add_finding note sensitive-files "dpkg activity in the last 24h — /etc changes may be package-driven (filtered context)"
    fi
  fi
  return 0
}

check_processes() {
  # Long-running (>24h) host processes not attributable to a container,
  # a system.slice unit, a user session, or init -> note. Attribution is
  # CGROUP-BASED: the kernel truncates comm to 15 chars and unit names
  # often differ from process names (systemd-journal != systemd-journald,
  # dbus-daemon != dbus.service, pid 1 is not a service at all), so
  # name-matching against 'systemctl list-units' produces mass false
  # positives. Kernel threads have cgroup "-".
  local line pid etimes comm ppid cgroup path
  while IFS= read -r line; do
    pid="$(printf '%s' "$line" | awk '{ print $1 }')"
    etimes="$(printf '%s' "$line" | awk '{ print $2 }')"
    comm="$(printf '%s' "$line" | awk '{ print $3 }')"
    ppid="$(printf '%s' "$line" | awk '{ print $4 }')"
    (( etimes > 86400 )) || continue
    [[ "$pid" == "$$" || "$pid" == "$PPID" ]] && continue
    cgroup="$(awk -F: '/^0::/{ print $3; exit }' "/proc/$pid/cgroup" 2>/dev/null)"
    [[ -n "$cgroup" ]] || continue          # raced away
    [[ "$cgroup" == "-" ]] && continue      # kernel thread (ps view)
    path="${cgroup#0::}"
    # Kernel threads sit in the ROOT cgroup ("/", not "-" in /proc/pid/cgroup)
    # and are parented to kthreadd (pid 2) or init (0). A userspace process
    # in the root cgroup with any other parent falls through to the note.
    [[ "$path" == "/" && ( "$ppid" == "2" || "$ppid" == "0" ) ]] && continue
    [[ "$path" == *docker* || "$path" == *containerd* || "$path" == *libpod* ]] && continue  # containerized
    [[ "$path" == "/init.scope" ]] && continue   # systemd itself
    [[ "$path" == /system.slice/* ]] && continue # system service (unit active iff cgroup exists)
    [[ "$path" == /user.slice/* ]] && continue   # user session/service (incl. Chuck's TUI sessions)
    add_finding note processes "long-running host process not attributable to a container, system unit, or user session: $comm (pid $pid, cgroup $path, up $((etimes / 3600))h)" "$line"
  done < <(ps -eo pid=,etimes=,comm=,ppid= --no-headers 2>/dev/null || true)
  return 0
}

check_baseline_age() {
  local age_days
  age_days=$(( (NOW_EPOCH - $(date -u -r "$BASELINE_FILE" +%s)) / 86400 ))
  if (( age_days > BASELINE_STALE_DAYS )); then
    add_finding note baseline-age "baseline is $age_days days old (stale > $BASELINE_STALE_DAYS d — drift detection is only as good as the baseline)"
  fi
  return 0
}

# --- Guest-surface assertions (guest-access plan rev 2 item 13 / H4) -----
# Static regression assertions so future changes can't silently widen guest
# access. Four groups (the check names appear in report/alerts on violation;
# a stdout line confirms all four when clean):
#   guest-allowlist   — the three guest MCP servers (mcp_search, mcp_vision,
#                       mcp_memory) back the guest group tool allowlist and
#                       still exist in litellm/config.yml, each with the F-1
#                       `extra_headers: [Authorization]` opt-in (without it
#                       guest identity collapses to the server fallback key);
#                       the key-inventory snapshot shows guest-holiday in the
#                       'guest' access group and a model restriction.
#   guest-vision      — vision guest restrictions are wired end to end:
#                       VISION_GUEST_KEYS passed by compose.mcp.yml (from
#                       the LITELLM_GUEST_KEYS aggregate), every provisioned
#                       guest key value present in that aggregate (else the
#                       refusal is inert for them — F-5 class), and BOTH
#                       guest refusal strings (local-path + URL) present in
#                       the vision server source.
#   guest-memory-acl  — memory identity wiring: MEMORY_GUEST_USER_IDS passed
#                       by compose.skill-runner.yml, every provisioned guest
#                       key var mapped in MEMORY_USER_KEYS, no family user
#                       listed in the guest audience, and a SET
#                       MEMORY_SPACES_JSON never opens the household read
#                       ACL to '*'.
#   guest-budget      — containment per the key-inventory snapshot: EVERY
#                       guest-* alias key carries a budget cap (<= $20, rev 2
#                       item 7) and a non-null expiry. Guests = any non-empty
#                       LITELLM_KEY_GUEST_* var in .env (guest-<name>
#                       convention; wired by `homelab.sh key add guest-<name>`).
# File paths are overridable via GUEST_SCAN_* env vars (documented in
# security-scan.conf) so the groups can be exercised against fixtures.
check_guest_surface() {
  (( GUEST_SCAN_ENABLED )) || return 0
  local repo="$SCRIPT_DIR/.."
  local cfg="${GUEST_SCAN_LITELLM_CONFIG:-$repo/litellm/config.yml}"
  local cmcp="${GUEST_SCAN_COMPOSE_MCP:-$repo/compose/compose.mcp.yml}"
  local cskill="${GUEST_SCAN_COMPOSE_SKILL:-$repo/compose/compose.skill-runner.yml}"
  local envf="${GUEST_SCAN_ENV_FILE:-$repo/.env}"
  local vsrv="${GUEST_SCAN_VISION_SERVER:-$repo/mcp/servers/vision/server.py}"
  local snap="${GUEST_SCAN_KEY_SNAPSHOT:-$SEC_DATA_DIR/key-inventory-snapshot.json}"
  local n_before=$(( $(wc -l < "$ANOMALIES") + $(wc -l < "$NOTES") ))

  # Provisioning: a guest is ANY non-empty LITELLM_KEY_GUEST_* var in .env
  # (guest-<name> convention; wired automatically by `homelab.sh key add
  # guest-<name>`). Guests come and go with the window: key-dependent
  # assertions only apply to provisioned guests; static wiring checks (F-1
  # header opt-in, vision refusal phrases, spaces ACLs) always run.
  local guest_vars=() gk gv
  while IFS= read -r _line; do
    [[ -n "$_line" ]] && guest_vars+=("${_line%%=*}")
  done < <(grep -E '^LITELLM_KEY_GUEST_[A-Z0-9_]+=.+' "$envf" 2>/dev/null || true)
  if (( ${#guest_vars[@]} == 0 )); then
    add_finding note guest-allowlist "no guest keys provisioned (no LITELLM_KEY_GUEST_* in .env) — key-dependent guest assertions (allowlist/budget/identity-map) skipped; static wiring checks still active"
  fi

  # -- guest-allowlist: guest MCP servers exist + F-1 header opt-in.
  local s
  for s in mcp_search mcp_vision mcp_memory; do
    if ! grep -qE "^  ${s}:" "$cfg" 2>/dev/null; then
      add_finding anomaly guest-allowlist "MCP server '$s' missing from litellm/config.yml — guest group allowlist backing broken"
      continue
    fi
    # Block = the '  <name>:' entry plus its indented body. Match the
    # '- Authorization' LIST ITEM only (a bare word grep would pass on a
    # comment mentioning the word).
    if ! awk -v srv="$s" '$0 == "  " srv ":" { f=1; next } /^  [A-Za-z_][A-Za-z0-9_]*:/ { f=0 } f' "$cfg" | grep -qE '^[[:space:]]*-[[:space:]]*Authorization[[:space:]]*$'; then
      add_finding anomaly guest-allowlist "MCP server '$s' lacks extra_headers Authorization in litellm/config.yml (F-1 regression — caller identity would not forward)"
    fi
  done

  # -- guest-allowlist + guest-budget from the key-inventory snapshot
  # (every guest-* alias key, per-key — not one fixed key).
  if (( ${#guest_vars[@]} == 0 )); then
    : # nothing provisioned — covered by the note above
  elif [[ -r "$snap" ]]; then
    local snap_lines
    snap_lines="$(python3 - "$snap" <<'PYEOF'
import json, sys, datetime
entries = json.load(open(sys.argv[1]))
guests = [k for k in entries if str(k.get("alias") or "").startswith("guest-")]
if not guests:
    print("ALLOWLIST|no guest-* keys in the inventory snapshot but guest keys are provisioned in .env — mint/wiring mismatch")
    sys.exit(0)
now = datetime.datetime.now(datetime.timezone.utc)
for k in guests:
    alias = k.get("alias")
    if "guest" not in (k.get("access_groups") or []):
        print(f"ALLOWLIST|{alias}: not in the 'guest' access group")
    models = sorted(k.get("models") or [])
    if not models:
        print(f"ALLOWLIST|{alias}: no model restriction (guest keys must be model-scoped)")
    mb = k.get("max_budget")
    if mb is None:
        print(f"BUDGET|{alias}: max_budget is null (no budget cap)")
    elif mb > 20:
        print(f"BUDGET|{alias}: max_budget {mb} exceeds the $20 cap (rev 2 item 7)")
    exp = k.get("expires")
    if not exp:
        print(f"BUDGET|{alias}: expires is null (no expiry)")
    else:
        try:
            when = datetime.datetime.fromisoformat(exp.replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=datetime.timezone.utc)
            if when < now:
                print(f"EXPIRED|{alias} key expired {exp} — revoke cleanup per docs/guest-revoke-runbook-2026-12-10.md")
        except ValueError:
            pass
PYEOF
)" || snap_lines=""
    while IFS='|' read -r grp detail; do
      case "$grp" in
        ALLOWLIST) [[ -n "$detail" ]] && add_finding anomaly guest-allowlist "$detail" ;;
        BUDGET)   [[ -n "$detail" ]] && add_finding anomaly guest-budget "$detail" ;;
        EXPIRED)  [[ -n "$detail" ]] && add_finding note guest-budget "$detail" ;;
      esac
    done <<< "$snap_lines"
  else
    add_finding note guest-allowlist "key-inventory snapshot unreadable ($snap) — guest allowlist/budget state unverifiable (run ./homelab.sh key audit --update-snapshot)"
  fi

  # -- guest-vision: restrictions wired end to end. (Per-key .env values are
  # checked in the identity block below.)
  if ! grep -qE '^[[:space:]]*- VISION_GUEST_KEYS=\$\{LITELLM_GUEST_KEYS' "$cmcp" 2>/dev/null; then
    add_finding anomaly guest-vision "VISION_GUEST_KEYS wiring missing from compose/compose.mcp.yml (expected \${LITELLM_GUEST_KEYS}) — guest vision restrictions would be inert (F-5 class)"
  fi
  local phrase
  for phrase in "URL sources are disabled for guest keys" \
                "local-path sources are disabled for guest keys"; do
    if ! grep -qF "$phrase" "$vsrv" 2>/dev/null; then
      add_finding anomaly guest-vision "vision server missing guest refusal: '$phrase' (mcp/servers/vision/server.py)"
    fi
  done

  # -- guest-memory-acl: identity + audience + spaces wiring.
  if ! grep -qE 'MEMORY_GUEST_USER_IDS=' "$cskill" 2>/dev/null; then
    add_finding anomaly guest-memory-acl "MEMORY_GUEST_USER_IDS not wired in compose/compose.skill-runner.yml — guest audience resolution broken"
  fi
  local muk gui fam msj agg
  muk="$(grep -E '^MEMORY_USER_KEYS=' "$envf" 2>/dev/null | head -1 || true)"
  agg="$(grep -E '^LITELLM_GUEST_KEYS=' "$envf" 2>/dev/null | head -1 | cut -d= -f2- || true)"
  for gk in "${guest_vars[@]-}"; do
    [[ -n "$gk" ]] || continue
    gv="$(grep -E "^${gk}=" "$envf" | head -1 | cut -d= -f2- | tr -d '\"')"
    # Identity map: some entry must point AT this var.
    if [[ "$muk" != *"=${gk}"* && "$muk" != *",${gk}"* ]]; then
      add_finding anomaly guest-memory-acl "guest key var ${gk} has no MEMORY_USER_KEYS entry — the guest would have no memory identity"
    fi
    # Aggregate list: the key value must be in LITELLM_GUEST_KEYS (vision refusals).
    if [[ -n "$gv" && ",${agg}," != *",${gv}," ]]; then
      add_finding anomaly guest-vision "guest key value ${gk} missing from LITELLM_GUEST_KEYS — mcp_vision would not recognize this guest (refusals inert for them)"
    fi
  done
  gui="$(grep -E '^MEMORY_GUEST_USER_IDS=' "$envf" 2>/dev/null | head -1 | cut -d= -f2- || true)"
  for fam in chuck dylan; do
    if [[ ",$gui," == *",$fam,"* ]]; then
      add_finding anomaly guest-memory-acl "MEMORY_GUEST_USER_IDS lists family user '$fam' — the guest audience must resolve to guest keys only"
    fi
  done
  msj="$(grep -E '^MEMORY_SPACES_JSON=' "$envf" 2>/dev/null | head -1 | cut -d= -f2- || true)"
  if [[ -n "$msj" ]] && ! python3 -c 'import json, sys; d = json.loads(sys.argv[1]); sys.exit(1 if "*" in ((d.get("household") or {}).get("read") or []) else 0)' "$msj" 2>/dev/null; then
    add_finding anomaly guest-memory-acl "MEMORY_SPACES_JSON household read ACL includes '*' — the family space would be guest-readable"
  fi

  # Stdout confirmation (assertion names visible in scan output when clean).
  local n_after=$(( $(wc -l < "$ANOMALIES") + $(wc -l < "$NOTES") ))
  if (( n_after == n_before )); then
    echo "guest-surface: 4/4 groups OK (guest-allowlist, guest-vision, guest-memory-acl, guest-budget)"
  fi
  return 0
}

# --- Repo-hygiene assertion (proposal 2026-12-13-repo-tmp-artifact-guard) ---
# Scratch artifacts under the repo root are a hygiene/leak risk: 2026-12-10
# Chuck flagged the repo-local tmp/ folder ("thats what we check into github
# and you may be leaking secrets/etc") and the same day's closeout cleaned
# todo/plan files out of the repo. Scratch/handoff artifacts go to
# /home/chuck/workspace, never under /home/chuck/homelab. This group is the
# scan's exit-code driver: any recorded repo-hygiene anomaly makes the whole
# scan exit 1 (other checks stay report-only, as before).
#
# Detections (repo-relative paths; REPO_HYGIENE_EXCLUDES and
# REPO_HYGIENE_TOOL_OUTPUT patterns skip them):
#   tmp/ directories        — repo-local scratch (retired 2026-12-10 per
#                             .gitignore; recurs 2026-12-13). A tmp/ whose
#                             ENTIRE content is tool output (default: the
#                             Pi Long Task tool's tmp/pi-long-task/)
#                             is durable tool output, not scratch
#                             (2026-12-15 false-positive follow-up).
#   *.bak* files            — the gitignore *.bak* family (stray backups of
#                             configs/env files); default-excluded: the
#                             sanctioned litellm/backups/ rollback chain
#   handoff/plan/verification markdown — UNTRACKED files OUTSIDE docs/ and
#                             proposals/ only (docs/ markdown such as
#                             docs/harness/HANDOVER_TEMPLATE.md is durable
#                             committed content; proposals/ is lifecycle-
#                             managed and its slugs legitimately contain
#                             these words — 2026-12-15 false-positive
#                             follow-up). Without git (e.g. a fixture copy)
#                             only root-level matches are flagged — the
#                             unambiguous scratch case.
#   transcript files        — *.jsonl (pi-session format) and
#                             *transcript*.{md,log,txt,json}
# node_modules/, .git/, and .venv/ are pruned from every find.
# NOISE_PATTERNS still applies: a suppressed finding is not counted, so the
# exit code follows the recorded (un-suppressed) findings.
repo_hygiene_excluded() { # $1 = repo-relative path
  local p="$1" x
  for x in "${REPO_HYGIENE_EXCLUDES[@]:-}"; do
    [[ -z "$x" ]] && continue
    printf '%s\n' "$p" | grep -qE "$x" && return 0
  done
  return 1
}

# Tool-output paths (durable by design, never scratch). The pattern is
# matched against the path AND the path with a trailing slash appended, so
# a directory pattern like '^tmp/pi-long-task/' also matches the directory
# entry itself, not only files underneath.
repo_hygiene_tool_output() { # $1 = repo-relative path
  local p="$1" x
  for x in "${REPO_HYGIENE_TOOL_OUTPUT[@]:-}"; do
    [[ -z "$x" ]] && continue
    printf '%s\n%s\n' "$p" "$p/" | grep -qE "$x" && return 0
  done
  return 1
}

# A directory is "tool output only" when it is empty or every direct child
# is tool output — i.e. the directory exists solely to hold tool output
# (the Pi Long Task tool's tmp/ holds tmp/pi-long-task/). Any other child
# makes the directory scratch and it is flagged as before. A find failure
# is NOT treated as clean (returns 1 = not exempt).
# $1 = repo root, $2 = repo-relative dir path.
repo_hygiene_dir_tool_output_only() {
  local root="$1" d="$2" child relchild listing
  if ! listing="$(find "$root/$d" -mindepth 1 -maxdepth 1 2>/dev/null)"; then
    return 1
  fi
  if [[ -z "$listing" ]]; then
    return 0   # empty directory: no scratch content
  fi
  while IFS= read -r child; do
    relchild="${child#"$root"/}"
    repo_hygiene_tool_output "$relchild" || return 1
  done <<< "$listing"
  return 0
}

check_repo_hygiene() {
  (( REPO_HYGIENE_ENABLED )) || return 0
  local repo="${REPO_HYGIENE_REPO:-$SCRIPT_DIR/..}"
  if ! repo="$(cd "$repo" 2>/dev/null && pwd)"; then
    add_finding note repo-hygiene "repo-hygiene scan skipped: root '$repo' not readable"
    return 0
  fi
  local rel p md_list

  # -- tmp/ directories (unless the directory's entire content is tool
  # output — e.g. the Pi Long Task tool's tmp/pi-long-task/).
  while IFS= read -r p; do
    [[ -n "$p" ]] || continue
    rel="${p#"$repo"/}"
    repo_hygiene_excluded "$rel" && continue
    repo_hygiene_dir_tool_output_only "$repo" "$rel" && continue
    add_finding anomaly repo-hygiene "scratch directory ${rel}/ under the repo root — move scratch/handoff artifacts to /home/chuck/workspace, never under the checked-in tree (proposal repo-tmp-artifact-guard; .gitignore: repo-local tmp/ retired 2026-12-10)"
  done < <(find "$repo" \( -name .git -o -name node_modules -o -name .venv \) -prune -o -type d -name tmp -print 2>/dev/null || true)

  # -- *.bak* files (the gitignore *.bak* family).
  while IFS= read -r p; do
    [[ -n "$p" ]] || continue
    rel="${p#"$repo"/}"
    repo_hygiene_excluded "$rel" && continue
    repo_hygiene_tool_output "$rel" && continue
    add_finding anomaly repo-hygiene "backup file ${rel} under the repo root — scratch backups go to /home/chuck/workspace, never under the checked-in tree (proposal repo-tmp-artifact-guard)"
  done < <(find "$repo" \( -name .git -o -name node_modules -o -name .venv \) -prune -o -type f -name '*.bak*' -print 2>/dev/null || true)

  # -- transcript files.
  while IFS= read -r p; do
    [[ -n "$p" ]] || continue
    rel="${p#"$repo"/}"
    repo_hygiene_excluded "$rel" && continue
    repo_hygiene_tool_output "$rel" && continue
    add_finding anomaly repo-hygiene "transcript file ${rel} under the repo root — session transcripts go to /home/chuck/workspace, never under the checked-in tree (proposal repo-tmp-artifact-guard)"
  done < <(find "$repo" \( -name .git -o -name node_modules -o -name .venv \) -prune -o -type f \( -name '*.jsonl' -o -iname '*transcript*.md' -o -iname '*transcript*.log' -o -iname '*transcript*.txt' -o -iname '*transcript*.json' \) -print 2>/dev/null || true)

  # -- handoff/plan/verification markdown (untracked only; tracked docs are
  # durable content; docs/ markdown such as docs/harness/HANDOVER_TEMPLATE.md
  # is durable committed content, proposals/ is lifecycle-managed — 2026-12-15
  # false-positive follow-up).
  if git -C "$repo" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    md_list="$(git -C "$repo" ls-files --others --exclude-standard 2>/dev/null \
      | grep -iE '(handoff|handover|plan|verification)[^/]*\.md$' \
      | grep -vE '^(proposals|docs)/' || true)"
  else
    # No git (fixture copy, or git refuses e.g. dubious ownership): only
    # root-level matches are unambiguous scratch.
    md_list="$(find "$repo" -maxdepth 1 -type f \( -iname '*handoff*.md' -o -iname '*handover*.md' -o -iname '*plan*.md' -o -iname '*verification*.md' \) -print 2>/dev/null || true)"
    md_list="$(printf '%s\n' "$md_list" | sed "s|^${repo%/}/||" || true)"
  fi
  while IFS= read -r rel; do
    [[ -n "$rel" ]] || continue
    repo_hygiene_excluded "$rel" && continue
    repo_hygiene_tool_output "$rel" && continue
    add_finding anomaly repo-hygiene "scratch handoff/plan/verification markdown ${rel} under the repo root — handoff/plan artifacts go to /home/chuck/workspace, never under the checked-in tree (proposal repo-tmp-artifact-guard)"
  done < <(printf '%s\n' "$md_list")

  # Stdout confirmation + exit-code driver (mirrors the guest-surface group's
  # clean-state line; violations are counted from the recorded anomalies so
  # NOISE_PATTERNS suppression fully disables a finding, exit code included).
  local n
  n="$(awk -F'\t' '$2 == "repo-hygiene"' "$ANOMALIES" | wc -l)"
  if (( n > 0 )); then
    REPO_HYGIENE_FAILED=1
    echo "repo-hygiene: $n scratch artifact(s) under $repo — scan will exit 1; move them to /home/chuck/workspace"
  else
    echo "repo-hygiene: OK (no tmp/ dirs, *.bak* files, scratch handoff/plan/verification markdown, or transcript files under $repo)"
  fi
  return 0
}

# --- Baseline diff table -------------------------------------------------
# render_diff BASE LIVE: full baseline-vs-live table for the report.
# The caller normalizes BOTH sides to the same item format (e.g. LISTENERS
# to addr:port, USERS to username). Items may contain spaces/tabs (cron
# lines, container name\timage) — line-oriented throughout, no word splitting.
render_diff() {
  local base="$1" live="$2"
  local item status rows=""
  local -A base_map=() live_map=()
  while IFS= read -r item; do
    [[ -n "$item" ]] || continue
    base_map["$item"]=1
  done < <(printf '%s\n' "$base")
  while IFS= read -r item; do
    [[ -n "$item" ]] || continue
    live_map["$item"]=1
  done < <(printf '%s\n' "$live")
  while IFS= read -r item; do
    [[ -n "$item" ]] || continue
    if [[ -n "${base_map[$item]:-}" && -n "${live_map[$item]:-}" ]]; then
      status="OK"
    elif [[ -n "${base_map[$item]:-}" ]]; then
      status="REMOVED"
    else
      status="ADDED"
    fi
    rows+="| $item | $status |"
    rows+=$'\n'
  done < <(printf '%s\n' "${!base_map[@]}" "${!live_map[@]}" | sort -u)
  printf '%s' "$rows"
}

# --- Report rendering ----------------------------------------------------
render_findings() {
  local file="$1" sev_label="$2"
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
  mkdir -p -m 755 "$REPORTS_DIR" "$METRICS_DIR"

  if [[ -f "$BASELINE_FILE" ]]; then
    HAS_BASELINE=1
  else
    HAS_BASELINE=0
    add_finding anomaly baseline-missing "baseline file missing: $BASELINE_FILE — run scripts/security-baseline.sh --update"
  fi

  check_authlog
  check_port_diff
  check_outbound
  check_account_cron_timer_drift
  check_container_drift
  check_mail_tools
  check_sensitive_files
  check_processes
  check_guest_surface
  check_repo_hygiene
  if (( HAS_BASELINE )); then
    check_baseline_age
  fi

  local n_anom n_note
  n_anom="$(wc -l < "$ANOMALIES")"
  n_note="$(wc -l < "$NOTES")"
  local verdict
  if (( n_anom == 0 && n_note == 0 )); then
    verdict="CLEAN"
  elif (( n_note == 0 )); then
    verdict="$n_anom anomalies"
  elif (( n_anom == 0 )); then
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
    echo "# Security Scan — $TODAY"
    echo
    echo "- host: $(hostname)"
    echo "- generated: $NOW_TS"
    echo "- baseline: $BASELINE_FILE"
    if [[ -f "$BASELINE_FILE" ]]; then
      echo "  (captured $(sed -nE 's/^# captured: //p' "$BASELINE_FILE" | head -n 1), age $(( (NOW_EPOCH - $(date -u -r "$BASELINE_FILE" +%s)) / 86400 ))d)"
    fi
    echo "- mode: $([[ $OBSERVATION_MODE == 1 ]] && echo "observation (report only, nothing escalated)" || echo "active")"
    echo "- verdict: $verdict"
    echo
    echo "verdict: $verdict"
    echo
    echo "## Anomalies ($n_anom)"
    echo
    if (( n_anom == 0 )); then
      echo "(none)"
      echo
    else
      render_findings "$ANOMALIES" anomaly
    fi
    echo "## Notes ($n_note)"
    echo
    if (( n_note == 0 )); then
      echo "(none)"
      echo
    else
      render_findings "$NOTES" note
    fi
    echo "## Baseline diff"
    echo
    echo "### LISTENERS"
    echo
    echo "| item (addr:port) | status |"
    echo "|---|---|"
    if (( HAS_BASELINE )); then
      render_diff "$(baseline_section LISTENERS | awk '$1 == "LISTEN" { print $2 }' | sort -u)" "$(live_listeners | awk '{ print $2 }' | sort -u)"
    else
      echo "| (no baseline) | SKIPPED |"
    fi
    echo
    echo "### USERS"
    echo
    echo "| user | status |"
    echo "|---|---|"
    if (( HAS_BASELINE )); then
      render_diff "$(baseline_section USERS | cut -d: -f1 | sort -u)" "$(live_users | sort -u)"
    else
      echo "| (no baseline) | SKIPPED |"
    fi
    echo
    echo "### CRON"
    echo
    echo "| entry | status |"
    echo "|---|---|"
    if (( HAS_BASELINE )); then
      render_diff "$(baseline_section CRON | sort -u)" "$(live_cron | sort -u)"
    else
      echo "| (no baseline) | SKIPPED |"
    fi
    echo
    echo "### TIMERS"
    echo
    echo "| timer unit | status |"
    echo "|---|---|"
    if (( HAS_BASELINE )); then
      render_diff "$(baseline_section TIMERS | sort -u)" "$(live_timers)"
    else
      echo "| (no baseline) | SKIPPED |"
    fi
    echo
    echo "### CONTAINERS"
    echo
    echo "| container (name<TAB>image) | status |"
    echo "|---|---|"
    if (( HAS_BASELINE )); then
      render_diff "$(baseline_section CONTAINERS | sort -u)" "$(live_containers)"
    else
      echo "| (no baseline) | SKIPPED |"
    fi
    echo
    echo "## auth.log (last 24h)"
    echo
    echo "auth-total: ${AUTH_TOTAL:-0}"
    echo "auth-unknown: ${AUTH_UNKNOWN:-0}"
    echo "auth-known: ${AUTH_KNOWN_LINE:-none}"
    echo
    if (( SUPPRESSED > 0 )); then
      echo "_suppressed by NOISE_PATTERNS: $SUPPRESSED_"
      echo
    fi
  } > "$REPORT_FILE"

  # --- Prometheus textfile metrics ---
  {
    echo "# HELP security_scan_anomalies_total Anomalies found by the latest security scan."
    echo "# TYPE security_scan_anomalies_total gauge"
    echo "security_scan_anomalies_total $n_anom"
    echo "# HELP security_scan_notes_total Notes found by the latest security scan."
    echo "# TYPE security_scan_notes_total gauge"
    echo "security_scan_notes_total $n_note"
    echo "# HELP security_scan_last_run_timestamp_seconds Unix timestamp of the last security scan run."
    echo "# TYPE security_scan_last_run_timestamp_seconds gauge"
    echo "security_scan_last_run_timestamp_seconds $NOW_EPOCH"
  } > "$METRICS_FILE"

  # --- retention ---
  if (( PRUNE )); then
    find "$REPORTS_DIR" -name 'security-report-*.md' -mtime +"$RETENTION_DAILY_DAYS" -delete 2>/dev/null || true
    find "$REPORTS_DIR" -name 'security-weekly-*.md' -mtime +"$((RETENTION_WEEKLY_WEEKS * 7))" -delete 2>/dev/null || true
  fi

  echo "scan complete: verdict=$verdict"
  echo "  report:  $REPORT_FILE"
  echo "  alerts:  $ALERTS_LOG (+$n_anom)"
  echo "  metrics: $METRICS_FILE"

  # repo-hygiene is the scan's exit-code driver (proposal
  # 2026-12-13-repo-tmp-artifact-guard): scratch artifacts under the repo
  # root fail the scan so the daily timer surfaces them as a failed unit.
  if (( REPO_HYGIENE_FAILED )); then
    echo "repo-hygiene: FAIL — scratch artifacts present under the repo root (see report); move them to /home/chuck/workspace"
    exit 1
  fi
}

main
