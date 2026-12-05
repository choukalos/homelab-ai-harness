#!/usr/bin/env python3
"""Creative-studio per-project spend report (studio plan P5, Q8).

Aggregates the two spend sources a creative project burns into one
Markdown report:

  1. GPU jobs — the media pipeline's durable job ledger
     (GET $MEDIA_PIPELINE_URL/jobs?status=all). Jobs carry
     `client=<project>/<unit>` tags, so attribution is by client-tag
     prefix on the project slug.
  2. LLM spend — the kanban `usage` table (task_id / project_id
     attribution): the orchestrator sessions (task + QA) for the
     project's kanban tasks.
  3. Key context — per-LiteLLM-key totals (/spend/keys) + 24h delta
     (Phase 6 spend-watch state), so the direct writer/critic calls
     (matrix-copywriter / matrix-coder invoked from task containers,
     which are NOT in the kanban usage table) are visible against the
     key that carries them.

No cap mechanism (Q8): the requesting user's LiteLLM key budget is the
hard cap; this report is visibility + per-project accounting only.

Sources (all read-only; each degrades gracefully — an unreachable source
is reported inline, never crashes the report, and the exit code is 0 as
long as at least one source answered, 1 if none did):
  - Media pipeline ledger: GET /jobs (default http://192.168.4.55:8189,
    override with MEDIA_PIPELINE_URL). On the GPU host itself
    (matrix), http://localhost:8189 also works.
  - kanban MySQL `usage` + `tasks` via `docker exec mcp_kanban node`
    (mysql2 is in the container; thor.local:3306 is not reachable from
    the host — same pattern as spend-awareness/tools/spend_check.py).
    **Thor-only** — off thor (or without the container), omit --task/
    --project and the section is skipped entirely; pass them anyway and
    the section reports the failure instead of crashing.
  - LiteLLM proxy /spend/keys (LITELLM_MASTER_KEY from homelab .env, or
    the environment) — skipped with a note when the key isn't found.
  - /home/chuck/data/security/state/key-spend-state.json (24h window)

Portable runs (e.g. GPU-only on matrix, where the ledger lives):
  MEDIA_PIPELINE_URL=http://localhost:8189 python3 creative_spend.py --slug <slug>
A copy kept on the NAS workspace share (mounted at /media-store on
matrix): /media-store/creative-studio/tools/creative_spend.py

Usage:
  python3 creative_spend.py --slug static_saints_story
  python3 creative_spend.py --slug static_saints_story --task 25
  python3 creative_spend.py --slug static_saints_story --task 25 --project 13 \
      --since 2026-11-29 --out docs/creative-studio/spend-2026-12-01.md
  python3 creative_spend.py --slug static_saints_story --json

At least one of --slug / --task / --project is required.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

HOMELAB = '/home/chuck/homelab'
ENV_FILE = os.path.join(HOMELAB, '.env')
SPEND_STATE = '/home/chuck/data/security/state/key-spend-state.json'
LITELLM_URL = os.environ.get('LITELLM_PROXY_URL', 'http://192.168.4.54:4000')
PIPELINE_URL = os.environ.get('MEDIA_PIPELINE_URL', 'http://192.168.4.55:8189').rstrip('/')


def env_get(name):
    try:
        with open(ENV_FILE) as f:
            for line in f:
                line = line.strip()
                if line.startswith(f'{name}='):
                    return line.split('=', 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return os.environ.get(name, '')


def parse_since(s):
    """ISO date/datetime or 'Nh'/'Nm'/'Nd' -> (iso_str, epoch_ms)."""
    if not s:
        return None, None
    now = datetime.now(timezone.utc)
    m = re.match(r'^(\d+)([hmd])$', s)
    if m:
        n = int(m.group(1))
        delta = {'h': timedelta(hours=n), 'm': timedelta(minutes=n),
                 'd': timedelta(days=n)}[m.group(2)]
        dt = now - delta
    else:
        for fmt in ('%Y-%m-%d', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%dT%H:%M:%SZ'):
            try:
                dt = datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
                break
            except ValueError:
                continue
        else:
            raise SystemExit(f'--since: unparseable {s!r} '
                             '(use YYYY-MM-DD, ISO datetime, or 2h/30m/7d)')
    return dt.isoformat(), int(dt.timestamp() * 1000)


# --------------------------------------------------------------- GPU jobs
def slug_variants(slug):
    """Client-tag prefix variants for a project slug.

    Tasks are free to tag jobs with the store slug verbatim
    (`static_saints_comic`) or a hyphenated form (`static-saints-comic` —
    the M1 smoke run used the latter). Match every variant so spend
    attribution never misses a run over a separator choice.
    """
    return {slug, slug.replace('_', '-'), slug.replace('-', '_')}


def pipeline_jobs(slug, since_iso, limit=200):
    """GET /jobs (status=all), filtered locally by client-tag prefix.

    The ledger's `client` filter is exact-match, and our tags are
    `<project>/<unit>` (sometimes deeper), so we pull the page and
    prefix-filter here. The ledger is durable (finished jobs survive
    restarts; result files ride 14-day retention); one page of 200 covers
    a project's run. The slug is matched against its underscore/hyphen
    variants (see slug_variants).
    """
    q = f'?status=all&limit={limit}'
    if since_iso:
        q += f'&since={urllib.parse.quote(since_iso)}'
    req = urllib.request.Request(f'{PIPELINE_URL}/jobs{q}')
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read())
    jobs = data.get('jobs', [])
    matched_variant = None
    if slug:
        variants = slug_variants(slug)
        for v in sorted(variants):
            hit = [j for j in jobs
                   if (j.get('client') or '') == v
                   or (j.get('client') or '').startswith(v + '/')]
            if hit:
                jobs = hit
                matched_variant = v
                break
        else:
            # no variant matched — return an empty page, not the full ledger
            jobs = []
    truncated = data.get('count', len(jobs)) >= limit and len(jobs) == limit
    return jobs, truncated, matched_variant


def jobs_section(jobs, truncated, matched_variant=None, slug=None):
    lines = []
    if not jobs:
        note = ('_No ledger jobs match this client prefix in the window. '
                'Check the client-tag prefix the task actually used — the '
                'ledger `client` filter is exact-match and tags are '
                '`<project>/<unit>`.')
        if slug and matched_variant is None:
            note += (f' (tried variants: ' + ', '.join(
                f'`{v}`' for v in sorted(slug_variants(slug))) + ')')
        lines.append(note + '_')
        return lines, {'jobs': 0, 'by_status': {}, 'wall_time_s': 0.0,
                       'cost_usd': 0.0}
    lines.append('| job | flow | status | client | model | dur (s) | cost (USD) | created |')
    lines.append('|---|---|---|---|---|---|---|---|')
    by_status, wall, cost = {}, 0.0, 0.0
    for j in jobs:
        st = j.get('status') or '?'
        by_status[st] = by_status.get(st, 0) + 1
        dur = float(j.get('duration_s') or 0)
        wall += dur
        c = float(j.get('cost_usd') or 0)
        cost += c
        lines.append(
            f"| `{j.get('job_id')}` | {j.get('flow') or '-'} | {st} "
            f"| {j.get('client') or '-'} | {j.get('model') or '-'} "
            f"| {dur:.1f} | {c:.4f} | {str(j.get('created') or '-')[:16]} |")
    if truncated:
        lines.append(f'\n> ⚠️ ledger page capped at 200 — totals may undercount.')
    return lines, {'jobs': len(jobs), 'by_status': by_status,
                   'wall_time_s': round(wall, 1), 'cost_usd': round(cost, 4)}


# ------------------------------------------------------- publish snapshot
def _post_multipart(url, fields, file_field, file_path, timeout=60):
    """Minimal multipart POST (same shape as the pipeline's asset API)."""
    boundary = '----creativeSpendSnapshot7d3a1'
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; '
                     f'name="{k}"\r\n\r\n{v}\r\n'.encode())
    with open(file_path, 'rb') as f:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; '
                     f'name="{file_field}"; filename="'
                     f'{os.path.basename(file_path)}"\r\n'
                     f'Content-Type: application/octet-stream\r\n\r\n'.encode())
        parts.append(f.read())
        parts.append(b'\r\n')
    parts.append(f'--{boundary}--\r\n'.encode())
    body = b''.join(parts)
    req = urllib.request.Request(url, data=body, headers={
        'Content-Type': f'multipart/form-data; boundary={boundary}'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _nas_project_root():
    """Locate the NAS workspace-share mount (the canonical project store)."""
    for root in ('/mnt/lego-media-store', '/media-store'):
        if os.path.isdir(os.path.join(root, 'creative-studio', 'projects')):
            return root
    return None


def snapshot_to_store(slug, jobs, truncated, matched_variant, since_iso):
    """Register the project's GPU-cost rollup in the project store.

    Publish-time insurance (smoke-run closeout follow-up (a)): if the
    ledger's 200-job window ever rolls a project's jobs out, the store
    keeps the durable cost record. Writes a small Markdown snapshot into
    the store as `spend/gpu-snapshot-<date>.md`.

    Route 1: the pipeline's projects asset API (validated + NAS-mirrored).
    Route 2 (fallback): direct write to the NAS workspace-share mount —
    the store IS the NAS tree (P0 flip), so a direct write lands in the
    canonical store (the M4 run's spend-report precedent). The API's
    per-kind asset-path validation doesn't allow a `spend/` root yet;
    widening it is a matrix-side pipeline change (queued as follow-up).
    """
    lines, stats = jobs_section(jobs, truncated, matched_variant, slug)
    date = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    md = [f'# GPU cost snapshot — {slug}', '',
          f'- as_of: {datetime.now(timezone.utc).isoformat(timespec="seconds")}',
          (f'- window: since {since_iso}' if since_iso
           else '- window: full durable ledger (last 200 jobs)')] + lines + ['',
          f"**GPU rollup: {stats['jobs']} jobs, "
          f"{stats['wall_time_s']} s wall-time, ${stats['cost_usd']:.4f}.**", '',
          '> Registered at publish time (creative_spend.py --snapshot). If the '
          'ledger window ever misses these jobs, this snapshot is the '
          'durable cost record. LLM spend lives in the kanban usage table — '
          'run the full report on thor for that half.']
    body = '\n'.join(md) + '\n'
    asset_path = f'spend/gpu-snapshot-{date}.md'
    # Route 1: the store API
    try:
        path = f'/tmp/creative-spend-snapshot-{slug}-{date}.md'
        with open(path, 'w') as f:
            f.write(body)
        resp = _post_multipart(f'{PIPELINE_URL}/projects/{slug}/assets',
                               {'path': asset_path}, 'file', path)
        return asset_path, {'route': 'api', 'response': resp}, stats
    except urllib.error.HTTPError as e:
        detail = ''
        try:
            detail = json.loads(e.read()).get('detail', '')
        except Exception:  # noqa: BLE001
            pass
        if 'must be under one of' not in detail:
            raise
    except urllib.error.URLError:
        raise  # ledger worked, assets didn't — surface it
    # Route 2: direct write to the canonical NAS store
    nas_root = _nas_project_root()
    if not nas_root:
        raise RuntimeError(
            f'store API rejected the spend/ path ({detail}) and no NAS '
            'workspace-share mount found (/mnt/lego-media-store or '
            '/media-store) — run from thor or matrix')
    dest_dir = os.path.join(nas_root, 'creative-studio', 'projects', slug, 'spend')
    os.makedirs(dest_dir, exist_ok=True)
    with open(os.path.join(dest_dir, os.path.basename(asset_path)), 'w') as f:
        f.write(body)
    return asset_path, {'route': 'nas-direct', 'nas_root': nas_root,
                        'api_detail': detail}, stats


# ------------------------------------------------------------- kanban LLM
KANBAN_QUERY = r"""
const mysql = require('/app/node_modules/mysql2/promise');
(async () => {
  const c = await mysql.createConnection({ host: 'thor.local', user: 'ai-kanban',
    password: process.env.KANBAN_DB_PASS, database: 'ai_kanban', connectTimeout: 5000 });
  const out = { tasks: [], usage: [] };
  const sinceMs = %s; // number, ms; 0 = no window
  if (%s !== null) {
    const [rows] = await c.query(
      'SELECT t.id, t.state, t.branch, t.project_id, LEFT(i.text, 90) title '
      + 'FROM `tasks` t LEFT JOIN `ideas` i ON i.id = t.idea_id '
      + 'WHERE t.id = %s', [ %s ]);
    out.tasks = rows;
    const [u] = await c.query(
      'SELECT task_id, owner, role, model, COUNT(*) calls, '
      + 'COALESCE(SUM(tokens_in),0) tin, COALESCE(SUM(tokens_out),0) tout, '
      + 'COALESCE(SUM(cost),0) cost FROM `usage` '
      + 'WHERE task_id = %s' + (sinceMs > 0 ? ' AND ts >= ' + sinceMs : '')
      + ' GROUP BY task_id, owner, role, model ORDER BY cost DESC', [ %s ]);
    out.usage = u;
  }
  if (%s !== null) {
    const [p] = await c.query('SELECT id, name FROM `projects` WHERE id = %s', [ %s ]);
    out.project = p[0] || null;
    const [u2] = await c.query(
      'SELECT task_id, owner, role, model, COUNT(*) calls, '
      + 'COALESCE(SUM(tokens_in),0) tin, COALESCE(SUM(tokens_out),0) tout, '
      + 'COALESCE(SUM(cost),0) cost FROM `usage` WHERE project_id = %s'
      + (sinceMs > 0 ? ' AND ts >= ' + sinceMs : '')
      + ' GROUP BY task_id, owner, role, model ORDER BY cost DESC', [ %s ]);
    out.project_usage = u2;
  }
  console.log(JSON.stringify(out));
  await c.end();
})().catch(e => { console.error(e.message); process.exit(1); });
"""


def kanban_usage(task_id, project_id, since_ms):
    """Per-task (and per-project) LLM spend from the kanban usage table."""
    if task_id is None and project_id is None:
        return None
    task_lit = 'null' if task_id is None else str(int(task_id))
    proj_lit = 'null' if project_id is None else str(int(project_id))
    since_lit = '0' if not since_ms else str(int(since_ms))  # JS number
    # positional args in query order (see KANBAN_QUERY): since, task_lit,
    # task x4, proj_lit, project x4
    args = [
        since_lit,
        task_lit,
        str(int(task_id)) if task_id is not None else 'null',
        str(int(task_id)) if task_id is not None else 'null',
        str(int(task_id)) if task_id is not None else 'null',
        str(int(task_id)) if task_id is not None else 'null',
        proj_lit,
        str(int(project_id)) if project_id is not None else 'null',
        str(int(project_id)) if project_id is not None else 'null',
        str(int(project_id)) if project_id is not None else 'null',
        str(int(project_id)) if project_id is not None else 'null',
    ]
    js = KANBAN_QUERY % tuple(args)
    try:
        out = subprocess.run(['docker', 'exec', 'mcp_kanban', 'node', '-e', js],
                             capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        return {'error': 'docker not available on this host — the kanban '
                         'usage table is thor-only (docker exec mcp_kanban); '
                         'run without --task/--project for a GPU/key-only report'}
    except PermissionError:
        return {'error': 'no permission to run docker — the kanban usage '
                         'table is thor-only; run without --task/--project'}
    if out.returncode != 0:
        return {'error': out.stderr.strip() or f'exit {out.returncode}'}
    try:
        return json.loads(out.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {'error': f'unparseable: {out.stdout[:200]!r}'}


def kanban_section(data):
    """Render the kanban-usage section.

    Returns (lines, scope_totals) where scope_totals covers the WIDEST scope
    requested (project > task): {calls, tokens, cost_usd, by_owner}.
    Project-level rows (task_id NULL — e.g. grooming sessions) carry the
    harness-stamped owner and are shown as '— (project-level)'.
    """
    if data is None:
        return None, None
    if 'error' in data:
        return [f'_kanban usage query failed: {data["error"]}_'], None
    lines = []

    def fresh():
        return {'calls': 0, 'tokens': 0, 'cost_usd': 0.0, 'by_owner': {}}

    def add(t, u, cost):
        t['calls'] += int(u['calls'])
        t['tokens'] += int(u['tin']) + int(u['tout'])
        t['cost_usd'] += cost
        owner = u.get('owner') or 'unknown'
        t['by_owner'][owner] = t['by_owner'].get(owner, 0.0) + cost

    task_totals = fresh()
    if data.get('tasks'):
        lines.append('**Tasks in scope:**')
        for t in data['tasks']:
            title = (t.get('title') or '').replace('\n', ' ').replace('|', '/')
            lines.append(f"- task `{t['id']}` ({t.get('state')}, branch "
                         f"`{t.get('branch') or '-'}`, project {t['project_id']}): {title}")
        lines.append('')
    if data.get('usage'):
        lines.append('| task | owner | role | model | calls | tokens | cost (USD) |')
        lines.append('|---|---|---|---|---|---|---|')
        for u in data['usage']:
            cost = float(u['cost'] or 0)
            add(task_totals, u, cost)
            tid = u['task_id'] if u['task_id'] is not None else '—'
            lines.append(f"| `{tid}` | {u.get('owner') or 'unknown'} | {u['role']} "
                         f"| {u['model']} | {u['calls']} "
                         f"| {int(u['tin']) + int(u['tout'])} | {cost:.4f} |")

    proj_totals = None
    if data.get('project'):
        p = data['project']
        lines.append(f"\n**Kanban project `{p['id']}` — {p['name']}** "
                     f"(all tasks + project-level):")
        if data.get('project_usage'):
            lines.append('| task | owner | role | model | calls | tokens | cost (USD) |')
            lines.append('|---|---|---|---|---|---|---|')
            proj_totals = fresh()
            for u in data['project_usage']:
                cost = float(u['cost'] or 0)
                add(proj_totals, u, cost)
                tid = u['task_id'] if u['task_id'] is not None else '— (project-level)'
                lines.append(f"| `{tid}` | {u.get('owner') or 'unknown'} "
                             f"| {u.get('role') or '-'} | {u['model']} | {u['calls']} "
                             f"| {int(u['tin']) + int(u['tout'])} | {cost:.4f} |")

    if not lines:
        lines = ['_No kanban usage rows in the window._']
    for t in (task_totals, proj_totals):
        if t:
            t['cost_usd'] = round(t['cost_usd'], 4)
            for o in t['by_owner']:
                t['by_owner'][o] = round(t['by_owner'][o], 4)
    scope = proj_totals if proj_totals else (task_totals or None)
    return lines, scope


# ---------------------------------------------------------- LiteLLM keys
def litellm_keys(master_key):
    req = urllib.request.Request(f'{LITELLM_URL}/spend/keys',
                                 headers={'Authorization': f'Bearer {master_key}'})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read())
    rows = data if isinstance(data, list) else data.get('data', data.get('keys', []))
    state = {}
    try:
        with open(SPEND_STATE) as f:
            state = json.load(f)
    except (OSError, ValueError):
        pass
    keys = []
    for row in rows:
        alias = row.get('key_alias') or (row.get('token') or '?')[:12]
        total = float(row.get('spend', 0) or 0)
        entry = {'alias': alias, 'total_usd': round(total, 2)}
        s = state.get(alias)
        if isinstance(s, dict) and 'total' in s:
            entry['spend_24h_usd'] = round(max(total - float(s['total']), 0.0), 2)
        keys.append(entry)
    keys.sort(key=lambda k: k['total_usd'], reverse=True)
    return keys


def keys_section(keys):
    lines = ['| key | total (USD) | 24h (USD) |', '|---|---|---|']
    for k in keys:
        h24 = k.get('spend_24h_usd')
        lines.append(f"| {k['alias']} | {k['total_usd']:.2f} "
                     f"| {f'{h24:.2f}' if h24 is not None else '—'} |")
    lines.append('\n> Direct writer/critic calls (e.g. `matrix-copywriter` via the '
                 'story-studio `llm_call.py` from task containers) are NOT in the '
                 'kanban usage table — they land on the calling LiteLLM key. A key '
                 'whose 24h number jumps during a creative run is carrying '
                 'project-attributable LLM spend.')
    return lines


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--slug', help='creative project slug (client-tag prefix, '
                                   'e.g. static_saints_story)')
    ap.add_argument('--task', type=int, help='kanban task id (LLM usage scope)')
    ap.add_argument('--project', type=int, help='kanban project id (LLM usage scope)')
    ap.add_argument('--since', help='window start: YYYY-MM-DD, ISO datetime, '
                                    'or 2h/30m/7d')
    ap.add_argument('--out', help='write the Markdown report to this path '
                                  '(also printed to stdout)')
    ap.add_argument('--snapshot', action='store_true',
                    help='publish-time rollup: register the project\'s GPU '
                     'cost snapshot in the project store (requires --slug '
                     'and a reachable pipeline)')
    ap.add_argument('--json', action='store_true', help='print raw JSON instead')
    args = ap.parse_args()
    if not (args.slug or args.task or args.project):
        ap.error('at least one of --slug / --task / --project is required')
    if args.snapshot and not args.slug:
        ap.error('--snapshot requires --slug')

    since_iso, since_ms = parse_since(args.since)
    as_of = datetime.now(timezone.utc).isoformat(timespec='seconds')
    result = {'as_of': as_of, 'slug': args.slug, 'task': args.task,
              'project': args.project, 'since': since_iso}

    # 1. GPU jobs
    if args.slug:
        try:
            jobs, truncated, matched = pipeline_jobs(args.slug, since_iso)
            result['jobs'] = {'jobs': jobs, 'truncated': truncated,
                              'matched_variant': matched}
        except Exception as e:  # noqa: BLE001 — report, don't crash
            result['jobs'] = {'error': str(e)}
        if args.snapshot:
            j = result['jobs']
            if 'error' in j:
                result['snapshot'] = {'error': f'ledger unreachable: {j["error"]}'}
            else:
                try:
                    asset_path, resp, stats = snapshot_to_store(
                        args.slug, j['jobs'], j['truncated'],
                        j.get('matched_variant'), since_iso)
                    result['snapshot'] = {'asset_path': asset_path,
                                          'response': resp, 'stats': stats}
                except Exception as e:  # noqa: BLE001
                    result['snapshot'] = {'error': str(e)}
    # 2. kanban LLM
    if args.task is not None or args.project is not None:
        try:
            result['kanban'] = kanban_usage(args.task, args.project, since_ms)
        except subprocess.TimeoutExpired:
            result['kanban'] = {'error': 'kanban query timed out (60s)'}
        except OSError as e:  # docker missing/unexecutable etc.
            result['kanban'] = {'error': f'kanban query failed: {e}'}
    # 3. key context
    master_key = env_get('LITELLM_MASTER_KEY')
    if not master_key:
        result['keys'] = {'error': 'LITELLM_MASTER_KEY not found (.env or env)'}
    else:
        try:
            result['keys'] = litellm_keys(master_key)
        except Exception as e:  # noqa: BLE001
            result['keys'] = {'error': str(e)}

    # graceful degradation: at least one source must have answered, else exit 1
    def any_source_ok():
        for k in ('jobs', 'kanban', 'keys'):
            v = result.get(k)
            if isinstance(v, dict) and 'error' in v:
                continue
            return True
        return False

    if args.json:
        print(json.dumps(result, indent=2))
        sys.exit(0 if any_source_ok() else 1)

    # --------------------------------------------------------- markdown
    md = []
    title = f'# Creative Spend Report — {args.slug or "n/a"}'
    md.append(title)
    md.append(f'\n- as_of: {as_of}')
    if since_iso:
        md.append(f'- window: since {since_iso}')
    if args.task is not None:
        md.append(f'- kanban task: {args.task}')
    if args.project is not None:
        md.append(f'- kanban project: {args.project}')
    md.append('- sources: media pipeline job ledger (durable; result files '
              '14-day retention), kanban `usage` table, LiteLLM /spend/keys')

    gpu_cost, kb_cost, kb_owners = 0.0, 0.0, ''
    if 'jobs' in result:
        md.append('\n## GPU jobs (media pipeline ledger)\n')
        j = result['jobs']
        if 'error' in j:
            md.append(f'_pipeline ledger unavailable: {j["error"]}_')
        else:
            if j.get('matched_variant') and j['matched_variant'] != args.slug:
                md.append(f'> client-tag prefix matched as '
                          f'`{j["matched_variant"]}` (slug variant of '
                          f'`{args.slug}`)\n')
            lines, stats = jobs_section(j['jobs'], j['truncated'],
                                        j.get('matched_variant'), args.slug)
            md.extend(lines)
            if stats['jobs']:
                md.append(f'\nTotals: **{stats["jobs"]} jobs** '
                          f'({", ".join(f"{v} {k}" for k, v in sorted(stats["by_status"].items()))}), '
                          f'wall-time {stats["wall_time_s"]} s, '
                          f'GPU cost **${stats["cost_usd"]:.4f}**')
                gpu_cost = stats['cost_usd']

    if 'snapshot' in result and not args.json:
        md.append('\n## Publish-time snapshot\n')
        s = result['snapshot']
        if 'error' in s:
            md.append(f'_snapshot registration failed: {s["error"]}_')
        else:
            route = s.get('response', {}).get('route', '?')
            md.append(f'- registered `{s["asset_path"]}` in the project store '
                      f'(route: {route})')
            md.append(f"- rollup: {s['stats']['jobs']} jobs, "
                      f"${s['stats']['cost_usd']:.4f} GPU")

    if 'kanban' in result:
        md.append('\n## LLM spend (kanban usage — orchestrator + grooming sessions)\n')
        lines, scope = kanban_section(result['kanban'])
        if lines is None:
            md.append('_no kanban scope given_')
        else:
            md.extend(lines)
            if scope:
                owners = ', '.join(f'{o}: ${v:.4f}'
                                   for o, v in sorted(scope['by_owner'].items()))
                md.append(f'\nScope totals: **{scope["cost_usd"]:.4f} USD** across '
                          f'{scope["calls"]} calls, {scope["tokens"]:,} tokens '
                          f'(by owner — {owners})')
                kb_cost = scope['cost_usd']
                kb_owners = owners

    if 'keys' in result:
        md.append('\n## LiteLLM key context (totals, not project-attributed)\n')
        k = result['keys']
        if 'error' in k:
            md.append(f'_key totals unavailable: {k["error"]}_')
        else:
            md.extend(keys_section(k))

    md.append('\n## Bottom line\n')
    md.append(f'- GPU (attributable, client-tagged): **${gpu_cost:.4f}**')
    if 'kanban' in result:
        extra = f' (by owner — {kb_owners})' if kb_owners else ''
        md.append(f'- LLM kanban sessions (attributable, task/project): '
                  f'**${kb_cost:.4f}**{extra}')
    md.append(f'- **Attributable project cost: ${gpu_cost + kb_cost:.4f}**')
    md.append('- Direct writer/critic LLM calls ride the LiteLLM key totals above '
              '(no per-project split available — Q8 visibility, not a cap).')

    report = '\n'.join(md) + '\n'
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, 'w') as f:
            f.write(report)
        print(f'wrote {args.out}', file=sys.stderr)
    print(report)
    if not any_source_ok():
        sys.exit(1)


if __name__ == '__main__':
    main()
