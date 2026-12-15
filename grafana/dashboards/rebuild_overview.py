#!/usr/bin/env python3
"""One-shot rebuild of homelab-overview.json (Dec 2026 dashboard refresh).

Changes:
  - Remove Services row + Container Overview panel
  - Security row: add 24h watch signals (401s, watch-healthy, posture
    violations, log signals)
  - AI Usage: add Total-work-$ (LLM+media), proxy-up, total-work barchart,
    and a vLLM local-inference quadrant (KV cache, decode tok/s p50/p90,
    prefill p50/p90, concurrency by model)
  - New Agent Work row: skill jobs, rerun rate, duration p95, memory
    writes, session ingest, harness-learning KPIs, media pipeline stats
  - GPU row: per-GPU series (matrix has 2 GPUs), $GPU_HOST variable,
    rename 'GPU Investment ROI' -> 'GPU Avg Util (1d)'
  - New Product row (MySQL datasource: Plausible KPIs)
  - Templating: + DS_MYSQL, + user, + GPU_HOST constant
  - refresh 10s -> 1m; row-title links to deep-dive dashboards
"""
import json, copy, itertools

PATH = 'grafana/dashboards/homelab-overview.json'
d = json.load(open(PATH))

_next_id = itertools.count(200)

DS_PROM = {"type": "prometheus", "uid": "${DS_PROMETHEUS}"}
DS_MYSQL = {"type": "mysql", "uid": "${DS_MYSQL}"}


def stat(title, expr, unit="short", thr=None, mapping=None, dec=None, w=4):
    steps = thr or [{"color": "green", "value": None}]
    p = {
        "id": next(_next_id), "title": title, "type": "stat",
        "datasource": DS_PROM,
        "fieldConfig": {
            "defaults": {
                "thresholds": {"mode": "absolute", "steps": steps},
                "unit": unit,
            },
            "overrides": [],
        },
        "options": {
            "colorMode": "background", "graphMode": "none",
            "justifyMode": "auto", "orientation": "auto",
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "textMode": "value_and_name",
        },
        "targets": [{"datasource": DS_PROM, "expr": expr, "legendFormat": "", "refId": "A"}],
    }
    if mapping:
        p["fieldConfig"]["defaults"]["mappings"] = mapping
    if dec is not None:
        p["fieldConfig"]["defaults"]["decimals"] = dec
    return p


def healthy_stat(title, expr, w=4):
    return stat(title, expr, w=w,
                thr=[{"color": "red", "value": None}, {"color": "green", "value": 1}],
                mapping=[{"type": "value", "options": {"0": "DOWN", "1": "OK"}}])


def ts(title, targets, unit="short", h=8, w=12, legend_mode="list"):
    return {
        "id": next(_next_id), "title": title, "type": "timeseries",
        "datasource": DS_PROM,
        "fieldConfig": {
            "defaults": {"unit": unit,
                         "custom": {"drawStyle": "line", "lineWidth": 2, "fillOpacity": 10}},
            "overrides": [],
        },
        "options": {"tooltip": {"mode": "multi"},
                    "legend": {"displayMode": legend_mode, "placement": "bottom"}},
        "targets": [{"datasource": DS_PROM, "expr": e, "legendFormat": l, "refId": r}
                    for r, e, l in targets],
    }


def barchart(title, expr, unit="short", h=8, w=12):
    return {
        "id": next(_next_id), "title": title, "type": "barchart",
        "datasource": DS_PROM,
        "fieldConfig": {"defaults": {"unit": unit}, "overrides": []},
        "options": {"legend": {"displayMode": "list", "placement": "bottom"},
                    "tooltip": {"mode": "single"}, "groupWidth": 0.7},
        "barWidth": 0.8,
        "targets": [{"datasource": DS_PROM, "expr": expr, "legendFormat": "{{user}}", "refId": "A"}],
    }


def row(title, links=None):
    r = {"id": next(_next_id), "title": title, "type": "row", "collapsed": False,
         "panels": [], "gridPos": {"h": 1, "w": 24, "x": 0, "y": 0}}
    if links:
        r["links"] = [{"asTooltip": t, "title": t, "type": "link", "url": u,
                       "targetBlank": True} for t, u in links]
    return r


OK_GREEN = [{"color": "red", "value": None}, {"color": "green", "value": 1}]

# ---------------------------------------------------------------- existing
by_title = {p.get('title'): p for p in d['panels']}

# 1. Remove Services row + Container Overview
drop_titles = {'Container Overview'}
d['panels'] = [p for p in d['panels']
               if not (p.get('title') in drop_titles
                       or (p.get('type') == 'row' and p.get('title') == 'Services'))]
by_title = {p.get('title'): p for p in d['panels']}

