#!/usr/bin/env python3
"""Creative regression runner (studio plan P5).

Runs the fixed challenge set (references/challenges.json) against the
creative stack — matrix-copywriter (writer), matrix-main (critic), and
the media pipeline (Qwen-Image-2.1, ACE-Step) — and records a
machine-checkable result: per-challenge deterministic checks, wall-time,
tokens, cost. A run is a MEASUREMENT, not a vibe: results land in
docs/creative-regression/results/ and are diffed against the previous run
so a model or skill change is measured.

No-conflict rules (the smoke run is live work):
- GPU challenges are SKIPPED (not queued) when the pipeline queue is busy
  (running or queued jobs > 0) unless --force-gpu.
- LLM challenges are time-boxed per challenge; a timeout is recorded as an
  error, never retried into the budget.
- GPU jobs are tagged client=creative-regression/<challenge-id> so the
  durable ledger + creative_spend.py can attribute them.

Sources (read/write as noted):
  - LiteLLM proxy /v1/chat/completions + /model/info (catalog rates for
    cost) (LITELLM_KEY_INTERNAL from /home/chuck/homelab/.env — the
    internal-service key, access to all aliases; fallback
    LITELLM_MASTER_KEY)
  - Media pipeline: POST /images, POST /music, GET /jobs/{id}, GET /health
    (default http://192.168.4.55:8189; override MEDIA_PIPELINE_URL)

Reasoning-model note:
  matrix-copywriter (gemma4:31b) and matrix-main (nemo chonk 95B) are
  REASONING models — their reasoning tokens count against max_tokens. A
  budget below the reasoning length returns EMPTY content (the text lands
  in the reasoning field). The runner enforces MODEL_MAX_TOKEN_FLOORS so
  a challenge's max_tokens is a content target, not a total budget;
  empty content is still recorded as an explicit error with a diagnostic
  (budget exhaustion), never as a cascade of check failures.

Usage:
  python3 run.py --dry-run
  python3 run.py --tag baseline --category writing
  python3 run.py --tag baseline --gpu
  python3 run.py --tag post-model-swap --only w01,c01,m01
  python3 run.py --tag baseline --json
"""
import argparse
import glob
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
ENV_FILE = os.path.join(REPO_ROOT, '.env')
CHALLENGES_FILE = os.path.join(os.path.dirname(__file__), '..', 'references', 'challenges.json')
RESULTS_DIR = os.path.join(REPO_ROOT, 'docs', 'creative-regression', 'results')
LITELLM_URL = os.environ.get('LITELLM_PROXY_URL', 'http://192.168.4.54:4000').rstrip('/')
PIPELINE_URL = os.environ.get('MEDIA_PIPELINE_URL', 'http://192.168.4.55:8189').rstrip('/')
TERMINAL = ('done', 'error', 'timeout', 'killed')
# Reasoning-model token floors: effective max_tokens = max(challenge
# max_tokens, floor). Calibrated 2026-11-29 against the v1 baseline:
# w07/c01 produced empty content at their set budgets (600/1500) and
# completed with content at 4000 (152 s / 18 s, queue idle); w04 then
# exhausted 4000 on reasoning alone (150-word scene, gemma4:31b), so the
# copywriter floor is 8000 — story-studio's llm_call.py proven default
# for full-chapter writing. matrix-main is the new critic alias; its
# reasoning budget must be calibrated against a fresh v2 baseline.
MODEL_MAX_TOKEN_FLOORS = {
    'matrix-copywriter': 8000,
    'matrix-main': 4000,
}
CHECK_TYPES = {
    'word_count_range', 'line_count_range', 'contains_all',
    'contains_any_count', 'not_contains', 'max_occurrences', 'ends_with',
    'json_valid', 'json_has_keys', 'json_array_min_len', 'job_done',
}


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


# ------------------------------------------------------------------ checks
def strip_fences(text):
    t = text.strip()
    m = re.match(r'^```(?:json)?\s*(.*?)\s*```$', t, re.DOTALL)
    return m.group(1) if m else t


