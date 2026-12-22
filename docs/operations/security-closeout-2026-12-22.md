# Security closeout — 2026-12-22

## Scope

Chuck refreshed the host security baseline and asked for the December
security findings to be documented without reopening the held Cloudflare
work. This record covers the baseline, the monitoring false-positive fixes,
and the proposal handoff. It is not a claim that every historical alert has
aged out of metrics.

## Baseline verified

- `/home/chuck/data/security/baseline.txt` was captured by Chuck with
  `scripts/security-baseline.sh --update` as root at
  `2026-12-22T20:56:26Z` on `thor`.
- The capture identifies `uid=0`; it contains no `UNREADABLE` listener or
  cron entries.
- A read-only comparison against the current host found **no added or
  removed containers, timers, or listener addresses**.
- The refreshed baseline reflects the intentional absence of the old
  `mem-int` throwaway container and the presence of
  `plausible-pages-export-daily.timer`. It does not confuse `mem-int` with
  the running `mcp_memory` or `qdrant` services.
- The backup-like `.env-back*` / `.env.bak*` files reported by the historical
  scan were reported deleted by Chuck; targeted checks found none. No backup
  contents were copied into Git, logs, or this record.

## Completed monitoring fixes

The following changes are in the working tree and have local verification;
they are not committed or pushed yet.

- **Portal integrity:** `scripts/security-surface-scan.sh` now uses per-command
  `safe.directory` exceptions for the actual portal worktree. This addresses
  root Git ownership warnings without disabling Git's ownership protection
  globally. Disposable clean and dirty fixtures verified that the clean
  worktree passes and genuine content changes still report tamper.
- **D8 ingestion:** an all-pass repeat run now emits an explicit ingested
  status, and malformed, stale, failed, or wrong-shaped artifacts remain
  findings. The five regression cases in
  `tests/test_security_surface_probe_ingest.py` pass.
- **Security Status queries:** both security and overview dashboards use the
  explicit Boolean-sum expression. Synthetic all-clear, one-anomaly, and
  stale-host cases returned the expected values. The live value remains `1`
  while older findings remain in metrics; it was not artificially cleared.
- **Intentional drift documentation:** `scripts/security-scan.conf` records
  the `mem-int` cleanup and the Plausible timer's origin in commit `3338146`.
  The timer is not treated as unexplained drift.

## Deferred work

- Cloudflared upgrade and tunnel/ingress verification remain on hold. They
  are tracked as open proposal
  [`tier2-cloudflared-quiet-window-update`](../../proposals/2026-12-22-tier2-cloudflared-quiet-window-update.md)
  with a matching MySQL row. No Cloudflare image, config, token, ingress, or
  probe change was made.
- No full Cloudflare-inclusive surface scan was run during the hold. The
  December 22 reports remain historical evidence; the next legitimate scan
  should use the updated scanner and a fresh root baseline comparison.
- The cumulative skill-runner histogram change and image rebuild remain a
  separate media-pipeline handoff item, not part of this security closeout.
- Dependency remediation and the other unrelated dirty files were not changed
  by this pass.

## Verification

- `python3 tests/test_security_surface_probe_ingest.py` — 5 tests passed.
- `bash -n scripts/security-surface-scan.sh` — passed.
- Dashboard JSON parsing and live provisioned-expression checks — passed.
- `git diff --check` and the pre-push security scan — passed before this
  documentation-only pass; rerun before any commit.
- Proposal file↔DB drift check with the existing admin-key environment —
  `proposal drift: 0`.
- No service restart, rebuild, Cloudflare operation, commit, or push was
  performed by this closeout record. The proposal's MySQL row was created as
  part of the requested handoff.

## Files in this closeout

- `scripts/security-surface-scan.sh`
- `scripts/security-scan.conf`
- `tests/test_security_surface_probe_ingest.py`
- `grafana/dashboards/security-monitoring.json`
- `grafana/dashboards/homelab-overview.json`
- `grafana/dashboards/README.md`
- `security_todo.md`
- `README.md`
- `proposals/README.md`
- `proposals/2026-12-22-tier2-cloudflared-quiet-window-update.md`
- `docs/operations/security-closeout-2026-12-22.md`

Unrelated pre-existing LiteLLM, telemetry, execution-metrics, test, and daily
dreamer-proposal changes remain untouched and unstaged.
