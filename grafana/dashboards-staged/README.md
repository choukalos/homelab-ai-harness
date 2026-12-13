# grafana/dashboards-staged/ — staged-inert dashboard JSON (P3-3)

Dashboards staged here are **NOT** provisioned. The live Grafana container
(compose/compose.monitoring.yml) mounts `../grafana/dashboards` (ro) and
provisions it every 30 s (`grafana/provisioning/dashboards/dashboards.yml`);
this directory is deliberately OUTSIDE that mount, so nothing here can reach
the live stack until Chuck moves it.

## harness-execution.json (P2-1 panels, deferred here from P2-1)

Small Grafana panel set over the skill-runner `/metrics` surfaces
(`task_first_pass_success_total`, `skill_jobs_total`,
`skill_job_duration_seconds`, `task_qa_rounds_histogram`), scraped by
VictoriaMetrics. Deferred from P2-1/P1-3a with reason (staged compose/stack
changes are P3-3 scope; the data surfaces were already ready).

## Activation (Chuck's call — Left for Chuck)

1. Review the JSON (uids/titles/queries).
2. `cp grafana/dashboards-staged/harness-execution.json grafana/dashboards/`
3. Wait ≤30 s (provisioning scan) or restart grafana; open
   http://192.168.4.54:3001/d/harness-execution-p2-1.

No compose change and no grafana recreate is required for the copy step
(the dashboards dir is already mounted); the recreate only becomes relevant
if the provisioning path itself changes.