def run_check(spec, output, job):
    """One deterministic check -> {name, pass, detail}."""
    name = spec['name']
    text = output or ''
    low = text.lower()
    try:
        if name == 'word_count_range':
            n = len(text.split())
            ok = spec['min'] <= n <= spec['max']
            return {'name': name, 'pass': ok, 'detail': f'{n} words (want {spec["min"]}-{spec["max"]})'}
        if name == 'line_count_range':
            n = len([l for l in text.splitlines() if l.strip()])
            ok = spec['min'] <= n <= spec['max']
            return {'name': name, 'pass': ok, 'detail': f'{n} non-empty lines (want {spec["min"]}-{spec["max"]})'}
        if name == 'contains_all':
            missing = [s for s in spec['all'] if s.lower() not in low]
            return {'name': name, 'pass': not missing,
                    'detail': f'missing: {missing}' if missing else 'all present'}
        if name == 'contains_any_count':
            hits = sorted({s for s in spec['any'] if s.lower() in low})
            ok = len(hits) >= spec['min']
            return {'name': name, 'pass': ok,
                    'detail': f'{len(hits)}/{spec["min"]}+ of: {hits}'}
        if name == 'not_contains':
            found = [s for s in spec['all'] if s.lower() in low]
            return {'name': name, 'pass': not found,
                    'detail': f'found forbidden: {found}' if found else 'clean'}
        if name == 'max_occurrences':
            n = low.count(spec['text'].lower())
            ok = n <= spec['max']
            return {'name': name, 'pass': ok,
                    'detail': f"'{spec['text']}' x{n} (max {spec['max']})"}
        if name == 'ends_with':
            lines = [l for l in text.splitlines() if l.strip()]
            last = lines[-1].rstrip() if lines else ''
            ok = any(last.endswith(s) for s in spec['any'])
            return {'name': name, 'pass': ok,
                    'detail': f'last line ends: ...{last[-40:]!r}'}
        if name == 'json_valid':
            try:
                json.loads(strip_fences(text))
                return {'name': name, 'pass': True, 'detail': 'valid JSON'}
            except ValueError as e:
                return {'name': name, 'pass': False, 'detail': f'invalid JSON: {e}'}
        if name == 'json_has_keys':
            try:
                obj = json.loads(strip_fences(text))
                missing = [k for k in spec['keys'] if k not in (obj if isinstance(obj, dict) else {})]
                return {'name': name, 'pass': not missing,
                        'detail': f'missing keys: {missing}' if missing else 'all keys present'}
            except ValueError as e:
                return {'name': name, 'pass': False, 'detail': f'not JSON: {e}'}
        if name == 'json_array_min_len':
            try:
                arr = json.loads(strip_fences(text))
                n = len(arr) if isinstance(arr, list) else 0
                ok = n >= spec['min']
                return {'name': name, 'pass': ok, 'detail': f'{n} entries (want {spec["min"]}+)'}
            except ValueError as e:
                return {'name': name, 'pass': False, 'detail': f'not a JSON array: {e}'}
        if name == 'job_done':
            st = (job or {}).get('status')
            ok = st == 'done'
            err = (job or {}).get('error')
            return {'name': name, 'pass': ok,
                    'detail': f'job status={st}' + (f' error={err}' if err else '')}
        return {'name': name, 'pass': False, 'detail': f'unknown check type (validation bug)'}
    except Exception as e:  # noqa: BLE001 — a check bug is a failed check, not a crash
        return {'name': name, 'pass': False, 'detail': f'check error: {e}'}


# ------------------------------------------------------------------ LLM
def model_rates():
    """{model: (input_rate, output_rate)} from the proxy catalog.

    Rates live under each entry's nested 'model_info' dict (verified
    2026-11-29: matrix-copywriter 1e-07/1e-07, legacy matrix-coder
    7.5e-07/4.5e-06 $/token; matrix-main is 3e-06/1.5e-05 $/token).
    A model with no configured rates is absent
    from the map — its cost is recorded null (shown as '—'), never $0.00.
    Failure to fetch (proxy down) degrades to {} — the run proceeds,
    costs unknown.
    """
    key = env_get('LITELLM_KEY_INTERNAL') or env_get('LITELLM_MASTER_KEY')
    try:
        req = urllib.request.Request(
            f'{LITELLM_URL}/model/info',
            headers={'Authorization': f'Bearer {key}'})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read())
    except Exception:  # noqa: BLE001 — cost is a nicety, the run is not
        return {}
    entries = data.get('data', data) if isinstance(data, dict) else data
    rates = {}
    for m in entries or []:
        name = m.get('model_name')
        info = m.get('model_info') or {}
        i, o = info.get('input_cost_per_token'), info.get('output_cost_per_token')
        if name and (i or o):
            rates[name] = (float(i or 0), float(o or 0))
    return rates