# 2. $user filter on the existing by-user panel
p = by_title['AI requests by user over time (5m)']
p['targets'][0]['expr'] = 'sum by (user) (increase(litellm_proxy_total_requests_metric_total{user=~"$user"}[5m]))'

# 3. GPU fixes: per-gpu series + $GPU_HOST + ROI rename
gpu_edits = {
    'GPU Utilization %':      ('DCGM_FI_DEV_GPU_UTIL{instance=~"$GPU_HOST"}', '{{gpu}}'),
    'GPU Temperature':        ('DCGM_FI_DEV_GPU_TEMP{instance=~"$GPU_HOST"}', '{{gpu}}'),
    'VRAM Usage':             ('DCGM_FI_DEV_FB_USED{instance=~"$GPU_HOST"}', '{{gpu}}'),
    'GPU Power':              ('DCGM_FI_DEV_POWER_USAGE{instance=~"$GPU_HOST"}', '{{gpu}}'),
}
for t, (expr, leg) in gpu_edits.items():
    p = by_title[t]
    p['targets'][0]['expr'] = expr
    p['targets'][0]['legendFormat'] = leg
by_title['GPU Utilization %']['fieldConfig']['defaults']['max'] = 100
by_title['GPU Utilization %']['fieldConfig']['defaults']['min'] = 0

p = by_title['GPU Utilization Over Time']
p['targets'][0]['expr'] = 'DCGM_FI_DEV_GPU_UTIL{instance=~"$GPU_HOST"}'
p['targets'][0]['legendFormat'] = 'gpu{{gpu}}'

p = by_title['GPU Temp & Power Over Time']
p['targets'][0]['expr'] = 'DCGM_FI_DEV_GPU_TEMP{instance=~"$GPU_HOST"}'
p['targets'][0]['legendFormat'] = 'gpu{{gpu}} temp'
p['targets'][1]['expr'] = 'DCGM_FI_DEV_POWER_USAGE{instance=~"$GPU_HOST"}'
p['targets'][1]['legendFormat'] = 'gpu{{gpu}} power'

p = by_title['VRAM Usage Over Time']
p['targets'][0]['expr'] = 'DCGM_FI_DEV_FB_USED{instance=~"$GPU_HOST"}'
p['targets'][0]['legendFormat'] = 'gpu{{gpu}} used'

p = by_title['GPU Investment ROI']
p['title'] = 'GPU Avg Util (1d)'
p['fieldConfig']['defaults']['unit'] = 'percent'
p['fieldConfig']['defaults']['max'] = 100
p['fieldConfig']['defaults']['min'] = 0

# ---------------------------------------------------------------- new panels

sec_extra = [
    stat('401s (24h)', 'sum(increase(caddy_unauthorized_total[24h]))'),
    healthy_stat('Key/Auth Watch Healthy',
                 'min(caddy_unauthorized_watch_healthy, litellm_key_spend_watch_healthy)', w=6),
    stat('Posture Violations', 'sum(security_posture_violations_total)',
         thr=[{"color": "green", "value": None}, {"color": "red", "value": 1}]),
    stat('Log Signals (window)', 'sum(security_log_signals_total)'),
]

ai_extra_stats = [
    stat('Total Work $ (LLM+media, range)',
         '(sum(increase(litellm_spend_metric_total{user=~"$user"}[$__range])) '
         '+ sum(increase(media_cost_usd_total{user=~"$user", stage!="storyboard"}[$__range]))) '
         'or sum(increase(litellm_spend_metric_total{user=~"$user"}[$__range]))',
         unit='currencyUSD'),
    healthy_stat('Proxy Up', 'up{job="litellm"}'),
]

vllm_panels = [
    ts('vLLM KV Cache & Queue (local)', [
        ('A', 'vllm:kv_cache_usage_perc{instance=~"$GPU_HOST"}', 'kv cache {{model_name}}'),
        ('B', 'vllm:num_requests_waiting{instance=~"$GPU_HOST"}', 'waiting {{model_name}}'),
    ], unit='percentunit'),
    ts('Generation Speed by Model — median & p90 tok/s', [
        ('A', '1 / histogram_quantile(0.5, sum by (le, model_name) '
              '(rate(vllm:request_time_per_output_token_seconds_bucket[1h])))',
         'median tok/s {{model_name}}'),
        ('B', '1 / histogram_quantile(0.9, sum by (le, model_name) '
              '(rate(vllm:request_time_per_output_token_seconds_bucket[1h])))',
         'p90 tpot -> tok/s {{model_name}}'),
    ]),
    ts('Prompt Processing (prefill) — median & p90 (s)', [
        ('A', 'histogram_quantile(0.5, sum by (le, model_name) '
              '(rate(vllm:request_prefill_time_seconds_bucket[1h])))',
         'median {{model_name}}'),
        ('B', 'histogram_quantile(0.9, sum by (le, model_name) '
              '(rate(vllm:request_prefill_time_seconds_bucket[1h])))',
         'p90 {{model_name}}'),
    ], unit='s'),
    ts('Concurrent Requests by Model (local vLLM)', [
        ('A', 'vllm:num_requests_running{instance=~"$GPU_HOST"}', 'running {{model_name}}'),
        ('B', 'vllm:num_requests_waiting{instance=~"$GPU_HOST"}', 'waiting {{model_name}}'),
    ]),
]

