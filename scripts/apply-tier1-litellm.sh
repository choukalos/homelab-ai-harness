#!/usr/bin/env bash
# DEPRECATED 2026-12-21 — fail closed.
#
# This was the one-off apply for proposals/2026-11-19-tier1-litellm-model-
# config-pass.md. It hardcodes the pre-matrix-main model set and restores a
# compose file from git, neither of which is safe for the current config.
# Do not resurrect it for the matrix-main cutover or a legacy rollback.
#
# Use the maintained pair instead:
#   APPLY_PROBE_MODEL=matrix-main scripts/litellm-config-apply.sh
#   scripts/litellm-config-rollback.sh <backup-file>
#
# The current apply script derives expected models from YAML, validates
# blocked-alias fallback edges, snapshots before swap, and prints the exact
# rollback command. The rollback script derives its expected set from the
# backup and verifies DB-backed model reconciliation.

set -euo pipefail

printf '%s\n' \
  'FATAL: apply-tier1-litellm.sh is deprecated and refuses to run.' \
  'Use scripts/litellm-config-apply.sh for a new apply, or' \
  'scripts/litellm-config-rollback.sh <backup-file> for a config rollback.' \
  'See docs/basalt_daily_swap_runbook.md for the full operator procedure.' >&2
exit 2
