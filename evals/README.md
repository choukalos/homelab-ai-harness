# evals/ — Golden suite + eval harness (harness_todo.md P0-1)

The objective arbiter for every harness change. Read
`docs/harness/EVAL_PROTOCOL.md` (comparison protocol + baseline refresh)
and `docs/harness/ABLATION.md` (quarterly removal evidence) first.

- `golden.py` — runner + comparator (`validate` / `self-test` / `run` / `compare`)
- `fixtures/fNN.json` — frozen task evals mined from real failures (never
  edit in place: bump `version`)
- `baselines.json` + `baselines.py` — P0a artifact baselines (song, comic,
  infographic, presentation, brief, video) with sha256 drift checks
- `pairs.json` + `pairs.py` — P0-2 successful artifact + workflow-config
  pairs (query per skill as few-shot context; `verify` checks paths,
  hashes, git-tracking)
- `preserved.json` + `preservation.py` — P0-2 removal-protection registry
  (Principle 2: `verify` fails when a preserved surface is deleted without
  ablation evidence + approval)
- `results/` — run + comparison records (commit with the change measured)

Host tests (plain python3, no pytest):

```bash
python3 evals/golden.py validate     # 24 fixtures, 0 errors
python3 evals/golden.py self-test    # 23 checks incl. no-op comparison proof
python3 evals/baselines.py verify    # 6/6 baselines match
python3 evals/pairs.py verify        # 6/6 artifact+config pairs verified
python3 evals/preservation.py verify # preserved surfaces intact
```

Inventory + protection policy: `docs/harness/PRESERVATION.md`.