agent_stats_1 = [
    stat('Skill Jobs Done (24h)', 'sum(increase(skill_jobs_total{status="completed"}[24h]))'),
    stat('Skill Jobs Failed (24h)', 'sum(increase(skill_jobs_total{status=~"failed|interrupted"}[24h]))',
         thr=[{"color": "green", "value": None}, {"color": "red", "value": 1}]),
    stat('Rerun Rate (7d)',
         'sum(increase(skill_jobs_rerun_total[7d])) / clamp_min(sum(increase(skill_jobs_total[7d])), 1)',
         unit='percentunit'),
    stat('Job Duration p95 (7d)',
         'histogram_quantile(0.95, sum by (le) (rate(skill_job_duration_seconds_bucket[7d])))',
         unit='s'),
    stat('Memory Writes (7d)', 'sum(increase(memory_writeback_stored_total[7d]))'),
    stat('Sessions Ingested (7d)', 'sum(increase(sessions_ingested_total[7d]))'),
]
agent_stats_2 = [
    stat('Lessons Stored (7d)',
         'sum(increase(harness_reflection_maintenance_total{kind="lesson"}[7d]))'),
    stat('Corrections (7d)',
         'sum(increase(harness_reflection_maintenance_total{kind="correction"}[7d]))',
         thr=[{"color": "green", "value": None}, {"color": "red", "value": 1}]),
    stat('Proposals Applied %',
         'sum(proposals_total{status="applied"}) / clamp_min(sum(proposals_total), 1)',
         unit='percentunit'),
    stat('Media Cost (7d)', 'sum(increase(media_cost_usd_total[7d]))', unit='currencyUSD'),
    stat('Media Queue Depth', 'media_queue_depth'),
    healthy_stat('Media Metering Up', 'media_up'),
]
agent_charts = [
    ts('Skill Jobs by Status (1h)', [
        ('A', 'sum by (status) (increase(skill_jobs_total[1h]))', '{{status}}'),
    ], h=8, w=12),
    ts('Skill Job Duration p95 by Skill (1h)', [
        ('A', 'histogram_quantile(0.95, sum by (le, skill) '
              '(rate(skill_job_duration_seconds_bucket[1h])))', '{{skill}}'),
    ], unit='s', h=8, w=12),
]

# Product row: reuse the proven panels from product-kpis.json
pk = json.load(open('grafana/dashboards/product-kpis.json'))
pk_by_title = {p.get('title'): p for p in pk['panels']}
prod_stats = []
for t in ['Pageviews (7d)', 'Unique visitors (7d)', 'Custom events (7d)']:
    p = copy.deepcopy(pk_by_title[t])
    p['id'] = next(_next_id)
    p['datasource'] = DS_MYSQL
    for tg in p.get('targets', []):
        tg['datasource'] = DS_MYSQL
    prod_stats.append(p)
prod_charts = []
for t in ['Pageviews over time (30d)', 'By site (30d)']:
    p = copy.deepcopy(pk_by_title[t])
    p['id'] = next(_next_id)
    p['datasource'] = DS_MYSQL
    for tg in p.get('targets', []):
        tg['datasource'] = DS_MYSQL
    prod_charts.append(p)