def llm_call(model, system, prompt, max_tokens, temperature, timeout):
    payload = {
        'model': model,
        'messages': (([{'role': 'system', 'content': system}] if system else [])
                     + [{'role': 'user', 'content': prompt}]),
        'max_tokens': max_tokens,
        'temperature': temperature,
    }
    key = env_get('LITELLM_KEY_INTERNAL') or env_get('LITELLM_MASTER_KEY')
    req = urllib.request.Request(
        f'{LITELLM_URL}/v1/chat/completions',
        data=json.dumps(payload).encode(),
        headers={'Content-Type': 'application/json',
                 'Authorization': f'Bearer {key}'},
        method='POST')
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read())
    wall = time.time() - t0
    msg = data['choices'][0]['message']
    content = msg.get('content') or ''
    usage = data.get('usage') or {}
    det = usage.get('completion_tokens_details') or {}
    reasoning = (det.get('reasoning_tokens')
                 or len(msg.get('reasoning_content') or '') // 4)  # ~4 chars/token
    return content, usage, wall, reasoning


# ------------------------------------------------------------------ GPU
def queue_counts():
    with urllib.request.urlopen(f'{PIPELINE_URL}/health', timeout=15) as r:
        h = json.loads(r.read())
    q = (h.get('queue') or {}).get('counts') or {}
    return int(q.get('running', 0)), int(q.get('queued', 0))


def submit_gpu(ch):
    flow = ch['flow']
    p = dict(ch.get('params') or {})
    p['user'] = 'chuck'
    p['client'] = f"creative-regression/{ch['id']}"
    if flow == 'images':
        for k, v in {'width': 1280, 'height': 720, 'seed': 42,
                     'steps': 25, 'model': 'qwen21'}.items():
            p.setdefault(k, v)
        endpoint = '/images'
    elif flow == 'music':
        p.setdefault('seed', 42)
        p.setdefault('duration', 30)
        endpoint = '/music'
    else:
        raise ValueError(f'unknown flow {flow!r}')
    req = urllib.request.Request(
        f'{PIPELINE_URL}{endpoint}', data=json.dumps(p).encode(),
        headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())['job_id']


def poll_job(jid, timeout):
    t0 = time.time()
    last = {'job_id': jid, 'status': 'pending'}
    while time.time() - t0 < timeout:
        with urllib.request.urlopen(f'{PIPELINE_URL}/jobs/{jid}', timeout=30) as r:
            last = json.loads(r.read())
        if last.get('status') in TERMINAL:
            return last
        time.sleep(10)
    return {**last, 'status': 'timeout-runner-budget'}


# ------------------------------------------------------------------ run
def load_challenges():
    with open(CHALLENGES_FILE) as f:
        return json.load(f)


def validate_set(data):
    errs = []
    seen = set()
    for ch in data.get('challenges', []):
        cid = ch.get('id', '?')
        if cid in seen:
            errs.append(f'{cid}: duplicate id')
        seen.add(cid)
        if ch.get('category') not in ('writing', 'critic', 'visual', 'music'):
            errs.append(f'{cid}: bad category {ch.get("category")!r}')
        if 'flow' in ch and ch['flow'] not in ('images', 'music'):
            errs.append(f'{cid}: bad flow {ch["flow"]!r}')
        if 'flow' not in ch and not ch.get('model'):
            errs.append(f'{cid}: needs model or flow')
        for spec in ch.get('checks', []):
            if spec.get('name') not in CHECK_TYPES:
                errs.append(f'{cid}: unknown check type {spec.get("name")!r}')
    return errs


def run_challenge(ch, gpu_ok, rates):
    rec = {'id': ch['id'], 'category': ch['category'],
           'model': ch.get('model', ch.get('flow')),
           'checks': [], 'status': 'pass'}
    if 'flow' in ch:
        if not gpu_ok:
            rec['status'] = 'skip'
            rec['error'] = 'gpu queue busy (no-conflict rule) — re-run with queue idle or --force-gpu'
            return rec
        jid = submit_gpu(ch)
        rec['job_id'] = jid
        job = poll_job(jid, ch.get('timeout_s', 900))
        rec['wall_time_s'] = round(float(job.get('duration_s') or 0), 1)
        rec['cost_usd'] = round(float(job.get('cost_usd') or 0), 4)
        rec['job_status'] = job.get('status')
        rec['job_error'] = job.get('error')
        output = json.dumps(job.get('output')) if job.get('output') is not None else ''
    else:
        # Reasoning-model floor: the challenge's max_tokens is a CONTENT
        # target; the effective budget also has to cover reasoning tokens.
        budget = max(ch.get('max_tokens', 2000),
                     MODEL_MAX_TOKEN_FLOORS.get(ch['model'], 0))
        rec['max_tokens_effective'] = budget
        try:
            content, usage, wall, reasoning = llm_call(
                ch['model'], ch.get('system'), ch['prompt'],
                budget, ch.get('temperature', 0.7),
                ch.get('timeout_s', 300))
            rec['wall_time_s'] = round(wall, 1)
            rec['tokens_in'] = usage.get('prompt_tokens', 0)
            rec['tokens_out'] = usage.get('completion_tokens', 0)
            rec['reasoning_tokens'] = reasoning
            i, o = rates.get(ch['model'], (None, None))
            if i is not None:
                rec['cost_usd'] = round(
                    rec['tokens_in'] * i + rec['tokens_out'] * o, 6)
            else:
                rec['cost_usd'] = None  # no catalog rate — unknown, not $0
            rec['output_preview'] = content[:200].replace('\n', ' ')
            if not content.strip():
                # Reasoning consumed the whole budget (the gemma/qwen3
                # pitfall). An explicit error, not 10 trivial check fails:
                # the measurement is "budget exhaustion", not "model
                # wrote nothing".
                rec['status'] = 'error'
                rec['error'] = (f'empty content — reasoning consumed '
                                f'{reasoning} of {budget} tokens '
                                f'(budget exhaustion; raise '
                                f'MODEL_MAX_TOKEN_FLOORS["{ch["model"]}"])')
                return rec
            output = content
        except Exception as e:  # noqa: BLE001 — record, continue
            rec['status'] = 'error'
            rec['error'] = str(e)
            rec['checks'] = [{'name': 'llm_call', 'pass': False, 'detail': str(e)}]
            return rec
    rec['checks'] = [run_check(spec, output, job if 'flow' in ch else None)
                     for spec in ch.get('checks', [])]
    if any(c['pass'] is False for c in rec['checks']):
        rec['status'] = 'fail'
    return rec


def previous_run(results_dir, exclude=''):
    files = sorted(glob.glob(os.path.join(results_dir, '*.json')))
    files = [f for f in files if not f.endswith('.partial.json')
             and os.path.basename(f) != exclude]
    if not files:
        return None, None
    with open(files[-1]) as f:
        prev = json.load(f)
    return prev, os.path.basename(files[-1])


def diff_summary(run, prev):
    if not prev:
        return None
    prev_by_id = {c['id']: c for c in prev.get('challenges', [])}
    rows = []
    for c in run['challenges']:
        p = prev_by_id.get(c['id'])
        if not p:
            rows.append({'id': c['id'], 'prev': '—', 'now': c['status'],
                         'cost_delta': None})
            continue
        nc, pc = c.get('cost_usd'), p.get('cost_usd')
        delta = (round(nc - pc, 4)
                 if nc is not None and pc is not None else None)
        rows.append({'id': c['id'], 'prev': p['status'], 'now': c['status'],
                     'cost_delta': delta})
    return {'prev_file': prev.get('meta', {}).get('file'),
            'prev_tag': prev.get('meta', {}).get('tag'),
            'rows': rows}


def render_md(run, diff):
    meta = run['meta']
    lines = [f"# Creative Regression — {meta['tag']}", '',
             f"- as_of: {meta['as_of']}",
             f"- key: {meta['key']}",
             f"- pipeline queue at run start: {meta['queue']}"]
    if meta.get('skipped_gpu_reason'):
        lines.append(f"- GPU challenges skipped: {meta['skipped_gpu_reason']}")
    lines += ['', '## Results', '',
              '| id | category | model | status | checks | wall (s) | tokens | cost (USD) |',
              '|---|---|---|---|---|---|---|---|']
    for c in run['challenges']:
        checks = ', '.join(f"{c['name']}{'✓' if c['pass'] else '✗'}"
                           for c in c['checks']) or '—'
        tok = (f"{c.get('tokens_in', 0)}/{c.get('tokens_out', 0)}"
               if c.get('tokens_in') is not None else '—')
        cost = (f"{c['cost_usd']:.4f}" if c.get('cost_usd') is not None
                else '—')
        lines.append(f"| {c['id']} | {c['category']} | {c['model']} | "
                     f"**{c['status']}** | {checks} | {c.get('wall_time_s', '—')} "
                     f"| {tok} | {cost} |")
        if c.get('error'):
            lines.append(f"| | | | | ↳ {c['error'][:120]} | | | |")
    s = run['summary']
    cost_note = ''
    if s.get('cost_unknown_llm'):
        cost_note = (f" — {s['cost_unknown_llm']} LLM challenge(s) have no "
                     f"catalog rate (shown as —, excluded from totals)")
    lines += ['', '## Totals', '',
              f"- by category: " + ', '.join(
                  f"{k}: {v['pass']} pass / {v['fail']} fail / "
                  f"{v['error']} error / {v['skip']} skip"
                  for k, v in s['by_category'].items()),
              f"- total cost: **${s['total_cost_usd']:.4f}** "
              f"(LLM {s['llm_cost_usd']:.4f} + GPU {s['gpu_cost_usd']:.4f})"
              f"{cost_note}",
              f"- total wall-time: {s['total_wall_s']} s"]
    if diff:
        lines += ['', f"## Delta vs {diff['prev_tag'] or diff['prev_file']}", '',
                  '| id | prev | now | cost Δ (USD) |', '|---|---|---|---|']
        for r in diff['rows']:
            d = f"{r['cost_delta']:+.4f}" if r['cost_delta'] is not None else '—'
            flag = ' **←**' if r['prev'] != r['now'] else ''
            lines.append(f"| {r['id']} | {r['prev']} | {r['now']} | {d} |{flag}")
        lines += ['', 'Read: a model/skill change is a REGRESSION if a stable '
                      'challenge flips pass→fail/error or its cost jumps '
                      'materially without a prompt change. Wall-time deltas '
                      'track the writer-XOR degradation (GPU contention).']
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tag', default='run', help='run tag (baseline, post-model-swap, ...)')
    ap.add_argument('--only', help='comma-separated challenge ids')
    ap.add_argument('--category', choices=['writing', 'critic', 'visual', 'music'])
    ap.add_argument('--gpu', action='store_true',
                    help='include GPU challenges (default: LLM only)')
    ap.add_argument('--force-gpu', action='store_true',
                    help='run GPU challenges even if the pipeline queue is busy')
    ap.add_argument('--dry-run', action='store_true',
                    help='validate the set + print the plan; no calls')
    ap.add_argument('--json', action='store_true', help='print raw JSON to stdout')
    ap.add_argument('--results-dir', default=RESULTS_DIR)
    args = ap.parse_args()

    data = load_challenges()
    errs = validate_set(data)
    if errs:
        print('challenge set validation FAILED:', file=sys.stderr)
        for e in errs:
            print(f'  - {e}', file=sys.stderr)
        sys.exit(2)

    only = set(args.only.split(',')) if args.only else None
    chs = [c for c in data['challenges']
           if (not only or c['id'] in only)
           and (not args.category or c['category'] == args.category)]
    gpu_chs = [c for c in chs if 'flow' in c]
    llm_chs = [c for c in chs if 'flow' not in c]

    queue = 'n/a'
    gpu_ok = False
    skip_reason = None
    if gpu_chs and (args.gpu or args.force_gpu):
        try:
            running, queued = queue_counts()
            queue = f'{running} running, {queued} queued'
            if args.force_gpu or (running + queued) == 0:
                gpu_ok = True
            else:
                skip_reason = (f'pipeline queue busy ({queue}) — no-conflict '
                               'rule: never queue behind live work')
        except Exception as e:  # noqa: BLE001
            skip_reason = f'pipeline health check failed: {e}'
    elif gpu_chs:
        skip_reason = 'GPU challenges not requested (use --gpu)'

    if args.dry_run:
        print(f'challenge set OK (v{data.get("version")}, '
              f'{len(data["challenges"])} challenges)')
        print(f'selected: {len(chs)} — LLM: {[c["id"] for c in llm_chs]} '
              f'GPU: {[c["id"] for c in gpu_chs]}')
        print(f'GPU gate: {"OPEN" if gpu_ok else ("SKIPPED — " + skip_reason) if gpu_chs else "n/a"}')
        print('dry run — no calls made')
        return

    as_of = datetime.now(timezone.utc).isoformat(timespec='seconds')
    ts = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    os.makedirs(args.results_dir, exist_ok=True)
    out_json = os.path.join(args.results_dir, f'{ts}-{args.tag}.json')
    out_md = os.path.join(args.results_dir, f'{ts}-{args.tag}.md')
    partial = out_json + '.partial'

    key_name = ('LITELLM_KEY_INTERNAL' if env_get('LITELLM_KEY_INTERNAL')
                else 'LITELLM_MASTER_KEY')
    rates = model_rates() if llm_chs else {}
    run = {
        'meta': {'tag': args.tag, 'as_of': as_of, 'key': key_name,
                 'queue': queue, 'skipped_gpu_reason': skip_reason,
                 'challenges_file_version': data.get('version'),
                 'file': f'{ts}-{args.tag}.json',
                 'cost_basis': ('proxy /model_info catalog rates'
                                if rates else 'rates unavailable — costs null'),
                 'model_max_token_floors': MODEL_MAX_TOKEN_FLOORS},
        'challenges': [],
    }

    def save():
        with open(partial, 'w') as f:
            json.dump(run, f, indent=1)

    for ch in chs:
        rec = run_challenge(ch, gpu_ok, rates)
        run['challenges'].append(rec)
        save()
        cost = (f"${rec['cost_usd']:.4f}" if rec.get('cost_usd') is not None
                else '$?')
        line = (f"[{rec['status']:>5}] {rec['id']} "
                f"({rec.get('wall_time_s', '—')} s, {cost}) "
                + ' '.join(c['name'] + ('✓' if c['pass'] else '✗')
                           for c in rec['checks']))
        print(line, flush=True)

    by_cat = {}
    for c in run['challenges']:
        v = by_cat.setdefault(c['category'],
                              {'pass': 0, 'fail': 0, 'error': 0, 'skip': 0})
        v[c['status']] = v.get(c['status'], 0) + 1
    llm_cost = sum(c['cost_usd'] for c in run['challenges']
                   if c.get('tokens_in') is not None
                   and c.get('cost_usd') is not None)
    cost_unknown = sum(1 for c in run['challenges']
                       if c.get('tokens_in') is not None
                       and c.get('cost_usd') is None)
    gpu_cost = sum(float(c.get('cost_usd') or 0) for c in run['challenges']
                   if c.get('job_id'))
    run['summary'] = {
        'by_category': by_cat,
        'total_cost_usd': round(llm_cost + gpu_cost, 4),
        'llm_cost_usd': round(llm_cost, 4),
        'gpu_cost_usd': round(gpu_cost, 4),
        'cost_unknown_llm': cost_unknown,
        'total_wall_s': round(sum(float(c.get('wall_time_s') or 0)
                                  for c in run['challenges']), 1),
    }
    prev, prev_name = previous_run(args.results_dir, exclude=run['meta']['file'])
    run['diff'] = diff_summary(run, prev) if prev else None
    with open(out_json, 'w') as f:
        json.dump(run, f, indent=1)
    os.unlink(partial)
    with open(out_md, 'w') as f:
        f.write(render_md(run, run['diff']))

    if args.json:
        print(json.dumps(run, indent=1))
    else:
        print(f"\nrun complete: {run['summary']['by_category']}")
        unk = (f" (+{run['summary']['cost_unknown_llm']} no-rate) "
               if run['summary']['cost_unknown_llm'] else '')
        print(f"cost ${run['summary']['total_cost_usd']:.4f} "
              f"(LLM {run['summary']['llm_cost_usd']:.4f} + "
              f"GPU {run['summary']['gpu_cost_usd']:.4f}){unk}, "
              f"wall {run['summary']['total_wall_s']} s")
        if run['diff']:
            print(f"delta vs {run['diff']['prev_tag'] or run['diff']['prev_file']}: "
                  + ', '.join(f"{r['id']} {r['prev']}→{r['now']}"
                              for r in run['diff']['rows'] if r['prev'] != r['now'])
                  or 'no status changes')
    print(f'results: {out_json}\nsummary: {out_md}')
    if any(c['status'] == 'error' for c in run['challenges']):
        sys.exit(1)


if __name__ == '__main__':
    main()