# ---------------------------------------------------------------- assemble
sections = [
    (row('Security', [('Security Monitoring', '/d/security-monitoring-dashboard')]), [
        [(by_title['Security Status'], 4, 5), (by_title['Host Scan Anomalies (P10)'], 4, 5),
         (by_title['Surface Scan Anomalies (P11)'], 4, 5), (by_title['Host Scan Last Run'], 4, 5),
         (by_title['Surface Scan Last Run'], 4, 5),
         (by_title['Probe Failures (all domains)'], 4, 5)],
        [(p, 6, 5) for p in sec_extra],
    ]),
    (row('Servers'), [
        [(by_title['Server Status'], 4, 5), (by_title['CPU Usage %'], 4, 5),
         (by_title['Memory Usage %'], 4, 5), (by_title['Load Average (5m/15m)'], 4, 5),
         (by_title['Disk Usage %'], 4, 5), (by_title['Disk Available'], 4, 5)],
        [(by_title['CPU Usage Over Time'], 12, 7), (by_title['Memory Usage Over Time'], 12, 7)],
    ]),
    (row('AI Usage', [('AI Work & Spend', '/d/ai-work-spend'),
                      ('LiteLLM Model Health', '/d/litellm-model-health')]), [
        [(by_title['Total $ Spend (range)'], 4, 5), (ai_extra_stats[0], 4, 5),
         (by_title['Total Tokens (range)'], 4, 5), (by_title['Avg Latency (range)'], 4, 5),
         (by_title['Failed Requests (range)'], 4, 5), (ai_extra_stats[1], 4, 5)],
        [(by_title['AI requests by user over time (5m)'], 24, 8)],
        [(barchart('Total Work $ by User (range)',
                   '(sum by (user) (increase(litellm_spend_metric_total{user=~"$user"}[$__range])) '
                   '+ sum by (user) (increase(media_cost_usd_total{user=~"$user", stage!="storyboard"}[$__range]))) '
                   'or sum by (user) (increase(litellm_spend_metric_total{user=~"$user"}[$__range]))',
                   unit='currencyUSD'), 12, 8),
         (vllm_panels[0], 12, 8)],
        [(vllm_panels[1], 12, 8), (vllm_panels[2], 12, 8)],
        [(vllm_panels[3], 12, 8)],
    ]),
    (row('Agent Work', [('Harness Learning', '/d/harness-learning-dashboard'),
                        ('Harness Execution', '/d/harness-execution-p2-1')]), [
        [(p, 4, 5) for p in agent_stats_1],
        [(p, 4, 5) for p in agent_stats_2],
        [(p, 12, 8) for p in agent_charts],
    ]),
    (row('API Keys'), [
        [(by_title['Active Keys'], 8, 5), (by_title['Total Spend (30d)'], 8, 5),
         (by_title['Top Spend Key'], 8, 5)],
        [(by_title['Top 3 Spend by Key (30d)'], 24, 7)],
    ]),
    (row('GPU Metrics'), [
        [(by_title['GPU Utilization %'], 4, 7), (by_title['GPU Temperature'], 4, 7),
         (by_title['VRAM Usage'], 4, 7), (by_title['GPU Power'], 4, 7),
         (by_title['GPU Investment ROI'], 8, 7)],
        [(by_title['GPU Utilization Over Time'], 8, 7),
         (by_title['GPU Temp & Power Over Time'], 8, 7),
         (by_title['VRAM Usage Over Time'], 8, 7)],
    ]),
    (row('Product', [('Product KPIs', '/d/product-kpis-dashboard'),
                     ('Roadtrip Usage', '/d/roadtrip-usage-dashboard')]), [
        [(p, 8, 5) for p in prod_stats],
        [(prod_charts[0], 12, 8), (prod_charts[1], 12, 8)],
    ]),
]

# ---------------------------------------------------------------- layout
out = []
y = 0
for rowp, grid in sections:
    rowp['gridPos'] = {"h": 1, "w": 24, "x": 0, "y": y}
    out.append(rowp)
    y += 1
    for row_panels in grid:
        x = 0
        maxh = 1
        for p, w, h in row_panels:
            p['gridPos'] = {"h": h, "w": w, "x": x, "y": y}
            out.append(p)
            x += w
            maxh = max(maxh, h)
        y += maxh
d['panels'] = out

# ---------------------------------------------------------------- top-level
d['refresh'] = '1m'
d['tags'] = ['homelab', 'overview', 'monitoring']

# templating: keep DS_PROMETHEUS, add DS_MYSQL + user + GPU_HOST
tv = d['templating']['list']
tv[:] = [v for v in tv if v.get('name') != 'DS_MYSQL']
tv.append({
    "name": "DS_MYSQL", "label": "MySQL", "type": "datasource", "query": "mysql",
    "current": {"text": "MySQL", "value": "mysql-datahub"},
    "hide": 0, "refresh": 1, "includeAll": False, "multi": False,
})
tv.append({
    "name": "user", "label": "User", "type": "query",
    "datasource": {"type": "prometheus", "uid": "${DS_PROMETHEUS}"},
    "query": "label_values(litellm_spend_metric_total, user)",
    "refresh": 2, "includeAll": True, "multi": True,
    "current": {"text": "All", "value": "$__all"}, "hide": 0,
})
tv.append({
    "name": "GPU_HOST", "label": "GPU host", "type": "constant", "query": "matrix",
    "current": {"text": "matrix", "value": "matrix"}, "hide": 1,
})

json.dump(d, open(PATH, 'w'), indent=1)
print('panels:', len(out), '| last y:', y)
for p in out:
    g = p['gridPos']
    print(f"y={g['y']:>3} x={g['x']:>2} w={g['w']:>2} h={g['h']:>2} {p['type']:<12} {p.get('title')}")
